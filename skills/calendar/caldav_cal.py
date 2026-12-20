"""
skills/calendar/caldav_cal.py – kalendrarna via internet, utan macOS.

Används på Linux-servern (och på Macen om BENGAN_KALENDER=caldav står i .env), i
stället för EventKit. apple_cal.py väljer vilken som används; resten av Bengan märker
ingen skillnad.

Två sorters kalendrar:
  - iCloud (Hem, Arbete, Privat, Bengan) via CalDAV, med ett appspecifikt
    lösenord från appleid.apple.com. Bengan LÄSER mina kalendrar och SKRIVER bara i
    kalendern Bengan, precis som med EventKit.
  - Andra kalendrar, t.ex. den delade Google-kalendern "Studiegruppen", via sin
    hemliga iCal-adress. Bara läsning.

Inloggningen ligger bland Bengans nycklar (core/nycklar.py), aldrig i .env eller git:
  "Bengan iCloud"    konto  {"anvandare": Apple-ID, "losenord": appspecifikt lösenord}
  "Bengan kalendrar" ics    {kalenderns namn: hemlig iCal-adress}

Koppla (frågar utan att visa lösenord och adresser):
  ./venv/bin/python -m skills.calendar.caldav_cal koppla      iCloud
  ./venv/bin/python -m skills.calendar.caldav_cal ics         lägga till en iCal-adress
  ./venv/bin/python -m skills.calendar.caldav_cal ta-bort NAMN ta bort en iCal-adress
  ./venv/bin/python -m skills.calendar.caldav_cal test        visa vilka kalendrar som hittas

Det appspecifika lösenordet går inte att begränsa till kalendern: det fungerar även för
iCloud-kontakterna och iCloud-mejlen (IMAP), men inte för att logga in på kontot, ändra
lösenordet eller nå iCloud Drive och bilderna. Det kan tas bort när som helst på
appleid.apple.com, och ska tas bort om servern blir stulen.
Inget om händelserna loggas, och inget går till Gemini härifrån.
"""

import json
import uuid
from datetime import date, datetime, timedelta, timezone

from core import nycklar
from core.logger import log_event

ICLOUD_URL = "https://caldav.icloud.com/"
SERVICE, ACCOUNT = "Bengan iCloud", "konto"
FEEDS_SERVICE, FEEDS = "Bengan kalendrar", "ics"
TIMEOUT = 30
KEEP_ALARM = "behall"

NOT_CONNECTED = ("Bengan är inte kopplad till iCloud-kalendern. Koppla med: "
                 "./venv/bin/python -m skills.calendar.caldav_cal koppla")   # samma text i apple_cal


# ---------- Från iCal-text till Bengans händelser (ingen nätverkstrafik, testas) ----------

def _local(value) -> tuple[datetime, bool]:
    """DTSTART/DTEND som lokal tid utan tidszon, och om det är ett datum (heldag)."""
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            value = value.astimezone().replace(tzinfo=None)   # till datorns tidszon, som EventKit
        return value, False
    return datetime.combine(value, datetime.min.time()), True


def _alarm_seconds(component) -> float | None:
    """Första larmets sekunder från starten (negativt = före), som EKAlarm.relativeOffset. None = inget."""
    for sub in component.subcomponents:
        if sub.name != "VALARM" or "TRIGGER" not in sub:
            continue
        trigger = sub.decoded("TRIGGER")
        if isinstance(trigger, timedelta) and str(sub["TRIGGER"].params.get("RELATED", "START")).upper() == "START":
            return trigger.total_seconds()
    return None


