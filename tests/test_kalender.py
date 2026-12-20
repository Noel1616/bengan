"""Tester för sidan Kalender (core/kalender.py) och sluttider och veckan i Apple Kalender."""

import unittest
from unittest import mock
from datetime import date, datetime, timedelta

from core import kalender
from skills.calendar import apple_cal
from skills.study import timeedit


def item(day, hour, end_hour=None, title="Möte", heldag=False):
    start = datetime(2026, 11, day, hour, 15)
    return {"start": start, "slut": datetime(2026, 11, day, end_hour, 0) if end_hour else None, "titel": title,
            "kurs": "", "kod": "", "plats": "", "kalla": "kalender", "heldag": heldag}


class BuildDaysTest(unittest.TestCase):
    def test_days_names_and_order(self):
        now = datetime(2026, 11, 24, 12, 0)
        days = kalender.build_days([item(25, 15), item(24, 8, 10), item(24, 11, 13), item(24, 0, heldag=True)], now)
        self.assertEqual(len(days), 7)
        self.assertEqual([d["namn"] for d in days[:3]], ["Idag", "Imorgon", "Torsdag"])
        self.assertEqual(days[0]["datumtext"], "tisdag 24 november")
        today = [e for e in days[0]["handelser"] if not e["ledigt"]]
        self.assertTrue(today[0]["heldag"])                       # heldag först
        self.assertEqual([e["start"] for e in today[1:]], ["8.15", "11.15"])
        self.assertTrue(today[1]["forbi"])
        self.assertTrue(today[2]["pagar"])
        self.assertEqual([e for e in days[1]["handelser"] if not e["ledigt"]][0]["slut"], "")   # ingen sluttid

    def test_outside_the_week_is_left_out(self):
        now = datetime(2026, 11, 24, 12, 0)
        days = kalender.build_days([item(23, 10)], now)
        self.assertFalse(any(not e["ledigt"] for d in days for e in d["handelser"]))


class FreeSlotsTest(unittest.TestCase):
    def test_gaps_between_events(self):
        now = datetime(2026, 11, 23, 12, 0)                 # dagen före, så hela dagen räknas
        events = [item(24, 10, 12), item(24, 12, 17), item(24, 0, heldag=True)]
        slots = kalender.free_slots(events, date(2026, 11, 24), now)
        self.assertEqual([(s["start"], s["slut"], s["langd"]) for s in slots],
                         [("8.00", "10.15", "2 h 15 min"), ("17.00", "20.00", "3 h")])   # 12.00–12.15 är för kort

    def test_today_starts_now_and_no_end_is_one_hour(self):
        now = datetime(2026, 11, 24, 9, 2)
        slots = kalender.free_slots([item(24, 14)], date(2026, 11, 24), now)    # 14.15 utan sluttid
        self.assertEqual([(s["start"], s["slut"]) for s in slots], [("9.05", "14.15"), ("15.15", "20.00")])

    def test_overlapping_and_late_events(self):
        now = datetime(2026, 11, 23, 12, 0)
        events = [item(24, 9, 12), item(24, 10, 11), item(24, 19, 23)]
        slots = kalender.free_slots(events, date(2026, 11, 24), now)
        self.assertEqual([(s["start"], s["slut"]) for s in slots], [("8.00", "9.15"), ("12.00", "19.15")])

    def test_gaps_are_sorted_in(self):
        days = kalender.build_days([item(24, 10, 12)], datetime(2026, 11, 24, 7, 0), busy=[item(24, 10, 12)])
        self.assertEqual([(e["start"], e["ledigt"]) for e in days[0]["handelser"]],
                         [("8.00", True), ("10.15", False), ("12.00", True)])
        self.assertEqual(days[0]["luckor"][1]["minuter"], 480)
        self.assertEqual(kalender.length_text(45), "45 min")


