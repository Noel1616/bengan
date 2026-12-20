"""
skills/study/course_notes.py - Kursanteckningar i Obsidian som studiecoachen utgår ifrån.

Varje kurs är en vanlig textfil (Markdown) i Obsidian-valvet, t.ex.
  ~/Documents/Obsidian Vault/Jarvis/Kurser/TATA24 Linjär algebra.md

Jarvis vet bara det som står i filerna, så Noel ser alltid vad coachen utgår ifrån
och kan rätta direkt i Obsidian.

Filens format:

    ---
    kurs: TATA24
    namn: Linjär algebra
    alias: matte, linalg
    slut: 2027-01-15
    visa: Föreläsning          (valfritt: pass i schemat som annars hoppas över)
    mindre viktigt: OpenDSA    (valfritt: rubriker som visas under en egen flik)
    lektionstid: 180           (valfritt: minuter per lektion på sidan Plan, standard 90)
    genomgång: 90              (valfritt: minuter för att gå igenom föreläsningen i efterhand,
                                ger ett eget kort före lektionen – eller före "Efter MJ4"-raden)
    ---
    ## Lektioner
    - [x] Le 1 – Vektorer · tis 3 nov
    - [ ] Le 2 – Matriser · ons 11 nov
    ## Labbar
    - [ ] Labb 1
    - [ ] Labb 2 – mål: 2026-11-20
    ## Deadlines
    - [ ] Tentamen – deadline: 2027-01-12

  - "[x]" betyder klar. Noel bockar av i Obsidian eller säger det till Jarvis.
  - "mål:" är ett eget mål, "deadline:" är ett riktigt datum från kursen.
  - Labbar utan datum får ett ungefärligt mål: de som är kvar sprids jämnt fram till "slut".
  - Datumet efter "·" på lektionerna skrivs av Jarvis från TimeEdit varje kväll
    (update_lesson_dates). Uppgifterna står inte i filen; dem har Noel i sina Claude-projekt.
  - Andra rubriker (t.ex. "## Läsning") visas med sin nästa ogjorda rad.
  - Rubriker under "mindre viktigt" visas under en egen flik på sidan Studiecoach och
    räknas inte när Jarvis säger om jag ligger efter, och de kommer inte med i kvällsplanen.
"""

# Behövs på Python 3.13 (servern): fältet "date" i Item skuggar typen date,
# och utan den här raden läses typerna direkt och "date | None" går fel.
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

DEFAULT_VAULT = Path.home() / "Documents" / "Obsidian Vault" / "Jarvis"

# Hur många ogjorda lektioner per kurs som visas i veckoplanen
NEXT_LESSONS = 3
# Lektioner, labbar och föreläsningar visas för denna vecka …
WEEK_DAYS = 7
# … men deadlines, mål, inlämningar och obligatoriska pass så här långt fram
DAYS_AHEAD = 21

# Pass i schemat som bara är intressanta denna vecka (resten visas längre fram)
ROUTINE_KINDS = {"lektion", "laboration", "föreläsning"}

# "- [ ] text", men också "[ ] text" utan streck (lätt att glömma när man skriver snabbt)
_ITEM = re.compile(r"^(?:[-*] )?\[( |x|X)\] (.+)$")
_DATE = re.compile(r"(mål|deadline):\s*(\d{4}-\d{2}-\d{2})")
# "Le 12 – ämne · ons 11 nov": namnet slutar vid " – " eller " · "
_SPLIT = re.compile(r" – | · ")
# Datumet som Jarvis skriver sist på lektionsraden, t.ex. " · ons 11 nov"
_LESSON_DATE = re.compile(r" · ((?:mån|tis|ons|tor|fre|lör|sön) \d{1,2} [a-zä]{3})$")
MONTHS_SHORT = ["jan", "feb", "mar", "apr", "maj", "jun", "jul", "aug", "sep", "okt", "nov", "dec"]


@dataclass
class Item:
    section: str          # "Lektioner", "Labbar", "Deadlines" …
    label: str            # "Le 12", "Labb 3"
    text: str             # hela raden efter rutan
    done: bool
    date: date | None = None
    date_kind: str = ""   # "mål", "deadline" eller "uppskattat"
    line_no: int = 0
    low: bool = False     # under en rubrik som är "mindre viktigt"


@dataclass
class Course:
    code: str
    name: str
    aliases: list[str]
    end: date | None
    items: list[Item]
    path: Path
    show_types: set[str] = None   # extra typer av pass att visa, t.ex. {"föreläsning"}
    low_sections: set[str] = None   # rubriker som är mindre viktiga, t.ex. {"opendsa"}
    meta: dict = None               # allt mellan --- och ---, t.ex. {"lektionstid": "180"}


