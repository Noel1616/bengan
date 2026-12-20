"""
core/kalender.py - Sidan Kalender, utan AI. Två flikar:

  Livet   mina egna kalendrar (läkarbesök, resor, fester), pass ur schemat bara om de
          står i IMPORTANT. Varje dag 90 dagar fram; sidan visar två veckor i taget och sedan "Längre fram".
  Skolan  hela schemat (TimeEdit) och skolkalendrarna (t.ex. grupprummen), med lediga luckor.

Bara läsning på datorn: TimeEdit och Apple Kalender (skills/calendar/apple_cal). Apple Påminnelser
läses inte (beslutat av mig december 2026); de sköts i appen Påminnelser.
Varje källa läses för sig: går en inte att läsa står det på sidan, och resten visas ändå.
"""

from datetime import date, datetime, timedelta

DAYS = 7
# Lediga luckor räknas mellan de här tiderna, och bara luckor på minst MIN_GAP minuter visas
DAY_START, DAY_END = 8, 20
MIN_GAP = 45
NO_END = timedelta(hours=1)   # en händelse utan sluttid räknas som en timme
# Pass i schemat som också syns under Livet: (kurs, typ). Kursen matchar kurskoden eller början av namnet.
# Tom: skolan hör till Studiecoach (beslutat av mig november 2026), t.ex. [("Mekanik", "Laboration")].
IMPORTANT: list[tuple[str, str]] = []
WEEKDAYS = ["måndag", "tisdag", "onsdag", "torsdag", "fredag", "lördag", "söndag"]
MONTHS = ["januari", "februari", "mars", "april", "maj", "juni", "juli", "augusti",
          "september", "oktober", "november", "december"]


def clock(t: datetime | None) -> str:
    return f"{t.hour}.{t.minute:02d}" if t else ""


def day_name(day: date, today: date) -> str:
    """'Idag', 'Imorgon' eller 'Torsdag'."""
    diff = (day - today).days
    return "Idag" if diff == 0 else "Imorgon" if diff == 1 else WEEKDAYS[day.weekday()].capitalize()


def from_schedule(ev) -> dict:
    what = ev.kind + (f" {ev.info}" if ev.info and len(ev.info) < 20 else "")
    return {"start": ev.start, "slut": ev.end, "titel": what, "kurs": ev.course_name or ev.course,
            "kod": ev.course, "plats": ev.location, "kalla": "schema", "heldag": False}


def alarm_choice(seconds, all_day: bool) -> str:
    """Larmets sekunder tillbaka till ett val i "Påminn mig" ("" = inget, "behall" = något annat, rörs inte)."""
    if seconds is None:
        return ""
    choices = ALARMS_ALL_DAY if all_day else ALARMS
    return next((k for k, v in choices.items() if v == int(seconds)), "behall")


def edit_fields(ev: dict) -> dict:
    """Det formuläret behöver för att ändra en händelse i kalendern Bengan (samma format som när den läggs in)."""
    hm = lambda t: f"{t.hour:02d}:{t.minute:02d}"
    last = ev["slut"].date()
    if ev["heldag"] and ev["slut"] == datetime.combine(last, datetime.min.time()) and last > ev["start"].date():
        last -= timedelta(days=1)          # Kalender kan spara heldagens slut som nästa dag kl 00.00
    return {"datum": ev["start"].date().isoformat(), "start": hm(ev["start"]), "slut": hm(ev["slut"]),
            "slutdatum": last.isoformat(), "heldag": ev["heldag"], "plats": ev["plats"], "titel": ev["titel"],
            "paminn": alarm_choice(ev.get("larm_s"), ev["heldag"])}


def from_calendar(ev: dict) -> dict:
    return {"start": ev["start"], "slut": ev["slut"], "titel": ev["titel"], "kurs": "", "kod": "",
            "plats": ev["plats"], "kalla": "kalender", "heldag": ev["heldag"],
            "id": ev.get("id", ""), "flyttbar": ev.get("flyttbar", False), "larm": ev.get("larm", False),
            "andra": edit_fields(ev) if ev.get("flyttbar") else None}


def is_important(ev) -> bool:
    """Ska passet i schemat synas under Livet (IMPORTANT)?"""
    return any((ev.course == course or (ev.course_name or "").startswith(course)) and ev.kind.lower() == kind.lower()
               for course, kind in IMPORTANT)