class SourcesTest(unittest.TestCase):
    def test_timeedit_end_time(self):
        ics = ("BEGIN:VEVENT\nDTSTART:20261124T101500\nDTEND:20261124T120000\nSUMMARY:TATA24\n"
               "DESCRIPTION:Undervisningstyp: Lektion\nEND:VEVENT\n")
        ev = timeedit.parse_ics(ics)[0]
        self.assertEqual(ev.end, datetime(2026, 11, 24, 12, 0))

    def test_apple_calendar_event(self):
        start, end = datetime(2026, 11, 24, 10, 0), datetime(2026, 11, 24, 11, 0)
        self.assertEqual(apple_cal.to_event(" Tandläkare ", start, end, None, 0),
                         {"titel": "Tandläkare", "start": start, "slut": end, "plats": "", "heldag": False,
                          "kalender": "", "skola": False, "id": "", "flyttbar": False, "larm": False, "larm_s": None})
        self.assertEqual(apple_cal.to_event(None, start, end, "City", 1)["titel"], "(utan titel)")

    def test_new_event_start(self):
        now = datetime(2026, 11, 30, 22, 40)
        self.assertEqual(apple_cal.event_start(9, 5, False, now), datetime(2026, 11, 30, 9, 5))
        self.assertEqual(apple_cal.event_start(9, 5, True, now), datetime(2026, 12, 1, 9, 5))   # över månadsskifte

    def test_bengan_calendar_is_read(self):
        self.assertIn(apple_cal.BENGAN_CALENDAR, apple_cal.CALENDARS)

    def test_no_access_is_explained(self):
        # Utan riktig läsning: annars kan en läsning i bakgrunden (från ett annat test) hinna emellan
        with mock.patch.object(apple_cal, "events", side_effect=RuntimeError(apple_cal.NO_ACCESS)):
            tips = kalender.load(datetime(2026, 11, 24, 12, 0))["tips"]
        self.assertIn(apple_cal.NO_ACCESS, tips)

    def test_agenda_from_the_calendar_cache(self):
        today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        evs = [apple_cal.to_event("Tandläkaren", today.replace(hour=9), today.replace(hour=10), "", False, "Hem"),
               apple_cal.to_event("Julafton", today, today + timedelta(days=1), "", True, "Hem"),
               apple_cal.to_event("Grupprum", today.replace(hour=13), today.replace(hour=17), "", False, "Studiegruppen")]
        with mock.patch.object(apple_cal, "_events_update", 1.0), mock.patch.object(apple_cal, "events", return_value=evs):
            self.assertEqual(apple_cal.get_today_agenda(), "Dagens schemalagda möten: Julafton; Tandläkaren kl 09:00")
        with mock.patch.object(apple_cal, "_events_update", 1.0), mock.patch.object(apple_cal, "events", return_value=[]):
            self.assertEqual(apple_cal.get_today_agenda(), "Inga schemalagda möten i kalendern idag.")

    def test_only_bengan_events_are_movable(self):
        start = datetime(2026, 11, 24, 10, 0)
        mine = apple_cal.to_event("Fika", start, start, "", False, apple_cal.BENGAN_CALENDAR, "abc", True)
        other = apple_cal.to_event("Tandläkare", start, start, "", False, "Hem", "def")
        self.assertEqual((mine["flyttbar"], mine["id"], mine["larm"]), (True, "abc", True))
        self.assertEqual((other["flyttbar"], other["id"]), (False, ""))      # id skickas inte ens till sidan


EVENT = {"course": "", "course_name": "", "kind": "", "info": "", "start": datetime(2026, 11, 25, 13, 15)}


class LifeTest(unittest.TestCase):
    def test_no_school_in_life_by_default(self):
        ev = timeedit.Event(**{**EVENT, "course": "TFYA93", "course_name": "Mekanik", "kind": "Laboration"})
        self.assertFalse(kalender.is_important(ev))

    @mock.patch.object(kalender, "IMPORTANT", [("Mekanik", "Laboration")])
    def test_only_important_school_passes(self):
        ev = lambda code, name, kind: timeedit.Event(**{**EVENT, "course": code, "course_name": name, "kind": kind})
        self.assertTrue(kalender.is_important(ev("TFYA93", "Mekanik", "Laboration")))
        self.assertFalse(kalender.is_important(ev("TFYA93", "Mekanik", "Lektion")))
        self.assertFalse(kalender.is_important(ev("TDDD86", "Datastrukturer", "Laboration")))

    def test_later_shows_only_days_with_something(self):
        now = datetime(2026, 11, 24, 12, 0)
        later = kalender.build_days([item(24, 10), item(28, 10)] + [{**item(15, 0, heldag=True), "start": datetime(2026, 12, 15)}],
                                    now, days=90, first=7, skip_empty=True)
        self.assertEqual([d["datum"] for d in later], ["2026-12-15"])



