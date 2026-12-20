"""
skills/food/drinks.py - Det jag dricker på en utekväll, från widgeten på iPhonen.

Widgeten (Scriptable, se scripts/scriptable/Bengan Dryck.js) eller genvägen "Drack"
sparar en liten fil per dryck i iCloud Drive/Bengan/Dryck/, med koden för drycken och
tiden i filnamnet:

    dryck öl50 2026-11-27 23.14.05.txt        (innehåll: öl50)
    dryck ångra 2026-11-27 23.15.10.txt       (tar bort den senaste drycken)

Servern läser mappen varje minut, lägger in drycken i matdagboken (data/mat.json) som
ett mellanmål märkt "dryck" och flyttar filen till Inlagda/. Tiden står i filnamnet,
så drycken hamnar rätt även om telefonen saknade nät och filen synkas först dagen efter.

Claude-widgeten skickar i stället direkt till Bengan via Tailscale (POST /api/dryck, se receive).

Regler (se CLAUDE.md):
  - Räknas utan AI. Kalorierna kommer från den fasta listan nedan, inget går till Gemini.
  - Loggen får bara antalet drycker, aldrig vad eller när.

Dryck efter midnatt räknas till dagen innan (före kl. 05), så att ölen 01.30 hör till
fredagskvällen och inte lördagen – samma gräns som för sömnen.
"""

import json
import os
import re
import shutil
import threading
import unicodedata
from datetime import date, datetime, timedelta
from pathlib import Path

from skills.food import icloud, meals

ICLOUD = Path.home() / "Library" / "Mobile Documents" / "com~apple~CloudDocs"
DEFAULT_INBOX = ICLOUD / "Bengan" / "Dryck"
SHORTCUTS_INBOX = ICLOUD / "Shortcuts" / "Bengan" / "Dryck"
# Genvägarna i Kontrollcenter sparar utan vald mapp, alltså i Genvägars egen iCloud-mapp
# (syns som iCloud Drive › Shortcuts › Bengan › Dryck på iPhonen)
SHORTCUTS_APP_INBOX = (Path.home() / "Library" / "Mobile Documents" / "iCloud~is~workflow~my~workflows"
                       / "Documents" / "Bengan" / "Dryck")
DONE_DIR = "Inlagda"
FAILED_DIR = "Kunde inte läsas"
MEAL = "mellanmål"
NIGHT_ENDS = 5            # före kl. 05 räknas till dagen innan
UNDO_HOURS = 12           # "ångra" tar bara bort en dryck från de senaste timmarna

# Kod: (namn, kcal, kolhydrater i gram). Ungefärliga värden; ändra här om du vill.
DRINKS = {
    "öl33":  ("Öl 33 cl", 140, 11),
    "öl40":  ("Öl 40 cl", 170, 13),
    "öl50":  ("Öl 50 cl", 215, 16),
    "shot":  ("Shot 4 cl", 95, 0),
    "drink": ("Drink", 200, 15),
    "vin":   ("Vin 15 cl", 125, 4),
    "cider": ("Cider 33 cl", 170, 20),
}
UNDO = "ångra"
START = "start"   # fokusläget Utekväll slogs på: bara för widgeten, läggs inte in

_TIME_IN_NAME = re.compile(r"(\d{4}-\d{2}-\d{2})[ T_](\d{1,2})[.:](\d{2})(?:[.:](\d{2}))?")


# ---------- Läsa filen ----------

def _words(text: str) -> list[str]:
    # "ol50" och "angra" utan prickar räknas också (om genvägen tappar å/ä/ö)
    # iCloud ger filnamn med "ö" som "o" + två prickar (NFD); gör om till ett tecken först
    t = unicodedata.normalize("NFC", text).lower().replace("ol", "öl").replace("angra", "ångra")
    return re.findall(r"[a-zåäö]+\d*", t)


def parse_code(text: str) -> str | None:
    """Dryckens kod ('öl50', 'shot' …), 'ångra' eller 'start', från filens text eller namn."""
    for w in _words(text):
        if w in DRINKS or w in (UNDO, START):
            return w
    return None


