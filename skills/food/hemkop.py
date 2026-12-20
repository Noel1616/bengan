"""
skills/food/hemkop.py – Läser Noels digitala kvitton från Hemköp (Mina sidor › Mina köp),
så att det han köpt kan hamna i kylen.

Så fungerar det (se avsnittet Hemköp i skills/food/CLAUDE.md):
  - Noel loggar in själv i ett fönster (`./jarvis hemkop logga-in`). Bara Hemköps
    sessionskakor sparas, i macOS Nyckelringen ("Bengan Hemköp"). Lösenord och
    BankID-koder ser Bengan aldrig. Kakan "kom ihåg mig" gäller cirka tre månader.
  - Var tredje timme hämtar servern listan över köp och kvittot (en PDF) för nya köp.
    Bengan bara läser; inget skickas eller ändras hos Hemköp.
  - Kvittot läses av vanlig kod, utan AI. Bara varorna sparas: namn, antal och vikt,
    i data/hemkop/kop.json (ignoreras av git). Priser, kortnummer, medlemsnummer och
    PDF:en sparas aldrig.
  - Går inloggningen ut kommer en notis, en gång: "Hemköp: logga in igen".

Det här skickas vart:
  - Till Hemköp (hemkop.se): listan över köp och kvittona, med Noels kakor. Inget annat.
  - Till Gemini: ingenting.
  - Loggen får antalet nya kvitton och varor, aldrig vilka varor, kakor eller belopp.

Kör från projektroten:
  python -m skills.food.hemkop logga-in    logga in (öppnar ett fönster)
  python -m skills.food.hemkop status      är du inloggad, och de senaste köpen
  python -m skills.food.hemkop hamta       hämta nya kvitton nu
  python -m skills.food.hemkop logga-ut    ta bort inloggningen ur Nyckelringen
"""

import io
import json
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import requests

from core import nycklar
from core.logger import log_event

KEYCHAIN_SERVICE = "Bengan Hemköp"
BASE = "https://www.hemkop.se"
PURCHASES = BASE + "/axfood/rest/v2/account/pagedOrderBonusCombined"
RECEIPT = BASE + "/axfood/rest/v2/order/orders/digitalreceipt/{ref}"
TIMEOUT = 30
DATA_FILE = Path(__file__).resolve().parents[2] / "data" / "hemkop" / "kop.json"
CHECK_EVERY = timedelta(hours=3)
FIRST_DAYS_BACK = 14          # första gången: köpen de senaste två veckorna

# Rader på kvittot som inte är mat
NOT_FOOD = ("PLASTKASSE", "PAPPERSKASSE", "PANT", "BATTERI", "TOALETTPAPPER", "HUSHÅLLSPAPPER")


# ---------- Inloggningen i Nyckelringen ----------

def save_session(cookies: list[dict], user_agent: str) -> None:
    nycklar.save(KEYCHAIN_SERVICE, "session", json.dumps({"kakor": cookies, "ua": user_agent}))


def read_session() -> dict | None:
    raw = nycklar.read(KEYCHAIN_SERVICE, "session")
    return json.loads(raw) if raw else None


def forget_session() -> None:
    nycklar.delete(KEYCHAIN_SERVICE, "session")


# ---------- Läsa kvittot (vanlig kod, ingen AI) ----------

ITEM = re.compile(r"^(?P<namn>.+?)\s+(?:(?P<st>\d+)st\*\S+\s+)?-?\d+,\d\d$")
WEIGHT = re.compile(r"^\s+(?P<kg>\d+,\d+)kg\*")
END = re.compile(r"^\s*Totalt \d+ var(a|or)\s*$")


def parse_receipt(text: str) -> list[dict]:
    """Varorna på ett kvitto: [{"namn": "KVARG 900G NAT 0,2%", "antal": 2}, {"namn": "LÖK RÖD", "kg": 0.15}].

    Varorna står mellan första strecklinjen och "Totalt N varor". Indragna rader är
    rabatter och pant, utom vikten ("0,150kg*39,95kr/kg") som hör till raden ovanför.
    """
    lines = text.splitlines()
    try:
        start = next(i for i, l in enumerate(lines) if l.startswith("-----")) + 1
    except StopIteration:
        return []
    items: list[dict] = []
    for line in lines[start:]:
        if END.match(line):
            break
        if not line.strip() or line.startswith("-----"):
            continue
        w = WEIGHT.match(line)
        if w:
            if items:
                items[-1]["kg"] = float(w["kg"].replace(",", "."))
                items[-1].pop("antal", None)
            continue
        if line[0].isspace():          # rabatt, klubbpris, pant
            continue
        line = line.removeprefix("* ").strip()
        m = ITEM.match(line)
        name = (m["namn"] if m else line).strip()   # utan pris: vikten står på nästa rad
        items.append({"namn": name, "antal": int(m["st"]) if m and m["st"] else 1})
    return [i for i in items if not any(word in i["namn"] for word in NOT_FOOD)]


