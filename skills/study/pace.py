"""
skills/study/pace.py - Hur ligger jag i fas? Översikten på sidan Studiecoach i appen.

Byggs av samma källor som resten av studiecoachen: kursanteckningarna i Obsidian
och schemat från TimeEdit. Ingen AI, bara räkning:

  - En lektion "borde vara gjord" om den har varit i schemat före idag.
    Lektioner som saknas i schemat men kommer före den första schemalagda
    (schemat börjar inte vid kursstart) räknas också som passerade.
  - Ligger efter = lektioner som borde vara gjorda men inte är avbockade,
    plus deadlines och egna mål som har passerat.
  - Labbar utan datum får en takt: hur många som är kvar och hur många
    labbtillfällen som finns kvar i schemat fram till kursens slut.
"""

import re
from datetime import date, timedelta

from skills.study import course_notes as cn

DAYS_SV = ["måndag", "tisdag", "onsdag", "torsdag", "fredag", "lördag", "söndag"]
MONTHS_SV = ["januari", "februari", "mars", "april", "maj", "juni", "juli",
             "augusti", "september", "oktober", "november", "december"]

# Deadlines så här långt fram visas i listan "Kommande"
UPCOMING_DAYS = 28
# … och så här långt fram i listan "Deadlines och tentor" på sidan Studiecoach
DEADLINE_LIST_DAYS = 70


def when(d: date, today: date) -> str:
    """'idag', 'imorgon', 'på torsdag', 'om 12 dagar' eller 'för 3 dagar sedan'."""
    days = (d - today).days
    if days == 0:
        return "idag"
    if days == 1:
        return "imorgon"
    if days == -1:
        return "igår"
    if days < 0:
        return f"för {-days} dagar sedan"
    if days < 7:
        return f"på {DAYS_SV[d.weekday()]}"
    return f"om {days} dagar"


def _lessons(course: cn.Course, events: list, today: date) -> list[dict]:
    lessons = [it for it in course.items if it.section.lower() == "lektioner"]
    dates = cn.lesson_dates(course, events)
    # Index för första lektionen som finns i schemat; de före den har redan varit
    first_scheduled = next((i for i, it in enumerate(lessons)
                            if cn._norm_label(it.label) in dates), len(lessons))
    out = []
    for i, it in enumerate(lessons):
        d = dates.get(cn._norm_label(it.label))
        passed = (d is not None and d < today) or (d is None and i < first_scheduled)
        if it.done:
            state = "klar"
        elif passed:
            state = "efter"
        elif d == today:
            state = "idag"
        else:
            state = "kommande"
        short = cn._lesson_short(it)
        topic = short.split(" – ", 1)[1] if " – " in short else ""
        out.append({"label": it.label, "number": it.label.replace("Le", "").strip(),
                    "topic": topic, "done": it.done, "state": state,
                    "ahead": it.done and not passed and d != today,   # gjord före lektionen
                    "date": d.isoformat() if d else None})
    return out


def _deadline_text(it: cn.Item) -> str:
    return cn._DATE.sub("", it.text).strip(" –-")


def _labs(course: cn.Course, events: list, today: date) -> dict | None:
    labs = [it for it in course.items if it.section.lower().startswith("labb")]
    if not labs:
        return None
    left = [it for it in labs if not it.done]
    sessions = sum(1 for ev in events
                   if ev.course == course.code and ev.kind.lower() == "laboration"
                   and today <= ev.start.date() <= (course.end or ev.start.date()))
    pace = ""
    if left and course.end and course.end > today:
        every = (course.end - today).days / len(left)
        pace = f"en labb var {round(every)}:e dag" if every >= 1.5 else "mer än en labb om dagen"
    return {
        "items": [{"label": it.label, "done": it.done} for it in labs],
        "left": len(left),
        "sessions": sessions,
        "pace": pace,
        "end": course.end.isoformat() if course.end else None,
    }


