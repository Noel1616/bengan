"""
skills/food/gym.py - Styrkepassen från openGym (gymloggen i mobilen).

openGym körs som en egen server på datorn (~/opengym, se avsnittet Träning i CLAUDE.md)
och sparar allt jag loggar i en JSON-fil per profil: ~/opengym/data/state-<id>.json.
Bengan läser bara den filen, ändrar den aldrig och skickar inget av den till AI:n.

Två saker görs:
  1. sync_sessions: varje färdigt pass i openGym blir ett gympass i data/traning.json, så
     att det räknas i dagsmålet och i veckorna. Finns redan ett gympass från iPhonens
     in/ut-automation vid samma tid kopplas de ihop i stället, så att det inte räknas två gånger.
     Ett pass som jag tar bort i Bengan kommer inte tillbaka (id:t sparas i "opengym_sedda").
  2. progress: hur det går i varje övning – bästa uppskattade 1RM per pass över tid.

Formatet (openGyms api/openapi.yaml, "Workout"):
  {"unit": "kg", "workouts": [{"id", "d": "2026-11-24", "start": ms, "end": ms, "name",
    "entries": [{"id": "0025", "sets": [{"w": 60, "r": 5, "done": true, "warmup": false}]}]}],
   "customEx": [{"id", "n": "Mitt namn"}]}
Övningarnas namn står i openGyms katalog: ~/opengym/catalogue/i18n/sv.json (id → namn).

1RM uppskattas med Epleys formel, vikt × (1 + reps/30), bara för set med högst 12 reps
(fler reps säger för lite om maxstyrkan). Uppvärmningsset räknas aldrig.
"""

import json
import os
from datetime import date, datetime, timedelta
from pathlib import Path

from skills.food import training

HOME = Path(os.environ.get("OPENGYM_DIR", Path.home() / "opengym"))
LB_TO_KG = 0.45359237
MAX_REPS_1RM = 12


# ---------- Filerna ----------

def data_dir() -> Path:
    return HOME / "data"


def state_file(folder: Path | None = None) -> Path | None:
    """Profilens fil. Finns flera profiler tas den som ändrades senast."""
    folder = folder or data_dir()
    try:
        files = list(folder.glob("state-*.json"))
    except OSError:
        return None
    return max(files, key=lambda p: p.stat().st_mtime) if files else None


def load_state(path: Path | None = None) -> dict | None:
    """openGyms data, eller None om servern inte är uppsatt eller filen inte går att läsa."""
    path = path or state_file()
    if not path:
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


_names_cache: dict | None = None


def catalogue_names(path: Path | None = None) -> dict:
    """Övningarnas svenska namn från openGyms katalog (läses en gång)."""
    global _names_cache
    if path is None and _names_cache is not None:
        return _names_cache
    try:
        raw = json.loads((path or HOME / "catalogue" / "i18n" / "sv.json").read_text(encoding="utf-8"))
        names = {k: v.get("name") for k, v in raw.items() if isinstance(v, dict) and v.get("name")}
    except (OSError, json.JSONDecodeError, AttributeError):
        names = {}
    if path is None:
        _names_cache = names
    return names


def exercise_name(ex_id: str, state: dict, names: dict | None = None) -> str:
    for c in state.get("customEx") or []:
        if isinstance(c, dict) and c.get("id") == ex_id and c.get("n"):
            return str(c["n"])
    name = (names if names is not None else catalogue_names()).get(ex_id)
    return name[:1].upper() + name[1:] if name else f"Övning {ex_id}"


# ---------- Passen ----------

def workouts(state: dict | None) -> list[dict]:
    """Färdiga pass (med datum), äldst först."""
    if not state:
        return []
    out = [w for w in state.get("workouts") or []
           if isinstance(w, dict) and isinstance(w.get("d"), str) and len(w["d"]) == 10]
    return sorted(out, key=lambda w: (w["d"], w.get("start") or 0))


def _kg(state: dict) -> float:
    return LB_TO_KG if state.get("unit") == "lb" else 1.0


def work_sets(entry: dict) -> list[dict]:
    """Arbetsseten i en övning: gjorda, inte uppvärmning, med vikt och reps."""
    out = []
    for s in entry.get("sets") or []:
        if not isinstance(s, dict) or s.get("done") is False:
            continue
        if s.get("warmup") or s.get("phase") == "warmup":
            continue
        w, r = s.get("w"), s.get("r")
        if isinstance(w, (int, float)) and isinstance(r, (int, float)) and w > 0 and r >= 1:
            out.append(s)
    return out


def e1rm(w: float, r: float) -> float | None:
    """Uppskattat 1RM (Epley). Ett set på 1 rep är själva maxet."""
    if w <= 0 or r < 1 or r > MAX_REPS_1RM:
        return None
    return round(w if r == 1 else w * (1 + r / 30), 1)


def _clock(ms) -> datetime | None:
    try:
        return datetime.fromtimestamp(float(ms) / 1000)
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _interval(s: dict) -> tuple[datetime, datetime] | None:
    """Tiden ett pass i traning.json pågick, om starttiden finns."""
    if not s.get("start"):
        return None
    start = datetime.fromisoformat(f"{s['datum']}T{s['start']}")
    return start, start + timedelta(minutes=s.get("minuter") or 0)


