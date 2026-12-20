"""
skills/study/planner.py - Veckoplanen: vad Noel gör och när (sidan Plan i appen).

Planen består av kort. Ett kort är en uppgift på en dag, på förmiddagen ("fm", fokus)
eller eftermiddagen ("em", lättare), med en ungefärlig tid i minuter. Noel flyttar
korten själv genom att dra dem på sidan. Allt räknas med vanlig kod, ingen AI.

Regler:
  - Förslag: "Föreslå veckan" gör kort av det som ska vara klart i Studiecoach
    (lektioner, egna mål, labbar och deadlines). Kortet läggs dagen före det ska vara
    klart, eller tidigare om dagen är full. Kort som Noel flyttat eller tagit bort rörs aldrig.
    Långa lektioner ("lektionstid: 180" i kursanteckningen) delas i kort om högst 90 min,
    och "genomgång: 90" ger ett kort för föreläsningen före lektionen (eller före "Efter MJ4").
  - Missat: när en dag är slut tar ett missat kort kursens nästa pass, och kursens kort
    efter det flyttas ett steg var (Le 14 hamnar aldrig efter Le 15). Kort utan kurs flyttas
    till första dagen med plats, närmast deadline först. Kortet räknar hur många gånger det flyttats.
  - Buffert: söndag eftermiddag får inga förslag, men tar emot det som flyttas.
  - Pass i schemat tar plats från sin del av dagen, utom de Noel markerat "går inte".
  - Kontrolluppgift ("UPG1 kontrolluppgift på Le 5" i kursanteckningen): föreläsningen och
    "Inför Le 5" planeras först av allt, före lektionen, eftersom uppgiften brukar komma därifrån.
  - Dålig dag: dagen krymper till det viktigaste kortet, resten flyttas fram.
  - Aldrig två missade dagar i rad: blev inget gjort igår börjar dagen med det minsta kortet.
  - Kort som hör till en rad i kursanteckningen (code + label) bockas av där också.

Planen sparas i data/plan.json (ignoreras av git) och skrivs bara åt ett håll till
Obsidian som Jarvis/Veckoplan.md, så att den syns där också.
"""

import json
import os
import re
import secrets
from datetime import date, timedelta
from pathlib import Path

from skills.study import course_notes as cn

PLAN_FILE = Path(__file__).resolve().parents[2] / "data" / "plan.json"

SLOTS = ("fm", "em")
SLOT_NAMES = {"fm": "Förmiddag", "em": "Eftermiddag"}
DAYS_SV = ["måndag", "tisdag", "onsdag", "torsdag", "fredag", "lördag", "söndag"]
MONTHS_SV = ["januari", "februari", "mars", "april", "maj", "juni", "juli",
             "augusti", "september", "oktober", "november", "december"]

# Hur mycket som får plats per dag i minuter (fokus på förmiddagen, lättare på eftermiddagen).
# Lektioner och labbar räknas inte här, men de tar plats från passet de ligger i.
FM_MINUTES = int(os.environ.get("PLAN_FORMIDDAG", 180))
EM_MINUTES = int(os.environ.get("PLAN_EFTERMIDDAG", 120))
BUFFER = {(6, "em")}          # söndag eftermiddag: bara för det som flyttas
PASS_MINUTES = 105            # ett pass i schemat (xx.15–xx+2.00)
# Hur lång varje del av dagen är (8–12 och 13–18). Passen tar tid från den, och det
# som blir kvar är taket – men aldrig mer än FM_MINUTES/EM_MINUTES.
WINDOW_MINUTES = {"fm": 240, "em": 300}
MINUTE_CHOICES = (20, 30, 45, 60, 90, 120)
SEARCH_DAYS = 21              # så långt fram ett missat kort letar efter plats

# Rader i kursanteckningen som inte är något att plugga på (själva tentan, närvaro)
_NOT_A_TASK = re.compile(r"tenta|närvaro|seminarium", re.IGNORECASE)
# "UPG1 kontrolluppgift på Le 5, bonus"
_CONTROL = re.compile(r"kontrolluppgift på (Le ?\d+)", re.IGNORECASE)