def events_from_ical(text: str | bytes, calendar_name: str, start: datetime, end: datetime,
                     writable: bool = False) -> list[dict]:
    """
    Händelserna i en iCal-text mellan start och end, med upprepningar uträknade, i samma form
    som apple_cal.to_event. Bara händelser i kalendern Bengan som inte upprepas får ett id
    (går att flytta, ändra och ta bort); writable=False ger aldrig id.
    """
    import icalendar
    import recurring_ical_events
    from skills.calendar import apple_cal

    cal = icalendar.Calendar.from_ical(text)
    # Upprepade händelser (eller ändrade förekomster av dem) flyttas inte härifrån. Det avgörs på
    # originalet, eftersom varje uträknad förekomst får ett RECURRENCE-ID.
    repeating = {str(c.get("UID")) for c in cal.walk("VEVENT") if "RRULE" in c or "RECURRENCE-ID" in c}
    out = []
    for ev in recurring_ical_events.of(cal).between(start, end):
        if str(ev.get("STATUS", "")).upper() == "CANCELLED":
            continue
        ev_start, all_day = _local(ev.decoded("DTSTART"))
        if "DTEND" in ev:
            ev_end, _ = _local(ev.decoded("DTEND"))
        elif "DURATION" in ev:
            ev_end = ev_start + ev.decoded("DURATION")
        else:
            ev_end = ev_start + (timedelta(days=1) if all_day else timedelta())
        uid = str(ev.get("UID", ""))
        event_id = uid if writable and uid not in repeating else ""
        out.append(apple_cal.to_event(str(ev.get("SUMMARY", "")), ev_start, ev_end, str(ev.get("LOCATION", "")),
                                      all_day, calendar_name, event_id, _alarm_seconds(ev)))
    return out


# ---------- Från Bengans händelse till iCal-text (testas) ----------

def _set_times(ev, start: datetime, end: datetime, all_day: bool) -> None:
    """Heldag: end är sista dagen (kl 00.00), som i apple_cal.create_event; i iCal är slutet dagen efter."""
    for key in ("DTSTART", "DTEND", "DURATION"):
        ev.pop(key, None)
    if all_day:
        ev.add("DTSTART", start.date())
        ev.add("DTEND", max(end.date(), start.date()) + timedelta(days=1))
    else:
        ev.add("DTSTART", start.astimezone(timezone.utc))     # naiv tid räknas som lokal
        ev.add("DTEND", end.astimezone(timezone.utc))


def _set_alarm(ev, title: str, alarm) -> None:
    if alarm == KEEP_ALARM:
        return
    ev.subcomponents = [s for s in ev.subcomponents if s.name != "VALARM"]
    if alarm is not None:
        import icalendar
        a = icalendar.Alarm()
        a.add("ACTION", "DISPLAY")
        a.add("DESCRIPTION", title)
        a.add("TRIGGER", timedelta(seconds=float(alarm)))
        ev.add_component(a)


def _fill(ev, title: str, start: datetime, end: datetime, all_day: bool, location: str, alarm) -> None:
    for key in ("SUMMARY", "LOCATION", "DTSTAMP"):
        ev.pop(key, None)
    ev.add("SUMMARY", title.strip())
    if location.strip():
        ev.add("LOCATION", location.strip())
    ev.add("DTSTAMP", datetime.now(timezone.utc))
    _set_times(ev, start, end, all_day)
    _set_alarm(ev, title.strip(), alarm)


def new_event_ical(title: str, start: datetime, end: datetime, all_day: bool = False, location: str = "",
                   alarm: int | None = None, uid: str = "") -> str:
    """En ny händelse som iCal-text."""
    import icalendar
    cal = icalendar.Calendar()
    cal.add("PRODID", "-//Bengan//SV")
    cal.add("VERSION", "2.0")
    ev = icalendar.Event()
    ev.add("UID", uid or f"{uuid.uuid4()}@bengan")
    _fill(ev, title, start, end, all_day, location, alarm)
    cal.add_component(ev)
    return cal.to_ical().decode()


def edited_ical(text: str | bytes, title: str, start: datetime, end: datetime, all_day: bool = False,
                location: str = "", alarm=None) -> str:
    """En befintlig händelse med allt ändrat. alarm som i create_event, eller KEEP_ALARM."""
    import icalendar
    cal = icalendar.Calendar.from_ical(text)
    ev = next(c for c in cal.walk("VEVENT"))
    _fill(ev, title, start, end, all_day, location, alarm)
    return cal.to_ical().decode()