def pdf_text(content: bytes) -> str:
    from pypdf import PdfReader
    return "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(content)).pages)


# ---------- Prata med Hemköp ----------

class NotLoggedIn(Exception):
    pass


class Hemkop:
    """En inloggad session mot Hemköps Mina sidor."""

    def __init__(self, session_data: dict | None = None):
        data = session_data or read_session()
        if not data:
            raise NotLoggedIn("Inte inloggad på Hemköp.")
        self.data = data
        self.http = requests.Session()
        self.http.headers.update({"User-Agent": data.get("ua", "Mozilla/5.0")})
        for c in data["kakor"]:
            self.http.cookies.set(c["name"], c["value"], domain=c.get("domain", ""), path=c.get("path", "/"))

    def _get(self, url: str, params: dict, want: str) -> requests.Response:
        r = self.http.get(url, params=params, timeout=TIMEOUT, allow_redirects=False)
        if r.status_code in (401, 403) or 300 <= r.status_code < 400:
            raise NotLoggedIn("Hemköp-inloggningen har gått ut.")
        r.raise_for_status()           # 5xx: Hemköp strular, prova igen senare
        if want not in (r.headers.get("content-type") or ""):
            raise NotLoggedIn("Hemköp svarade inte som inloggad.")
        return r

    def purchases(self, since: date, until: date) -> list[dict]:
        """Köpen i butik med digitalt kvitto, äldst först."""
        r = self._get(PURCHASES, {"currentPage": 0, "fromDate": since.isoformat(),
                                  "toDate": until.isoformat(), "pageSize": 200}, "json")
        out = []
        for t in r.json().get("loyaltyTransactionsInPage") or []:
            if not (t.get("digitalReceiptAvailable") and t.get("digitalReceiptReference")):
                continue
            out.append(t)
        return sorted(out, key=lambda t: t["bookingDate"])

    def receipt_text(self, t: dict) -> str:
        day = datetime.fromtimestamp(t["bookingDate"] / 1000).date().isoformat()
        r = self._get(RECEIPT.format(ref=t["digitalReceiptReference"]),
                      {"date": day, "storeId": t.get("storeCustomerId"), "source": t.get("receiptSource"),
                       "memberCardNumber": t.get("memberCardNumber")}, "pdf")
        return pdf_text(r.content)

    def keep_fresh_cookies(self) -> None:
        """Hemköp byter sessionskakan ibland; spara den nya så att inloggningen håller."""
        fresh = {(c.name, c.domain): c.value for c in self.http.cookies}
        changed = False
        for c in self.data["kakor"]:
            v = fresh.get((c["name"], c["domain"]))
            if v and v != c["value"]:
                c["value"], changed = v, True
        if changed:
            save_session(self.data["kakor"], self.data.get("ua", "Mozilla/5.0"))


# ---------- Sparade köp ----------

def load_state() -> dict:
    if DATA_FILE.exists():
        return json.loads(DATA_FILE.read_text(encoding="utf-8"))
    return {"kvitton": {}}


def save_state(state: dict) -> None:
    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = DATA_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(DATA_FILE)


def fetch_new(hk: Hemkop | None = None, today: date | None = None) -> list[dict]:
    """Hämtar kvitton som inte redan är sparade. Returnerar de nya köpen."""
    today = today or date.today()
    state = load_state()
    hk = hk or Hemkop()
    known = state["kvitton"]
    last = max((k["datum"][:10] for k in known.values()), default=None)
    since = date.fromisoformat(last) - timedelta(days=1) if last else today - timedelta(days=FIRST_DAYS_BACK)
    new = []
    for t in hk.purchases(since, today):
        ref = t["digitalReceiptReference"]
        if ref in known:
            continue
        items = parse_receipt(hk.receipt_text(t))
        when = datetime.fromtimestamp(t["bookingDate"] / 1000).isoformat(timespec="minutes")
        known[ref] = {"datum": when, "butik": t.get("storeName", ""), "varor": items}
        new.append(known[ref])
    hk.keep_fresh_cookies()
    state["kollad"] = datetime.now().isoformat(timespec="minutes")
    state.pop("utloggad", None)
    save_state(state)
    return new


