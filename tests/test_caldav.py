"""
Tester för skills/calendar/caldav_cal.py (kalendern utan macOS) och för att apple_cal
skickar vidare till den. Inget går mot iCloud: iCal-texten byggs här och nätverket ersätts.
"""

import os
import unittest
from datetime import date, datetime, timedelta
from unittest import mock

from skills.calendar import apple_cal, caldav_cal

RANGE = (datetime(2026, 12, 1), datetime(2027, 1, 1))

ICAL = """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//test//SV
BEGIN:VEVENT
UID:mote-1
DTSTAMP:20261101T000000Z
SUMMARY:Tandläkaren
LOCATION:Storgatan 1
DTSTART;TZID=Europe/Stockholm:20261204T090000
DTEND;TZID=Europe/Stockholm:20261204T100000
BEGIN:VALARM
ACTION:DISPLAY
DESCRIPTION:Tandläkaren
TRIGGER:-PT15M
END:VALARM
END:VEVENT
BEGIN:VEVENT
UID:heldag-1
DTSTAMP:20261101T000000Z
SUMMARY:Julafton
DTSTART;VALUE=DATE:20261224
DTEND;VALUE=DATE:20261225
END:VEVENT
BEGIN:VEVENT
UID:vecka-1
DTSTAMP:20261101T000000Z
SUMMARY:Innebandy
DTSTART;TZID=Europe/Stockholm:20261202T180000
DTEND;TZID=Europe/Stockholm:20261202T193000
RRULE:FREQ=WEEKLY;COUNT=3
END:VEVENT
BEGIN:VEVENT
UID:installt-1
DTSTAMP:20261101T000000Z
SUMMARY:Inställt
STATUS:CANCELLED
DTSTART;TZID=Europe/Stockholm:20261205T120000
DTEND;TZID=Europe/Stockholm:20261205T130000
END:VEVENT
END:VCALENDAR
"""


def by_title(events):
    return {e["titel"]: e for e in events}


class TestReading(unittest.TestCase):
    def setUp(self):
        self.tz = mock.patch.dict(os.environ, {"TZ": "Europe/Stockholm"})
        self.tz.start()
        import time
        time.tzset()

    def tearDown(self):
        self.tz.stop()
        import time
        time.tzset()

    def test_events_like_eventkit(self):
        events = caldav_cal.events_from_ical(ICAL, "Bengan", *RANGE, writable=True)
        self.assertEqual(len(events), 5)                       # 1 + 1 + 3 innebandy, inte det inställda
        mote = by_title(events)["Tandläkaren"]
        self.assertEqual(mote["start"], datetime(2026, 12, 4, 9, 0))
        self.assertEqual(mote["slut"], datetime(2026, 12, 4, 10, 0))
        self.assertEqual(mote["plats"], "Storgatan 1")
        self.assertEqual(mote["larm_s"], -900)
        self.assertTrue(mote["flyttbar"])
        self.assertEqual(mote["id"], "mote-1")

    def test_all_day_ends_next_midnight(self):
        jul = by_title(caldav_cal.events_from_ical(ICAL, "Hem", *RANGE))["Julafton"]
        self.assertTrue(jul["heldag"])
        self.assertEqual((jul["start"], jul["slut"]), (datetime(2026, 12, 24), datetime(2026, 12, 25)))

    def test_repeating_and_other_calendars_are_not_movable(self):
        events = caldav_cal.events_from_ical(ICAL, "Bengan", *RANGE, writable=True)
        innebandy = [e for e in events if e["titel"] == "Innebandy"]
        self.assertEqual([e["start"].day for e in innebandy], [2, 9, 16])
        self.assertFalse(any(e["flyttbar"] for e in innebandy))
        others = caldav_cal.events_from_ical(ICAL, "Hem", *RANGE, writable=False)
        self.assertFalse(any(e["id"] for e in others))

    def test_new_event_round_trip(self):
        text = caldav_cal.new_event_ical("Plugga", datetime(2026, 12, 10, 13, 15), datetime(2026, 12, 10, 17),
                                         location="AG25", alarm=-3600, uid="ny-1")
        ev = caldav_cal.events_from_ical(text, "Bengan", *RANGE, writable=True)[0]
        self.assertEqual((ev["titel"], ev["start"], ev["slut"]), ("Plugga", datetime(2026, 12, 10, 13, 15),
                                                                  datetime(2026, 12, 10, 17)))
        self.assertEqual((ev["plats"], ev["larm_s"], ev["id"]), ("AG25", -3600, "ny-1"))

    def test_new_all_day_event_includes_last_day(self):
        text = caldav_cal.new_event_ical("Resa", datetime(2026, 12, 20), datetime(2026, 12, 22), all_day=True)
        ev = caldav_cal.events_from_ical(text, "Bengan", *RANGE)[0]
        self.assertEqual((ev["start"], ev["slut"]), (datetime(2026, 12, 20), datetime(2026, 12, 23)))

    def test_edit_keeps_or_removes_alarm(self):
        text = caldav_cal.new_event_ical("A", datetime(2026, 12, 10, 9), datetime(2026, 12, 10, 10), alarm=-900)
        kept = caldav_cal.edited_ical(text, "B", datetime(2026, 12, 11, 9), datetime(2026, 12, 11, 10),
                                      alarm=apple_cal.KEEP_ALARM)
        ev = caldav_cal.events_from_ical(kept, "Bengan", *RANGE)[0]
        self.assertEqual((ev["titel"], ev["start"].day, ev["larm_s"]), ("B", 11, -900))
        gone = caldav_cal.edited_ical(text, "B", datetime(2026, 12, 11, 9), datetime(2026, 12, 11, 10), alarm=None)
        self.assertIsNone(caldav_cal.events_from_ical(gone, "Bengan", *RANGE)[0]["larm_s"])

    def test_move_keeps_time_and_length(self):
        text = caldav_cal.new_event_ical("A", datetime(2026, 12, 10, 9, 30), datetime(2026, 12, 10, 11))
        ev = caldav_cal.events_from_ical(caldav_cal.moved_ical(text, date(2026, 12, 15)), "Bengan", *RANGE)[0]
        self.assertEqual((ev["start"], ev["slut"]), (datetime(2026, 12, 15, 9, 30), datetime(2026, 12, 15, 11)))
        allday = caldav_cal.new_event_ical("R", datetime(2026, 12, 10), datetime(2026, 12, 11), all_day=True)
        ev = caldav_cal.events_from_ical(caldav_cal.moved_ical(allday, date(2026, 12, 20)), "Bengan", *RANGE)[0]
        self.assertEqual((ev["start"], ev["slut"]), (datetime(2026, 12, 20), datetime(2026, 12, 22)))


