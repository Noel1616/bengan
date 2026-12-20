"""
skills/calendar/apple_cal.py - Blixtsnabb och privat koppling till Apple Kalender.
Använder lokal bakgrundscache så att Jarvis svarar på en millisekund utan fördröjning.

På Macen läses kalendrarna med EventKit. På Linux-servern (eller med BENGAN_KALENDER=caldav
i .env) läses och skrivs de i stället via internet, i skills/calendar/caldav_cal.py; resten
av Bengan märker ingen skillnad.

Bengan rör inte Apple Påminnelser (beslutat av mig december 2026): påminnelserna sköts i
appen Påminnelser, och Bengans egna påminnelser är hans notiser (t.ex. om grupprummen).
"""

import os
import sys
import threading
import time
from datetime import datetime, timedelta


def use_caldav() -> bool:
    """CalDAV i stället för EventKit: på Linux, eller om BENGAN_KALENDER=caldav (eventkit tvingar EventKit)."""
    choice = os.environ.get("BENGAN_KALENDER", "").strip().lower()
    if choice:
        return choice == "caldav"
    return sys.platform != "darwin"


def get_today_agenda() -> str:
    """Dagens händelser i mina kalendrar, ur samma cache som sidan Kalender (uppdateras i bakgrunden)."""
    if not _events_update:
        _fetch_events()          # första gången: vänta på kalendern i stället för att svara "inga möten"
    try:
        evs = events()
    except RuntimeError as e:
        return f"Kalendern gick inte att läsa: {e}"
    today = datetime.now().date()
    todays = sorted((e for e in evs if e["start"].date() <= today <= e["slut"].date()
                     and e["kalender"] in LIFE_CALENDARS), key=lambda e: (not e["heldag"], e["start"]))
    parts = [e["titel"] + ("" if e["heldag"] else f" kl {e['start']:%H:%M}") for e in todays]
    return f"Dagens schemalagda möten: {'; '.join(parts)}" if parts else "Inga schemalagda möten i kalendern idag."


def event_start(hour: int, minute: int, is_tomorrow: bool, now: datetime) -> datetime:
    """När en ny händelse börjar: idag eller imorgon, på hel minut."""
    day = now.date() + timedelta(days=1 if is_tomorrow else 0)
    return datetime(day.year, day.month, day.day, hour, minute)


def create_event(title: str, start: datetime, end: datetime, all_day: bool = False, location: str = "",
                 alarm: int | None = None) -> str:
    """
    Lägger in en händelse i kalendern Bengan (skapas första gången). Returnerar "" eller vad som gick fel.
    Bengan skriver aldrig i mina andra kalendrar, så allt Bengan lagt in syns, döljs eller tas bort på ett ställe.
    För heldag är start första dagen och end sista dagen (båda kl 00.00).
    alarm = sekunder från starten då notisen kommer (negativt = före), None = ingen notis.
    Notisen skickas av Kalender på iPhone och Macen, så den kommer även när Bengan inte kör.
    """
    global _events_update
    if use_caldav():
        from skills.calendar import caldav_cal
        error = caldav_cal.create_event(title, start, end, all_day, location, alarm, BENGAN_CALENDAR)
        if not error:
            _events_update = 0.0
        return error
    try:
        import EventKit
        from Foundation import NSDate
        store = _get_store()
        if not _has_access(EventKit):
            return NO_ACCESS
        ev = EventKit.EKEvent.eventWithEventStore_(store)
        ev.setTitle_(title.strip())
        ev.setAllDay_(all_day)
        ev.setStartDate_(NSDate.dateWithTimeIntervalSince1970_(start.timestamp()))
        ev.setEndDate_(NSDate.dateWithTimeIntervalSince1970_(end.timestamp()))
        if location.strip():
            ev.setLocation_(location.strip())
        if alarm is not None:
            ev.addAlarm_(EventKit.EKAlarm.alarmWithRelativeOffset_(float(alarm)))
        ev.setCalendar_(_bengan_calendar(EventKit))
        ok, err = store.saveEvent_span_commit_error_(ev, EventKit.EKSpanThisEvent, True, None)
        if not ok:
            return f"Kunde inte lägga in händelsen: {err.localizedDescription() if err else 'okänt fel'}"
    except Exception as e:
        return f"Fel vid anrop till Kalender: {e}"
    _events_update = 0.0        # sidan Kalender läser om kalendern nästa gång
    return ""


