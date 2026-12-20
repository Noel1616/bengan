"""
interfaces/mobil.py - Bengan i mobilen, via Tailscale.

Så fungerar det:
  - Tailscale ("tailscale serve") tar emot https://<namn>.ts.net i mitt privata nät och skickar
    vidare till servern på 127.0.0.1:8080. Servern lyssnar fortfarande bara på den egna datorn,
    och bara mina egna enheter i Tailscale når adressen.
  - Adressen står i .env som MOBIL_ADRESS (t.ex. bengan-mac.tail1234.ts.net). Saknas den är
    mobilen avslagen och allt fungerar som förut.
  - En mobil parkopplas en gång: appen på Macen visar en kod (6 siffror, gäller 5 minuter, en gång),
    som skrivs in i mobilen. Mobilen får en egen nyckel i en kaka (Secure, HttpOnly, 180 dagar).
    Bara en hash av nyckeln sparas (data/mobiler.json), så filen räcker inte för att logga in.
    En mobil tas bort på sidan Mobil i appen på Macen.
  - Mobilen når bara det som står i REMOTE_PATHS (även Sälja och notiserna). Ekonomin (och loggen) är låst: den låses upp med
    en PIN-kod i 5 minuter åt gången, och den sparas aldrig i mobilen (no-store, och offlineläget
    i sw.js hoppar över den). Är ekonomin låst får Gemini inte heller använda ekonomiverktygen.
  - Mobiler kan aldrig hantera mobiler (/api/mobil är bara för Macen).
  - Genvägarna i iPhonen (mat, vikt, sömn) har ingen kaka. De använder i stället en egen
    inkorgsnyckel i headern "X-Bengan-Inkorg", som bara kan lämna saker i inkorgen
    (POST /api/inkorg/<typ>), aldrig läsa något. Nyckeln skapas och tas bort på sidan Mobil
    på datorn, visas en gång, och bara en hash sparas. Den fungerar bara via Tailscale.
  - Claude-widgeten för dryck har varken kaka eller nyckel (en nyckel ska inte ligga i widgetens
    kod). Den släpps in på mitt Tailscale-konto (MOBIL_KONTO i .env), bara till POST /api/dryck,
    som bara kan lägga till och ångra drycker och aldrig visar något.
"""

import hashlib
import hmac
import html
import json
import os
import secrets
import threading
import time
from datetime import datetime
from pathlib import Path

STORE = Path(__file__).resolve().parent.parent / "data" / "mobiler.json"
COOKIE = "bengan_mobil"
COOKIE_DAYS = 180
CODE_SECONDS = 5 * 60
CODE_ATTEMPTS = 5
UNLOCK_SECONDS = 5 * 60
PIN_ATTEMPTS = 5
PIN_LOCK_SECONDS = 15 * 60
MAX_NAME_LENGTH = 40

# Det en mobil når utan att låsa upp ekonomin. Allt annat är stängt (hellre för lite än för mycket).
REMOTE_PATHS = {
    "/", "/idag", "/kalender", "/plan", "/studier", "/mat", "/traning", "/kyl", "/salja", "/servern", "/bakgrund", "/sw.js", "/ko.js", "/manifest.json", "/ikon.png",
    "/api/chat", "/api/voice", "/api/confirm", "/api/studier", "/api/studier/klar",
    "/api/plan", "/api/agenda", "/api/mat", "/api/traning", "/api/kyl", "/api/servern", "/api/idag", "/api/kalender", "/api/kalender/ny", "/api/kalender/flytta",
    "/api/kalender/andra", "/api/kalender/ta_bort",
    "/api/push", "/api/salja",
}
REMOTE_PREFIXES = ("/api/mat/", "/api/traning/", "/api/kyl/", "/api/salja/")
# Når en mobil utan parkoppling: kopplingen, hemskärmsikonen och offlinelägets kod (ingen data)
PUBLIC_PATHS = {"/koppla", "/manifest.json", "/ikon.png", "/sw.js", "/ko.js"}