def course_status(course: cn.Course, events: list, today: date) -> dict:
    lessons = _lessons(course, events, today)
    behind = [l["label"] for l in lessons if l["state"] == "efter"]

    overdue, upcoming = [], []
    for it in course.items:
        if it.done or it.date is None or it.section.lower() == "lektioner" \
                or it.date_kind == "uppskattat" or it.low:
            continue
        entry = {"label": it.label,
                 "text": _deadline_text(it) if it.section.lower() == "deadlines" else it.label,
                 "date": it.date.isoformat(), "when": when(it.date, today),
                 "kind": it.date_kind, "days": (it.date - today).days}
        (overdue if it.date < today else upcoming).append(entry)

    # Läsning och liknande: nästa ogjorda rad per avsnitt
    reading = []
    for section in dict.fromkeys(it.section for it in course.items):
        if section.lower() in ("lektioner", "deadlines") or section.lower().startswith("labb") \
                or section.lower() in (course.low_sections or set()):
            continue
        nxt = next((it for it in course.items if it.section == section and not it.done), None)
        # Rader med datum (t.ex. "Inför Le 3 – mål: …") visas redan bland det som kommer
        if nxt and nxt.date is None:
            reading.append({"section": section, "text": nxt.text})

    labs = _labs(course, events, today)
    if behind or overdue:
        status = "efter"
    elif any(l["ahead"] for l in lessons):
        status = "före"
    else:
        status = "i fas"

    return {
        "code": course.code,
        "name": course.name or course.code,
        "short": course.aliases[0] if course.aliases else (course.name or course.code),
        "status": status,
        "behind": behind,
        "lessons": lessons,
        "lessons_done": sum(1 for l in lessons if l["done"]),
        "labs": labs,
        "overdue": sorted(overdue, key=lambda e: e["date"]),
        "upcoming": sorted(upcoming, key=lambda e: e["date"]),
        "reading": reading,
    }


def _count(n: int, one: str, many: str) -> str:
    words = {1: "en", 2: "två", 3: "tre", 4: "fyra", 5: "fem"}
    return f"{words.get(n, n)} {one if n == 1 else many}"


def headline(courses: list[dict], subject: str = "Du") -> str:
    """En mening överst: var ligger jag efter, eller att allt är i fas."""
    parts = []
    for c in courses:
        bits = []
        if c["behind"]:
            bits.append(_count(len(c["behind"]), "lektion", "lektioner"))
        if c["overdue"]:
            bits.append(_count(len(c["overdue"]), "deadline", "deadlines"))
        if bits:
            parts.append(f"{' och '.join(bits)} i {c['short']}")
    if not parts:
        return f"{subject} ligger i fas i alla kurser."
    if len(parts) == 1:
        return f"{subject} ligger efter med {parts[0]}."
    return f"{subject} ligger efter med {', '.join(parts[:-1])} och {parts[-1]}."


def _behind_names(c: dict) -> list[str]:
    """'lektion 11, determinanter' och försenade deadlines – sådant som går att säga högt."""
    names = []
    for label in c["behind"]:
        lesson = next((l for l in c["lessons"] if l["label"] == label), None)
        name = f"lektion {lesson['number']}" if lesson else label
        topic = re.sub(r"\s*\(.*?\)", "", lesson["topic"]).strip() if lesson else ""
        if topic:   # utan "(kap 1–3.3)", det låter konstigt uppläst
            name += f", {topic[0].lower()}{topic[1:]}"
        names.append(name)
    names += [e["text"] for e in c["overdue"]]
    return names


def spoken_summary(data: dict, subject: str = "Du") -> str:
    """
    Läget i en eller två meningar, för kvällsplanen, notisen och chatten.
    Säger vad som ligger efter (högst tre saker per kurs) men aldrig vilka uppgifter.
    """
    text = headline(data["courses"], subject)
    details = []
    for c in data["courses"]:
        names = _behind_names(c)
        if names:
            more = f" och {len(names) - 3} till" if len(names) > 3 else ""
            details.append(f"I {c['short']}: {'; '.join(names[:3])}{more}.")
    return " ".join([text] + details)


def _short_name(course: cn.Course) -> str:
    return course.aliases[0] if course.aliases else (course.name or course.code)


