"""
core/idag.py - Sidan Idag: allt viktigt för dagen på ett ställe, utan AI.

Samlar det som redan finns, bara läsning på datorn:
  - passen i schemat idag (TimeEdit) och när jag måste gå hemifrån (RESTID_MINUTER)
  - dagens kort från Plan (bockas av på sidan, samma ändring som på Plan)
  - maten och träningen idag
  - deadlines de närmaste sju dagarna och hur jag ligger till (Studiecoach)
  - lediga luckor resten av dagen och livet idag: mina kalendrar (core/kalender.py)
  - en varningsrad om servern, bara när något är fel (skills/server/halsa.py)

Varje del läses för sig: går en källa inte att läsa (t.ex. TimeEdit nere) står
det på den delen, och resten av sidan visas ändå.
"""

from datetime import date, datetime, timedelta

DEADLINE_DAYS = 7


def clock(t: datetime) -> str:
    return f"{t.hour}.{t.minute:02d}"


def passes_today(events, now: datetime) -> list[dict]:
    """Dagens pass i ordning, med vilket som är nästa och vilka som redan börjat."""
    todays = sorted((ev for ev in events if ev.start.date() == now.date()), key=lambda ev: ev.start)
    out = []
    next_marked = False
    for ev in todays:
        started = ev.start <= now
        is_next = not started and not next_marked
        next_marked = next_marked or is_next
        what = ev.kind + (f" {ev.info}" if ev.info and len(ev.info) < 20 else "")
        out.append({"tid": clock(ev.start), "vad": what, "kurs": ev.course_name or ev.course,
                    "plats": ev.location, "nasta": is_next, "forbi": started})
    return out


def leave_text(events, now: datetime, travel: int) -> str | None:
    """'Gå hemifrån senast 9.55' före dagens första pass, så länge det inte redan börjat."""
    todays = sorted(ev.start for ev in events if ev.start.date() == now.date())
    if not todays or todays[0] <= now:
        return None
    leave = todays[0] - timedelta(minutes=travel)
    return f"Gå hemifrån senast {clock(leave)}" if leave > now else f"Dags att gå – första passet {clock(todays[0])}"


def upcoming_deadlines(deadlines: list[dict], days: int = DEADLINE_DAYS) -> list[dict]:
    """Deadlines som inte passerat och ligger inom days dagar (från Studiecoach)."""
    return [{"text": d["text"], "kurs": d.get("course", ""), "nar": d.get("when", ""), "dagar": d["days"]}
            for d in deadlines if 0 <= d["days"] <= days]


def _part(name: str, read, errors: list[str]):
    """Läser en del av sidan; går det inte står det på sidan i stället för att allt stoppas."""
    try:
        return read()
    except Exception:
        errors.append(name)
        return None


def load(now: datetime | None = None) -> dict:
    """Allt sidan Idag visar."""
    import os
    from skills.study import course_notes as cn, timeedit, planner, pace
    from skills.food import meals, training

    now = now or datetime.now()
    today = now.date()
    errors: list[str] = []
    try:
        travel = int(os.environ.get("RESTID_MINUTER", "20"))
    except ValueError:
        travel = 20

    def schedule():
        courses = cn.load_courses()
        events, _ = timeedit.relevant_events(today, today, extra_types=cn.extra_types(courses))
        return {"pass": passes_today(events, now), "ga": leave_text(events, now, travel)}

    def plan():
        week = planner.load_week(0, today=today)
        day = next((d for d in week["days"] if d["today"]), None)
        if day is None:
            return []
        return [{**c, "del": slot} for slot in ("fm", "em") for c in day["slots"][slot]["cards"]]

    def food():
        d = meals.day_overview(today)
        return {"kcal": d["totals"]["kcal"], "protein": d["totals"]["protein"], "mal": d["goal"]["kcal"],
                "protein_mal": d["goal"]["protein"], "traning_kcal": d["goal"]["training"], "kvar": d["left"],
                "pass": [{"typ": training.TYPES.get(s["typ"], (s["typ"],))[0], "minuter": s.get("minuter"),
                          "kcal": s.get("kcal"), "pagar": s.get("pagar", False)}
                         for s in training.sessions_on(today)]}

    def studies():
        o = pace.load_overview(today)
        return {"rubrik": o["headline"], "deadlines": upcoming_deadlines(o["deadlines"]),
                "kurser": [{"namn": c["short"], "status": c["status"]} for c in o["courses"]]}

    cal = {}

    def calendar() -> dict:
        """Sidan Kalenders data (core/kalender.py), läst en gång."""
        if not cal:
            from core import kalender
            cal.update(kalender.load(now))
        return cal

    def free():
        """Dagens lediga luckor från nu (schemat och Apple Kalender). None om en källa saknas."""
        c = calendar()
        if "schemat" in c["fel"] or "Apple Kalender" in c["fel"]:
            return None
        return c["skolan"]["dagar"][0]["luckor"]

    def life():
        """Livet idag: händelserna i mina kalendrar (inte schemat)."""
        c = calendar()
        if "Apple Kalender" in c["fel"]:
            raise RuntimeError("kalendern gick inte att läsa")
        return [e for e in c["livet"]["dagar"][0]["handelser"] if e["kalla"] != "schema"]

    def server():
        from skills.server import halsa
        return halsa.warnings() if halsa.on_server() else []

    return {
        "datum": today.isoformat(),
        "nu": now.strftime("%H:%M"),
        "schema": _part("schemat", schedule, errors),
        "kort": _part("planen", plan, errors),
        "mat": _part("maten", food, errors),
        "studier": _part("kurserna", studies, errors),
        "luckor": _part("kalendern", free, errors),
        "livet": _part("livet", life, errors),
        "servern": _part("servern", server, errors),
        "fel": errors,
    }
