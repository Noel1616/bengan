"""
skills/tradera/api.py – Traderas officiella REST-API (v4), med Noels app "Bengan".

Nycklarna ligger i macOS Nyckelringen ("Bengan Tradera"), aldrig i .env eller git:
  app          {"id", "nyckel", "publik"}   appens nycklar från Developer Center
  anvandare    {"id", "token", "giltig_till"} Noels godkännande (token-inloggningen)

Dokumentation: https://api.tradera.com/llms-full.txt. Varje anrop går mot riktiga Tradera –
det finns ingen testmiljö – så annonser publiceras bara när Noel tryckt "Lägg upp".
"""

import base64
import json
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

from core import nycklar

BASE = "https://api.tradera.com/v4"
KEYCHAIN_SERVICE = "Bengan Tradera"
TIMEOUT = 30
CACHE_DIR = Path(__file__).resolve().parents[2] / "data" / "tradera"
CACHE_DAYS = 7

IMAGE_FORMATS = {".gif": 0, ".jpg": 1, ".jpeg": 1, ".png": 2}
RESULT_CODES = {1: "ok", 2: "bildfel", 4: "fel", 8: "tidsgräns", 16: "försök igen",
                32: "ändring inte tillåten", 64: "för många aktiva annonser",
                128: "väntar", 256: "inte skickad"}


class NotConnected(Exception):
    """Nycklarna eller Noels godkännande saknas eller har gått ut."""


class TraderaError(Exception):
    pass


# ---------- Nyckelringen ----------

def _read(name: str) -> dict | None:
    raw = nycklar.read(KEYCHAIN_SERVICE, name)
    return json.loads(raw) if raw else None


def _write(name: str, value: dict) -> None:
    nycklar.save(KEYCHAIN_SERVICE, name, json.dumps(value))


def save_app(app_id: int, app_key: str, public_key: str) -> None:
    _write("app", {"id": int(app_id), "nyckel": app_key.strip(), "publik": public_key.strip()})


def save_user(user_id: int, token: str, expires: str | None) -> None:
    _write("anvandare", {"id": int(user_id), "token": token, "giltig_till": expires})


def read_app() -> dict | None:
    return _read("app")


def token_expiry() -> datetime | None:
    user = _read("anvandare")
    if not user or not user.get("giltig_till"):
        return None
    try:
        t = datetime.fromisoformat(user["giltig_till"].replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


# ---------- Anropen ----------

class Tradera:
    def __init__(self, need_user: bool = True):
        app = _read("app")
        if not app:
            raise NotConnected("Tradera är inte kopplat. Kör ./jarvis tradera koppla.")
        self.http = requests.Session()
        self.http.headers.update({"X-App-Id": str(app["id"]), "X-App-Key": app["nyckel"],
                                  "Accept": "application/json"})
        self.user_id = None
        user = _read("anvandare")
        if user:
            self.user_id = user["id"]
            self.http.headers.update({"X-User-Id": str(user["id"]), "X-User-Token": user["token"]})
        if need_user:
            expires = token_expiry()
            if not user or (expires and expires <= datetime.now(timezone.utc)):
                raise NotConnected("Bengans godkännande hos Tradera saknas eller har gått ut. "
                                   "Kör ./jarvis tradera koppla.")

    def _call(self, method: str, path: str, params=None, body=None):
        for attempt in range(2):
            r = self.http.request(method, BASE + path, params=params, json=body, timeout=TIMEOUT)
            if r.status_code == 429 and attempt == 0:
                time.sleep(5)      # för många anrop: vänta en gång, aldrig i en slinga
                continue
            break
        if r.status_code in (401, 403):
            raise NotConnected("Tradera släpper inte in Bengan – kör ./jarvis tradera koppla igen.")
        if r.status_code >= 400:
            try:
                message = r.json().get("error", {}).get("message")
            except ValueError:
                message = None
            raise TraderaError(message or f"Tradera svarade {r.status_code}.")
        return r.json() if r.content else None

    # --- läsa (bara appens nycklar) ---

    def categories(self) -> list[dict]:
        return _cached("kategorier.json", lambda: self._call("GET", "/categories"))

    def attribute_definitions(self, category_id: int) -> list[dict]:
        return _cached(f"attribut-{int(category_id)}.json",
                       lambda: self._call("GET", f"/categories/{int(category_id)}/attribute-definitions"))

    def shipping_options(self) -> dict:
        return _cached("frakt.json", lambda: self._call("GET", "/reference-data/shipping-options",
                                                         params={"fromCountryCodes": "SE"}))

    def search(self, query: str) -> dict:
        return self._call("GET", "/search", params={"query": query[:100]})

    def price_suggestion(self, query: str, category_id: int) -> dict:
        return self._call("GET", "/pricing/suggestion",
                          params={"query": query[:100], "categoryId": int(category_id)})

    # --- Noels konto (kräver godkännandet) ---

    def me(self) -> dict:
        return self._call("GET", "/users/me")

    def create_item(self, item: dict) -> dict:
        """Förbereder en annons (autoCommit false): inget publiceras förrän commit()."""
        return self._call("POST", "/listings/items", body={**item, "autoCommit": False})

    def add_image(self, request_id: int, path: Path) -> None:
        fmt = IMAGE_FORMATS.get(path.suffix.lower())
        if fmt is None:
            raise TraderaError(f"Bildformatet {path.suffix} går inte.")
        self._call("POST", f"/listings/items/{int(request_id)}/images",
                   body={"imageData": base64.b64encode(path.read_bytes()).decode(), "imageFormat": fmt})

    def commit(self, request_id: int) -> None:
        self._call("POST", f"/listings/items/{int(request_id)}/commit")

    def request_results(self, request_ids: list[int]) -> list[dict]:
        return self._call("GET", "/listings/request-results",
                          params=[("requestIds", int(i)) for i in request_ids]) or []

    def seller_transactions(self, since: str) -> list[dict]:
        return self._call("GET", "/listings/seller-transactions", params={"minTransactionDate": since}) or []


def _cached(name: str, fetch):
    """Sådant som sällan ändras (kategorier, frakt) sparas en vecka i data/tradera/."""
    path = CACHE_DIR / name
    try:
        if time.time() - path.stat().st_mtime < CACHE_DAYS * 86400:
            return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    data = fetch()
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return data


# ---------- Kategorier ----------

def leaf_paths(categories: list[dict], prefix: str = "") -> dict[int, str]:
    """{kategori-id: "Kläder › Herr › Tröjor"} för kategorier utan underkategorier."""
    out = {}
    for c in categories or []:
        name = f"{prefix} › {c['name']}" if prefix else c["name"]
        children = c.get("childCategories") or []
        if children:
            out.update(leaf_paths(children, name))
        else:
            out[c["id"]] = name
    return out
