"""
test_morgonplan.py – Enhetstester för kvällssammanfattningen och morgonplanen (core/morgonplan.py).

Använder påhittade kurser och pass – varken Obsidian eller TimeEdit rörs.
Kör från projektroten med:  python -m unittest discover tests -v
"""

import os
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

from core import morgonplan as mp
from skills.study.course_notes import parse_course
from skills.study.timeedit import Event

MATTE = parse_course("""---
kurs: TATA24
namn: Linjär algebra
alias: matte
---
## Lektioner
- [x] Le 11 – Determinanter: 4.1: 1
- [ ] Le 12 – Linjära avbildningar: 7.2: 1
## Deadlines
[ ] Tentamen – deadline: 2027-01-16
""")

MEK = parse_course("""---
kurs: TFYA93
namn: Mekanik
alias: mekanik
---
## Deadlines
- [ ] Labbtest – deadline: 2026-11-12
""")

DAY = date(2026, 11, 11)  # en onsdag


def ev(course, kind, info, hour, day=DAY, location="A1", name=""):
    return Event(course=course, course_name=name or course, kind=kind, info=info,
                 start=datetime(day.year, day.month, day.day, hour, 15), location=location)


class TestMorgonplan(unittest.TestCase):

    def setUp(self):
        self._old = os.environ.pop("RESTID_MINUTER", None)

    def tearDown(self):
        os.environ.pop("RESTID_MINUTER", None)
        if self._old is not None:
            os.environ["RESTID_MINUTER"] = self._old

    def test_first_pass_and_when_to_leave(self):
        os.environ["RESTID_MINUTER"] = "30"
        events = [ev("TATA24", "Lektion", "Le12", 8), ev("TFYA93", "Föreläsning", "MJ3", 10)]
        text = mp.build_plan([MATTE, MEK], events, DAY)
        self.assertIn("onsdag den 11 november", text)
        self.assertTrue(text.startswith("God morgon, sir. Det är onsdag"))
        self.assertIn("Första passet är lektion 12 i matte i A1 klockan 8.15", text)
        self.assertIn("Gå hemifrån senast 7.45", text)
        self.assertIn("Klockan 10.15: föreläsning MJ3 i mekanik", text)

    def test_pace_line_is_last(self):
        text = mp.build_plan([MATTE], [], DAY, "Ni ligger i fas i alla kurser.")
        self.assertTrue(text.endswith("Ni ligger i fas i alla kurser."))

    def test_no_passes(self):
        text = mp.build_plan([MATTE], [], DAY)
        self.assertIn("Inga pass", text)
        self.assertIn("Förslag i dag: Le 12 – Linjära avbildningar i matte", text)

    def test_close_deadline_is_focus_and_listed(self):
        text = mp.build_plan([MATTE, MEK], [], DAY)
        self.assertIn("Förslag i dag: Labbtest i mekanik", text)
        self.assertIn("mekanik: Labbtest, imorgon", text)  # imorgon räknat från planens dag
        self.assertNotIn("Tentamen", text)   # mer än en vecka bort

    def test_submission_from_schedule_listed(self):
        events = [ev("TDDD70", "Inlämning", "Deadline inlämning", 23, day=date(2026, 11, 13),
                     name="Ingenjörsprofessionalism")]
        text = mp.build_plan([], events, DAY)
        self.assertIn("Ingenjörsprofessionalism: inlämning, fredag den 13 november", text)

    def test_line_without_dash_is_read(self):
        self.assertEqual(MATTE.items[-1].label, "Tentamen")
        self.assertEqual(MATTE.items[-1].date, date(2027, 1, 16))

    def test_save_with_date(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["JARVIS_VAULT"] = tmp
            try:
                mp.save_plan(DAY, "God morgon, sir.")
                text = (Path(tmp) / "Imorgon.md").read_text(encoding="utf-8")
                self.assertEqual(text, f"---\ndatum: {DAY.isoformat()}\n---\nGod morgon, sir.\n")
            finally:
                os.environ.pop("JARVIS_VAULT", None)



class PlanCardsTest(unittest.TestCase):
    def test_cards_from_plan_replace_the_suggestion(self):
        cards = [{"title": "Le 13", "slot": "fm", "done": False},
                 {"title": "Uppsats: disposition", "slot": "em", "done": False},
                 {"title": "Redan gjord", "slot": "fm", "done": True}]
        text = mp.build_plan([MATTE], [], DAY, plan_cards=cards)
        self.assertIn("Planen för dagen. Förmiddag: Le 13. Eftermiddag: Uppsats: disposition.", text)
        self.assertNotIn("Förslag", text)
        self.assertNotIn("Redan gjord", text)


if __name__ == "__main__":
    unittest.main()
