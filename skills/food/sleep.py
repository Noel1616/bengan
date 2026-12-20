"""
skills/food/sleep.py - Min sömn, från Hälsa på iPhonen (tills Garmin-klockan finns).

iPhonen sparar "tid i sängen" (när jag slutar och börjar använda mobilen) och ibland
sömnfaser i Hälsa. Genvägen "Sömndata (Bengan)" skickar nattens poster till Bengan
(POST /api/inkorg/somn, se skills/food/inbox.py), en rad per post:

    2026-11-22 23:41 | 2026-11-23 03:12 | I sängen
    2026-11-23 03:20 | 2026-11-23 07:05 | Kärnsömn

Bengan sparar posterna i data/somn.json. Samma post två gånger sparas bara en gång,
så genvägen kan gärna skicka de senaste två dygnen (eller 30 dagar första
gången).

Regler (se CLAUDE.md):
  - Räknas utan AI. Sömnen går aldrig till Gemini och skrivs aldrig i Obsidian,
    bara till sidan Träning i appen.
  - Loggen får bara antal poster, aldrig tiderna.

En natt hör till dagen jag vaknar. Poster som börjar mellan 12 och 18 (tupplurar) räknas inte.
"""

import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path


LOG_FILE = Path(__file__).parent.parent.parent / "data" / "somn.json"
KEEP_DAYS = 400
WAKE_GAP_MINUTES = 5     # en lucka i "i sängen" längre än så = jag tog upp mobilen

# Hälsas namn (svenska eller engelska) → mitt namn. Ordningen spelar roll: "kärn" före "sov".
STAGES = [
    ("djup", "djup"), ("deep", "djup"),
    ("rem", "rem"),
    ("kärn", "karn"), ("core", "karn"), ("lätt", "karn"),
    ("vaken", "vaken"), ("awake", "vaken"),
    ("säng", "sang"), ("in bed", "sang"), ("inbed", "sang"),
    ("sov", "sover"), ("asleep", "sover"), ("sleep", "sover"),
]
ASLEEP = ("djup", "rem", "karn", "sover")

MONTHS = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "maj": 5, "may": 5, "jun": 6, "jul": 7,
          "aug": 8, "sep": 9, "okt": 10, "oct": 10, "nov": 11, "dec": 12}
_ISO = re.compile(r"(\d{4})-(\d{2})-(\d{2})[ T,]*(?:kl\.?\s*)?(\d{1,2})[:.](\d{2})")
_WORDS = re.compile(r"(\d{1,2})\s+([a-zåäö]{3})[a-zåäö]*\.?\s+(\d{4})[ ,]*(?:kl\.?\s*|at\s*)?(\d{1,2})[:.](\d{2})", re.I)


# ---------- Läsa genvägens text ----------

def parse_time(text: str) -> datetime | None:
    """'2026-11-23 07:05' eller '23 nov. 2026 kl. 07:05' (Genvägars standard)."""
    m = _ISO.search(text)
    try:
        if m:
            y, mo, d, h, mi = map(int, m.groups())
            return datetime(y, mo, d, h, mi)
        m = _WORDS.search(text)
        if m and m.group(2).lower() in MONTHS:
            return datetime(int(m.group(3)), MONTHS[m.group(2).lower()], int(m.group(1)),
                            int(m.group(4)), int(m.group(5)))
    except ValueError:
        pass
    return None


def parse_stage(text: str) -> str | None:
    t = text.lower()
    return next((mine for word, mine in STAGES if word in t), None)


def parse_text(text: str) -> list[dict]:
    """En post per rad: start | slut | typ. Rader som inte går att läsa hoppas över."""
    out = []
    for line in text.splitlines():
        parts = [p.strip() for p in re.split(r"[|;\t]", line) if p.strip()]
        if len(parts) < 3:
            continue
        start, end, stage = parse_time(parts[0]), parse_time(parts[1]), parse_stage(" ".join(parts[2:]))
        if start and end and stage and timedelta(0) < end - start <= timedelta(hours=16):
            out.append({"start": start.isoformat(timespec="minutes"),
                        "slut": end.isoformat(timespec="minutes"), "typ": stage})
    return out


