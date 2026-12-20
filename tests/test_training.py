"""
test_training.py – Tester för träningspassen (skills/food/training.py).

Använder en tillfällig fil och påhittade in/ut-filer, som från iPhonens automationer.
Kör från projektroten med:  python -m unittest discover tests -v
"""

import os
import tempfile
import unittest
from datetime import date
from pathlib import Path

from skills.food import training

DAY = date(2026, 11, 16)


class TrainingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.log = Path(self.tmp.name) / "traning.json"
        os.environ.pop("VIKT_KG", None)

    def tearDown(self):
        self.tmp.cleanup()

    def sessions(self):
        return training.load(self.log)["pass"]

    def test_kcal_estimate(self):
        # Gym: MET 5 → (5 − 1) × 75 kg × 1 h = 300 kcal
        self.assertEqual(training.estimate_kcal("gym", 60, 75), 300)
        self.assertEqual(training.estimate_kcal("löpning", 30, 75), 330)
        self.assertIsNone(training.estimate_kcal("gym", 60, None))

    def test_manual_session_and_change_type(self):
        training.set_weight(70, self.log)
        s = training.add_session(DAY, "gym", 60, "07:30", path=self.log)
        self.assertEqual((s["kcal"], s["kalla"]), (280, "manuell"))
        # Det var ett löppass – kalorierna räknas om
        s = training.update_session(s["id"], "löpning", 40, "07:30", path=self.log)
        self.assertEqual((s["typ"], s["kcal"], s["andrad"]), ("löpning", 411, True))
        # Egna kalorier behålls, även när vikten ändras
        s = training.update_session(s["id"], "löpning", 40, "07:30", kcal=450, path=self.log)
        training.set_weight(80, self.log)
        self.assertEqual(training.load(self.log)["pass"][0]["kcal"], 450)
        self.assertEqual(training.kcal_on(DAY, self.log), 450)
        self.assertIsNotNone(training.remove_session(s["id"], self.log))
        self.assertEqual(training.kcal_on(DAY, self.log), 0)

    def test_bad_input_is_rejected(self):
        for args in [("dans", 60, None, None), ("gym", 0, None, None), ("gym", 60, "25:00", None),
                     ("gym", 60, None, -5)]:
            with self.assertRaises(ValueError, msg=str(args)):
                training.add_session(DAY, *args, path=self.log)
        with self.assertRaises(ValueError):
            training.set_weight(5, self.log)

    def test_weeks_and_summary(self):
        training.set_weight(75, self.log)
        training.add_session(date(2026, 11, 16), "gym", 60, path=self.log)       # måndag v.47
        training.add_session(date(2026, 11, 18), "löpning", 30, path=self.log)
        training.add_session(date(2026, 11, 10), "gym", 45, path=self.log)       # v.46
        weeks = training.weeks(date(2026, 11, 19), 2, self.log)
        self.assertEqual([(w["week"], w["count"], w["minutes"]) for w in weeks], [(47, 2, 90), (46, 1, 45)])
        text = training.last_session_summary(date(2026, 11, 19), self.log)
        self.assertIn("löpning igår", text)
        self.assertIn("2 pass, 90 min", text)


if __name__ == "__main__":
    unittest.main()
