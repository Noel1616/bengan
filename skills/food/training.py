"""
skills/food/training.py - Mina träningspass, tills Garmin-klockan finns.

Passen kommer från openGym (gymloggen i mobilen, skills/food/gym.py), som vet när
passet började och slutade, eller läggs in för hand på sidan Träning (t.ex. ett löppass).
iPhonens automationer för in/ut vid gymmet är borttagna (december 2026): openGym har tiden.

Kalorier uppskattas utan AI: (MET − 1) × vikt × timmar. MET är hur ansträngande
en aktivitet är (vila = 1); minus 1 eftersom vilan redan ingår i dagsmålet.
Vikten kommer från vågen (weight.py), annars skrivs den in på sidan Träning (eller VIKT_KG i .env). Passen sparas i data/traning.json.
När Garmin kopplas in ersätter den uppskattningarna.
"""

import json
import os
import re
import uuid
from datetime import date, timedelta
from pathlib import Path

LOG_FILE = Path(__file__).parent.parent.parent / "data" / "traning.json"

# Typ: (namn att visa, MET – ungefärliga värden från Compendium of Physical Activities)
TYPES = {
    "gym": ("Gym / styrka", 5.0),
    "löpning": ("Löpning", 9.8),
    "cykel": ("Cykling", 7.5),
    "promenad": ("Promenad", 3.5),
    "simning": ("Simning", 7.0),
    "gruppträning": ("Gruppträning", 6.5),
    "annat": ("Annat", 5.0),
}
MAX_MINUTES = 600


# ---------- Filen ----------

def load(path: Path = LOG_FILE) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        data = {}
    data.setdefault("vikt_kg", None)
    data.setdefault("pass", [])
    return data