def vault_dir() -> Path:
    """Mappen med kursanteckningar. Kan ändras med miljövariabeln JARVIS_VAULT."""
    return Path(os.environ.get("JARVIS_VAULT", DEFAULT_VAULT))


def parse_course(text: str, path: Path = Path("")) -> Course:
    """Läser en kursanteckning till en Course."""
    lines = text.splitlines()
    meta: dict[str, str] = {}

    # Inställningar mellan --- och --- överst i filen
    start = 0
    if lines and lines[0].strip() == "---":
        for i, line in enumerate(lines[1:], start=1):
            if line.strip() == "---":
                start = i + 1
                break
            if ":" in line:
                key, value = line.split(":", 1)
                meta[key.strip().lower()] = value.strip()

    low = {s.strip().lower() for s in meta.get("mindre viktigt", "").split(",") if s.strip()}
    items: list[Item] = []
    section = ""
    for i in range(start, len(lines)):
        line = lines[i].strip()
        if line.startswith("## "):
            section = line[3:].strip()
            continue
        m = _ITEM.match(line)
        if not m:
            continue
        rest = m.group(2).strip()
        item = Item(section=section, label=_SPLIT.split(rest, 1)[0].strip(), text=rest,
                    done=m.group(1).lower() == "x", line_no=i, low=section.lower() in low)
        d = _DATE.search(rest)
        if d:
            item.date_kind = d.group(1)
            item.date = date.fromisoformat(d.group(2))
        items.append(item)

    end = date.fromisoformat(meta["slut"]) if meta.get("slut") else None
    aliases = [a.strip().lower() for a in meta.get("alias", "").split(",") if a.strip()]
    show = {t.strip().lower() for t in meta.get("visa", "").split(",") if t.strip()}
    return Course(code=meta.get("kurs", path.stem), name=meta.get("namn", ""),
                  aliases=aliases, end=end, items=items, path=path, show_types=show,
                  low_sections=low, meta=meta)


def extra_types(courses: list[Course]) -> dict[str, set[str]]:
    """Vilka extra typer av pass varje kurs vill se, för filtret i timeedit.py."""
    return {c.code: c.show_types for c in courses if c.show_types}


def load_courses(folder: Path | None = None) -> list[Course]:
    """Läser alla kursanteckningar i Kurser-mappen."""
    folder = (folder or vault_dir()) / "Kurser"
    if not folder.exists():
        return []
    return [parse_course(p.read_text(encoding="utf-8"), p) for p in sorted(folder.glob("*.md"))]


def estimate_goals(course: Course, today: date) -> None:
    """Ger labbar utan datum ett ungefärligt mål, jämnt utspritt fram till kursens slut."""
    open_labs = [it for it in course.items
                 if it.section.lower().startswith("labb") and not it.done and it.date is None]
    if not open_labs or course.end is None or course.end <= today:
        return
    span = (course.end - today).days
    for n, item in enumerate(open_labs, start=1):
        item.date = today + timedelta(days=round(span * n / len(open_labs)))
        item.date_kind = "uppskattat"


def _fmt(d: date, today: date) -> str:
    days = (d - today).days
    if days < 0:
        return f"{d.isoformat()} (försenad {-days} d)"
    if days == 0:
        return f"{d.isoformat()} (idag)"
    return f"{d.isoformat()} (om {days} d)"


WEEKDAYS = ["mån", "tis", "ons", "tor", "fre", "lör", "sön"]


def _lesson_short(item: Item) -> str:
    """
    'Le 12 – Linjära avbildningar: 7.2: 1,2,3' blir 'Le 12 – Linjära avbildningar'.
    Uppgifterna står kvar i anteckningen men visas inte i veckoplanen
    (dem går Noel igenom i sina kursprojekt i Claude).
    """
    text = _LESSON_DATE.sub("", item.text)        # utan datumet
    rest = text.split(" – ", 1)[1] if " – " in text else ""
    topic = rest.split(":")[0].split(" · ")[0].strip()
    return f"{item.label} – {topic}" if re.search(r"[A-Za-zÅÄÖåäö]", topic) else item.label