def sync_sessions(state: dict | None = None, path: Path = training.LOG_FILE) -> list[dict]:
    """För in nya openGym-pass i data/traning.json. Returnerar de pass som lades till."""
    state = load_state() if state is None else state
    if not state:
        return []
    data = training.load(path)
    seen = set(data.get("opengym_sedda") or [])
    added, changed = [], False
    for w in workouts(state):
        wid = str(w.get("id") or "")
        if not wid or wid in seen:
            continue
        start, end = _clock(w.get("start")), _clock(w.get("end"))
        if not start or not end or end <= start:
            continue        # pågår fortfarande (inget slut) – tas nästa minut
        minutes = max(1, min(training.MAX_MINUTES, round((end - start).total_seconds() / 60)))
        day = date.fromisoformat(w["d"])
        # Samma pass som redan lagts in (för hand, eller förr av iPhonens in/ut)?
        twin = None
        for s in data["pass"]:
            iv = _interval(s)
            if s["datum"] == w["d"] and s["typ"] == "gym" and not s.get("opengym") and iv \
                    and iv[0] < end and start < iv[1]:
                twin = s
                break
        if twin:
            twin["opengym"] = wid
        else:
            s = training._session(day, "gym", minutes, start.strftime("%H:%M"), None,
                                  "opengym", training.weight(path))
            s["opengym"] = wid
            data["pass"].append(s)
            added.append(s)
        seen.add(wid)
        changed = True
    if changed:
        data["opengym_sedda"] = sorted(seen)
        training.save(data, path)
    return added


# ---------- Progression ----------

def progress(state: dict | None = None, today: date | None = None, weeks: int = 12,
             limit: int = 8, names: dict | None = None) -> list[dict]:
    """Övningarna jag gjort senaste veckorna, med bästa set och 1RM per pass.

    Sorterat efter hur ofta övningen gjorts (vanligast först)."""
    state = load_state() if state is None else state
    if not state:
        return []
    today = today or date.today()
    since = (today - timedelta(weeks=weeks)).isoformat()
    factor = _kg(state)
    per_ex: dict[str, list[dict]] = {}
    for w in workouts(state):
        if w["d"] < since or w["d"] > today.isoformat():
            continue
        for entry in w.get("entries") or []:
            if not isinstance(entry, dict) or not entry.get("id"):
                continue
            sets = work_sets(entry)
            if not sets:
                continue
            top = max(sets, key=lambda s: (s["w"], s["r"]))
            best = max((e1rm(s["w"] * factor, s["r"]) or 0 for s in sets), default=0) or None
            per_ex.setdefault(str(entry["id"]), []).append({
                "datum": w["d"],
                "vikt": round(top["w"] * factor, 1),
                "reps": int(top["r"]),
                "set": len(sets),
                "volym": round(sum(s["w"] * factor * s["r"] for s in sets)),
                "e1rm": best,
            })
    out = []
    for ex_id, points in per_ex.items():
        with_1rm = [p for p in points if p["e1rm"]]
        first, last = (with_1rm[0], with_1rm[-1]) if with_1rm else (None, None)
        out.append({
            "id": ex_id,
            "namn": exercise_name(ex_id, state, names),
            "pass": points,
            "senast": points[-1],
            "basta_e1rm": max((p["e1rm"] for p in with_1rm), default=None),
            # Förändringen i 1RM från första till senaste passet i perioden
            "andring": round(last["e1rm"] - first["e1rm"], 1) if first and last is not first else None,
        })
    out.sort(key=lambda x: (-len(x["pass"]), x["namn"]))
    return out[:limit]


def last_workout(state: dict | None = None, names: dict | None = None) -> dict | None:
    """Senaste passet: namn, datum och bästa set per övning."""
    state = load_state() if state is None else state
    ws = workouts(state)
    if not ws:
        return None
    w, factor = ws[-1], _kg(state)
    ovningar = []
    for entry in w.get("entries") or []:
        sets = work_sets(entry) if isinstance(entry, dict) else []
        if sets:
            top = max(sets, key=lambda s: (s["w"], s["r"]))
            ovningar.append({"namn": exercise_name(str(entry.get("id")), state, names),
                             "set": len(sets), "vikt": round(top["w"] * factor, 1), "reps": int(top["r"])})
    return {"namn": w.get("name") or "Pass", "datum": w["d"], "ovningar": ovningar}


def _num(x: float) -> str:
    return (f"{x:.1f}".rstrip("0").rstrip(".")).replace(".", ",")


def chat_summary(today: date | None = None) -> str:
    """Kort text till chatten: senaste styrkepasset och hur de vanligaste övningarna går.
    Bara övningsnamn och toppset – aldrig hela historiken."""
    state = load_state()
    last = last_workout(state)
    if not last:
        return ""
    text = f"Senaste styrkepasset ({last['datum']}): " + ", ".join(
        f"{o['namn'].lower()} {o['set']}×{o['reps']} {_num(o['vikt'])} kg" for o in last["ovningar"][:6])
    trend = [p for p in progress(state, today, limit=4) if p["andring"] is not None]
    if trend:
        text += ". 1RM senaste 12 veckorna: " + ", ".join(
            f"{p['namn'].lower()} {'+' if p['andring'] >= 0 else ''}{_num(p['andring'])} kg" for p in trend)
    return text + "."


def page_data(today: date | None = None) -> dict:
    """Det sidan Träning visar under Styrka."""
    state = load_state()
    return {"kopplad": state is not None,
            "ovningar": progress(state, today),
            "senaste": last_workout(state)}