# ---------- Spara och läsa ----------

def empty_plan() -> dict:
    return {"cards": [], "bad_days": [], "missed_days": [], "removed_keys": [], "skipped_passes": [],
            "rolled_until": None}


def load(path: Path | None = None) -> dict:
    path = path or PLAN_FILE
    if not path.exists():
        return empty_plan()
    plan = json.loads(path.read_text(encoding="utf-8"))
    for key, value in empty_plan().items():
        plan.setdefault(key, value)
    return plan


def save(plan: dict, path: Path | None = None) -> None:
    path = path or PLAN_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    # Egen temporärfil per sparning: två klick samtidigt får inte skriva i samma fil
    # (då blev plan.json trasig, 12 dec 2026)
    tmp = path.with_suffix(f".{secrets.token_hex(4)}.tmp")
    tmp.write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def new_card(title: str, day: date, slot: str = "fm", minutes: int = 60, *, course: str = "",
             code: str = "", label: str = "", due: date | None = None, manual: bool = True,
             key: str = "") -> dict:
    """
    Ett kort. code + label kopplar det till en rad i kursanteckningen (bockas av där också).
    key känner igen förslag, så att samma sak inte föreslås två gånger.
    """
    return {"id": secrets.token_hex(4), "title": title, "course": course, "code": code,
            "label": label, "key": key or (f"{code}|{label}" if code else ""),
            "day": day.isoformat(), "slot": slot, "minutes": minutes, "done": False,
            "due": due.isoformat() if due else None, "moved": 0, "manual": manual}


def _day(card: dict) -> date:
    return date.fromisoformat(card["day"])


def _due(card: dict) -> date:
    return date.fromisoformat(card["due"]) if card.get("due") else date.max


def find(plan: dict, card_id: str) -> dict | None:
    return next((c for c in plan["cards"] if c["id"] == card_id), None)


# ---------- Plats per dag ----------

def fixed_passes(events: list, day: date, skipped=()) -> list[dict]:
    """
    Passen i schemat en dag, med vilken del av dagen de ligger i.
    skipped är nycklarna till pass Noel inte går på (de tar ingen plats).
    """
    out = []
    for ev in sorted((e for e in events if e.start.date() == day), key=lambda e: e.start):
        text = f"{ev.kind} {ev.info}".strip() if len(ev.info) <= 12 else ev.kind
        key = f"{ev.start:%Y-%m-%d %H.%M} {ev.course} {text}"
        out.append({"key": key, "time": ev.start.strftime("%H.%M"), "text": text, "course": ev.course,
                    "slot": "fm" if ev.start.hour < 12 else "em", "skipped": key in skipped})
    return out


def capacity(day: date, slot: str, events: list, use_buffer: bool = False, skipped=()) -> int:
    """Minuter som får plats i en del av dagen, minus passen i schemat som Noel går på."""
    if (day.weekday(), slot) in BUFFER and not use_buffer:
        return 0
    base = FM_MINUTES if slot == "fm" else EM_MINUTES
    passes = sum(1 for p in fixed_passes(events, day, skipped) if p["slot"] == slot and not p["skipped"])
    return max(0, min(base, WINDOW_MINUTES[slot] - passes * PASS_MINUTES))


def used(plan: dict, day: date, slot: str) -> int:
    return sum(c["minutes"] for c in plan["cards"]
               if c["day"] == day.isoformat() and c["slot"] == slot)


def _fits_slot(plan: dict, card: dict, day: date, slot: str, events: list, use_buffer: bool) -> bool:
    cap = capacity(day, slot, events, use_buffer, plan["skipped_passes"])
    return used(plan, day, slot) + card["minutes"] <= cap