_lock = threading.Lock()
_code: dict | None = None        # {"kod", "giltig_till", "forsok"}
_unlocked: dict[str, float] = {}  # enhetens id -> när ekonomin låses igen
_pin_fails = {"antal": 0, "last_till": 0.0}


# --- Adressen ---

def remote_host() -> str | None:
    """Tailscale-adressen från .env, utan https:// och snedstreck. None om mobilen är avslagen."""
    value = os.getenv("MOBIL_ADRESS", "").strip().lower()
    value = value.removeprefix("https://").removeprefix("http://").strip("/")
    return value or None


def is_remote_host(host: str) -> bool:
    """Kommer förfrågan via Tailscale-adressen? (Tailscale skickar Host utan port.)"""
    remote = remote_host()
    return remote is not None and host.lower() in (remote, f"{remote}:443")


def remote_allows(path: str, unlocked: bool) -> bool:
    """Vad en parkopplad mobil får nå. Med upplåst ekonomi allt utom hanteringen av mobiler."""
    if path.startswith("/api/mobil"):
        return False
    if unlocked:
        return True
    return path in REMOTE_PATHS or path.startswith(REMOTE_PREFIXES)


# --- Dryckeswidgeten ---

DRINK_PATH = "/api/dryck"
ACCOUNT_HEADER = "Tailscale-User-Login"


def account_ok(login: str | None) -> bool:
    """
    Kommer förfrågan från mitt eget Tailscale-konto? "tailscale serve" skriver själv headern
    och tar bort den om avsändaren försöker sätta den. Utan MOBIL_KONTO är det alltid nej.
    """
    wanted = os.getenv("MOBIL_KONTO", "").strip().lower()
    return bool(wanted and login) and hmac.compare_digest(login.strip().lower().encode(), wanted.encode())


# --- Lagring ---

def _load() -> dict:
    try:
        return json.loads(STORE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"enheter": [], "pin": None}


def _save(data: dict) -> None:
    STORE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STORE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.chmod(tmp, 0o600)   # bara jag får läsa
    tmp.replace(STORE)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


# --- Parkoppling ---

def new_code() -> str:
    """En ny kod att skriva in i mobilen. Gäller 5 minuter och en gång; en gammal kod slutar gälla."""
    global _code
    with _lock:
        _code = {"kod": f"{secrets.randbelow(10**6):06d}", "giltig_till": time.time() + CODE_SECONDS, "forsok": 0}
        return _code["kod"]


def active_code() -> dict | None:
    with _lock:
        if _code and time.time() < _code["giltig_till"] and _code["forsok"] < CODE_ATTEMPTS:
            return {"kod": _code["kod"], "sekunder": int(_code["giltig_till"] - time.time())}
        return None


def pair(code: str, name: str) -> str | None:
    """Kopplar en mobil om koden stämmer. Returnerar mobilens nyckel (till kakan), annars None."""
    global _code
    with _lock:
        if not _code or time.time() >= _code["giltig_till"] or _code["forsok"] >= CODE_ATTEMPTS:
            return None
        _code["forsok"] += 1
        if not hmac.compare_digest(code.strip(), _code["kod"]):
            return None
        _code = None   # en gång
        token = secrets.token_urlsafe(32)
        data = _load()
        now = datetime.now().isoformat(timespec="minutes")
        data["enheter"].append({"id": secrets.token_hex(4), "namn": (name.strip() or "Mobil")[:MAX_NAME_LENGTH],
                                "hash": _hash(token), "skapad": now, "senast": now})
        _save(data)
        return token


def device_for(token: str | None) -> dict | None:
    """Den parkopplade mobilen som har nyckeln, eller None."""
    if not token:
        return None
    wanted = _hash(token)
    with _lock:
        data = _load()
        for device in data["enheter"]:
            if hmac.compare_digest(device["hash"], wanted):
                now = datetime.now().isoformat(timespec="minutes")
                if device.get("senast", "")[:13] != now[:13]:   # skriv högst en gång i timmen
                    device["senast"] = now
                    _save(data)
                return {k: device[k] for k in ("id", "namn", "skapad", "senast")}
    return None


