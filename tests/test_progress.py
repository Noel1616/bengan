"""
test_progress.py – Tester för utvecklingen: kalorier mot vikt (skills/food/progress.py).

Använder tillfälliga filer med påhittad mat, träning och vikt.
Kör från projektroten med:  python -m unittest discover tests -v
"""

import json
import os
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from skills.food import progress, weight

TODAY = date(2026, 12, 31)


class ProgressTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        tmp = Path(self.tmp.name)
        self.food, self.training, self.weight = tmp / "mat.json", tmp / "traning.json", tmp / "vikt.json"
        self.training.write_text(json.dumps({"pass": []}), encoding="utf-8")
        os.environ["KCAL_MAL"] = "2500"

    def tearDown(self):
        self.tmp.cleanup()
        os.environ.pop("KCAL_MAL", None)

    def write_food(self, per_day: dict[str, float]):
        entries = [{"datum": d, "kcal": k, "protein": 150, "maltid": "middag", "namn": "mat"}
                   for d, k in per_day.items()]
        self.food.write_text(json.dumps(entries), encoding="utf-8")

    def rows(self):
        return progress.daily(TODAY, 84, self.food, self.training, self.weight)

    def test_incomplete_days_and_today_do_not_count(self):
        self.write_food({"2026-12-29": 2600, "2026-12-30": 180, "2026-12-31": 2600})
        r = {x["datum"]: x for x in self.rows()}
        self.assertTrue(r["2026-12-29"]["komplett"])
        self.assertFalse(r["2026-12-30"]["komplett"])     # bara 180 kcal loggat
        self.assertFalse(r["2026-12-31"]["komplett"])     # idag är inte slut

    def test_training_is_added_to_goal(self):
        self.training.write_text(json.dumps({"pass": [
            {"datum": "2026-12-30", "kcal": 300, "minuter": 60, "typ": "gym"}]}), encoding="utf-8")
        r = {x["datum"]: x for x in self.rows()}
        self.assertEqual((r["2026-12-30"]["mal"], r["2026-12-30"]["pass"]), (2800, 1))

    def test_slope(self):
        self.assertAlmostEqual(progress.slope_per_day([(0, 80), (7, 79.5), (14, 79)]), -1 / 14)
        self.assertIsNone(progress.slope_per_day([(0, 80)]))

    def test_expenditure_from_intake_and_weight(self):
        # Fyra veckor med 2 600 kcal om dagen och 0,5 kg ner i veckan:
        # förbrukningen = 2 600 + 0,5 × 7 700 / 7 = 3 150
        days = [TODAY - timedelta(days=i) for i in range(1, 29)]
        self.write_food({d.isoformat(): 2600 for d in days})
        lines = [f"{d.isoformat()} 07:00 | vikt | {80 + 0.5 / 7 * (TODAY - d).days:.3f}"
                 for d in days[::2]]
        weight.add_samples(weight.parse_text("\n".join(lines)), self.weight, TODAY)
        e = progress.expenditure(self.rows(), TODAY)
        self.assertTrue(e["klar"])
        self.assertAlmostEqual(e["forbrukning"], 3150, delta=20)   # vikterna avrundas till 0,1 kg
        self.assertAlmostEqual(e["kg_per_vecka"], -0.5, places=1)
        self.assertEqual(e["mal"], 2500)
        self.assertAlmostEqual(e["mal_kg_per_vecka"], -0.59, places=1)   # (2 500 − 3 150) × 7 / 7 700

    def test_expenditure_needs_enough_data(self):
        self.write_food({(TODAY - timedelta(days=i)).isoformat(): 2600 for i in range(1, 5)})
        weight.add_samples(weight.parse_text("2026-12-30 07:00 | 80"), self.weight, TODAY)
        e = progress.expenditure(self.rows(), TODAY)
        self.assertFalse(e["klar"])
        self.assertEqual((e["matdagar"], e["vagningar"]), (4, 1))

    def test_weeks(self):
        self.write_food({"2026-12-21": 2400, "2026-12-22": 2600, "2026-12-28": 2500, "2026-12-29": 100})
        weight.add_samples(weight.parse_text("2026-12-22 07:00 | 80\n2026-12-29 07:00 | 79,4"), self.weight, TODAY)
        w = progress.weeks(self.rows(), TODAY)
        self.assertEqual(w[0]["vecka"], 53)
        self.assertEqual((w[0]["kcal"], w[0]["matdagar"]), (2500, 1))     # 29 dec räknas inte (100 kcal)
        self.assertEqual(w[0]["andring"], -0.6)
        self.assertEqual(w[1]["kcal"], 2500)


if __name__ == "__main__":
    unittest.main()