def _fits(plan: dict, card: dict, day: date, events: list, use_buffer: bool) -> bool:
    """
    True om kortet får plats den dagen. Ett kort med "flex" (genomgång av en föreläsning)
    får byta del av dagen om dess vanliga del är full; då byts card["slot"].
    """
    if day.isoformat() in plan["bad_days"]:
        return False
    if _fits_slot(plan, card, day, card["slot"], events, use_buffer):
        return True
    other = "fm" if card["slot"] == "em" else "em"
    if card.get("flex") and _fits_slot(plan, card, day, other, events, use_buffer):
        card["slot"] = other
        return True
    return False


def place_earliest(plan: dict, card: dict, start: date, events: list, use_buffer: bool = True) -> None:
    """Lägger kortet på första dagen från start som har plats (annars på start)."""
    for i in range(SEARCH_DAYS):
        day = start + timedelta(days=i)
        if _fits(plan, card, day, events, use_buffer):
            card["day"] = day.isoformat()
            return
    card["day"] = start.isoformat()


def place_near(plan: dict, card: dict, target: date, first: date, last: date, events: list) -> None:
    """
    Lägger kortet på target, annars dagarna före (inte före first), annars efter (till last),
    annars första dagen med plats efter last. Hellre sent än en överfull dag.
    """
    days = [target - timedelta(days=i) for i in range((target - first).days + 1)]
    days += [target + timedelta(days=i) for i in range(1, (last - target).days + 1)]
    for day in days:
        if _fits(plan, card, day, events, use_buffer=False):
            card["day"] = day.isoformat()
            return
    # Får inte plats före last: första dagen därefter med plats (kortet visas som sent)
    place_earliest(plan, card, last + timedelta(days=1), events, use_buffer=False)


# ---------- Missade kort ----------

def roll_over(plan: dict, today: date, events: list) -> bool:
    """
    Flyttar det som inte blev gjort före idag till första dagen med plats.
    Kort med närmast deadline flyttas först. Returnerar True om något ändrades.
    """
    late = [c for c in plan["cards"] if not c["done"] and _day(c) < today]
    if not late:
        plan["rolled_until"] = today.isoformat()
        return False
    # Dagar där inget blev gjort (dåliga dagar räknas som gjorda)
    for d in sorted({c["day"] for c in late}):
        if d in plan["bad_days"] or d in plan["missed_days"]:
            continue
        if not any(c["done"] for c in plan["cards"] if c["day"] == d):
            plan["missed_days"].append(d)
    # Kort i en kurs flyttas ett steg i kursens egen ordning; resten till första dagen med plats
    by_course: dict[str, list] = {}
    loose = []
    for card in late:
        (by_course.setdefault(_course_key(card), []) if _course_key(card) else loose).append(card)
    for cards in sorted(by_course.values(), key=lambda cs: min(_due(c) for c in cs)):
        _shift_course(plan, cards, today, events)
    for card in sorted(loose, key=lambda c: (_due(c), c["slot"], c["day"])):
        card["day"] = "0001-01-01"            # räknas inte som upptagen plats medan den letar
        card["moved"] = card.get("moved", 0) + 1
        place_earliest(plan, card, today, events)
    plan["rolled_until"] = today.isoformat()
    return True


def _course_key(card: dict) -> str:
    return card.get("code") or card.get("course") or ""


def _plan_order(plan: dict):
    """Ordningen korten görs i: dag, förmiddag före eftermiddag, sedan ordningen på sidan."""
    index = {id(c): i for i, c in enumerate(plan["cards"])}
    return lambda c: (c["day"], SLOTS.index(c["slot"]), index[id(c)])


def _shift_course(plan: dict, missed: list, today: date, events: list) -> None:
    """
    Missade kort i en kurs tar kursens nästa pass, och allt efter flyttas ett steg:
    kurskorten behåller sina platser men byter innehåll i ordning. Så hamnar Le 14 aldrig
    efter Le 15. De sista korten, som blir utan pass, får första dagen med plats efter
    kursens sista pass. Kortet räknar bara flytten om det var det som missades.
    """
    key = _course_key(missed[0])
    order = _plan_order(plan)
    future = sorted((c for c in plan["cards"] if not c["done"] and _course_key(c) == key
                     and _day(c) >= today), key=order)
    queue = sorted(missed, key=order) + future
    places = [(c["day"], c["slot"]) for c in future]
    for card in missed:
        card["moved"] = card.get("moved", 0) + 1
    for card, (day, slot) in zip(queue, places):
        card["day"], card["slot"] = day, slot
    start = _day(future[-1]) + timedelta(days=1) if future else today
    prev = None
    for card in queue[len(places):]:
        card["day"] = "0001-01-01"            # räknas inte som upptagen plats medan den letar
        place_earliest(plan, card, start, events)
        if prev:
            _keep_order(plan, prev, card, events)     # inte förmiddag efter eftermiddag samma dag
        prev, start = card, _day(card)