def week_plan(courses: list[cn.Course], events: list, today: date, offset: int = 0,
              low: bool = False) -> dict:
    """
    Veckomallen: för varje dag måndag–söndag, vad som ska vara klart den dagen
    för att ligga i fas. Lektioner ligger på dagen de är i schemat, deadlines och
    egna mål på sitt datum, och labbar på sitt ungefärliga mål.
    offset = 0 är den här veckan, 1 nästa vecka osv.
    low = True ger fliken "Mindre viktigt" i stället: bara rader under sådana rubriker,
    plus "behind" med det som inte blev gjort tidigare veckor.
    """
    monday = today - timedelta(days=today.weekday()) + timedelta(weeks=offset)
    days = [monday + timedelta(days=i) for i in range(7)]
    by_day: dict[date, list] = {d: [] for d in days}

    for c in courses:
        dates = cn.lesson_dates(c, events)
        for it in c.items:
            if it.low != low:
                continue
            section = it.section.lower()
            if section == "lektioner":
                d = dates.get(cn._norm_label(it.label))
                short = cn._lesson_short(it)
                text = short.split(" – ", 1)[1] if " – " in short else ""
                kind = "lektion"
            elif it.date is not None:
                d = it.date
                text = _deadline_text(it) if section == "deadlines" else it.label
                kind = {"deadline": "deadline", "mål": "mål", "uppskattat": "ungefär"}.get(it.date_kind, "")
            else:
                continue
            if d in by_day:
                by_day[d].append({"code": c.code, "course": _short_name(c), "label": it.label,
                                  "text": text if kind != "lektion" else f"{it.label} {text}".strip(),
                                  "kind": kind, "done": it.done,
                                  "late": not it.done and d < today})

    order = {"deadline": 0, "lektion": 1, "mål": 2, "ungefär": 3}
    week = monday.isocalendar().week
    sunday = days[-1]
    span = (f"{monday.day}–{sunday.day} {MONTHS_SV[sunday.month - 1]}" if monday.month == sunday.month
            else f"{monday.day} {MONTHS_SV[monday.month - 1]} – {sunday.day} {MONTHS_SV[sunday.month - 1]}")
    items = [it for d in days for it in by_day[d]]
    behind = []
    if low and offset <= 0:
        behind = [{"code": c.code, "course": _short_name(c), "label": it.label, "text": it.label,
                   "kind": "mål", "done": False, "late": True}
                  for c in courses for it in c.items
                  if it.low and not it.done and it.date and it.date < monday]
    return {
        "offset": offset,
        "title": f"Vecka {week}",
        "span": span,
        "total": len(items),
        "done": sum(1 for it in items if it["done"]),
        "days": [{"date": d.isoformat(), "name": DAYS_SV[d.weekday()], "day": d.day,
                  "today": d == today, "past": d < today,
                  "items": sorted(by_day[d], key=lambda it: (order.get(it["kind"], 9), it["course"]))}
                 for d in days],
        "behind": behind,
    }


def overview(courses: list[cn.Course], events: list, today: date, offset: int = 0) -> dict:
    """Allt som sidan Studiecoach visar, som en dict (skickas som JSON)."""
    statuses = [course_status(c, events, today) for c in courses]
    upcoming = sorted(
        ({**e, "course": c["short"]} for c in statuses for e in c["upcoming"]
         if e["days"] <= UPCOMING_DAYS),
        key=lambda e: e["date"])
    week = today.isocalendar().week
    return {
        "today": today.isoformat(),
        "date_text": f"{DAYS_SV[today.weekday()]} {today.day} {MONTHS_SV[today.month - 1]}, vecka {week}",
        "headline": headline(statuses),
        "next": upcoming[0] if upcoming else None,
        "courses": statuses,
        "upcoming": upcoming,
        "deadlines": sorted(
            ({**e, "course": c["short"], "code": c["code"], "late": e["days"] < 0}
             for c in statuses for e in c["overdue"] + c["upcoming"] if e["days"] <= DEADLINE_LIST_DAYS),
            key=lambda e: e["date"]),
        "extra_items": extra_items(courses, today),
        "week": week_plan(courses, events, today, offset),
        "extra": week_plan(courses, events, today, offset, low=True),
    }


def extra_items(courses: list[cn.Course], today: date) -> list[dict]:
    """Det som är kvar under rubriker som är "mindre viktigt", med datum först."""
    rows = [{"code": c.code, "course": _short_name(c), "label": it.label, "text": it.label,
             "date": it.date.isoformat() if it.date else None,
             "late": bool(it.date and it.date < today)}
            for c in courses for it in c.items if it.low and not it.done]
    return sorted(rows, key=lambda r: r["date"] or "9999")


def _all_events(courses: list[cn.Course], today: date) -> list:
    """Schemat från fyra månader bakåt till kursernas slut (minst två månader fram)."""
    from skills.study import timeedit
    end = max([c.end for c in courses if c.end] + [today + timedelta(days=60)])
    events, _ = timeedit.relevant_events(today - timedelta(days=120), end,
                                         extra_types=cn.extra_types(courses))
    return events


def load_overview(today: date | None = None, offset: int = 0) -> dict:
    """Läser kursanteckningarna och schemat och bygger översikten (offset = vilken vecka)."""
    today = today or date.today()
    courses = cn.load_courses()
    for c in courses:
        cn.estimate_goals(c, today)
    return overview(courses, _all_events(courses, today), today, offset)


def refresh_lesson_dates(today: date | None = None) -> list[str]:
    """Skriver in lektionernas datum från TimeEdit i kursanteckningarna. Körs varje kväll."""
    today = today or date.today()
    courses = cn.load_courses()
    events = _all_events(courses, today)
    return [c.code for c in courses if cn.update_lesson_dates(c, events)]
