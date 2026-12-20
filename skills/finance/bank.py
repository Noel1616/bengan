"""
skills/finance/bank.py – Bankkopplingen från terminalen.

  ./venv/bin/python -m skills.finance.bank koppla [sökväg till .pem]
      Lägger nyckeln i Nyckelringen (första gången), öppnar BankID hos banken
      och hämtar så långt bakåt som banken tillåter. Görs igen var 180:e dag.
  ./venv/bin/python -m skills.finance.bank hamta [--auto]
      Hämtar nya köp. Körs en gång om dagen av scripts/bank.sh (launchd) med
      --auto, som hoppar över om dagens hämtning redan lyckats. Ekonomisidan
      hämtar också när den öppnas, om dagens hämtning inte lyckats (fetch_if_due).
  ./venv/bin/python -m skills.finance.bank status
      Hur länge samtycket gäller, vilka konton och hur många köp som finns.
  ./venv/bin/python -m skills.finance.bank koppla-bort
      Avslutar samtycket hos banken. De köp som redan hämtats ligger kvar.

Regler (avsnittet Bankkoppling i CLAUDE.md):
  - Loggen säger ATT något hämtats, aldrig VAD: tid, ok eller fel, antal köp.
  - Har samtycket gått ut blir det en notis, sedan inga fler försök förrän
    du kopplat igen. Påminnelse en vecka innan det går ut.
  - Notis efter tre misslyckade hämtningar i rad. Notiser visar aldrig belopp
    eller butiker.
  - Hämtningen pratar aldrig med Gemini.

Adressen banken skickar dig till efter BankID står i .env som
BANK_REDIRECT_URL och måste vara samma som i Enable Bankings kontrollpanel.
Sidan behöver inte gå att öppna – du klistrar bara in adressen i terminalen.
Vilken bank som används står i .env som BANK_NAMN (standard "SEB").
"""

import argparse
import contextlib
import json
import os
import re
import secrets
import sys
import threading
import webbrowser
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from dotenv import load_dotenv

from core.logger import log_event
from core.notis import notify
from skills.finance import bank_secrets, bank_store
from skills.finance.enable_banking import BankError, ConsentExpired, EnableBanking, RateLimited

load_dotenv()

STATUS_FILE = bank_store.BANK_DIR / "status.json"
LOG_FILE = bank_store.BANK_DIR / "hamtning.log"
DEFAULT_REDIRECT = "https://localhost/bengan-bank"
CONSENT_DAYS = 180
FIRST_FETCH_DAYS = 89     # om banken inte klarar "så långt bakåt som möjligt"
OVERLAP_DAYS = 5          # hämta några dagar bakåt, ifall något bokförts sent
WARN_DAYS = 7
FAILS_BEFORE_NOTICE = 3
RETRY_MINUTES = 30        # ekonomisidan: högst ett försök per halvtimme
_fetch_lock = threading.Lock()
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


# --- Status (ingen kontodata, bara hur hämtningen gått) ------------------------