def _chain_rank(card: dict) -> int:
    """Ordningen inom en lektion: genomgång, del 1, del 2 … och sist själva lektionen."""
    last = (card.get("key") or "").rsplit("|", 1)[-1]
    if last == "genomgång":
        return 0
    return int(last) if last.isdigit() else 99


def reorder_course(plan: dict, key: str, today: date) -> int:
    """
    Sorterar en kurs föreslagna kort i rätt ordning på de platser kursen redan har (från idag):
    närmast deadline först (lektioner som redan varit, utan datum, allra först), och inom en
    lektion genomgång, del 1, del 2. Kort Noel dragit själv rörs inte. Returnerar antal flyttade.
    """
    order = _plan_order(plan)
    cards = sorted((c for c in plan["cards"] if _course_key(c) == key and not c["done"]
                    and not c.get("manual") and _day(c) >= today), key=order)
    places = [(c["day"], c["slot"]) for c in cards]
    wanted = sorted(cards, key=lambda c: (date.fromisoformat(c["due"]) if c.get("due") else date.min,
                                          _chain_rank(c), order(c)))
    changed = 0
    for card, (day, slot) in zip(wanted, places):
        if (card["day"], card["slot"]) != (day, slot):
            card["day"], card["slot"] = day, slot
            changed += 1
    return changed


def restart(plan: dict, today: date) -> bool:
    """True om inget blev gjort igår: då börjar dagen med det minsta kortet."""
    return (today - timedelta(days=1)).isoformat() in plan["missed_days"]


def set_bad_day(plan: dict, day: date, on: bool, events: list) -> None:
    """Dålig dag: behåll det viktigaste kortet, flytta resten fram. Av igen: bara markeringen."""
    iso = day.isoformat()
    if not on:
        plan["bad_days"] = [d for d in plan["bad_days"] if d != iso]
        return
    if iso not in plan["bad_days"]:
        plan["bad_days"].append(iso)
    todo = sorted((c for c in plan["cards"] if c["day"] == iso and not c["done"]),
                  key=lambda c: (_due(c), c["slot"] != "fm", c["minutes"]))
    for card in todo[1:]:
        card["day"] = "0001-01-01"
        card["moved"] = card.get("moved", 0) + 1
        place_earliest(plan, card, day + timedelta(days=1), events)


# ---------- Förslag från Studiecoach ----------

def _short_name(course: cn.Course) -> str:
    return course.aliases[0] if course.aliases else (course.name or course.code)


def _minutes(course: cn.Course, key: str, default: int) -> int:
    """Minuter från kursanteckningens inställningar, t.ex. "lektionstid: 180"."""
    try:
        return int((course.meta or {}).get(key, default))
    except ValueError:
        return default


def _entry(course: cn.Course, key: str, title: str, minutes: int, slot: str = "fm",
           label: str = "", next_day: bool = False) -> dict:
    """
    Ett kort som ska föreslås. Bara kort med label bockar av raden i kursanteckningen.
    next_day = kortet läggs tidigast dagen efter kortet före i kedjan.
    """
    return {"key": key, "title": title, "minutes": minutes, "slot": slot, "next_day": next_day,
            "flex": "|genomgång" in key,
            "code": course.code, "label": label, "course": _short_name(course)}