# ---------- Filen ----------

def load(path: Path = LOG_FILE) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        data = {}
    data.setdefault("prov", [])
    return data


def save(data: dict, path: Path = LOG_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data["prov"].sort(key=lambda p: (p["start"], p["slut"], p["typ"]))
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def add_samples(samples: list[dict], path: Path = LOG_FILE, today: date | None = None) -> int:
    """Sparar nya poster (dubbletter hoppas över). Returnerar hur många som var nya."""
    data = load(path)
    seen = {(p["start"], p["slut"], p["typ"]) for p in data["prov"]}
    new = [s for s in samples if (s["start"], s["slut"], s["typ"]) not in seen]
    oldest = ((today or date.today()) - timedelta(days=KEEP_DAYS)).isoformat()
    data["prov"] = [p for p in data["prov"] + new if p["start"] >= oldest]
    if new:
        save(data, path)
    return len(new)


# ---------- Nätter ----------

def night_of(start: datetime) -> date | None:
    """Dagen jag vaknar. None för tupplurar (start 12–18)."""
    if 12 <= start.hour < 18:
        return None
    return (start + timedelta(hours=12)).date()


def _merge(spans: list[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    """Slår ihop tider som överlappar, så att samma minut aldrig räknas två gånger."""
    out = []
    for s, e in sorted(spans):
        if out and s <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return out


def _minutes(spans) -> int:
    return round(sum((e - s).total_seconds() for s, e in spans) / 60)


def summarize(samples: list[dict]) -> dict:
    """En natt: när jag lade mig och vaknade, sömn, vaken tid, uppvak och faser."""
    by_type: dict[str, list] = {}
    for p in samples:
        by_type.setdefault(p["typ"], []).append(
            (datetime.fromisoformat(p["start"]), datetime.fromisoformat(p["slut"])))
    every = _merge([x for spans in by_type.values() for x in spans])
    asleep = _merge([x for t in ASLEEP for x in by_type.get(t, [])])
    awake = _merge(by_type.get("vaken", []))
    gaps = [(a[1], b[0]) for a, b in zip(every, every[1:])
            if (b[0] - a[1]) > timedelta(minutes=WAKE_GAP_MINUTES)]

    if asleep:
        sleep_min = _minutes(asleep)
    else:
        # Bara "i sängen" från iPhonen: tiden i sängen minus det jag var vaken
        sleep_min = max(0, _minutes(every) - _minutes(awake))
    phases = {t: _minutes(_merge(by_type[t])) for t in ("djup", "karn", "rem") if t in by_type}
    return {
        "lade_mig": every[0][0].strftime("%H:%M"),
        "vaknade": every[-1][1].strftime("%H:%M"),
        "i_sangen": round((every[-1][1] - every[0][0]).total_seconds() / 60),
        "somn": sleep_min,
        "vaken": _minutes(awake) + _minutes(gaps),
        "uppvak": len(awake) + len(gaps),
        "faser": phases,
        "bara_sangen": not asleep,
    }


def nights(last_day: date, count: int = 7, path: Path = LOG_FILE) -> list[dict]:
    """De senaste nätterna fram till last_day, nyast först. Nätter utan data hoppas över."""
    first = last_day - timedelta(days=count - 1)
    grouped: dict[date, list] = {}
    for p in load(path)["prov"]:
        n = night_of(datetime.fromisoformat(p["start"]))
        if n and first <= n <= last_day:
            grouped.setdefault(n, []).append(p)
    return [{"datum": d.isoformat(), **summarize(grouped[d])} for d in sorted(grouped, reverse=True)]


def overview(last_day: date, path: Path = LOG_FILE) -> dict:
    """Det sidan visar: veckans nätter och snittet."""
    week = nights(last_day, 7, path)
    avg = None
    if week:
        avg = {"somn": round(sum(n["somn"] for n in week) / len(week)),
               "uppvak": round(sum(n["uppvak"] for n in week) / len(week), 1),
               "natter": len(week)}
    return {"nights": week, "average": avg}