def file_time(path: Path) -> datetime:
    """Tiden i filnamnet, annars filens egen tid."""
    m = _TIME_IN_NAME.search(path.stem)
    if m:
        try:
            return datetime.fromisoformat(
                f"{m.group(1)} {int(m.group(2)):02d}:{m.group(3)}:{m.group(4) or '00'}")
        except ValueError:
            pass
    return datetime.fromtimestamp(path.stat().st_mtime)


def evening_of(when: datetime) -> date:
    """Vilken dag drycken hör till: före kl. 05 är det fortfarande kvällen innan."""
    return (when - timedelta(hours=NIGHT_ENDS)).date()


# ---------- Lägga in och ångra ----------

def add_drink(code: str, when: datetime, path: Path = meals.LOG_FILE,
              event_id: str | None = None) -> dict:
    name, kcal, carbs = DRINKS[code]
    entry = meals._entry(evening_of(when), MEAL, name, {"kcal": kcal, "kolhydrater": carbs}, 1, False)
    entry.update({"dryck": True, "tid": when.isoformat(timespec="minutes")})
    if event_id:
        entry["dryck_id"] = event_id   # widgetens id, så att "ångra" tar rätt rad
    meals.save_log(meals.load_log(path) + [entry], path)
    return entry


def undo_last(when: datetime, path: Path = meals.LOG_FILE) -> dict | None:
    """Tar bort den senaste drycken före 'when' (inom UNDO_HOURS). None om ingen fanns."""
    oldest = (when - timedelta(hours=UNDO_HOURS)).isoformat(timespec="minutes")
    latest = when.isoformat(timespec="minutes")
    candidates = [e for e in meals.load_log(path)
                  if e.get("dryck") and oldest <= e.get("tid", "") <= latest]
    if not candidates:
        return None
    last = max(candidates, key=lambda e: e["tid"])
    return meals.remove_entry(last["id"], path)


def drinks_on(day: date, path: Path = meals.LOG_FILE) -> list[dict]:
    """Dryckerna en kväll (för morgonkollen)."""
    return [e for e in meals.load_log(path) if e.get("dryck") and e["datum"] == day.isoformat()]


# ---------- Inkorgen i iCloud ----------

def inbox_dirs() -> list[Path]:
    return [Path(os.environ.get("DRYCK_INKORG", DEFAULT_INBOX)), SHORTCUTS_APP_INBOX, SHORTCUTS_INBOX]


def _move(p: Path, folder: Path, sub: str) -> None:
    (folder / sub).mkdir(exist_ok=True)
    target = folder / sub / p.name
    n = 2
    while target.exists():
        target = folder / sub / f"{p.stem} {n}{p.suffix}"
        n += 1
    shutil.move(str(p), str(target))


def process_folder(folder: Path, path: Path = meals.LOG_FILE, done_to: Path | None = None) -> dict:
    """
    Läser alla filer i mappen, i tidsordning (så att "ångra" tar rätt dryck).
    done_to är mappen vars Inlagda/ de lästa filerna flyttas till (standard: samma mapp).
    Servern samlar alla i Bengan/Dryck/Inlagda/, så att widgeten bara behöver läsa den.
    Returnerar {"tillagda": n, "angrade": n}.
    """
    done_to = done_to or folder
    result = {"tillagda": 0, "angrade": 0}
    if not folder.is_dir():
        return result
    files = []
    for p in folder.iterdir():
        if not p.is_file() or p.name.startswith(".") or p.suffix.lower() not in (".txt", ""):
            if icloud.is_placeholder(p):
                icloud.request_download(p)
            continue
        if icloud.not_ready(p):
            continue
        files.append((file_time(p), p))
    for when, p in sorted(files):
        code = parse_code(p.read_text(encoding="utf-8", errors="replace") + " " + p.stem)
        if code is None:
            _move(p, folder, FAILED_DIR)
        elif code == START:
            _move(p, done_to, DONE_DIR)      # widgeten läser den i Inlagda/
        elif code == UNDO:
            if undo_last(when, path):
                result["angrade"] += 1
            _move(p, done_to, DONE_DIR)
        else:
            add_drink(code, when, path)
            result["tillagda"] += 1
            _move(p, done_to, DONE_DIR)
    return result