def _event_row(ev, course: Course | None) -> str:
    """En rad för ett pass i schemat, med uppgifterna från kursanteckningen om lektionen finns där."""
    when = f"{WEEKDAYS[ev.start.weekday()]} {ev.start:%d/%m %H:%M}"
    row = f"  - {when} {ev.kind}"
    if ev.info:
        row += f" {ev.info}"
    item = None
    if course and ev.info:
        item = next((it for it in course.items if _norm_label(it.label) == _norm_label(ev.info)), None)
    if item:
        short = _lesson_short(item)
        if short != item.label:
            row += f" ({short.split(' – ', 1)[1]})"
        if item.done:
            row += " – redan gjord"
    return row


def week_overview(courses: list[Course], today: date, events: list | None = None,
                  skipped_groups: int = 0) -> str:
    """
    Text med vad Noel har att göra: viktiga pass i schemat (events från TimeEdit),
    nästa ogjorda lektioner och kommande labbar och deadlines.
    """
    events = events or []
    if not courses and not events:
        return (f"Det finns inga kursanteckningar än i {vault_dir() / 'Kurser'} och inget schema. "
                "Lägg till en kurs där så kan jag hjälpa till.")

    by_code = {c.code: c for c in courses}
    codes = list(by_code)
    for ev in events:
        if ev.course not in codes:
            codes.append(ev.course)

    week_end = today + timedelta(days=WEEK_DAYS)

    parts = []
    for code in codes:
        course = by_code.get(code)
        all_events = [ev for ev in events if ev.course == code]
        name = course.name if course else (all_events[0].course_name if all_events else "")
        title = f"{code} {name}".strip()

        # Denna vecka: allt. Längre fram: bara inlämningar, tentor, obligatoriska pass o.d.
        course_events = [ev for ev in all_events if ev.start.date() < week_end]
        later = [ev for ev in all_events if ev.start.date() >= week_end
                 and ev.kind.lower() not in ROUTINE_KINDS
                 and (ev.start.date() - today).days <= DAYS_AHEAD]
        rows = [_event_row(ev, course) for ev in course_events]
        rows += [_event_row(ev, course).replace("  - ", "  - Längre fram: ", 1) for ev in later]

        if course is None:
            if rows:
                parts.append(f"{title} (ingen kursanteckning):\n" + "\n".join(rows))
            continue

        estimate_goals(course, today)
        all_lessons = [it for it in course.items if it.section.lower() == "lektioner"]
        scheduled = {_norm_label(ev.info) for ev in course_events if ev.info}
        positions = [i for i, it in enumerate(all_lessons) if _norm_label(it.label) in scheduled]
        if positions:
            # Lektioner i schemat denna vecka: visa bara de tidigare som inte är gjorda
            behind = [it for it in all_lessons[:positions[0]] if not it.done]
            for it in behind:
                rows.append(f"  - Ligger efter: {_lesson_short(it)}")
        else:
            for it in [it for it in all_lessons if not it.done][:NEXT_LESSONS]:
                rows.append(f"  - Nästa: {_lesson_short(it)}")

        dated = [it for it in course.items
                 if not it.done and it.date and it.section.lower() != "lektioner" and not it.low
                 and (it.date - today).days <= DAYS_AHEAD]
        for it in sorted(dated, key=lambda x: x.date):
            if it.date_kind == "uppskattat":
                rows.append(f"  - {it.label} – ungefärligt mål {_fmt(it.date, today)}")
            else:
                text = _DATE.sub("", it.text).strip(" –")
                rows.append(f"  - {text} – {it.date_kind} {_fmt(it.date, today)}")

        # Andra rubriker, t.ex. Läsning: nästa ogjorda rad utan datum
        other = [s for s in dict.fromkeys(it.section for it in course.items)
                 if s.lower() not in ("lektioner", "labbar", "deadlines")]
        for section in other:
            nxt = next((it for it in course.items
                        if it.section == section and not it.done and it.date is None), None)
            if nxt:
                rows.append(f"  - Nästa i {section}: {nxt.text}")

        # Mindre viktigt: bara nästa ogjorda rad, så att det inte tar över
        low = next((it for it in course.items if it.low and not it.done), None)
        if low:
            rows.append(f"  - Mindre viktigt: {_DATE.sub('', low.text).strip(' –')}"
                        + (f" – mål {_fmt(low.date, today)}" if low.date else ""))

        if rows:
            parts.append(f"{title}:\n" + "\n".join(rows))
        else:
            parts.append(f"{title}: inget ogjort just nu.")

    text = f"Vecka från {today.isoformat()}:\n\n" + "\n\n".join(parts)
    if skipped_groups:
        text += (f"\n\n({skipped_groups} pass gäller en viss grupp och visas inte, eftersom "
                 "TIMEEDIT_GRUPPER inte är inställt.)")
    return text