def auto(now: datetime | None = None) -> None:
    """Körs varje minut av servern; hämtar bara var tredje timme. Notis en gång om utloggad."""
    now = now or datetime.now()
    state = load_state()
    if state.get("utloggad"):
        return                          # väntar på att Noel loggar in igen
    checked = state.get("kollad")
    if checked and now - datetime.fromisoformat(checked) < CHECK_EVERY:
        return
    if read_session() is None:
        return                          # aldrig inloggad: gör ingenting
    try:
        new = fetch_new(today=now.date())
    except NotLoggedIn:
        state["utloggad"] = now.isoformat(timespec="minutes")
        save_state(state)
        log_event("hemköp utloggad")
        from core import notis
        notis.notify("Hemköp: logga in igen (./jarvis hemkop logga-in), annars kommer inga nya köp till kylen.")
        return
    except requests.RequestException:
        state["kollad"] = now.isoformat(timespec="minutes")   # nätfel: prova vid nästa kontroll
        save_state(state)
        return
    if new:
        log_event("hemköp kvitton", kvitton=len(new), varor=sum(len(k["varor"]) for k in new))


# ---------- Logga in ----------

def login() -> None:
    """Öppnar ett fönster där Noel loggar in själv. Sparar bara Hemköps kakor i Nyckelringen."""
    from playwright.sync_api import sync_playwright

    print("Ett fönster öppnas. Logga in på hemkop.se. Fönstret stängs när du är inne på Mina sidor.")
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context(locale="sv-SE")
        page = context.new_page()
        page.goto(BASE + "/mina-sidor/kop")
        # Vänta (högst 10 min) tills kakan "kom ihåg mig" finns, alltså efter inloggningen
        deadline = datetime.now() + timedelta(minutes=10)
        while not any(c["name"] == "axfoodRememberMe" for c in context.cookies()):
            if datetime.now() > deadline or page.is_closed():
                browser.close()
                print("Ingen inloggning hittades. Försök igen.")
                return
            page.wait_for_timeout(1000)
        page.wait_for_timeout(2000)    # låt sidan sätta klart sina kakor
        cookies = [{"name": c["name"], "value": c["value"], "domain": c["domain"], "path": c["path"]}
                   for c in context.cookies() if "hemkop.se" in c["domain"]]
        user_agent = page.evaluate("navigator.userAgent")
        browser.close()
    save_session(cookies, user_agent)
    state = load_state()
    state.pop("utloggad", None)
    state.pop("kollad", None)          # hämta direkt vid nästa minut
    save_state(state)
    log_event("hemköp inloggad")   # bara att det hände, aldrig kakorna
    print(f"Klart. Inloggningen är sparad i Nyckelringen (\"{KEYCHAIN_SERVICE}\").")


def status() -> None:
    state = load_state()
    print("Inloggning sparad: " + ("ja" if read_session() else "nej"))
    if state.get("utloggad"):
        print(f"Utloggad sedan {state['utloggad']}. Kör: ./jarvis hemkop logga-in")
    if state.get("kollad"):
        print(f"Senast kollad: {state['kollad']}")
    for k in sorted(state["kvitton"].values(), key=lambda k: k["datum"])[-5:]:
        varor = ", ".join(v["namn"] + (f" {v['kg']} kg" if "kg" in v else f" ×{v['antal']}" if v["antal"] > 1 else "")
                          for v in k["varor"])
        print(f"  {k['datum'].replace('T', ' ')}: {varor or '(ingen mat)'}")


def main(argv: list[str]) -> None:
    cmd = argv[0] if argv else "status"
    if cmd == "logga-in":
        login()
    elif cmd == "logga-ut":
        forget_session()
        print("Inloggningen är borttagen ur Nyckelringen.")
    elif cmd == "status":
        status()
    elif cmd == "hamta":
        try:
            new = fetch_new()
        except NotLoggedIn as e:
            print(f"{e} Kör: ./jarvis hemkop logga-in")
            return
        print(f"{len(new)} nya kvitton.")
        status()
    else:
        print(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
