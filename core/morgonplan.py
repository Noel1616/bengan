"""
core/morgonplan.py - Kvällssammanfattning och morgonplan.

På kvällen gör Jarvis en plan för morgondagen av schemat (TimeEdit) och
kursanteckningarna (Obsidian), och sparar den som Jarvis/Imorgon.md i Obsidian
så att Noel kan läsa den.

Ingen AI används här: texten byggs av fasta regler så att den blir förutsägbar.

    python -m core.morgonplan gor      gör planen för imorgon (körs på kvällen)
    python -m core.morgonplan visa     skriver ut planen för imorgon utan att spara

På kvällen visas också en notis med hur Noel ligger till i kurserna, och
lektionernas datum i kursanteckningarna uppdateras från TimeEdit.

Restiden hemifrån ställs in med RESTID_MINUTER i .env (standard 20).
"""

import os
import re
import sys
from datetime import date, datetime, timedelta

from core.notis import notify
from skills.study import course_notes as cn
from skills.study import timeedit
from skills.study import pace

DAYS_SV = ["måndag", "tisdag", "onsdag", "torsdag", "fredag", "lördag", "söndag"]
MONTHS_SV = ["januari", "februari", "mars", "april", "maj", "juni", "juli",
             "augusti", "september", "oktober", "november", "december"]

# Deadlines så här många dagar framåt nämns i planen
DEADLINE_DAYS = 7


def travel_minutes() -> int:
    try:
        return int(os.environ.get("RESTID_MINUTER", "20"))
    except ValueError:
        return 20


def _day_name(d: date, today: date | None = None) -> str:
    if today and d == today:
        return "idag"
    if today and d == today + timedelta(days=1):
        return "imorgon"
    return f"{DAYS_SV[d.weekday()]} den {d.day} {MONTHS_SV[d.month - 1]}"


def _clock(t: datetime) -> str:
    return f"{t.hour}.{t.minute:02d}"


def _short(course) -> str:
    """Kort namn att säga: första aliaset ('matte'), annars kursnamnet."""
    return course.aliases[0] if course.aliases else (course.name or course.code)


_SHORT_BY_CODE: dict[str, str] = {}


def _event_text(ev) -> str:
    what = ev.kind.lower()
    lesson = re.fullmatch(r"Le\s*(\d+)", ev.info or "")
    if lesson:
        what = f"lektion {lesson.group(1)}"          # "Le12" låter konstigt uppläst
    elif ev.info and len(ev.info) < 20:
        what += f" {ev.info}"
    text = f"{what} i {_SHORT_BY_CODE.get(ev.course) or ev.course_name.lower() or ev.course}"
    if ev.location:
        text += f" i {ev.location}"
    return text


def _deadlines(courses, events, day: date) -> list[tuple[date, str]]:
    """Deadlines och mål från anteckningarna och inlämningar från schemat, närmast först."""
    out = []
    for c in courses:
        cn.estimate_goals(c, day)
        for it in c.items:
            if it.done or it.date is None or it.section.lower() == "lektioner" or it.low:
                continue
            if (it.date - day).days <= DEADLINE_DAYS:
                if it.date_kind == "uppskattat":
                    name = f"{it.label} (ungefärligt mål)"
                elif it.date_kind == "mål":
                    name = f"{cn._DATE.sub('', it.text).strip(' –')} (eget mål)"
                else:
                    name = cn._DATE.sub("", it.text).strip(" –-")
                out.append((it.date, f"{_short(c)}: {name}"))
    for ev in events:
        if ev.kind.lower() in ("inlämning", "tentamen", "kontrollskrivning") \
                and 0 <= (ev.start.date() - day).days <= DEADLINE_DAYS:
            course = _SHORT_BY_CODE.get(ev.course) or ev.course_name or ev.course
            out.append((ev.start.date(), f"{course}: {ev.kind.lower()}"))
    return sorted(out)


def _focus(courses, day: date) -> str | None:
    """En sak att göra: först det försenade, sedan närmaste mål, sedan det Noel ligger efter med."""
    candidates = []
    for c in courses:
        for it in c.items:
            if it.done or it.section.lower() == "lektioner" or it.date is None or it.low:
                continue
            label = cn._DATE.sub("", it.text).strip(" –-") if it.section.lower() == "deadlines" else it.label
            candidates.append((it.date, f"{label} i {_short(c)}"))
    candidates.sort()
    if candidates and (candidates[0][0] - day).days <= 3:
        return candidates[0][1]

    for c in courses:
        lessons = [it for it in c.items if it.section.lower() == "lektioner" and not it.done]
        if lessons:
            return f"{cn._lesson_short(lessons[0])} i {_short(c)}"
    return candidates[0][1] if candidates else None


