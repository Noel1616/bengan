"""
skills/tradera/koppla.py – Kopplar Bengan till Noels Tradera-konto. Körs av Noel i terminalen.

  ./jarvis tradera koppla     första gången: appens nycklar, sedan Noels godkännande
  ./jarvis tradera status     är Bengan kopplad, och hur länge till

1. Appens tre nycklar (Developer Center › Applications › Bengan › Keys) skrivs in här och
   sparas i Nyckelringen ("Bengan Tradera"). De visas inte när du skriver.
2. Traderas egen inloggningssida öppnas i webbläsaren. Du loggar in och godkänner Bengan.
3. Tradera skickar dig till https://localhost/bengan-tradera?... – sidan behöver inte gå att
   öppna. Kopiera hela adressen från adressfältet och klistra in den här.
   Bengans nyckel (token) sparas i Nyckelringen. Lösenordet ser Bengan aldrig.
"""

import subprocess
import sys
import uuid
from getpass import getpass
from urllib.parse import parse_qs, quote, urlparse

from core.logger import log_event
from skills.tradera import api


def parse_return_url(url: str) -> dict:
    """Plockar ut token, utgångstid och användar-id ur adressen Tradera skickade dig till."""
    q = {k: v[0] for k, v in parse_qs(urlparse(url.strip()).query).items()}
    if not q.get("userId", "").isdigit():
        raise ValueError("Hittade inget userId i adressen – kopiera hela adressen från adressfältet.")
    return {"user_id": int(q["userId"]), "token": q.get("token"), "exp": q.get("exp")}


def connect() -> None:
    app = api.read_app()
    if not app or "--nya-nycklar" in sys.argv:
        print("Öppna Developer Center › Applications › Bengan › Keys på api.tradera.com.")
        app_id = input("Application ID: ").strip()
        app_key = getpass("App Key (syns inte): ").strip()
        public_key = getpass("Public Key (syns inte): ").strip()
        if not app_id.isdigit() or len(app_key) < 30 or len(public_key) < 30:
            print("Det ser inte rätt ut. Inget sparat.")
            return
        api.save_app(int(app_id), app_key, public_key)
        app = api.read_app()
        print("Appens nycklar är sparade i Nyckelringen.")

    secret = str(uuid.uuid4()).upper()
    url = (f"https://api.tradera.com/token-login?appId={app['id']}"
           f"&pkey={quote(app['publik'])}&skey={secret}")
    print("\nTraderas inloggning öppnas i webbläsaren. Logga in och godkänn Bengan.\n"
          "Du hamnar sedan på en sida som inte går att öppna (localhost) – det är rätt.")
    subprocess.run(["open", url], check=False)
    try:
        back = parse_return_url(input("\nKlistra in hela adressen från adressfältet: "))
    except ValueError as e:
        print(e)
        return

    token, expires = back["token"], back["exp"]
    if not token:
        # Utan "Display token on return URL": hämta nyckeln med samma hemliga kod
        api.save_user(back["user_id"], "", None)
        got = api.Tradera(need_user=False)._call("POST", "/auth/token",
                                                  body={"userId": back["user_id"], "secretKey": secret})
        token, expires = got["authToken"], got.get("hardExpirationTime")
    api.save_user(back["user_id"], token, expires)

    alias = api.Tradera().me().get("alias", "")
    log_event("tradera kopplad")   # bara att det hände, aldrig nycklarna
    print(f"\nKlart! Bengan är kopplad till {alias or 'ditt konto'}"
          + (f" till {expires[:10]}." if expires else "."))


def status() -> None:
    if not api.read_app():
        print("Inte kopplad. Kör ./jarvis tradera koppla.")
        return
    expires = api.token_expiry()
    try:
        alias = api.Tradera().me().get("alias", "")
        print(f"Kopplad till {alias}" + (f", gäller till {expires:%Y-%m-%d}." if expires else "."))
    except api.NotConnected as e:
        print(e)
    except Exception as e:
        print(f"Kom inte fram till Tradera ({type(e).__name__}).")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    connect() if cmd == "koppla" else status()