def _norm_label(label: str) -> str:
    """'Lektion 12', 'le12' och 'Le 12' blir samma sak."""
    s = label.lower().strip()
    s = re.sub(r"^lektion", "le", s)
    s = re.sub(r"^laboration", "labb", s)
    return re.sub(r"\s+", "", s)


def find_course(courses: list[Course], name: str) -> Course | None:
    """Hittar kurs på kod, namn eller alias (t.ex. 'matte')."""
    q = name.lower().strip()
    for c in courses:
        if q in (c.code.lower(), c.name.lower()) or q in c.aliases:
            return c
    for c in courses:
        if q and (q in c.code.lower() or q in c.name.lower()):
            return c
    return None


def mark_done(courses: list[Course], course_name: str, label: str) -> str:
    """Bockar av en lektion, labb eller deadline i kursanteckningen."""
    course = find_course(courses, course_name)
    if course is None:
        names = ", ".join(c.code for c in courses) or "inga"
        return f"Hittade ingen kurs som heter '{course_name}'. Kurser: {names}."

    wanted = _norm_label(label)
    item = next((it for it in course.items if _norm_label(it.label) == wanted), None)
    if item is None:
        return f"Hittade inte '{label}' i {course.code}."
    if item.done:
        return f"{item.label} i {course.code} var redan avbockad."

    lines = course.path.read_text(encoding="utf-8").splitlines(keepends=True)
    lines[item.line_no] = lines[item.line_no].replace("[ ]", "[x]", 1)
    course.path.write_text("".join(lines), encoding="utf-8")
    item.done = True
    return f"{item.label} i {course.code} är avbockad."


def lesson_dates(course: Course, events: list) -> dict[str, date]:
    """Första gången varje lektion finns i schemat (t.ex. två grupper), per lektionsnamn."""
    out: dict[str, date] = {}
    for ev in events:
        if ev.course == course.code and ev.kind.lower() == "lektion" and ev.info:
            key = _norm_label(ev.info)
            d = ev.start.date()
            if key not in out or d < out[key]:
                out[key] = d
    return out


def _short_date(d: date) -> str:
    return f"{WEEKDAYS[d.weekday()]} {d.day} {MONTHS_SHORT[d.month - 1]}"


def update_lesson_dates(course: Course, events: list) -> bool:
    """
    Skriver om lektionsraderna till "Le 12 – ämne · ons 11 nov" med datum från schemat.
    Uppgifterna (allt efter ämnet) tas bort. Lektioner som inte finns i schemat
    behåller datumet de hade. Returnerar True om filen ändrades.
    """
    dates = lesson_dates(course, events)
    lines = course.path.read_text(encoding="utf-8").splitlines(keepends=True)
    changed = False
    for it in course.items:
        if it.section.lower() != "lektioner":
            continue
        d = dates.get(_norm_label(it.label))
        m = _LESSON_DATE.search(it.text)
        old_date = m.group(1) if m else ""
        when = _short_date(d) if d else old_date
        new_text = _lesson_short(it) + (f" · {when}" if when else "")
        if new_text == it.text:
            continue
        line = lines[it.line_no]
        lines[it.line_no] = line[:line.index(it.text)] + new_text + line[line.index(it.text) + len(it.text):]
        it.text = new_text
        changed = True
    if changed:
        course.path.write_text("".join(lines), encoding="utf-8")
    return changed


def set_done(courses: list[Course], code: str, label: str, done: bool) -> bool:
    """
    Bockar av (eller av-bockar) en rad i kursanteckningen. Används när Noel klickar
    på sidan Studiecoach. Returnerar False om kursen eller raden inte finns.
    """
    course = next((c for c in courses if c.code == code), None)
    if course is None:
        return False
    wanted = _norm_label(label)
    item = next((it for it in course.items if _norm_label(it.label) == wanted), None)
    if item is None:
        return False
    if item.done != done:
        lines = course.path.read_text(encoding="utf-8").splitlines(keepends=True)
        old, new = ("[ ]", "[x]") if done else ("[x]", "[ ]")
        line = lines[item.line_no].replace("[X]", "[x]", 1)
        lines[item.line_no] = line.replace(old, new, 1)
        course.path.write_text("".join(lines), encoding="utf-8")
        item.done = done
    return True


if __name__ == "__main__":
    from datetime import timedelta
    from dotenv import load_dotenv
    from skills.study import timeedit
    load_dotenv()
    today = date.today()
    courses = load_courses()
    events, skipped = timeedit.relevant_events(today, today + timedelta(days=DAYS_AHEAD),
                                               extra_types=extra_types(courses))
    print(week_overview(courses, today, events, skipped))
