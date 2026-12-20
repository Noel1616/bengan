"""
interfaces/push.py – Notiser i mobilen (webbnotiser till appen på hemskärmen).

Så fungerar det:
  - Mobilen slår på notiser en gång med knappen på sidan Sälja (iPhone kräver ett tryck och
    att appen ligger på hemskärmen). Mobilen ger då en adress hos Apple dit notiser skickas;
    den sparas i data/push.json (ignoreras av git).
  - Notisen krypteras i Bengan med mobilens egen nyckel innan den skickas, så Apple ser bara
    att något skickas, inte vad. Bengans signeringsnyckel ligger i Nyckelringen ("Bengan push").
  - Notiser får bara innehålla korta texter som "Nytt bud: Hoodie 150 kr" – aldrig bankdata,
    namn på personer eller hela meddelanden.
"""

import json
from pathlib import Path

from cryptography.hazmat.primitives import serialization

from core import nycklar

STORE = Path(__file__).resolve().parent.parent / "data" / "push.json"
KEYCHAIN_SERVICE = "Bengan push"


def _vapid():
    from py_vapid import Vapid
    pem = nycklar.read(KEYCHAIN_SERVICE, "vapid")
    if pem:
        return Vapid.from_pem(pem.encode())
    v = Vapid()
    v.generate_keys()
    nycklar.save(KEYCHAIN_SERVICE, "vapid", v.private_pem().decode())
    return v


def public_key() -> str:
    """Den publika nyckeln som mobilen behöver för att slå på notiser (base64url)."""
    import base64
    raw = _vapid().public_key.public_bytes(serialization.Encoding.X962,
                                           serialization.PublicFormat.UncompressedPoint)
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _load() -> list[dict]:
    try:
        return json.loads(STORE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def _save(subs: list[dict]) -> None:
    STORE.parent.mkdir(parents=True, exist_ok=True)
    STORE.write_text(json.dumps(subs, indent=1), encoding="utf-8")
    STORE.chmod(0o600)


def subscribe(sub: dict) -> None:
    """Sparar en mobils notisadress (ersätter en gammal med samma adress)."""
    endpoint = str(sub.get("endpoint") or "")
    keys = sub.get("keys") or {}
    if not endpoint.startswith("https://") or not keys.get("p256dh") or not keys.get("auth"):
        raise ValueError("Ogiltig notisadress.")
    clean = {"endpoint": endpoint, "keys": {"p256dh": str(keys["p256dh"]), "auth": str(keys["auth"])}}
    _save([s for s in _load() if s["endpoint"] != endpoint] + [clean])


def has_subscribers() -> bool:
    return bool(_load())


def send(title: str, body: str, url: str = "/") -> int:
    """Skickar en notis till alla mobiler som slagit på notiser. Svarar med hur många som fick den."""
    from pywebpush import WebPushException, webpush
    import os
    subs = _load()
    if not subs:
        return 0
    vapid = _vapid()
    host = os.getenv("MOBIL_ADRESS", "localhost").removeprefix("https://").strip("/")
    data = json.dumps({"title": title, "body": body, "url": url}, ensure_ascii=False)
    sent, keep = 0, []
    for s in subs:
        try:
            webpush(s, data, vapid_private_key=vapid, vapid_claims={"sub": f"https://{host}"},
                    ttl=24 * 3600, timeout=15)
            sent += 1
            keep.append(s)
        except WebPushException as e:
            status = getattr(e.response, "status_code", None)
            if status not in (404, 410):     # 404/410: mobilen har slagit av notiserna – glöm den
                keep.append(s)
        except Exception:
            keep.append(s)
    if len(keep) != len(subs):
        _save(keep)
    return sent