def move_event(event_id: str, new_day) -> str:
    """
    Flyttar en händelse i kalendern Bengan till en annan dag, med samma klockslag och längd.
    Returnerar "" eller vad som gick fel. Händelser i andra kalendrar flyttas aldrig.
    """
    global _events_update
    if use_caldav():
        from skills.calendar import caldav_cal
        error = caldav_cal.move_event(event_id, new_day, BENGAN_CALENDAR)
        if not error:
            _events_update = 0.0
        return error
    try:
        import EventKit
        from Foundation import NSDate
        store = _get_store()
        if not _has_access(EventKit):
            return NO_ACCESS
        ev = store.eventWithIdentifier_(event_id)
        if ev is None:
            return "Hittade inte händelsen (den kan ha tagits bort)."
        if ev.calendar().title() != BENGAN_CALENDAR:
            return f"Bara händelser i kalendern {BENGAN_CALENDAR} kan flyttas härifrån."
        start = datetime.fromtimestamp(ev.startDate().timeIntervalSince1970())
        end = datetime.fromtimestamp(ev.endDate().timeIntervalSince1970())
        shift = datetime.combine(new_day, start.time()) - start
        ev.setStartDate_(NSDate.dateWithTimeIntervalSince1970_((start + shift).timestamp()))
        ev.setEndDate_(NSDate.dateWithTimeIntervalSince1970_((end + shift).timestamp()))
        ok, err = store.saveEvent_span_commit_error_(ev, EventKit.EKSpanThisEvent, True, None)
        if not ok:
            return f"Kunde inte flytta händelsen: {err.localizedDescription() if err else 'okänt fel'}"
    except Exception as e:
        return f"Fel vid anrop till Kalender: {e}"
    _events_update = 0.0
    return ""


KEEP_ALARM = "behall"     # vid ändring: rör inte larmet (t.ex. ett larm som lagts in på iPhone)


def _bengan_event(EventKit, store, event_id: str):
    """Händelsen med id:t, men bara om den ligger i kalendern Bengan. Ger (händelse, fel)."""
    ev = store.eventWithIdentifier_(event_id)
    if ev is None:
        return None, "Hittade inte händelsen (den kan ha tagits bort)."
    if ev.calendar().title() != BENGAN_CALENDAR:
        return None, f"Bara händelser i kalendern {BENGAN_CALENDAR} kan ändras härifrån."
    return ev, ""


def update_event(event_id: str, title: str, start: datetime, end: datetime, all_day: bool = False,
                 location: str = "", alarm=None) -> str:
    """Ändrar allt i en händelse i kalendern Bengan. alarm som i create_event, eller KEEP_ALARM. Ger "" eller fel."""
    global _events_update
    if use_caldav():
        from skills.calendar import caldav_cal
        error = caldav_cal.update_event(event_id, title, start, end, all_day, location, alarm, BENGAN_CALENDAR)
        if not error:
            _events_update = 0.0
        return error
    try:
        import EventKit
        from Foundation import NSDate
        store = _get_store()
        if not _has_access(EventKit):
            return NO_ACCESS
        ev, error = _bengan_event(EventKit, store, event_id)
        if error:
            return error
        ev.setTitle_(title.strip())
        ev.setAllDay_(all_day)
        ev.setStartDate_(NSDate.dateWithTimeIntervalSince1970_(start.timestamp()))
        ev.setEndDate_(NSDate.dateWithTimeIntervalSince1970_(end.timestamp()))
        ev.setLocation_(location.strip() or None)
        if alarm != KEEP_ALARM:
            for old in list(ev.alarms() or []):
                ev.removeAlarm_(old)
            if alarm is not None:
                ev.addAlarm_(EventKit.EKAlarm.alarmWithRelativeOffset_(float(alarm)))
        ok, err = store.saveEvent_span_commit_error_(ev, EventKit.EKSpanThisEvent, True, None)
        if not ok:
            return f"Kunde inte spara: {err.localizedDescription() if err else 'okänt fel'}"
    except Exception as e:
        return f"Fel vid anrop till Kalender: {e}"
    _events_update = 0.0
    return ""