# ---------- Direkt från Claude-widgeten (POST /api/dryck) ----------

SEEN_FILE = meals.LOG_FILE.parent / "dryck_mottagna.json"
TEST = "test"             # provar bara vägen hit, lägger inte in något
MAX_BATCH = 100
MAX_BODY = 20_000         # byte, räcker för MAX_BATCH händelser
MAX_AGE_DAYS = 14         # så länge kan en dryck vänta i telefonens kö
_ID = re.compile(r"[A-Za-z0-9-]{8,40}")
_receive_lock = threading.Lock()


def _load_seen(path: Path) -> dict[str, str]:
    """Id:n som redan tagits emot, med dagen de kom."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _event(item, now: datetime) -> tuple[str, str, datetime, str | None]:
    """Kontrollerar en händelse: (id, kod, tid, id på drycken som ångras). Fel ger ValueError."""
    if not isinstance(item, dict):
        raise ValueError("Varje händelse ska ha id, kod och tid.")
    event_id, code, ms, target = (item.get(k) for k in ("id", "kod", "tid", "galler"))
    if not isinstance(event_id, str) or not _ID.fullmatch(event_id):
        raise ValueError("Ogiltigt id.")
    if not isinstance(code, str) or (code not in DRINKS and code not in (UNDO, TEST)):
        raise ValueError("Okänd dryck.")
    if code == UNDO and not (isinstance(target, str) and _ID.fullmatch(target)):
        raise ValueError("Ångra behöver id på drycken.")
    if isinstance(ms, bool) or not isinstance(ms, (int, float)):
        raise ValueError("Tiden ska vara millisekunder.")
    try:
        when = datetime.fromtimestamp(ms / 1000)
    except (ValueError, OverflowError, OSError):
        raise ValueError("Ogiltig tid.") from None
    if not now - timedelta(days=MAX_AGE_DAYS) <= when <= now + timedelta(minutes=10):
        raise ValueError("Tiden är för gammal eller i framtiden.")
    return event_id, code, when, target


def receive(payload, now: datetime | None = None, path: Path = meals.LOG_FILE,
            seen_path: Path = SEEN_FILE) -> dict:
    """
    Tar emot widgetens kö: {"handelser": [{"id", "kod", "tid", "galler"?}]}, tid i millisekunder.
    Samma id räknas bara en gång, så widgeten kan skicka om utan att något blir dubbelt.
    Är något fel läggs ingenting in (ValueError, servern svarar 400).
    Svaret har bara antal, aldrig vad som finns i matdagboken.
    """
    now = now or datetime.now()
    items = payload.get("handelser") if isinstance(payload, dict) else None
    if not isinstance(items, list) or not 0 < len(items) <= MAX_BATCH:
        raise ValueError(f"Skicka 1 till {MAX_BATCH} händelser.")
    events = [_event(item, now) for item in items]
    result = {"mottagna": len(events), "tillagda": 0, "angrade": 0}
    with _receive_lock:
        seen = _load_seen(seen_path)
        for event_id, code, when, target in events:
            if code == TEST or event_id in seen:
                continue
            if code == UNDO:
                row = next((e for e in meals.load_log(path) if e.get("dryck_id") == target), None)
                if row and meals.remove_entry(row["id"], path):
                    result["angrade"] += 1
                seen[target] = now.date().isoformat()   # kommer drycken senare läggs den inte in
            else:
                add_drink(code, when, path, event_id)
                result["tillagda"] += 1
            seen[event_id] = now.date().isoformat()
        # Äldre id:n behövs inte: så gamla händelser tas ändå inte emot
        oldest = (now - timedelta(days=2 * MAX_AGE_DAYS)).date().isoformat()
        seen = {k: day for k, day in seen.items() if day >= oldest}
        if result["tillagda"] or result["angrade"] or seen != _load_seen(seen_path):
            seen_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = seen_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(seen), encoding="utf-8")
            tmp.replace(seen_path)
    return result
