"""
core/notis.py – Bengans notiser, på samma sätt på Macen och servern.

  - Mobilen: en pushnotis (interfaces/push.py) till alla mobiler som slagit på notiser.
    Ett tryck på notisen öppnar appen på rätt sida (`vy`, t.ex. "studiecoach").
  - Macen: dessutom en notis på datorn, som förut. På Linux (servern) finns ingen skärm,
    så där blir det bara mobilen.

Notiser får bara innehålla korta texter ("Checka in i K3 nu"), aldrig belopp, köp,
sömn eller hela meddelanden (se interfaces/push.py).
"""

import subprocess
import sys


def notify(text: str, vy: str = "") -> None:
    """Skickar en notis. Får aldrig stoppa jobbet som skickar den, så fel skrivs bara ut."""
    _to_phone(text, vy)
    if sys.platform == "darwin":
        _on_mac(text)


def _to_phone(text: str, vy: str) -> None:
    try:
        from interfaces import push
        push.send("Bengan", text, f"/?vy={vy}" if vy else "/")
    except Exception as e:
        # Bara typen av fel: felet kan innehålla adressen till mobilen
        print(f"Notisen till mobilen gick inte att skicka: {type(e).__name__}")


def _on_mac(text: str) -> None:
    """En macOS-notis. Texten skickas som argument, så den kan inte tolkas som kod."""
    script = 'on run argv\ndisplay notification (item 1 of argv) with title "Bengan" sound name "Glass"\nend run'
    try:
        subprocess.run(["osascript", "-e", script, text], check=False, timeout=10)
    except Exception as e:
        print(f"Notisen gick inte att visa: {e}")