def moved_ical(text: str | bytes, new_day: date) -> str:
    """Samma händelse på en annan dag, med samma klockslag och längd (och samma larm)."""
    import icalendar
    cal = icalendar.Calendar.from_ical(text)
    ev = next(c for c in cal.walk("VEVENT"))
    start, all_day = _local(ev.decoded("DTSTART"))
    end, _ = _local(ev.decoded("DTEND")) if "DTEND" in ev else (start + ev.decoded("DURATION"), False)
    shift = datetime.combine(new_day, start.time()) - start
    if all_day:
        ev.pop("DTSTART"); ev.pop("DTEND", None); ev.pop("DURATION", None)
        ev.add("DTSTART", (start + shift).date())
        ev.add("DTEND", (end + shift).date())          # redan dagen efter sista dagen
    else:
        _set_times(ev, start + shift, end + shift, False)
    ev.pop("DTSTAMP", None)
    ev.add("DTSTAMP", datetime.now(timezone.utc))
    return cal.to_ical().decode()


# ---------- Mot iCloud och iCal-adresserna ----------

def _account() -> dict | None:
    raw = nycklar.read(SERVICE, ACCOUNT)
    return json.loads(raw) if raw else None


def _feeds() -> dict:
    raw = nycklar.read(FEEDS_SERVICE, FEEDS)
    return json.loads(raw) if raw else {}


def _icloud_calendars() -> list:
    import caldav
    account = _account()
    if not account:
        raise RuntimeError(NOT_CONNECTED)
    client = caldav.DAVClient(url=ICLOUD_URL, username=account["anvandare"], password=account["losenord"],
                              timeout=TIMEOUT)
    return client.principal().calendars()


def _name(cal) -> str:
    return cal.get_display_name() or cal.name or ""


# iCal-adresser som inte gick att läsa (loggas en gång per namn, inte var femte minut)
_failed_feeds: set[str] = set()


def _feed_events(name: str, url: str, start: datetime, end: datetime) -> list[dict]:
    """
    Händelserna från en iCal-adress. En adress som inte fungerar (fel adress, borttagen
    behörighet, nätfel) hoppas över, så att resten av kalendern ändå visas. Loggen får
    bara namnet och feltypen, aldrig adressen.
    """
    import requests

    try:
        r = requests.get(url.replace("webcal://", "https://"), timeout=TIMEOUT)
        r.raise_for_status()
        if not r.content.lstrip().startswith(b"BEGIN:VCALENDAR"):
            raise ValueError("inte en kalender")
        events = events_from_ical(r.content, name, start, end)
    except Exception as e:
        if name not in _failed_feeds:
            _failed_feeds.add(name)
            status = getattr(getattr(e, "response", None), "status_code", None)
            log_event("fel", source="kalender", kalender=name, error=type(e).__name__, status=status)
        return []
    _failed_feeds.discard(name)
    return events


def fetch_events(start: datetime, end: datetime, wanted: tuple, bengan: str) -> list[dict]:
    """
    Händelserna i kalendrarna i wanted (finns ingen av dem i iCloud läses alla iCloud-kalendrar),
    plus iCal-adresserna. Kastar ett fel om iCloud inte går att nå; en iCal-adress som inte
    fungerar hoppas bara över.
    """
    out = []
    calendars = _icloud_calendars()
    chosen = [c for c in calendars if _name(c) in wanted] or calendars
    for cal in chosen:
        name = _name(cal)
        for obj in cal.search(event=True, start=start, end=end):
            out += events_from_ical(obj.data, name, start, end, writable=(name == bengan))
    for name, url in _feeds().items():
        out += _feed_events(name, url, start, end)
    return out


def _bengan_calendar(bengan: str, create: bool = False):
    for cal in _icloud_calendars():
        if _name(cal) == bengan:
            return cal
    if not create:
        return None
    import caldav
    account = _account()
    client = caldav.DAVClient(url=ICLOUD_URL, username=account["anvandare"], password=account["losenord"],
                              timeout=TIMEOUT)
    return client.principal().make_calendar(name=bengan)


def _bengan_event(event_id: str, bengan: str):
    """Händelsen med id:t, men bara i kalendern Bengan. Ger (händelse, fel)."""
    cal = _bengan_calendar(bengan)
    if cal is None:
        return None, "Hittade inte händelsen (den kan ha tagits bort)."
    try:
        return cal.event_by_uid(event_id), ""
    except Exception:
        return None, "Hittade inte händelsen (den kan ha tagits bort)."