class TestAppleCalUsesCaldav(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, {"BENGAN_KALENDER": "caldav"})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        # Kalendercachen delas med andra tester (t.ex. Idag): lämna den som från början
        apple_cal._cached_events, apple_cal._events_error, apple_cal._events_update = [], "", 0.0

    def test_choice(self):
        self.assertTrue(apple_cal.use_caldav())
        with mock.patch.dict(os.environ, {"BENGAN_KALENDER": "eventkit"}):
            self.assertFalse(apple_cal.use_caldav())

    def test_writes_go_to_bengan_calendar(self):
        start = datetime(2026, 12, 10, 9)
        with mock.patch.object(caldav_cal, "create_event", return_value="") as create, \
             mock.patch.object(caldav_cal, "move_event", return_value="") as move, \
             mock.patch.object(caldav_cal, "delete_event", return_value="nej") as delete:
            self.assertEqual(apple_cal.create_event("A", start, start + timedelta(hours=1)), "")
            self.assertEqual(apple_cal.move_event("id-1", date(2026, 12, 11)), "")
            self.assertEqual(apple_cal.delete_event("id-1"), "nej")
        self.assertEqual(create.call_args.args[-1], apple_cal.BENGAN_CALENDAR)
        self.assertEqual(move.call_args.args, ("id-1", date(2026, 12, 11), apple_cal.BENGAN_CALENDAR))
        self.assertEqual(delete.call_args.args, ("id-1", apple_cal.BENGAN_CALENDAR))

    def test_fetch_and_errors(self):
        with mock.patch.object(caldav_cal, "fetch_events", return_value=[{"titel": "x"}]):
            apple_cal._fetch_events()
            self.assertEqual(apple_cal.events(), [{"titel": "x"}])
        with mock.patch.object(caldav_cal, "fetch_events", side_effect=RuntimeError(caldav_cal.NOT_CONNECTED)):
            apple_cal._fetch_events()
            with self.assertRaisesRegex(RuntimeError, "inte kopplad"):
                apple_cal.events()
        with mock.patch.object(caldav_cal, "fetch_events", side_effect=OSError("nätet")):
            apple_cal._fetch_events()
            with self.assertRaisesRegex(RuntimeError, r"gick inte att läsa \(OSError\)"):
                apple_cal.events()


class TestFeeds(unittest.TestCase):
    """En iCal-adress som inte fungerar hoppas över; resten av kalendern visas ändå."""

    def response(self, status=200, body=b""):
        import requests
        r = requests.Response()
        r.status_code, r._content = status, body
        return r

    def fetch(self, answers):
        feeds = {"Bra": "https://bra.example/a.ics", "Trasig": "https://trasig.example/b.ics"}
        with mock.patch.object(caldav_cal, "_icloud_calendars", return_value=[]), \
                mock.patch.object(caldav_cal, "_feeds", return_value=feeds), \
                mock.patch("requests.get", side_effect=lambda url, timeout: answers[url.split("/")[2]]), \
                mock.patch.object(caldav_cal, "log_event") as log:
            caldav_cal._failed_feeds.clear()
            events = caldav_cal.fetch_events(*RANGE, ("Hem",), "Bengan")
            caldav_cal.fetch_events(*RANGE, ("Hem",), "Bengan")
        return events, log

    def test_bad_feed_is_skipped_and_logged_once_without_address(self):
        events, log = self.fetch({"bra.example": self.response(body=ICAL.encode()),
                                  "trasig.example": self.response(401, b"<html>")})
        self.assertTrue(events)
        self.assertTrue(all(e["kalender"] == "Bra" for e in events))
        log.assert_called_once()
        self.assertEqual(log.call_args.kwargs["kalender"], "Trasig")
        self.assertNotIn("trasig.example", str(log.call_args))

    def test_html_instead_of_calendar_is_skipped(self):
        events, log = self.fetch({"bra.example": self.response(body=ICAL.encode()),
                                  "trasig.example": self.response(200, b"<html>logga in</html>")})
        self.assertTrue(events)
        self.assertEqual(log.call_args.kwargs["error"], "ValueError")


if __name__ == "__main__":
    unittest.main()
