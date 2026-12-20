"""
core/nycklar.py – alla Bengans hemliga nycklar, på ett ställe.

Var nycklarna ligger beror på datorn:
  - På Macen: i macOS Nyckelringen (syns i appen Nyckelhanterare, sök på "Bengan").
  - På Linux-servern: i filen ~/.config/bengan/nycklar.json, som bara Bengans
    användare får läsa (rättigheter 600, mappen 700). Bengan vägrar läsa filen om
    någon annan kan läsa den.
Miljövariabeln BENGAN_NYCKLAR pekar ut en annan fil och gör att filen används även
på Macen (används av testerna).

Nycklarna ligger aldrig i projektet, i .env eller i git. Varje del av Bengan har en
egen "tjänst" med egna namn:

  Bengan           gemini_api_key
  Bengan bank      app_id, privat_nyckel, session, lagringsnyckel
  Bengan push      vapid
  Bengan Tradera   app, anvandare
  Bengan TimeEdit  session
  Bengan iCloud    konto        (Apple-ID och appspecifikt lösenord för kalendern)
  Bengan kalendrar ics          (hemliga iCal-adresser, t.ex. Google-kalendern)

Kommandon:
  ./venv/bin/python -m core.nycklar gemini      lägga in eller byta Gemini-nyckeln
                                                (frågar utan att visa den)

  Flytta alla nycklar till servern (direkt över SSH, ingen fil däremellan):
  ./venv/bin/python -m core.nycklar exportera | ssh bengan 'cd jarvis && venv/bin/python -m core.nycklar importera'
"""

import json
import os
import sys
from pathlib import Path

SERVICE = "Bengan"
GEMINI = "gemini_api_key"

# Alla nycklar Bengan känner till: det som flyttas med exportera/importera
KNOWN = {
    "Bengan": [GEMINI],
    "Bengan bank": ["app_id", "privat_nyckel", "session", "lagringsnyckel"],
    "Bengan push": ["vapid"],
    "Bengan Tradera": ["app", "anvandare"],
    "Bengan TimeEdit": ["session"],
    "Bengan iCloud": ["konto"],
    "Bengan kalendrar": ["ics"],
}

DEFAULT_FILE = Path.home() / ".config" / "bengan" / "nycklar.json"


# ---------- Var nycklarna ligger ----------

def _file() -> Path | None:
    """Nyckelfilen, eller None om macOS Nyckelringen ska användas."""
    if os.environ.get("BENGAN_NYCKLAR"):
        return Path(os.environ["BENGAN_NYCKLAR"])
    if sys.platform == "darwin":
        return None
    return DEFAULT_FILE


def _load(path: Path) -> dict:
    if not path.exists():
        return {}
    if path.stat().st_mode & 0o077:
        raise PermissionError(f"{path} kan läsas av andra än Bengan. Rätta med: chmod 600 {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def _store(path: Path, data: dict) -> None:
    """Skriver hela filen på nytt. Filen skapas med 600 från början, så den är aldrig läsbar för andra."""
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    tmp = path.with_name(path.name + ".ny")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)     # byts på en gång, så filen är aldrig halvskriven


# ---------- Läsa, spara, ta bort ----------

def read(service: str, name: str) -> str | None:
    """Läser en nyckel. None om den inte finns."""
    path = _file()
    if path is None:
        import keyring
        return keyring.get_password(service, name)
    return _load(path).get(service, {}).get(name)


def save(service: str, name: str, value: str) -> None:
    """Sparar (eller ersätter) en nyckel."""
    path = _file()
    if path is None:
        import keyring
        keyring.set_password(service, name, value)
        return
    data = _load(path)
    data.setdefault(service, {})[name] = value
    _store(path, data)


def delete(service: str, name: str) -> None:
    """Tar bort en nyckel. Gör ingenting om den inte finns."""
    path = _file()
    if path is None:
        import keyring
        from keyring.errors import PasswordDeleteError
        try:
            keyring.delete_password(service, name)
        except PasswordDeleteError:
            pass
        return
    data = _load(path)
    if name in data.get(service, {}):
        del data[service][name]
        if not data[service]:
            del data[service]
        _store(path, data)


# ---------- Gemini ----------

def gemini_key() -> str:
    """Gemini-nyckeln: först Nyckelringen (eller nyckelfilen), sedan GEMINI_API_KEY."""
    key = ""
    try:
        key = read(SERVICE, GEMINI) or ""
    except Exception:
        pass        # nycklarna går inte att nå (t.ex. i ett test): försök med miljövariabeln
    key = key or os.environ.get("GEMINI_API_KEY", "")
    if not key:
        raise EnvironmentError("Gemini-nyckeln saknas. Lägg in den med "
                               "./venv/bin/python -m core.nycklar gemini")
    return key


def save_gemini_key(key: str) -> None:
    save(SERVICE, GEMINI, key.strip())


# ---------- Flytta till servern ----------

def export_all() -> dict:
    """Alla kända nycklar som finns, som {tjänst: {namn: värde}}."""
    out = {}
    for service, names in KNOWN.items():
        for name in names:
            value = read(service, name)
            if value is not None:
                out.setdefault(service, {})[name] = value
    return out


def import_all(data: dict) -> int:
    """Sparar nycklar från export_all. Bara kända namn tas emot. Ger antalet som sparades."""
    count = 0
    for service, items in data.items():
        for name, value in items.items():
            if name in KNOWN.get(service, []) and isinstance(value, str):
                save(service, name, value)
                count += 1
    return count


def _where() -> str:
    path = _file()
    return "Nyckelringen" if path is None else str(path)


if __name__ == "__main__":
    import getpass

    command = sys.argv[1:]
    if command == ["gemini"]:
        new = getpass.getpass("Gemini-nyckel (visas inte): ")
        if not new.strip():
            print("Ingen nyckel angiven, inget ändrat.")
            sys.exit(1)
        save_gemini_key(new)
        print(f"Sparad i {_where()}.")
    elif command == ["exportera"]:
        if sys.stdout.isatty():
            print("Nycklarna visas aldrig på skärmen. Skicka dem direkt till servern:\n"
                  "  ./venv/bin/python -m core.nycklar exportera | ssh bengan "
                  "'cd jarvis && venv/bin/python -m core.nycklar importera'")
            sys.exit(1)
        json.dump(export_all(), sys.stdout)
    elif command == ["importera"]:
        count = import_all(json.load(sys.stdin))
        print(f"{count} nycklar sparade i {_where()}.")
    else:
        print("Använd: ./venv/bin/python -m core.nycklar gemini | exportera | importera")
        sys.exit(1)
