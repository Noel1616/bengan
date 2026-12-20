"""
skills/food/weight.py - Min vikt från vågen (Renpho), via Hälsa på iPhonen.

Renpho-appen skriver varje vägning till Hälsa. Genvägen "Vikt (Bengan)" skickar varje
morgon de senaste dygnens vägningar till Bengan (POST /api/inkorg/vikt, se
skills/food/inbox.py), en rad per vägning:

    2026-11-25 07:12 | vikt | 78,4 kg
    2026-11-25 07:12 | fett | 18,5 %

Bengan sparar vägningarna i data/vikt.json. Samma vägning två gånger sparas bara en
gång, så genvägen kan köras hur ofta som helst.

Regler (se CLAUDE.md):
  - Räknas utan AI. Vikten och kroppsfettet går aldrig till Gemini och skrivs inte i
    Obsidian, bara till sidan Träning i appen.
  - Loggen får bara antal vägningar, aldrig siffrorna.

Vikten svänger 1–2 kg från dag till dag (vatten, mat), så det som räknas är snittet:
dagens värde är dagens första vägning (oftast morgonen), och "aktuell vikt" är snittet
av dagarna den senaste veckan. Den används för träningskalorierna (training.py).
"""

import json
import re
from datetime import date, timedelta
from pathlib import Path

from skills.food.sleep import parse_time      # samma datumformat som sömnfilerna

LOG_FILE = Path(__file__).parent.parent.parent / "data" / "vikt.json"
KEEP_DAYS = 800
FRESH_DAYS = 30          # äldre vägningar än så används inte för kalorierna

LIMITS = {"vikt": (30, 250), "fett": (3, 60)}      # rimliga värden; annat är felläsningar
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")


# ---------- Läsa genvägens text ----------

def parse_kind(text: str) -> str | None:
    """'vikt' eller 'fett', från ordet eller enheten på raden."""
    t = text.lower()
    if "fett" in t or "fat" in t or "%" in t:
        return "fett"
    if "vikt" in t or "weight" in t or "kg" in t:
        return "vikt"
    return None


def parse_text(text: str) -> list[dict]:
    """
    En vägning per rad: tid | typ | värde. Typen kan saknas (då är det vikten), och
    det som står efter siffran (t.ex. datumet en gång till) spelar ingen roll.
    Rader som inte går att läsa hoppas över.
    """
    out = []
    for line in text.splitlines():
        parts = [p.strip() for p in re.split(r"[|;\t]", line) if p.strip()]
        if len(parts) < 2:
            continue
        when = parse_time(parts[0])
        rest = " ".join(parts[1:])
        m = _NUMBER.search(rest)
        # Utan ord eller enhet är det vikten (det är den genvägen skickar i första hand)
        kind = parse_kind(rest) or "vikt"
        if not (when and kind and m):
            continue
        value = float(m.group().replace(",", "."))
        if kind == "fett" and value < 1:
            value *= 100        # Hälsa kan ge kroppsfettet som andel (0,185 = 18,5 %)
        lo, hi = LIMITS[kind]
        if lo <= value <= hi:
            out.append({"tid": when.isoformat(timespec="minutes"), "typ": kind, "varde": round(value, 1)})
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
    data["prov"].sort(key=lambda p: (p["tid"], p["typ"]))
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def add_samples(samples: list[dict], path: Path = LOG_FILE, today: date | None = None) -> int:
    """Sparar nya vägningar (dubbletter hoppas över). Returnerar hur många som var nya."""
    data = load(path)
    seen = {(p["tid"], p["typ"]) for p in data["prov"]}
    new = []
    for s in samples:
        if (s["tid"], s["typ"]) not in seen:
            seen.add((s["tid"], s["typ"]))
            new.append(s)
    oldest = ((today or date.today()) - timedelta(days=KEEP_DAYS)).isoformat()
    data["prov"] = [p for p in data["prov"] + new if p["tid"] >= oldest]
    if new:
        save(data, path)
    return len(new)


# ---------- Dagar och snitt ----------

def days(path: Path = LOG_FILE) -> list[dict]:
    """En rad per dag med vägning: dagens första vikt och fett. Äldst först."""
    by_day: dict[str, dict] = {}
    for p in sorted(load(path)["prov"], key=lambda p: p["tid"]):
        d = by_day.setdefault(p["tid"][:10], {"datum": p["tid"][:10], "kg": None, "fett": None})
        key = "kg" if p["typ"] == "vikt" else "fett"
        if d[key] is None:
            d[key] = p["varde"]
    return [by_day[k] for k in sorted(by_day)]


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 1) if values else None


def average(rows: list[dict], first: date, last: date, key: str = "kg") -> float | None:
    """Snittet av dagarna first–last (båda med)."""
    return _mean([r[key] for r in rows if r[key] is not None
                  and first.isoformat() <= r["datum"] <= last.isoformat()])


def current(today: date | None = None, path: Path = LOG_FILE) -> float | None:
    """
    Aktuell vikt: snittet av veckan fram till senaste vägningen. None om jag inte
    vägt mig de senaste 30 dagarna (då gäller vikten jag skrivit in på sidan).
    """
    today = today or date.today()
    rows = [r for r in days(path) if r["kg"] is not None and r["datum"] <= today.isoformat()]
    if not rows:
        return None
    last = date.fromisoformat(rows[-1]["datum"])
    if (today - last).days > FRESH_DAYS:
        return None
    return average(rows, last - timedelta(days=6), last)


def overview(today: date, path: Path = LOG_FILE) -> dict:
    """Det sidan visar: senaste vägningen, veckosnittet, ändringen och 12 veckor bakåt."""
    rows = [r for r in days(path) if r["datum"] <= today.isoformat()]
    if not rows:
        return {"senaste": None}
    week = average(rows, today - timedelta(days=6), today)
    before = average(rows, today - timedelta(days=34), today - timedelta(days=28))
    monday = today - timedelta(days=today.weekday())
    weeks = []
    for i in range(12):
        start = monday - timedelta(weeks=i)
        end = start + timedelta(days=6)
        kg = average(rows, start, end)
        if kg is not None:
            weeks.append({"vecka": start.isocalendar()[1], "monday": start.isoformat(), "kg": kg,
                          "fett": average(rows, start, end, "fett"),
                          "vagningar": sum(1 for r in rows if start.isoformat() <= r["datum"] <= end.isoformat()
                                           and r["kg"] is not None)})
    first_day = (today - timedelta(days=89)).isoformat()
    return {
        "senaste": rows[-1],
        "snitt_vecka": week,
        "andring_4v": round(week - before, 1) if week is not None and before is not None else None,
        "veckor": weeks,                                          # nyast först
        "kurva": [{"datum": r["datum"], "kg": r["kg"]} for r in rows
                  if r["kg"] is not None and r["datum"] >= first_day],   # 90 dagar, äldst först
    }