def list_devices() -> list[dict]:
    """Mobilerna, utan nycklar (för sidan Mobil på Macen)."""
    with _lock:
        return [{k: d[k] for k in ("id", "namn", "skapad", "senast")} for d in _load()["enheter"]]


def remove(device_id: str) -> bool:
    with _lock:
        data = _load()
        kept = [d for d in data["enheter"] if d["id"] != device_id]
        if len(kept) == len(data["enheter"]):
            return False
        data["enheter"] = kept
        _save(data)
        _unlocked.pop(device_id, None)
        return True


# --- Inkorgsnyckeln för genvägarna ---

INBOX_HEADER = "X-Bengan-Inkorg"
INBOX_PREFIX = "/api/inkorg/"


def new_inbox_key() -> str:
    """En ny nyckel för genvägarna. Den gamla slutar gälla. Visas bara en gång."""
    token = secrets.token_urlsafe(32)
    now = datetime.now().isoformat(timespec="minutes")
    with _lock:
        data = _load()
        data["inkorg"] = {"hash": _hash(token), "skapad": now, "senast": None}
        _save(data)
    return token


def inbox_key_ok(token: str | None) -> bool:
    """Stämmer genvägens nyckel? Sparar när den användes senast (högst en gång i timmen)."""
    if not token:
        return False
    with _lock:
        data = _load()
        key = data.get("inkorg")
        if not key or not hmac.compare_digest(key["hash"], _hash(token)):
            return False
        now = datetime.now().isoformat(timespec="minutes")
        if (key.get("senast") or "")[:13] != now[:13]:
            key["senast"] = now
            _save(data)
        return True


def inbox_key_info() -> dict | None:
    """När nyckeln skapades och användes senast (utan nyckeln), för sidan Mobil."""
    with _lock:
        key = _load().get("inkorg")
        return {"skapad": key["skapad"], "senast": key.get("senast")} if key else None


def remove_inbox_key() -> bool:
    with _lock:
        data = _load()
        if not data.pop("inkorg", None):
            return False
        _save(data)
        return True


# --- PIN-koden för ekonomin ---

def _pin_hash(pin: str, salt: bytes) -> str:
    return hashlib.scrypt(pin.encode("utf-8"), salt=salt, n=2**14, r=8, p=1).hex()


def valid_pin(pin: str) -> bool:
    return pin.isdigit() and 4 <= len(pin) <= 8


def set_pin(pin: str) -> bool:
    if not valid_pin(pin):
        return False
    salt = secrets.token_bytes(16)
    with _lock:
        data = _load()
        data["pin"] = {"salt": salt.hex(), "hash": _pin_hash(pin, salt)}
        _save(data)
        _unlocked.clear()
    return True


def has_pin() -> bool:
    with _lock:
        return bool(_load().get("pin"))


def unlock(device_id: str, pin: str) -> str:
    """Låser upp ekonomin för en mobil i 5 minuter. Svarar "ok", "fel", "spärrad" eller "ingen_pin"."""
    with _lock:
        if time.time() < _pin_fails["last_till"]:
            return "spärrad"
        saved = _load().get("pin")
        if not saved:
            return "ingen_pin"
        if valid_pin(pin) and hmac.compare_digest(_pin_hash(pin, bytes.fromhex(saved["salt"])), saved["hash"]):
            _pin_fails["antal"] = 0
            _unlocked[device_id] = time.time() + UNLOCK_SECONDS
            return "ok"
        _pin_fails["antal"] += 1
        if _pin_fails["antal"] >= PIN_ATTEMPTS:   # fem fel i rad: vänta en kvart
            _pin_fails.update(antal=0, last_till=time.time() + PIN_LOCK_SECONDS)
            return "spärrad"
        return "fel"


def is_unlocked(device_id: str) -> bool:
    with _lock:
        return time.time() < _unlocked.get(device_id, 0)


