"""
skills/study/timeedit.py - Läser kursschemat från TimeEdit och skippar det oviktiga.

Schemat hämtas från prenumerationslänken i .env (TIMEEDIT_URL) och sparas i
data/timeedit.ics, så att det bara laddas ner en gång i timmen och fungerar
även utan internet.

Filtret behåller bara det som spelar roll:
  - lektioner (för att veta vilket lektionsnummer som är när)
  - labbar, inlämningar, tentor, kontrollskrivningar, redovisningar
  - allt som är märkt "obligatorisk"
Föreläsningar, mässor och liknande hoppas över, utom i kurser där kursanteckningen
säger något annat (t.ex. "visa: Föreläsning").

Pass som gäller en viss grupp (t.ex. "Grupp B" eller seminariegrupp "D06")
behålls bara om gruppen finns i TIMEEDIT_GRUPPER i .env, t.ex.
  TIMEEDIT_GRUPPER=Grupp B, Grupp 3, D06
"""

import os
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, date, timezone
from pathlib import Path

import requests

CACHE = Path(__file__).resolve().parents[2] / "data" / "timeedit.ics"
CACHE_MAX_AGE = 60 * 60  # sekunder

# Undervisningstyper som behålls (små bokstäver)
KEEP_TYPES = {"lektion", "laboration", "inlämning", "tentamen", "kontrollskrivning",
              "redovisning", "dugga", "examination"}

_GROUP = re.compile(r"\b(Grupp \w+|D\d{2})\b")


@dataclass
class Event:
    course: str           # "TATA24"
    course_name: str      # "Linjär algebra"
    kind: str             # "Lektion", "Laboration" …
    info: str             # "Le12", "Deadline inlämning …"
    start: datetime       # lokal tid
    location: str = ""
    groups: list[str] = field(default_factory=list)
    end: datetime | None = None   # sluttid, om TimeEdit har den


def _unescape(value: str) -> str:
    return value.replace("\\n", "\n").replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\")


def _field(text: str, name: str) -> str:
    """Hämtar t.ex. 'Kurs' ur DESCRIPTION-raden 'Kurs: Mekanik'."""
    m = re.search(rf"^{name}:\s*(.*)$", text, re.MULTILINE)
    return m.group(1).strip() if m else ""


def _parse_time(value: str) -> datetime:
    """'20261123T091500Z' (UTC) eller '20261123T101500' (lokal tid) till lokal tid utan tidszon."""
    if value.endswith("Z"):
        return datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None)
    return datetime.strptime(value[:15], "%Y%m%dT%H%M%S")


def parse_ics(text: str) -> list[Event]:
    """Gör om en .ics-fil från TimeEdit till en lista med Event."""
    # Långa rader är radbrutna med en inledande blankstegs-tecken
    text = text.replace("\r\n", "\n").replace("\n ", "")
    events = []
    for block in text.split("BEGIN:VEVENT")[1:]:
        props = {}
        for line in block.splitlines():
            if ":" in line:
                key, value = line.split(":", 1)
                props.setdefault(key.split(";")[0], _unescape(value))
        if "DTSTART" not in props:
            continue

        dt = _parse_time(props["DTSTART"])
        end = _parse_time(props["DTEND"]) if "DTEND" in props else None

        summary = props.get("SUMMARY", "")
        desc = props.get("DESCRIPTION", "")
        info = _field(desc, "Information")
        events.append(Event(
            course=summary.split(",")[0].strip(),
            course_name=_field(desc, "Kurs"),
            kind=_field(desc, "Undervisningstyp"),
            info=info,
            start=dt,
            location=", ".join(part.replace("Lokal:", "").strip()
                               for part in props.get("LOCATION", "").split("\n") if part.strip()),
            groups=_GROUP.findall(summary + " " + info),
            end=end,
        ))
    return events


def my_groups() -> set[str]:
    raw = os.environ.get("TIMEEDIT_GRUPPER", "")
    return {g.strip().lower() for g in raw.split(",") if g.strip()}


def is_important(ev: Event, extra_types: dict[str, set[str]] | None = None) -> bool:
    """
    True om typen av pass är värd att veta om (oavsett grupp).
    extra_types gör undantag per kurs, t.ex. {"TFYA93": {"föreläsning"}}.
    """
    kind = ev.kind.lower()
    extra = (extra_types or {}).get(ev.course, set())
    return kind in KEEP_TYPES or kind in extra or "obligatorisk" in ev.info.lower()


def is_my_group(ev: Event, groups: set[str]) -> bool:
    """Pass utan grupp gäller alla; annars måste gruppen vara Noels."""
    return not ev.groups or any(g.lower() in groups for g in ev.groups)


def fetch_ics(url: str | None = None) -> str:
    """Hämtar schemat, men använder den sparade kopian om den är färsk eller om nätet strular."""
    url = url or os.environ.get("TIMEEDIT_URL", "")
    if CACHE.exists() and time.time() - CACHE.stat().st_mtime < CACHE_MAX_AGE:
        return CACHE.read_text(encoding="utf-8")
    if url:
        try:
            resp = requests.get(url, timeout=15)
            resp.raise_for_status()
            resp.encoding = "utf-8"
            text = resp.text
            CACHE.parent.mkdir(exist_ok=True)
            CACHE.write_text(text, encoding="utf-8")
            return text
        except Exception:
            pass
    return CACHE.read_text(encoding="utf-8") if CACHE.exists() else ""


def relevant_events(start: date, end: date, ics_text: str | None = None,
                    extra_types: dict[str, set[str]] | None = None) -> tuple[list[Event], int]:
    """
    Pass mellan start och end (inklusive) som är värda att veta om.
    Returnerar också hur många grupp-pass som hoppades över för att gruppen inte är inställd.
    """
    text = fetch_ics() if ics_text is None else ics_text
    groups = my_groups()
    kept, skipped_groups = [], 0
    for ev in parse_ics(text):
        if not (start <= ev.start.date() <= end) or not is_important(ev, extra_types):
            continue
        if is_my_group(ev, groups):
            kept.append(ev)
        elif not groups:
            skipped_groups += 1
    return sorted(kept, key=lambda e: e.start), skipped_groups