def create_event(title, start, end, all_day, location, alarm, bengan: str) -> str:
    try:
        _bengan_calendar(bengan, create=True).save_event(new_event_ical(title, start, end, all_day, location, alarm))
    except Exception as e:
        return f"Fel vid anrop till iCloud-kalendern: {e.__class__.__name__}"
    return ""


def update_event(event_id, title, start, end, all_day, location, alarm, bengan: str) -> str:
    try:
        ev, error = _bengan_event(event_id, bengan)
        if error:
            return error
        ev.data = edited_ical(ev.data, title, start, end, all_day, location, alarm)
        ev.save()
    except Exception as e:
        return f"Fel vid anrop till iCloud-kalendern: {e.__class__.__name__}"
    return ""


def move_event(event_id, new_day, bengan: str) -> str:
    try:
        ev, error = _bengan_event(event_id, bengan)
        if error:
            return error
        ev.data = moved_ical(ev.data, new_day)
        ev.save()
    except Exception as e:
        return f"Fel vid anrop till iCloud-kalendern: {e.__class__.__name__}"
    return ""


def delete_event(event_id, bengan: str) -> str:
    try:
        ev, error = _bengan_event(event_id, bengan)
        if error:
            return error
        ev.delete()
    except Exception as e:
        return f"Fel vid anrop till iCloud-kalendern: {e.__class__.__name__}"
    return ""


# ---------- Koppla ----------

if __name__ == "__main__":
    import getpass
    import sys

    command = sys.argv[1:]
    if command == ["koppla"]:
        print("Skapa ett appspecifikt lösenord på appleid.apple.com › Inloggning och säkerhet ›\n"
              "Appspecifika lösenord (döp det till Bengan).")
        user = input("Apple-ID (e-post): ").strip()
        password = getpass.getpass("Appspecifikt lösenord (visas inte): ").strip()
        if not user or not password:
            print("Inget ändrat.")
            sys.exit(1)
        nycklar.save(SERVICE, ACCOUNT, json.dumps({"anvandare": user, "losenord": password}))
        try:
            names = [_name(c) for c in _icloud_calendars()]
        except Exception as e:
            nycklar.delete(SERVICE, ACCOUNT)
            print(f"Det gick inte att logga in ({e.__class__.__name__}). Inget sparat.")
            sys.exit(1)
        print(f"Kopplad. Kalendrar i iCloud: {', '.join(names)}")
    elif command == ["ics"]:
        print("Google Kalender: Inställningar › kalendern › Integrera kalendern › "
              "Hemlig adress i iCal-format.")
        name = input("Kalenderns namn i Bengan (t.ex. Studiegruppen): ").strip()
        url = getpass.getpass("Adressen (visas inte): ").strip()
        if not name or not url.startswith(("https://", "webcal://")):
            print("Inget ändrat.")
            sys.exit(1)
        feeds = _feeds()
        feeds[name] = url
        nycklar.save(FEEDS_SERVICE, FEEDS, json.dumps(feeds))
        print(f"Sparad. Bengan läser nu {name}.")
    elif len(command) == 2 and command[0] == "ta-bort":
        feeds = _feeds()
        if feeds.pop(command[1], None) is None:
            print(f"Ingen iCal-adress heter {command[1]}. Finns: {', '.join(feeds) or 'inga'}")
            sys.exit(1)
        nycklar.save(FEEDS_SERVICE, FEEDS, json.dumps(feeds))
        print(f"Borttagen: {command[1]}.")
    elif command == ["test"]:
        try:
            print("iCloud:", ", ".join(_name(c) for c in _icloud_calendars()))
        except Exception as e:
            print("iCloud:", NOT_CONNECTED if str(e) == NOT_CONNECTED else f"fel ({e.__class__.__name__})")
        print("iCal-adresser:", ", ".join(_feeds()) or "inga")
    else:
        print("Använd: ./venv/bin/python -m skills.calendar.caldav_cal koppla | ics | ta-bort NAMN | test")
        sys.exit(1)