def length_text(minutes: int) -> str:
    """75 -> '1 h 15 min', 120 -> '2 h', 45 -> '45 min'."""
    h, m = divmod(minutes, 60)
    return " ".join(p for p in (f"{h} h" if h else "", f"{m} min" if m else "") if p)


def free_slots(items: list[dict], day: date, now: datetime) -> list[dict]:
    """
    Lediga luckor en dag mellan DAY_START och DAY_END, minst MIN_GAP minuter.
    Heldagshändelser tar ingen tid. Idag räknas bara tiden från nu.
    """
    start = datetime.combine(day, datetime.min.time()) + timedelta(hours=DAY_START)
    end = datetime.combine(day, datetime.min.time()) + timedelta(hours=DAY_END)
    if day == now.date():
        # från nu, avrundat uppåt till hela fem minuter
        rounded = now.replace(second=0, microsecond=0) + timedelta(minutes=-now.minute % 5)
        start = max(start, rounded)
    busy = sorted((i["start"], i["slut"] or i["start"] + NO_END)
                  for i in items if not i["heldag"] and i["start"].date() == day)
    slots, free_from = [], start
    for b_start, b_end in busy + [(end, end)]:
        b_start = min(b_start, end)
        if (b_start - free_from) >= timedelta(minutes=MIN_GAP):
            slots.append((free_from, b_start))
        free_from = max(free_from, b_end)
    return [{"start": clock(a), "slut": clock(b), "minuter": int((b - a).total_seconds() // 60),
             "langd": length_text(int((b - a).total_seconds() // 60)), "_start": a} for a, b in slots]


def build_days(items: list[dict], now: datetime, days: int = DAYS, busy: list[dict] | None = None,
               first: int = 0, skip_empty: bool = False) -> list[dict]:
    """
    Delar upp händelserna per dag (heldag först, sedan efter tid) och markerar det som pågår eller är förbi.
    Med busy (allt som tar tid, även det som inte visas) räknas lediga luckor: de ligger både för sig
    ("luckor") och insorterade bland händelserna, med "ledigt": True.
    first och skip_empty används för "Längre fram": från dag first, bara dagar med något.
    """
    today = now.date()
    out = []
    for n in range(first, days):
        day = today + timedelta(days=n)
        todays = [i for i in items if i["start"].date() == day]
        if skip_empty and not todays:
            continue
        slots = free_slots([b for b in busy if b["start"].date() == day], day, now) if busy is not None else []
        rows = [{
            "start": "" if i["heldag"] else clock(i["start"]),
            "slut": "" if i["heldag"] else clock(i["slut"]),
            "titel": i["titel"], "kurs": i["kurs"], "kod": i["kod"], "plats": i["plats"],
            "kalla": i["kalla"], "heldag": i["heldag"], "ledigt": False,
            "id": i.get("id", ""), "flyttbar": i.get("flyttbar", False), "larm": i.get("larm", False),
            "andra": i.get("andra"),
            "forbi": not i["heldag"] and (i["slut"] or i["start"]) <= now,
            "pagar": not i["heldag"] and i["start"] <= now < (i["slut"] or i["start"]),
            "_sort": (not i["heldag"], i["start"]),
        } for i in todays]
        rows += [{"start": g["start"], "slut": g["slut"], "titel": "Ledigt", "langd": g["langd"], "ledigt": True,
                  "heldag": False, "forbi": False, "pagar": False, "_sort": (True, g["_start"])} for g in slots]
        rows.sort(key=lambda r: r.pop("_sort"))
        out.append({
            "datum": day.isoformat(),
            "namn": day_name(day, today),
            "datumtext": f"{WEEKDAYS[day.weekday()]} {day.day} {MONTHS[day.month - 1]}",
            "handelser": rows,
            "luckor": [{k: v for k, v in g.items() if k != "_start"} for g in slots],
        })
    return out


def load(now: datetime | None = None) -> dict:
    """Allt sidan Kalender visar: {"livet": {dagar}, "skolan": {dagar}, fel, tips}."""
    from skills.study import course_notes as cn, timeedit
    from skills.calendar import apple_cal

    now = now or datetime.now()
    today = now.date()
    life, school, errors, tips = [], [], [], []
    try:
        courses = cn.load_courses()
        events, _ = timeedit.relevant_events(today, today + timedelta(days=DAYS - 1),
                                             extra_types=cn.extra_types(courses))
        school += [from_schedule(ev) for ev in events]
        life += [from_schedule(ev) for ev in events if is_important(ev)]
    except Exception:
        errors.append("schemat")
    try:
        for ev in apple_cal.events():
            (school if ev["skola"] else life).append(from_calendar(ev))
    except Exception as e:
        errors.append("Apple Kalender")
        if str(e) in (apple_cal.NO_ACCESS, apple_cal.NOT_CONNECTED):
            tips.append(str(e))                       # sidan visar vad jag ska slå på eller koppla
    # Lediga luckor räknas mot allt som tar tid: hela schemat och livets händelser
    busy = school + [i for i in life if i["kalla"] == "kalender"]
    return {
        "nu": now.strftime("%H:%M"), "fel": errors, "tips": " ".join(tips),
        # Livet: varje dag tre månader fram (sidan visar två veckor åt gången, sedan bara dagar med något)
        "livet": {"dagar": build_days(life, now, days=apple_cal.DAYS_AHEAD)},
        "skolan": {"dagar": build_days(school, now, busy=busy)},
    }


# --- Ny händelse från sidan Kalender (knappen "Lägg till") ---
MAX_TITLE, MAX_PLACE = 120, 120


# "Påminn mig": valen på sidan -> sekunder från starten (negativt = före). Heldag börjar kl 00.00.
ALARMS = {"0": 0, "15": -15 * 60, "60": -60 * 60, "1440": -24 * 60 * 60}
ALARMS_ALL_DAY = {"dag9": 9 * 60 * 60, "kvall18": -6 * 60 * 60}     # samma dag kl 9, dagen före kl 18


def parse_alarm(value, all_day: bool):
    """Valet i "Påminn mig" till sekunder, None för ingen notis, eller "behall" (vid ändring: rör inte larmet)."""
    value = str(value or "")
    if not value:
        return None
    if value == "behall":
        return "behall"
    choices = ALARMS_ALL_DAY if all_day else ALARMS
    if value not in choices:
        raise ValueError("Ogiltig påminnelse.")
    return choices[value]


def parse_new(payload: dict) -> dict:
    """
    Kontrollerar en ny händelse från sidan: {titel, datum, start, slut, heldag, slutdatum, plats, paminn}.
    Ger {titel, start, slut, heldag, plats, larm} med riktiga tider, eller ValueError med en text till sidan.
    Utan sluttid blir händelsen en timme; en heldag kan sträcka sig över flera dagar (resor).
    """
    title = str(payload.get("titel", "")).strip()
    place = str(payload.get("plats", "")).strip()
    alarm = parse_alarm(payload.get("paminn", ""), payload.get("heldag") is True)
    if not title:
        raise ValueError("Skriv vad det är.")
    if len(title) > MAX_TITLE or len(place) > MAX_PLACE:
        raise ValueError("För lång text.")
    try:
        day = date.fromisoformat(str(payload.get("datum", "")))
    except ValueError:
        raise ValueError("Välj ett datum.")
    if payload.get("heldag") is True:
        try:
            last = date.fromisoformat(str(payload.get("slutdatum") or day.isoformat()))
        except ValueError:
            raise ValueError("Ogiltigt slutdatum.")
        if last < day:
            raise ValueError("Slutdatumet är före startdatumet.")
        if (last - day).days > 60:
            raise ValueError("Högst 60 dagar.")
        return {"titel": title, "plats": place, "heldag": True, "larm": alarm,
                "start": datetime.combine(day, datetime.min.time()), "slut": datetime.combine(last, datetime.min.time())}

    def at(text: str) -> datetime:
        h, m = (int(x) for x in text.replace(".", ":").split(":"))
        return datetime(day.year, day.month, day.day, h, m)

    try:
        start = at(str(payload.get("start", "")))
        end = at(str(payload["slut"])) if payload.get("slut") else start + timedelta(hours=1)
    except (ValueError, TypeError):
        raise ValueError("Ogiltig tid.")
    if end <= start:
        raise ValueError("Sluttiden är före starttiden.")
    return {"titel": title, "plats": place, "heldag": False, "larm": alarm, "start": start, "slut": end}
