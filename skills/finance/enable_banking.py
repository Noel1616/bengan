"""
skills/finance/enable_banking.py – Pratar med Enable Bankings API (bara läsrätt).

Enable Banking är en aggregator: Bengan pratar med dem, och de pratar med
banken (SEB). Bengan använder bara AIS (läsa konton och köp), aldrig PIS
(betalningar). Dokumentation: https://enablebanking.com/docs/api/reference/

Så går det till:
  1. Varje anrop har en kort biljett (JWT) som signeras med din privata nyckel.
     Biljetten gäller en timme; Enable Banking tillåter högst ett dygn.
  2. start_auth() ger en länk där du godkänner med BankID hos banken.
  3. Banken skickar tillbaka dig med en kod, och create_session() byter den
     mot ett sessions-id som gäller tills samtycket går ut (högst 180 dagar).
  4. transactions() hämtar köpen, sida för sida.

Säkerhet:
  - Felmeddelanden innehåller bara HTTP-status och felkod, aldrig svaret från
    banken. Då kan inga köp hamna i loggar eller felutskrifter.
  - Inga PSU-rubriker (din IP-adress och webbläsare) skickas. Enable Banking
    säger att de inte ska skickas när du inte själv är med, och då gäller
    bankens gräns på fyra hämtningar per dygn.
"""

import re
import time
from datetime import date

import jwt
import requests

API = "https://api.enablebanking.com"
JWT_LIFETIME = 3600          # sekunder; Enable Banking tillåter högst 86 400
MAX_PAGES = 200              # skydd mot en oändlig sidloop


class BankError(Exception):
    """Fel från banken eller Enable Banking. Meddelandet innehåller aldrig kontodata."""


class ConsentExpired(BankError):
    """Samtycket har gått ut eller dragits tillbaka. Kräver nytt BankID."""


class RateLimited(BankError):
    """Banken tillåter inte fler hämtningar just nu (högst fyra per dygn)."""


def make_jwt(app_id: str, private_key: str, now: float | None = None) -> str:
    """Biljetten som visar att anropet kommer från ditt program."""
    issued = int(now if now is not None else time.time())
    claims = {
        "iss": "enablebanking.com",
        "aud": "api.enablebanking.com",
        "iat": issued,
        "exp": issued + JWT_LIFETIME,
    }
    return jwt.encode(claims, private_key, algorithm="RS256", headers={"kid": app_id})


def _error_code(resp) -> str:
    """Plockar felkoden (t.ex. EXPIRED_SESSION) ur svaret, men bara om den ser ut som en kod."""
    try:
        code = resp.json().get("error", "")
    except Exception:
        return ""
    if isinstance(code, str) and re.fullmatch(r"[A-Z_]{1,60}", code):
        return code
    return ""


class EnableBanking:
    """
    En liten klient för de anrop Bengan behöver.

    http är ett requests.Session-liknande objekt. Testerna skickar in ett
    påhittat, så att inget riktigt anrop görs.
    """

    def __init__(self, app_id: str, private_key: str, http=None):
        self.app_id = app_id
        self.private_key = private_key
        self.http = http or requests.Session()

    def _request(self, method: str, path: str, params: dict | None = None, body: dict | None = None) -> dict:
        headers = {"Authorization": f"Bearer {make_jwt(self.app_id, self.private_key)}"}
        try:
            resp = self.http.request(method, API + path, headers=headers,
                                     params=params, json=body, timeout=60)
        except requests.RequestException as e:
            # "from None" gör att det ursprungliga felet (med detaljer) inte följer med
            raise BankError(f"nätfel ({type(e).__name__})") from None

        if resp.status_code == 200:
            return resp.json()

        code = _error_code(resp)
        if code == "EXPIRED_SESSION":
            raise ConsentExpired("samtycket har gått ut")
        if resp.status_code == 429 or code == "ASPSP_RATE_LIMIT_EXCEEDED":
            raise RateLimited("för många hämtningar")
        raise BankError(f"HTTP {resp.status_code} {code}".strip())

    # --- Koppla med BankID -------------------------------------------------

    def find_aspsp(self, name: str = "SEB", country: str = "SE") -> dict:
        """
        Bankens namn och land exakt som Enable Banking vill ha dem.
        Exakt namn vinner, så att "SEB" inte råkar bli t.ex. "SEB Kort".
        """
        data = self._request("GET", "/aspsps", params={"country": country})
        aspsps = data.get("aspsps", [])
        wanted = name.lower()
        for aspsp in aspsps:
            if aspsp.get("name", "").lower() == wanted:
                return aspsp
        for aspsp in aspsps:
            if wanted in aspsp.get("name", "").lower():
                return aspsp
        raise BankError(f"hittar inte {name} bland bankerna i {country}")

    def start_auth(self, aspsp: dict, redirect_url: str, state: str, valid_until: str) -> str:
        """Startar BankID-godkännandet och returnerar länken du ska öppna."""
        body = {
            "access": {"valid_until": valid_until},
            "aspsp": {"name": aspsp["name"], "country": aspsp["country"]},
            "state": state,
            "redirect_url": redirect_url,
            "psu_type": "personal",
            "language": "sv",
        }
        return self._request("POST", "/auth", body=body)["url"]

    def create_session(self, code: str) -> dict:
        """
        Byter koden från banken mot en session.

        Returnerar bara det Bengan behöver: sessions-id, giltighetstid och för
        varje konto dess id i sessionen (uid), en stabil nyckel (hash) och ett
        namn. Kontonummer och ägarens namn sparas inte.

        Namnet blir "Konto 1", "Konto 2" ... med kontotypen inom parentes om
        banken skickar den. Bankens fält "name" används aldrig – SEB lägger
        ägarens namn där.
        """
        data = self._request("POST", "/sessions", body={"code": code})
        accounts = []
        for i, acc in enumerate(data.get("accounts", []), start=1):
            product = (acc.get("product") or "").strip()
            accounts.append({
                "uid": acc["uid"],
                "hash": acc.get("identification_hash") or acc["uid"],
                "namn": f"Konto {i} ({product})" if product else f"Konto {i}",
            })
        return {
            "session_id": data["session_id"],
            "valid_until": data.get("access", {}).get("valid_until", ""),
            "accounts": accounts,
        }

    def session_status(self, session_id: str) -> str:
        """T.ex. AUTHORIZED, EXPIRED eller REVOKED."""
        return self._request("GET", f"/sessions/{session_id}").get("status", "")

    def delete_session(self, session_id: str) -> None:
        """Avslutar sessionen; samtycket hos banken stängs om det går."""
        self._request("DELETE", f"/sessions/{session_id}")

    # --- Hämta köp ---------------------------------------------------------

    def transactions(self, account_uid: str, date_from: date | None = None,
                     longest: bool = False) -> list[dict]:
        """
        Alla köp för ett konto från date_from, eller så långt bakåt som banken
        tillåter om longest=True (används direkt efter BankID).

        Svaret kan vara uppdelat på flera sidor. Så länge continuation_key
        inte är tom finns det mer, även om sidan var tom.
        """
        params = {}
        if longest:
            params["strategy"] = "longest"
        elif date_from:
            params["date_from"] = date_from.isoformat()

        result = []
        for _ in range(MAX_PAGES):
            data = self._request("GET", f"/accounts/{account_uid}/transactions", params=params)
            result.extend(data.get("transactions") or [])
            key = data.get("continuation_key")
            if not key:
                return result
            params = {**params, "continuation_key": key}
        raise BankError("för många sidor med köp")
