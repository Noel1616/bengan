"""Tester för sidan Idag (core/idag.py)."""

import unittest
from datetime import date, datetime
from unittest import mock

from core import idag
from skills.study.timeedit import Event


def ev(hour, minute=15, kind="Lektion", info="Le12", day=date(2026, 11, 24)):
    return Event(course="TATA24", course_name="Linjär algebra", kind=kind, info=info,
                 start=datetime.combine(day, datetime.min.time()).replace(hour=hour, minute=minute),
                 location="Ada Lovelace")


class PassesTest(unittest.TestCase):
    def test_next_and_past(self):
        now = datetime(2026, 11, 24, 12, 0)
        passes = idag.passes_today([ev(15), ev(10), ev(13)], now)
        self.assertEqual([p["tid"] for p in passes], ["10.15", "13.15", "15.15"])
        self.assertEqual([p["forbi"] for p in passes], [True, False, False])
        self.assertEqual([p["nasta"] for p in passes], [False, True, False])   # bara ett "nästa"
        self.assertEqual(passes[0]["vad"], "Lektion Le12")

    def test_other_days_are_left_out(self):
        now = datetime(2026, 11, 24, 8, 0)
        self.assertEqual(idag.passes_today([ev(10, day=date(2026, 11, 25))], now), [])


class LeaveTest(unittest.TestCase):
    def test_leave_before_first_pass(self):
        now = datetime(2026, 11, 24, 7, 30)
        self.assertEqual(idag.leave_text([ev(10), ev(8)], now, travel=20), "Gå hemifrån senast 7.55")

    def test_time_to_go(self):
        now = datetime(2026, 11, 24, 8, 0)
        self.assertEqual(idag.leave_text([ev(8)], now, travel=20), "Dags att gå – första passet 8.15")

    def test_nothing_after_first_pass_started(self):
        now = datetime(2026, 11, 24, 9, 0)
        self.assertIsNone(idag.leave_text([ev(8), ev(13)], now, travel=20))
        self.assertIsNone(idag.leave_text([], now, travel=20))


class DeadlinesTest(unittest.TestCase):
    def test_only_coming_deadlines_within_a_week(self):
        deadlines = [{"text": "Försenad", "days": -1, "course": "matte", "when": "igår"},
                     {"text": "Snart", "days": 2, "course": "mekanik", "when": "på onsdag"},
                     {"text": "Långt bort", "days": 12, "course": "matte", "when": "om 12 dagar"}]
        self.assertEqual([d["text"] for d in idag.upcoming_deadlines(deadlines)], ["Snart"])


class LoadTest(unittest.TestCase):
    def test_a_broken_source_does_not_stop_the_page(self):
        with mock.patch("skills.study.timeedit.relevant_events", side_effect=OSError("nere")), \
             mock.patch("skills.study.course_notes.load_courses", return_value=[]), \
             mock.patch("skills.study.planner.load_week", return_value={"days": []}), \
             mock.patch("skills.study.pace.load_overview", side_effect=OSError("nere")), \
             mock.patch("skills.food.meals.day_overview", return_value={
                 "totals": {"kcal": 500, "protein": 30}, "goal": {"kcal": 2500, "protein": None, "training": 0},
                 "left": 2000}), \
             mock.patch("skills.food.training.sessions_on", return_value=[]), \
             mock.patch("skills.calendar.apple_cal.events", return_value=[]):
            data = idag.load(datetime(2026, 11, 24, 9, 0))
        self.assertIsNone(data["schema"])
        self.assertIsNone(data["studier"])
        self.assertEqual(data["mat"]["kvar"], 2000)
        self.assertEqual(data["kort"], [])
        self.assertEqual(data["fel"], ["schemat", "kurserna"])


if __name__ == "__main__":
    unittest.main()