def delete_event(event_id: str) -> str:
    """Tar bort en händelse i kalendern Bengan (andra kalendrar rörs aldrig). Ger "" eller fel."""
    global _events_update
    if use_caldav():
        from skills.calendar import caldav_cal
        error = caldav_cal.delete_event(event_id, BENGAN_CALENDAR)
        if not error:
            _events_update = 0.0
        return error
    try:
        import EventKit
        store = _get_store()
        if not _has_access(EventKit):
            return NO_ACCESS
        ev, error = _bengan_event(EventKit, store, event_id)
        if error:
            return error
        ok, err = store.removeEvent_span_commit_error_(ev, EventKit.EKSpanThisEvent, True, None)
        if not ok:
            return f"Kunde inte ta bort: {err.localizedDescription() if err else 'okänt fel'}"
    except Exception as e:
        return f"Fel vid anrop till Kalender: {e}"
    _events_update = 0.0
    return ""


def add_calendar_event(title: str, hour: int = 12, minute: int = 0, is_tomorrow: bool = False) -> str:
    """Från chatten: en händelse på en timme idag eller imorgon, i kalendern Bengan."""
    start = event_start(hour, minute, is_tomorrow, datetime.now())
    error = create_event(title, start, start + timedelta(hours=1))
    if error:
        return error
    dag_text = "imorgon" if is_tomorrow else "idag"
    return f"'{title}' ligger nu i kalendern {BENGAN_CALENDAR} {dag_text} kl {hour:02d}:{minute:02d}."




# --- Kalendrarna (för Kalender och Idag), bara läsning, hämtas i bakgrunden ---
# Läses med EventKit, Apples eget kalendergränssnitt. Till skillnad från AppleScript behöver
# appen Kalender inte vara öppen. Kräver att Python har "Full åtkomst" under
# Systeminställningar › Integritet och säkerhet › Kalendrar (en gång).

DAYS_AHEAD = 90              # Livet visar "Längre fram" tre månader bort
BENGAN_CALENDAR = "Bengan"   # den enda kalender Bengan skriver i
# Livet: mina egna kalendrar. Skolan: t.ex. den delade Google-kalendern med grupprummen
# (läggs till i macOS under Internetkonton › Google, skriv sedan in dess namn här).
LIFE_CALENDARS = ("Hem", "Arbete", "Privat", BENGAN_CALENDAR)
SCHOOL_CALENDARS = ("Studiegruppen",)   # delad Google-kalender (bockas i på calendar.google.com/calendar/syncselect)
CALENDARS = LIFE_CALENDARS + SCHOOL_CALENDARS   # finns ingen av dem läses alla

_cached_events: list[dict] = []
_events_update = 0.0
_events_error = ""       # varför senaste läsningen inte gick, tomt när den gick bra
_store = None            # en EKEventStore per process (den är dyr att skapa)

NO_ACCESS = ("Bengan får inte läsa kalendern. Slå på Full åtkomst för Python under "
             "Systeminställningar › Integritet och säkerhet › Kalendrar.")
NOT_CONNECTED = ("Bengan är inte kopplad till iCloud-kalendern. Koppla med: "
                 "./venv/bin/python -m skills.calendar.caldav_cal koppla")


def to_event(title, start: datetime, end: datetime, location, all_day: bool, calendar: str = "",
             event_id: str = "", alarm: float | None = None) -> dict:
    """
    En händelse som sidan Kalender vill ha den:
    {titel, start, slut, plats, heldag, kalender, skola, id, flyttbar, larm, larm_s}.
    Bara händelser i kalendern Bengan går att flytta, ändra och ta bort (och har ett id till sidan).
    alarm = första larmets sekunder från starten (negativt = före), None = inget larm.
    """
    movable = calendar == BENGAN_CALENDAR and bool(event_id)
    return {"titel": (title or "").strip() or "(utan titel)", "start": start, "slut": end,
            "plats": (location or "").strip(), "heldag": bool(all_day), "kalender": calendar,
            "skola": calendar in SCHOOL_CALENDARS, "id": event_id if movable else "", "flyttbar": movable,
            "larm": alarm is not None, "larm_s": alarm}


def _get_store():
    global _store
    if _store is None:
        import EventKit
        _store = EventKit.EKEventStore.alloc().init()
    return _store