class NewEventTest(unittest.TestCase):
    def test_timed_event(self):
        new = kalender.parse_new({"titel": " Tandläkare ", "datum": "2026-12-03", "start": "09:30", "slut": "10:15",
                                  "plats": "Folktandvården"})
        self.assertEqual((new["titel"], new["start"], new["slut"], new["heldag"], new["plats"]),
                         ("Tandläkare", datetime(2026, 12, 3, 9, 30), datetime(2026, 12, 3, 10, 15), False, "Folktandvården"))

    def test_no_end_is_one_hour(self):
        new = kalender.parse_new({"titel": "Fest", "datum": "2026-12-05", "start": "19:00"})
        self.assertEqual(new["slut"], datetime(2026, 12, 5, 20, 0))

    def test_trip_over_several_days(self):
        new = kalender.parse_new({"titel": "Resa", "datum": "2026-12-20", "heldag": True, "slutdatum": "2026-12-27"})
        self.assertEqual((new["start"], new["slut"], new["heldag"]),
                         (datetime(2026, 12, 20), datetime(2026, 12, 27), True))

    def test_reminder_choice(self):
        new = kalender.parse_new({"titel": "Tandläkare", "datum": "2026-12-03", "start": "09:30", "paminn": "60"})
        self.assertEqual(new["larm"], -3600)
        self.assertIsNone(kalender.parse_new({"titel": "x", "datum": "2026-12-03", "start": "09:30"})["larm"])
        trip = kalender.parse_new({"titel": "Resa", "datum": "2026-12-20", "heldag": True, "paminn": "kvall18"})
        self.assertEqual(trip["larm"], -6 * 3600)                 # dagen före kl 18
        with self.assertRaises(ValueError):
            kalender.parse_new({"titel": "x", "datum": "2026-12-03", "start": "09:30", "paminn": "dag9"})   # bara för heldag

    def test_bad_input(self):
        for payload in [{"titel": "", "datum": "2026-12-03", "start": "09:00"},
                        {"titel": "x", "datum": "", "start": "09:00"},
                        {"titel": "x", "datum": "2026-12-03", "start": "nio"},
                        {"titel": "x", "datum": "2026-12-03", "start": "10:00", "slut": "09:00"},
                        {"titel": "x", "datum": "2026-12-03", "heldag": True, "slutdatum": "2026-12-01"},
                        {"titel": "x" * 200, "datum": "2026-12-03", "start": "09:00"}]:
            with self.assertRaises(ValueError):
                kalender.parse_new(payload)



class EditTest(unittest.TestCase):
    def test_edit_fields_for_the_form(self):
        start, end = datetime(2026, 12, 3, 9, 30), datetime(2026, 12, 3, 10, 15)
        ev = apple_cal.to_event("Tandläkare", start, end, "City", False, apple_cal.BENGAN_CALENDAR, "abc", -3600.0)
        f = kalender.edit_fields(ev)
        self.assertEqual((f["datum"], f["start"], f["slut"], f["paminn"], f["plats"]),
                         ("2026-12-03", "09:30", "10:15", "60", "City"))
        self.assertIsNotNone(kalender.from_calendar(ev)["andra"])
        other = apple_cal.to_event("Fest", start, end, "", False, "Hem", "def")
        self.assertIsNone(kalender.from_calendar(other)["andra"])          # andra kalendrar kan inte ändras

    def test_all_day_end_and_unknown_alarm(self):
        ev = apple_cal.to_event("Resa", datetime(2026, 12, 20), datetime(2026, 12, 28), "", True,
                                apple_cal.BENGAN_CALENDAR, "x", -120.0)
        f = kalender.edit_fields(ev)
        self.assertEqual(f["slutdatum"], "2026-12-27")                     # sparat som nästa dag kl 00.00
        self.assertEqual(f["paminn"], "behall")                            # larm lagt på iPhone: rörs inte
        self.assertEqual(kalender.parse_alarm("behall", True), "behall")


if __name__ == "__main__":
    unittest.main()