def _plan_text(cards: list[dict]) -> str:
    """Dagens kort från sidan Plan: 'Förmiddag: Le 13, röda MJ5. Eftermiddag: uppsats.'"""
    parts = []
    for slot, name in (("fm", "Förmiddag"), ("em", "Eftermiddag")):
        titles = [c["title"] for c in cards if c["slot"] == slot and not c["done"]]
        if titles:
            parts.append(f"{name}: {', '.join(titles)}.")
    return " ".join(parts)


def build_plan(courses, events, day: date, pace_text: str | None = None,
               plan_cards: list[dict] | None = None) -> str:
    """
    Morgonplanen för en dag som text att läsa upp (och spara i Obsidian).
    pace_text är hur Noel ligger till i kurserna (från skills/study/pace.py).
    plan_cards är dagens kort från sidan Plan (skills/study/planner.py); finns de
    ersätter de förslaget som annars räknas fram här.
    """
    _SHORT_BY_CODE.clear()
    _SHORT_BY_CODE.update({c.code: _short(c) for c in courses})
    todays = [ev for ev in events if ev.start.date() == day]
    # Planen görs på kvällen men läses på morgonen, så dagen sägs med namn och inte "imorgon"
    lines = [f"God morgon, sir. Det är {_day_name(day)}."]

    if todays:
        first = todays[0]
        leave = first.start - timedelta(minutes=travel_minutes())
        lines.append(f"Första passet är {_event_text(first)} klockan {_clock(first.start)}. "
                     f"Gå hemifrån senast {_clock(leave)}.")
        for ev in todays[1:]:
            lines.append(f"Klockan {_clock(ev.start)}: {_event_text(ev)}.")
    else:
        lines.append("Inga pass i schemat som kräver att ni är på plats.")

    planned = _plan_text(plan_cards or [])
    focus = None if planned else _focus(courses, day)
    if planned:
        lines.append(f"Planen för dagen. {planned}")
    if focus:
        when = "före första passet" if todays else "i dag"
        lines.append(f"Förslag {when}: {focus}.")

    deadlines = _deadlines(courses, events, day)
    if deadlines:
        parts = []
        for d, text in deadlines:
            days = (d - day).days
            when = "försenad" if days < 0 else ("idag" if days == 0 else _day_name(d, day))
            parts.append(f"{text}, {when}")
        lines.append("Deadlines den närmaste veckan: " + "; ".join(parts) + ".")

    if pace_text:
        lines.append(pace_text)

    return "\n".join(lines)


def _load(day: date):
    courses = cn.load_courses()
    events, _ = timeedit.relevant_events(day, day + timedelta(days=DEADLINE_DAYS),
                                         extra_types=cn.extra_types(courses))
    return courses, events


def pace_for(day: date) -> str:
    """Hur Noel ligger till när dagen börjar: allt som var i schemat före den räknas."""
    return pace.spoken_summary(pace.load_overview(day), subject="Ni")


def plan_for(day: date) -> str:
    courses, events = _load(day)
    try:
        from skills.study import planner
        cards = planner.cards_for(day)
    except Exception as e:          # planen får aldrig stoppa kvällsplanen
        print(f"Kunde inte läsa veckoplanen: {e}")
        cards = []
    return build_plan(courses, events, day, pace_for(day), cards)


def plan_file():
    return cn.vault_dir() / "Imorgon.md"


def save_plan(day: date, text: str) -> None:
    """Sparar planen i Obsidian med datumet överst, så att morgonen vet att den gäller."""
    path = plan_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\ndatum: {day.isoformat()}\n---\n{text}\n", encoding="utf-8")


def main(argv: list[str]) -> None:
    from dotenv import load_dotenv
    load_dotenv()
    cmd = argv[1] if len(argv) > 1 else "visa"
    today = date.today()
    tomorrow = today + timedelta(days=1)

    if cmd == "gor":
        # Schemat kan ha ändrats: skriv in lektionernas datum i Obsidian först
        changed = pace.refresh_lesson_dates(today)
        if changed:
            print("Nya lektionsdatum i:", ", ".join(changed))
        text = plan_for(tomorrow)
        save_plan(tomorrow, text)
        print(text)
        # Kvällens notis: läget nu (det som har varit i schemat till och med idag)
        notify(pace.spoken_summary(pace.load_overview(tomorrow)) +
               " Hela planen ligger i Obsidian under Imorgon.", "plan")
    else:
        print(plan_for(tomorrow))


if __name__ == "__main__":
    main(sys.argv)