def _lesson_chain(course: cn.Course, it: cn.Item) -> list[dict]:
    """
    Korten för en lektion: först genomgång av föreläsningen (om kursen har "genomgång:"),
    sedan själva lektionen, delad i bitar om högst 90 minuter ("del 1 av 2") på olika dagar.
    """
    title = cn._lesson_short(it)
    base = f"{course.code}|{it.label}"
    chain = []
    review = _minutes(course, "genomgång", 0)
    if review:
        # Att lyssna och läsa är lättare än att räkna, så det ligger på eftermiddagen
        chain.append(_entry(course, f"{base}|genomgång", f"Gå igenom föreläsningen till {title}",
                            review, slot="em"))
    total = _minutes(course, "lektionstid", 90)
    parts = max(1, -(-total // 90))                 # avrundat uppåt
    for n in range(1, parts + 1):
        last = n == parts
        chain.append(_entry(course, base if last else f"{base}|{n}",
                            title if parts == 1 else f"{title} (del {n} av {parts})",
                            round(total / parts), label=it.label if last else "",
                            next_day=n > 1))     # utspritt: nästa del dagen efter
    return chain


def candidates(courses: list[cn.Course], events: list, today: date) -> list[dict]:
    """
    Det som ska göras enligt kursanteckningarna. Varje förslag är en kedja av kort
    som ska göras i ordning: {"chain": [...], "due": dag, "target": dag kedjan helst börjar}.
    """
    out = []
    for c in courses:
        cn.estimate_goals(c, today)
        dates = cn.lesson_dates(c, events)
        # Lektioner med en egen förberedelserad, t.ex. "Inför Le 4: häftet L4 1–6"
        prepped = {cn._norm_label(m.group(1)) for it in c.items
                   if (m := re.match(r"Inför (Le ?\d+)\b", it.label))}
        lessons = [it for it in c.items if it.section.lower() == "lektioner"]
        done_lessons = {cn._norm_label(it.label) for it in lessons if it.done}
        first_scheduled = next((i for i, it in enumerate(lessons)
                                if cn._norm_label(it.label) in dates), len(lessons))
        review = _minutes(c, "genomgång", 0)
        # Kontrolluppgifter (bonus på tentan) tas oftast från lektionsbladet, så då är
        # förberedelsen till den lektionen viktigast: {"le5": datum}
        controls = {cn._norm_label(m.group(1)): it.date for it in c.items
                    if not it.done and it.date and (m := _CONTROL.search(it.text))}
        # Vilken föreläsning en lektion bygger på: "Le 5 – Svängningar (MJ6)" → {"le5": "MJ6"}
        lecture_of = {cn._norm_label(it.label): m.group(1) for it in lessons
                      if (m := re.search(r"\((MJ\d+)", it.text))}
        for it in c.items:
            if it.done or it.low:
                continue
            section = it.section.lower()
            key = f"{c.code}|{it.label}"
            if section == "lektioner":
                if cn._norm_label(it.label) in prepped:
                    continue        # "Inför Le 4" räcker
                d = dates.get(cn._norm_label(it.label))
                if d is None and lessons.index(it) >= first_scheduled:
                    continue        # inte i schemat än
                # Utan datum men före de schemalagda: har redan varit, alltså efter
                out.append({"chain": _lesson_chain(c, it), "due": d,
                            "target": (d - timedelta(days=1)) if d else today - timedelta(days=1)})
            elif it.date is not None:
                m = re.match(r"Inför (Le ?\d+)\b", it.label)
                if m and cn._norm_label(m.group(1)) in done_lessons:
                    continue        # lektionen är redan gjord
                text = cn._DATE.sub("", it.text).strip(" –-")
                if section == "deadlines" and (_NOT_A_TASK.search(text) or _CONTROL.search(text)):
                    continue        # kontrolluppgiften förbereds med "Inför Le N"
                if section == "deadlines":
                    chain = [_entry(c, key, text, 60, "em", it.label)]
                    target = it.date - timedelta(days=1)
                elif it.date_kind == "uppskattat":
                    chain = [_entry(c, key, it.label, 90, label=it.label)]
                    target = it.date - timedelta(days=2)
                else:
                    chain = [_entry(c, key, it.label, 60, label=it.label)]
                    target = it.date
                    due = it.date
                    important = False
                    # "Efter MJ4: röda …" kräver att föreläsningen MJ4 är genomgången först
                    after = re.match(r"Efter (\w+\d+)\b", it.label)
                    lecture = after.group(1) if after else ""
                    lesson = cn._norm_label(m.group(1)) if m else ""
                    if lesson in controls:
                        # Kontrolluppgift på lektionen: föreläsningen och häftet före allt annat
                        lecture = lecture_of.get(lesson, "")
                        chain[0]["title"] += " – kontrolluppgift (bonus)"
                        due = dates.get(lesson) or controls[lesson]
                        target = due - timedelta(days=1)
                        important = True
                    if review and lecture:
                        chain.insert(0, _entry(c, f"{c.code}|{lecture}|genomgång",
                                               f"Gå igenom {lecture}", review, slot="em"))
                    out.append({"chain": chain, "due": due, "target": target, "important": important})
                    continue
                out.append({"chain": chain, "due": it.date, "target": target})
    return out


def _key(card: dict) -> str:
    return card.get("key") or f"{card.get('code')}|{card.get('label')}"


def suggest(plan: dict, courses: list[cn.Course], events: list, monday: date, today: date) -> int:
    """
    Lägger till kort för veckan som börjar monday (från fredag och framåt även nästa vecka,
    så att det viktigaste där får plats först). Korten i en kedja hamnar i ordning
    (genomgång före lektionen). Returnerar hur många kort som lades till.
    """
    sunday = monday + timedelta(days=6)
    first = max(monday, today)
    if first > sunday:
        return 0
    if (sunday - first).days < 3:
        sunday += timedelta(days=7)      # på helgen planeras nästa vecka också
    taken = {_key(c) for c in plan["cards"]} | set(plan["removed_keys"])
    added = 0
    # Det med närmast deadline först; lektioner som redan varit (utan datum) allra först
    # Kontrolluppgifter (bonus) går före allt annat
    def order(e):
        return (not e.get("important"), e["due"] or (date.min if e["target"] < today else date.max))
    for cand in sorted(candidates(courses, events, today), key=order):
        target = cand["target"]
        late = target < first
        if target > sunday or (late and monday > today):
            continue
        prev = prev_card = None
        for e in cand["chain"]:
            if e["key"] in taken:
                continue
            card = new_card(e["title"], first, e["slot"], e["minutes"], course=e["course"],
                            code=e["code"], label=e["label"], due=cand["due"], manual=False, key=e["key"])
            if e["flex"]:
                card["flex"] = True          # får ligga på förmiddagen om eftermiddagen är full
            plan["cards"].append(card)
            card["day"] = "0001-01-01"
            if prev is None and late:
                # Ligger efter: första dagen med plats, även om det blir nästa vecka
                place_earliest(plan, card, first, events, use_buffer=False)
            elif prev is None:
                place_near(plan, card, target, first, sunday, events)
            else:                    # efter förra kortet i kedjan
                _place_after(plan, card, prev + timedelta(days=1) if e["next_day"] else prev, events)
                _keep_order(plan, prev_card, card, events)
            prev = _day(card)
            prev_card = card
            taken.add(e["key"])
            added += 1
    return added


def _keep_order(plan: dict, before: dict, after: dict, events: list) -> None:
    """
    Samma dag men förmiddag efter eftermiddag blir fel ordning (t.ex. häftet före
    genomgången av föreläsningen). Då flyttas genomgången till förmiddagen om den får
    plats där, annars läggs det senare kortet dagen efter.
    """
    if before["day"] != after["day"] or not (before["slot"] == "em" and after["slot"] == "fm"):
        return
    day = _day(before)
    if before.get("flex") and _fits_slot(plan, before, day, "fm", events, use_buffer=False):
        before["slot"] = "fm"
        return
    after["day"] = "0001-01-01"
    _place_after(plan, after, day + timedelta(days=1), events)


def _place_after(plan: dict, card: dict, start: date, events: list) -> None:
    """Första dagen från start med plats (utan bufferten)."""
    place_earliest(plan, card, start, events, use_buffer=False)


def sync_from_notes(plan: dict, courses: list[cn.Course]) -> bool:
    """Kort som hör till en rad i kursanteckningen är klara när raden är avbockad."""
    done = {f"{c.code}|{cn._norm_label(it.label)}": it.done for c in courses for it in c.items}
    changed = False
    for card in plan["cards"]:
        key = f"{card.get('code')}|{cn._norm_label(card.get('label') or '')}"
        if card.get("code") and key in done and card["done"] != done[key]:
            card["done"] = done[key]
            changed = True
        # Delarna före lektionen ("Le 13|1", "Le 13|genomgång") är klara när lektionen är det
        parts = (card.get("key") or "").split("|")
        if (len(parts) == 3 and not card["done"]
                and done.get(f"{parts[0]}|{cn._norm_label(parts[1])}")):
            card["done"] = True
            changed = True
    return changed


# ---------- Ändringar från sidan ----------

def move(plan: dict, card: dict, day: date, slot: str, before_id: str | None = None) -> None:
    """Flyttar kortet till en dag och del av dagen, före kortet before_id (annars sist)."""
    plan["cards"].remove(card)
    card.update(day=day.isoformat(), slot=slot, manual=True)
    index = len(plan["cards"])
    if before_id:
        target = find(plan, before_id)
        if target is not None:
            index = plan["cards"].index(target)
    plan["cards"].insert(index, card)


def skip_pass(plan: dict, key: str, skip: bool) -> None:
    """Markerar ett pass i schemat som "går inte" (eller går igen). Då tar det ingen plats."""
    plan["skipped_passes"] = [k for k in plan["skipped_passes"] if k != key]
    if skip:
        plan["skipped_passes"].append(key)


def remove(plan: dict, card: dict) -> None:
    """Tar bort kortet. Förslag på samma sak kommer inte tillbaka."""
    plan["cards"].remove(card)
    if card.get("key"):
        plan["removed_keys"].append(card["key"])


# ---------- Det sidan visar ----------

def _span(monday: date) -> str:
    sunday = monday + timedelta(days=6)
    if monday.month == sunday.month:
        return f"{monday.day}–{sunday.day} {MONTHS_SV[sunday.month - 1]}"
    return f"{monday.day} {MONTHS_SV[monday.month - 1]} – {sunday.day} {MONTHS_SV[sunday.month - 1]}"


def week_view(plan: dict, monday: date, today: date, events: list) -> dict:
    days = []
    over = 0
    for i in range(7):
        day = monday + timedelta(days=i)
        iso = day.isoformat()
        passes = fixed_passes(events, day, plan["skipped_passes"])
        slots = {}
        for slot in SLOTS:
            cards = [{**c, "late": bool(c.get("due") and c["due"] < iso and not c["done"])}
                     for c in plan["cards"] if c["day"] == iso and c["slot"] == slot]
            if day == today and restart(plan, today):
                cards.sort(key=lambda c: (c["done"], c["minutes"]))
            cap = capacity(day, slot, events, True, plan["skipped_passes"])
            use = sum(c["minutes"] for c in cards)
            over += use > cap and not day < today
            slots[slot] = {"name": SLOT_NAMES[slot], "cards": cards, "used": use, "cap": cap,
                           "buffer": (day.weekday(), slot) in BUFFER,
                           "passes": [p for p in passes if p["slot"] == slot]}
        all_cards = slots["fm"]["cards"] + slots["em"]["cards"]
        days.append({"date": iso, "name": DAYS_SV[i], "day": day.day, "today": day == today,
                     "past": day < today, "bad": iso in plan["bad_days"],
                     "done": sum(c["done"] for c in all_cards), "total": len(all_cards),
                     "slots": slots})
    cards = [c for d in days for s in d["slots"].values() for c in s["cards"]]
    return {"title": f"Vecka {monday.isocalendar().week}", "span": _span(monday),
            "monday": monday.isoformat(), "today": today.isoformat(),
            "restart": restart(plan, today) and monday <= today <= monday + timedelta(days=6),
            "over": over, "done": sum(c["done"] for c in cards), "total": len(cards),
            "minute_choices": MINUTE_CHOICES, "days": days}


def day_cards(plan: dict, day: date) -> list[dict]:
    """Korten en dag, förmiddagen först (för kvällsplanen)."""
    cards = [c for c in plan["cards"] if c["day"] == day.isoformat()]
    return sorted(cards, key=lambda c: SLOTS.index(c["slot"]))


def _minutes_text(m: int) -> str:
    return f"{m} min" if m < 60 else (f"{m // 60} h" if m % 60 == 0 else f"{m // 60} h {m % 60} min")


def markdown(plan: dict, today: date, events: list) -> str:
    """Veckoplan.md: idag och sex dagar fram, med passen i schemat i kursiv stil."""
    lines = ["# Veckoplan", "",
             "*Skrivs av Bengan från sidan Plan i appen. Ändra och bocka av där – "
             "ändringar här skrivs över.*", ""]
    for i in range(7):
        day = today + timedelta(days=i)
        lines.append(f"## {DAYS_SV[day.weekday()].capitalize()} {day.day} {MONTHS_SV[day.month - 1]}"
                     + (" – dålig dag" if day.isoformat() in plan["bad_days"] else ""))
        rows = []
        for slot in SLOTS:
            for p in fixed_passes(events, day, plan["skipped_passes"]):
                if p["slot"] == slot and not p["skipped"]:
                    rows.append(f"- *{p['time']} {p['text']} ({p['course']})*")
            for c in plan["cards"]:
                if c["day"] == day.isoformat() and c["slot"] == slot:
                    course = f" ({c['course']})" if c.get("course") else ""
                    rows.append(f"- [{'x' if c['done'] else ' '}] {SLOT_NAMES[slot]}: {c['title']}"
                                f"{course} · {_minutes_text(c['minutes'])}")
        lines += rows or ["- Inget planerat"]
        lines.append("")
    return "\n".join(lines)


def write_markdown(plan: dict, today: date, events: list) -> None:
    """Skriver Veckoplan.md i Obsidian, bara om något ändrats."""
    path = cn.vault_dir() / "Veckoplan.md"
    text = markdown(plan, today, events)
    if not path.parent.exists():
        return
    if not path.exists() or path.read_text(encoding="utf-8") != text:
        path.write_text(text, encoding="utf-8")


# ---------- Allt på en gång (används av servern och kvällsplanen) ----------

def _load_sources(today: date):
    from skills.study import pace
    courses = cn.load_courses()
    return courses, pace._all_events(courses, today)


def refresh(plan: dict, courses: list[cn.Course], events: list, today: date) -> bool:
    """Flyttar missade kort och hämtar avbockningar från Obsidian. True om något ändrades."""
    changed = sync_from_notes(plan, courses)
    return roll_over(plan, today, events) or changed


def load_week(offset: int = 0, today: date | None = None, change=None) -> dict:
    """
    Läser planen, flyttar missade kort, gör ändringen change(plan, courses, events, today)
    om en sådan finns, sparar och returnerar veckan som sidan visar.
    """
    today = today or date.today()
    courses, events = _load_sources(today)
    plan = load()
    changed = refresh(plan, courses, events, today)
    if change is not None:
        change(plan, courses, events, today)
        changed = True
    if changed:
        save(plan)
    write_markdown(plan, today, events)
    monday = today - timedelta(days=today.weekday()) + timedelta(weeks=offset)
    return week_view(plan, monday, today, events)


def cards_for(day: date) -> list[dict]:
    """Korten en dag som de kommer att se ut när dagen börjar (det missade idag flyttas)."""
    plan = load()
    if not plan["cards"]:
        return []
    courses, events = _load_sources(day)
    sync_from_notes(plan, courses)
    roll_over(plan, day, events)          # sparas inte: bara en förhandsvisning
    return day_cards(plan, day)