def lock(device_id: str) -> None:
    with _lock:
        _unlocked.pop(device_id, None)


# --- Enkla sidor i mobilen (koppla och upplåsning) ---

def cookie_header(token: str) -> str:
    return f"{COOKIE}={token}; Max-Age={COOKIE_DAYS * 86400}; Path=/; Secure; HttpOnly; SameSite=Strict"


def page(title: str, body: str) -> str:
    """En liten sida i appens färger. title och body ska redan vara säkra (escape)."""
    return f"""<!DOCTYPE html><html lang="sv"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no, viewport-fit=cover">
<style>html {{ touch-action: manipulation; }}</style><script>document.addEventListener('gesturestart', e => e.preventDefault());</script>   <!-- ingen zoom i mobilappen (nyp eller dubbeltryck) -->
<meta name="theme-color" content="#F3EEE6"><title>{title}</title>
<style>
  body {{ margin: 0; min-height: 100dvh; display: grid; place-items: center; background: #F3EEE6; color: #2A2420;
         font: 16px/1.5 -apple-system, BlinkMacSystemFont, system-ui, sans-serif; -webkit-font-smoothing: antialiased; }}
  main {{ width: min(360px, calc(100% - 32px)); background: rgba(255,255,255,.8); border: 1px solid #E4DCCF;
         border-radius: 20px; padding: 26px 22px; box-shadow: 0 20px 40px -20px rgba(60,40,20,.3); }}
  h1 {{ font-family: ui-serif, "New York", Georgia, serif; font-weight: 600; font-size: 26px; letter-spacing: -0.02em; margin: 0 0 6px; }}
  p {{ color: #5A4F45; margin: 0 0 16px; }}
  input {{ width: 100%; box-sizing: border-box; font: inherit; font-size: 22px; letter-spacing: .3em; text-align: center;
          padding: 12px; border: 1px solid #D3C7B6; border-radius: 12px; background: #fff; margin-bottom: 10px; }}
  input.name {{ font-size: 16px; letter-spacing: 0; text-align: left; }}
  button {{ width: 100%; font: inherit; font-weight: 600; padding: 12px; border: 0; border-radius: 12px;
           background: #C96442; color: #fff; transition: transform .3s; }}
  button:active {{ transform: scale(.97); transition-duration: 80ms; }}
  .err {{ color: #9E4527; font-weight: 500; }}
  a {{ color: #9E4527; }}
</style></head><body><main>{body}</main></body></html>"""


def pair_page(error: str = "") -> str:
    err = f'<p class="err">{html.escape(error)}</p>' if error else ""
    return page("Koppla till Bengan", f"""<h1>Koppla mobilen</h1>
<p>Öppna Bengan på datorn, gå till <b>Mobil</b> och tryck på <b>Visa kod</b>. Skriv in koden här.</p>{err}
<form method="post" action="/koppla">
  <input name="kod" inputmode="numeric" autocomplete="one-time-code" maxlength="6" placeholder="000000" required autofocus>
  <input class="name" name="namn" maxlength="{MAX_NAME_LENGTH}" placeholder="Namn, t.ex. iPhone" value="iPhone">
  <button>Koppla</button>
</form>""")


def unlock_page(error: str = "") -> str:
    err = f'<p class="err">{html.escape(error)}</p>' if error else ""
    if not has_pin():
        return page("Ekonomin är låst", """<h1>Ekonomin är låst</h1>
<p>Sätt en PIN-kod på datorn först (Bengan → Mobil), så kan ekonomin låsas upp här i fem minuter åt gången.</p>""")
    return page("Ekonomin är låst", f"""<h1>Ekonomin är låst</h1>
<p>Skriv PIN-koden för att se ekonomin i fem minuter. Den sparas aldrig i mobilen.</p>{err}
<form method="post" action="/ekonomi/las-upp">
  <input name="pin" type="password" inputmode="numeric" autocomplete="off" maxlength="8" required autofocus>
  <button>Lås upp</button>
</form>""")