def load_status() -> dict:
    try:
        return json.loads(STATUS_FILE.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_status(status: dict) -> None:
    STATUS_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATUS_FILE.write_text(json.dumps(status, ensure_ascii=False, indent=2), encoding="utf-8")


def load_session() -> dict | None:
    raw = bank_secrets.read_secret("session")
    return json.loads(raw) if raw else None


def days_left(session: dict, now: datetime) -> int | None:
    """Hela dagar kvar av samtycket, eller None om banken inte sagt något."""
    try:
        until = datetime.fromisoformat(session["valid_until"].replace("Z", "+00:00"))
    except (KeyError, ValueError):
        return None
    return (until - now).days


# --- Nycklar ---------------------------------------------------------------------

def ensure_keys(pem_path: str | None = None) -> tuple[str, str]:
    """
    Program-id och privat nyckel från Nyckelringen. Första gången läses de från
    .pem-filen som kontrollpanelen sparade i Hämtade filer.
    """
    app_id = bank_secrets.read_secret("app_id")
    key = bank_secrets.read_secret("privat_nyckel")
    if app_id and key:
        return app_id, key

    if not pem_path:
        pem_path = input("Sökväg till .pem-filen från Enable Banking (dra in filen hit): ").strip().strip("'\"")
    path = Path(pem_path).expanduser()
    key = path.read_text(encoding="utf-8")
    if "PRIVATE KEY" not in key:
        raise BankError("filen ser inte ut som en privat nyckel")

    match = UUID.search(path.stem.lower())
    app_id = match.group(0) if match else input("Program-id (Application ID) från kontrollpanelen: ").strip()

    bank_secrets.save_secret("app_id", app_id)
    bank_secrets.save_secret("privat_nyckel", key)
    print("Nyckeln ligger nu i Nyckelringen (\"Bengan bank\").")
    print(f"Radera .pem-filen, den behövs inte längre: {path}")
    return app_id, key


def make_client() -> EnableBanking:
    app_id = bank_secrets.read_secret("app_id")
    key = bank_secrets.read_secret("privat_nyckel")
    if not (app_id and key):
        raise BankError("nyckeln saknas – kör först: python -m skills.finance.bank koppla")
    return EnableBanking(app_id, key)


# --- Koppla med BankID -------------------------------------------------------------

def parse_redirect(address: str, state: str) -> str:
    """Koden ur adressen banken skickade dig till. Kontrollerar att den hör till just den här kopplingen."""
    query = parse_qs(urlparse(address.strip()).query)
    if "error" in query:
        raise BankError(f"banken svarade {query['error'][0][:40]}")
    if query.get("state", [""])[0] != state:
        raise BankError("adressen hör inte till den här kopplingen (fel state)")
    code = query.get("code", [""])[0]
    if not code:
        raise BankError("ingen kod i adressen")
    return code


def consent_valid_until(aspsp: dict, now: datetime) -> str:
    """Högst 180 dagar, eller kortare om banken inte tillåter så lång tid."""
    days = CONSENT_DAYS
    limit = aspsp.get("maximum_consent_validity")   # sekunder
    if isinstance(limit, int) and limit > 0:
        days = min(days, limit // 86400)
    return (now + timedelta(days=days)).isoformat(timespec="seconds")


def first_fetch(client: EnableBanking, session: dict) -> int:
    """Direkt efter BankID: så långt bakåt som banken tillåter."""
    records = bank_store.load()
    new = []
    for acc in session["accounts"]:
        try:
            raws = client.transactions(acc["uid"], longest=True)
        except (ConsentExpired, RateLimited):
            raise
        except BankError:
            raws = client.transactions(acc["uid"], date_from=date.today() - timedelta(days=FIRST_FETCH_DAYS))
        new += bank_store.to_records(raws, acc["namn"], acc["hash"])
    records, added = bank_store.merge(records, new)
    bank_store.save(records)
    return added


def connect(pem_path: str | None = None) -> None:
    app_id, key = ensure_keys(pem_path)
    client = EnableBanking(app_id, key)
    aspsp = client.find_aspsp(os.environ.get("BANK_NAMN", "SEB"))
    now = datetime.now(timezone.utc)
    state = secrets.token_urlsafe(16)
    redirect = os.environ.get("BANK_REDIRECT_URL", DEFAULT_REDIRECT)

    url = client.start_auth(aspsp, redirect, state, consent_valid_until(aspsp, now))
    print("\nGodkänn med BankID i webbläsaren (bara läsrätt).")
    print("Efteråt skickas du till en adress som börjar med", redirect)
    print("Sidan behöver inte gå att öppna. Kopiera hela adressen och klistra in den här.\n")
    webbrowser.open(url)
    code = parse_redirect(input("Adress: "), state)

    session = client.create_session(code)
    # Banken kan ge kontona i ny ordning: behåll namnen från förra kopplingen.
    records = bank_store.load()
    session["accounts"] = bank_store.keep_names(session["accounts"], records)
    if bank_store.rename(records, session["accounts"]):
        bank_store.save(records)
    bank_secrets.save_secret("session", json.dumps(session))
    save_status({"senast_ok": None, "misslyckade": 0, "utgatt": False})
    names = ", ".join(a["namn"] for a in session["accounts"]) or "inga konton"
    print(f"Kopplat: {names}. Samtycket gäller till {session['valid_until'][:10]}.")

    added = first_fetch(client, session)
    status = load_status()
    status["senast_ok"] = now.isoformat(timespec="seconds")
    save_status(status)
    log_event("bank", status="kopplad", konton=len(session["accounts"]), nya=added)
    print(f"Hämtade {added} köp.")


# --- Daglig hämtning -------------------------------------------------------------------

def fetch_new(client: EnableBanking, session: dict, records: list[dict], today: date,
              redate: bool = False) -> tuple[list[dict], int]:
    """
    Hämtar från senaste kända dag (minus några dagar) för varje konto.

    redate=True hämtar en gång så långt bakåt som banken tillåter utan BankID
    (FIRST_FETCH_DAYS), så att redan sparade köp får köpdagen i stället för
    bokföringsdagen. Äldre köp behåller bokföringsdagen.
    """
    new = []
    for acc in session["accounts"]:
        last = bank_store.last_date(records, acc["hash"])
        start = last - timedelta(days=OVERLAP_DAYS) if last else today - timedelta(days=FIRST_FETCH_DAYS)
        if redate:
            try:
                raws = client.transactions(acc["uid"], date_from=today - timedelta(days=FIRST_FETCH_DAYS))
            except (ConsentExpired, RateLimited):
                raise
            except BankError as e:
                if not str(e).startswith("HTTP 4"):
                    raise   # nätfel eller driftstörning: försök igen nästa dag
                raws = client.transactions(acc["uid"], date_from=start)   # banken ville inte så långt bakåt
        else:
            raws = client.transactions(acc["uid"], date_from=start)
        new += bank_store.to_records(raws, acc["namn"], acc["hash"])
    return bank_store.merge(records, new)


def _failed(status: dict, reason: str) -> None:
    status["misslyckade"] = status.get("misslyckade", 0) + 1
    log_event("bank", status="fel", orsak=reason)
    if status["misslyckade"] == FAILS_BEFORE_NOTICE:
        notify("Bengan har inte kunnat hämta köp tre gånger i rad.")
    print(f"Hämtningen misslyckades: {reason}")


def done_today(status: dict, now: datetime) -> bool:
    """Har en hämtning redan lyckats i dag (svensk tid)?"""
    try:
        last = datetime.fromisoformat(status["senast_ok"])
    except (KeyError, TypeError, ValueError):
        return False
    return last.astimezone().date() == now.astimezone().date()


def fetch(client: EnableBanking | None = None, now: datetime | None = None, auto: bool = False) -> None:
    """
    En hämtning. Fel loggas med orsak men aldrig med innehåll.

    auto=True (från launchd) hoppar över om dagens hämtning redan lyckats,
    så att körningen vid inloggning inte blir en extra hämtning.
    """
    now = now or datetime.now(timezone.utc)
    status = load_status()
    session = load_session()
    if not session:
        print("Ingen bankkoppling. Kör: python -m skills.finance.bank koppla")
        return
    if auto and done_today(status, now):
        print("Redan hämtat i dag.")
        return
    if status.get("utgatt"):
        print("Bankkopplingen har gått ut. Förnya med: python -m skills.finance.bank koppla")
        return

    left = days_left(session, now)
    try:
        if left is not None and left < 0:
            raise ConsentExpired("samtycket har gått ut")   # ingen idé att fråga banken
        client = client or make_client()
        redate = not status.get("kopdag")
        records, added = fetch_new(client, session, bank_store.load(), now.date(), redate=redate)
        bank_store.save(records)
    except ConsentExpired:
        status["utgatt"] = True
        log_event("bank", status="fel", orsak="samtycke utgått")
        notify("Bankkopplingen har gått ut. Förnya den med BankID.")
        print("Samtycket har gått ut. Förnya med: python -m skills.finance.bank koppla")
    except RateLimited:
        _failed(status, "banken tillåter inte fler hämtningar just nu")
    except (BankError, bank_store.StoreError) as e:
        _failed(status, str(e))
    except Exception as e:
        # Bara feltypen – meddelandet skulle kunna innehålla data
        _failed(status, f"oväntat fel ({type(e).__name__})")
    else:
        status.update(senast_ok=now.isoformat(timespec="seconds"), misslyckade=0, kopdag=True)
        log_event("bank", status="ok", nya=added)
        print(f"Nya köp: {added}.")
        if left is not None and left <= WARN_DAYS and status.get("varnat") != now.date().isoformat():
            notify(f"Bankkopplingen går ut om {left} dagar. Förnya den med BankID.")
            status["varnat"] = now.date().isoformat()
    save_status(status)


def fetch_if_due(client: EnableBanking | None = None, now: datetime | None = None) -> None:
    """
    Körs när ekonomisidan öppnas: hämtar om dagens hämtning inte lyckats än.

    Morgonhämtningen misslyckas ofta för att nätet inte hunnit komma igång när
    datorn vaknar. När sidan öppnas är nätet igång, så då hämtar vi i stället.
    Högst ett försök per RETRY_MINUTES, så att varje omladdning inte blir ett
    nytt anrop till banken om något är fel. Utskriften hamnar i hamtning.log.
    """
    now = now or datetime.now(timezone.utc)
    with _fetch_lock:   # två sidor som öppnas samtidigt ska inte hämta två gånger
        status = load_status()
        if not load_session() or status.get("utgatt") or done_today(status, now):
            return
        try:
            tried = datetime.fromisoformat(status["senast_forsok"])
            if now - tried < timedelta(minutes=RETRY_MINUTES):
                return
        except (KeyError, TypeError, ValueError):
            pass
        save_status({**status, "senast_forsok": now.isoformat(timespec="seconds")})
        with open(LOG_FILE, "a", encoding="utf-8") as log, contextlib.redirect_stdout(log):
            print(now.astimezone().strftime("%Y-%m-%d %H:%M"), "(ekonomisidan)", end=" ")
            fetch(client, now=now, auto=True)


# --- Status och koppla bort ------------------------------------------------------------

def show_status() -> None:
    session = load_session()
    status = load_status()
    if not session:
        print("Ingen bankkoppling.")
        return
    left = days_left(session, datetime.now(timezone.utc))
    print(f"Samtycket gäller till {session.get('valid_until', '?')[:10]}"
          + (f" ({left} dagar kvar)." if left is not None else "."))
    if status.get("utgatt"):
        print("Samtycket har gått ut – kör koppla igen.")
    print("Konton:", ", ".join(a["namn"] for a in session["accounts"]) or "inga")
    try:
        print(f"Sparade köp: {len(bank_store.load())}")
    except bank_store.StoreError as e:
        print(f"Sparade köp: går inte att läsa ({e})")
    print(f"Senaste lyckade hämtning: {status.get('senast_ok') or 'ingen än'}")
    if status.get("misslyckade"):
        print(f"Misslyckade i rad: {status['misslyckade']}")


def disconnect() -> None:
    session = load_session()
    if session:
        try:
            make_client().delete_session(session["session_id"])
        except BankError as e:
            print(f"Kunde inte avsluta hos banken ({e}). Dra tillbaka samtycket i bankens app.")
    bank_secrets.delete_secret("session")
    save_status({"senast_ok": None, "misslyckade": 0, "utgatt": False})
    log_event("bank", status="bortkopplad")
    print("Bankkopplingen är avslutad. Hämtade köp ligger kvar krypterade.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="bank", description="Bengans bankkoppling (bara läsrätt).")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("koppla", help="koppla med BankID och hämta historiken")
    p.add_argument("pem", nargs="?", help=".pem-filen från Enable Banking (bara första gången)")
    h = sub.add_parser("hamta", help="hämta nya köp")
    h.add_argument("--auto", action="store_true", help="från launchd: hoppa över om redan hämtat i dag")
    sub.add_parser("status", help="visa samtycke och antal köp")
    sub.add_parser("koppla-bort", help="avsluta samtycket")
    args = parser.parse_args(argv)

    if args.cmd == "hamta":
        if args.auto:   # tid först på raden i data/bank/hamtning.log
            print(datetime.now().strftime("%Y-%m-%d %H:%M"), end=" ", flush=True)
        fetch(auto=args.auto)
        return 0
    try:
        if args.cmd == "koppla":
            connect(args.pem)
        elif args.cmd == "status":
            show_status()
        else:
            disconnect()
    except (BankError, bank_store.StoreError, OSError) as e:
        print(f"Det gick inte: {e}")
        log_event("bank", status="fel", orsak=f"{args.cmd}: {type(e).__name__}")
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\nAvbrutet. Inget har sparats.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