def save(data: dict, path: Path = LOG_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data["pass"].sort(key=lambda s: (s["datum"], s.get("start") or ""))
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


# ---------- Vikt och kalorier ----------

def weight_info(path: Path = LOG_FILE) -> tuple[float | None, str | None]:
    """
    Vikten som kalorierna räknas med, och varifrån den kommer:
      1. "vagen": veckosnittet från vågen (weight.py), om jag vägt mig senaste 30 dagarna
      2. "sidan": vikten jag skrivit in på sidan Träning
      3. "env":   VIKT_KG i .env
    """
    if path == LOG_FILE:    # i testerna (en annan fil) används inte den riktiga vågen
        from skills.food import weight as scale
        kg = scale.current()
        if kg:
            return kg, "vagen"
    w = load(path).get("vikt_kg")
    if w:
        return float(w), "sidan"
    try:
        return float(os.environ["VIKT_KG"]), "env"
    except (KeyError, ValueError):
        return None, None


def weight(path: Path = LOG_FILE) -> float | None:
    """Vikten som kalorierna räknas med (se weight_info)."""
    return weight_info(path)[0]


def set_weight(kg: float, path: Path = LOG_FILE) -> None:
    if not 30 <= kg <= 250:
        raise ValueError("Vikten ska vara mellan 30 och 250 kg.")
    data = load(path)
    data["vikt_kg"] = round(kg, 1)
    # Uppskattningarna räknas om med den nya vikten (inte de jag själv skrivit in)
    for s in data["pass"]:
        if not s.get("kcal_egen"):
            s["kcal"] = estimate_kcal(s["typ"], s["minuter"], kg)
    save(data, path)


def estimate_kcal(kind: str, minutes: float, kg: float | None) -> float | None:
    """Förbrukade kalorier utöver vila. None om vikten saknas."""
    if not kg or not minutes:
        return None
    met = TYPES.get(kind, TYPES["annat"])[1]
    return round((met - 1) * kg * minutes / 60)


# ---------- Pass ----------

def _session(day: date, kind: str, minutes: int, start: str | None, kcal: float | None,
             source: str, kg: float | None) -> dict:
    return {
        "id": uuid.uuid4().hex[:8],
        "datum": day.isoformat(),
        "start": start,
        "minuter": int(minutes),
        "typ": kind,
        "kcal": kcal if kcal is not None else estimate_kcal(kind, minutes, kg),
        "kcal_egen": kcal is not None,      # True om jag själv skrivit in kalorierna
        "kalla": source,                    # "automatisk" eller "manuell"
    }


def _check(kind: str, minutes, start: str | None, kcal) -> None:
    if kind not in TYPES:
        raise ValueError(f"Okänd typ: {kind}")
    if not isinstance(minutes, (int, float)) or not 1 <= minutes <= MAX_MINUTES:
        raise ValueError("Längden ska vara 1–600 minuter.")
    if start and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", start):
        raise ValueError("Starttiden ska skrivas som 17:05.")
    if kcal is not None and (not isinstance(kcal, (int, float)) or not 0 <= kcal <= 3000):
        raise ValueError("Kalorierna ska vara 0–3000.")


def add_session(day: date, kind: str, minutes: int, start: str | None = None,
                kcal: float | None = None, path: Path = LOG_FILE) -> dict:
    """Ett pass jag lägger in själv. Utan kcal uppskattas de."""
    _check(kind, minutes, start, kcal)
    data = load(path)
    s = _session(day, kind, minutes, start, kcal, "manuell", weight(path))
    data["pass"].append(s)
    save(data, path)
    return s


def update_session(session_id: str, kind: str, minutes: int, start: str | None = None,
                   kcal: float | None = None, path: Path = LOG_FILE) -> dict | None:
    """Ändrar ett pass, t.ex. från gym till löpning. Utan kcal räknas de om."""
    _check(kind, minutes, start, kcal)
    data = load(path)
    s = next((x for x in data["pass"] if x["id"] == session_id), None)
    if s is None:
        return None
    s.update({"typ": kind, "minuter": int(minutes), "start": start or None, "andrad": True,
              "kcal_egen": kcal is not None, "pagar": False})
    s["kcal"] = kcal if kcal is not None else estimate_kcal(kind, minutes, weight(path))
    save(data, path)
    return s


def remove_session(session_id: str, path: Path = LOG_FILE) -> dict | None:
    data = load(path)
    s = next((x for x in data["pass"] if x["id"] == session_id), None)
    if s:
        data["pass"].remove(s)
        save(data, path)
    return s


def sessions_on(day: date, path: Path = LOG_FILE) -> list[dict]:
    return [s for s in load(path)["pass"] if s["datum"] == day.isoformat()]


def kcal_on(day: date, path: Path = LOG_FILE) -> float:
    """Uppskattad förbrukning från träning en dag (pågående pass räknas inte)."""
    return sum(s.get("kcal") or 0 for s in sessions_on(day, path) if not s.get("pagar"))


def weeks(today: date, count: int = 4, path: Path = LOG_FILE) -> list[dict]:
    """De senaste veckorna: antal pass, tid och kalorier per vecka, nyast först."""
    sessions = [s for s in load(path)["pass"] if not s.get("pagar")]
    monday = today - timedelta(days=today.weekday())
    out = []
    for i in range(count):
        start = monday - timedelta(weeks=i)
        end = start + timedelta(days=7)
        these = [s for s in sessions if start.isoformat() <= s["datum"] < end.isoformat()]
        out.append({
            "week": start.isocalendar()[1],
            "monday": start.isoformat(),
            "count": len(these),
            "minutes": sum(s["minuter"] for s in these),
            "kcal": round(sum(s.get("kcal") or 0 for s in these)),
            "days": sorted({s["datum"] for s in these}),
        })
    return out


def last_session_summary(today: date | None = None, path: Path = LOG_FILE) -> str:
    """En kort text till Bengan: senaste passet och veckan."""
    today = today or date.today()
    sessions = [s for s in load(path)["pass"] if not s.get("pagar")]
    if not sessions:
        return "Inga träningspass registrerade än."
    last = sessions[-1]
    d = date.fromisoformat(last["datum"])
    ago = (today - d).days
    when = {0: "idag", 1: "igår"}.get(ago, f"för {ago} dagar sedan ({d.isoformat()})")
    text = f"Senaste passet: {TYPES[last['typ']][0].lower()} {when}, {last['minuter']} min"
    if last.get("kcal"):
        text += f", ungefär {last['kcal']:.0f} kcal"
    w = weeks(today, 1, path)[0]
    return text + f". Den här veckan: {w['count']} pass, {w['minutes']} min."