def _bengan_calendar(EventKit):
    """Kalendern Bengan. Finns den inte skapas den, i samma konto som mina nya händelser hamnar i (iCloud)."""
    store = _get_store()
    for cal in store.calendarsForEntityType_(EventKit.EKEntityTypeEvent):
        if cal.title() == BENGAN_CALENDAR and cal.allowsContentModifications():
            return cal
    cal = EventKit.EKCalendar.calendarForEntityType_eventStore_(EventKit.EKEntityTypeEvent, store)
    cal.setTitle_(BENGAN_CALENDAR)
    cal.setSource_(store.defaultCalendarForNewEvents().source())
    ok, err = store.saveCalendar_commit_error_(cal, True, None)
    if not ok:
        raise RuntimeError(f"kunde inte skapa kalendern {BENGAN_CALENDAR}: {err.localizedDescription() if err else ''}")
    return cal


def _has_access(EventKit) -> bool:
    """3 = full åtkomst. 4 = bara lägga till, 2 = nekad, 0 = inte frågat än."""
    status = EventKit.EKEventStore.authorizationStatusForEntityType_(EventKit.EKEntityTypeEvent)
    if status == 0:      # aldrig frågat: be om lov (macOS visar en ruta, om den kan)
        done, answer = threading.Event(), {}

        def reply(ok, err):          # måste returnera None, annars kraschar EventKit hela servern
            answer["ok"] = ok
            done.set()

        _get_store().requestFullAccessToEventsWithCompletion_(reply)
        done.wait(60)
        return bool(answer.get("ok"))
    return status == 3


def _fetch_events():
    global _cached_events, _events_update, _events_error
    if use_caldav():
        from skills.calendar import caldav_cal
        try:
            day_start = datetime.combine(datetime.now().date(), datetime.min.time())
            _cached_events = caldav_cal.fetch_events(day_start, day_start + timedelta(days=DAYS_AHEAD),
                                                     CALENDARS, BENGAN_CALENDAR)
            _events_error = ""
        except Exception as e:
            _events_error = (str(e) if str(e) == NOT_CONNECTED
                             else f"iCloud-kalendern gick inte att läsa ({e.__class__.__name__})")
        _events_update = time.time()
        return
    try:
        import EventKit
        from Foundation import NSDate
        store = _get_store()
        if not _has_access(EventKit):
            _events_error = NO_ACCESS
        else:
            store.refreshSourcesIfNecessary()   # be macOS hämta nytt från iCloud och Google om det behövs
            day_start = datetime.combine(datetime.now().date(), datetime.min.time())
            day_end = day_start + timedelta(days=DAYS_AHEAD)
            calendars = list(store.calendarsForEntityType_(EventKit.EKEntityTypeEvent))
            chosen = [c for c in calendars if c.title() in CALENDARS] or calendars
            pred = store.predicateForEventsWithStartDate_endDate_calendars_(
                NSDate.dateWithTimeIntervalSince1970_(day_start.timestamp()),
                NSDate.dateWithTimeIntervalSince1970_(day_end.timestamp()), chosen)
            when = lambda d: datetime.fromtimestamp(d.timeIntervalSince1970())
            _cached_events = [to_event(e.title(), when(e.startDate()), when(e.endDate()), e.location(),
                                       e.isAllDay(), e.calendar().title(), e.eventIdentifier() or "",
                                       e.alarms()[0].relativeOffset() if e.hasAlarms() and e.alarms() else None)
                              for e in store.eventsMatchingPredicate_(pred)]
            _events_error = ""
    except Exception as e:
        _events_error = f"Apple Kalender gick inte att läsa ({e.__class__.__name__})"
    _events_update = time.time()


def events() -> list[dict]:
    """
    Händelserna i Apple Kalender från idag och DAYS_AHEAD dagar fram:
    {titel, start, slut, plats, heldag, kalender, skola}.
    Svarar direkt från cachen och uppdaterar i bakgrunden om den är äldre än fem minuter.
    """
    if time.time() - _events_update > 300:
        threading.Thread(target=_fetch_events, daemon=True).start()
    if _events_error:
        raise RuntimeError(_events_error)   # sidan säger det i stället för att visa en tom kalender
    return list(_cached_events)


if __name__ == "__main__":
    print(get_today_agenda())
