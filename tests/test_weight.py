"""
test_weight.py – Tester för vikten från vågen (skills/food/weight.py).

Använder en tillfällig fil och påhittade textfiler, som från genvägen på iPhonen.
Kör från projektroten med:  python -m unittest discover tests -v
"""

import tempfile
import unittest
from datetime import date
from pathlib import Path

from skills.food import weight

TODAY = date(2026, 11, 25)


class ParseTest(unittest.TestCase):
    def test_weight_and_fat(self):
        rows = weight.parse_text("2026-11-25 07:12 | vikt | 78,4 kg\n"
                                 "2026-11-25 07:12 | fett | 18,5 %\n")
        self.assertEqual(rows, [
            {"tid": "2026-11-25T07:12", "typ": "vikt", "varde": 78.4},
            {"tid": "2026-11-25T07:12", "typ": "fett", "varde": 18.5},
        ])

    def test_swedish_date_and_unit_only(self):
        rows = weight.parse_text("25 nov. 2026 kl. 07:12 | 78.4 kg")
        self.assertEqual(rows[0]["typ"], "vikt")
        self.assertEqual(rows[0]["tid"], "2026-11-25T07:12")

    def test_number_only_is_weight(self):
        # Så som genvägen skrev den första gången: datumet i stället för typen
        rows = weight.parse_text("2026-11-25 21:53 | 80.050000001 | 2026-11-25 21:53")
        self.assertEqual(rows, [{"tid": "2026-11-25T21:53", "typ": "vikt", "varde": 80.1}])

    def test_fat_as_fraction(self):
        self.assertEqual(weight.parse_text("2026-11-25 07:12 | fett | 0,185")[0]["varde"], 18.5)

    def test_bad_lines_are_skipped(self):
        text = "hej\n2026-11-25 07:12 | vikt | 7,8 kg\n2026-11-25 07:12 | något\nigår | vikt | 78"
        self.assertEqual(weight.parse_text(text), [])


class DaysTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.log = Path(self.tmp.name) / "vikt.json"

    def tearDown(self):
        self.tmp.cleanup()

    def add(self, text):
        return weight.add_samples(weight.parse_text(text), self.log, TODAY)

    def test_duplicates_are_saved_once(self):
        line = "2026-11-25 07:12 | vikt | 78,4 kg\n"
        self.assertEqual(self.add(line + line), 1)
        self.assertEqual(self.add(line), 0)

    def test_first_weighing_of_the_day_counts(self):
        self.add("2026-11-25 07:12 | vikt | 78,4\n2026-11-25 19:30 | vikt | 79,6\n")
        self.assertEqual(weight.days(self.log)[0]["kg"], 78.4)

    def test_current_is_week_average(self):
        self.add("2026-11-10 07:00 | vikt | 90\n"      # för gammal för veckan
                 "2026-11-21 07:00 | vikt | 79,0\n"
                 "2026-11-23 07:00 | vikt | 78,0\n"
                 "2026-11-25 07:00 | vikt | 77,0\n")
        self.assertEqual(weight.current(TODAY, self.log), 78.0)

    def test_old_weighings_are_not_used(self):
        self.add("2026-10-01 07:00 | vikt | 80\n")
        self.assertIsNone(weight.current(TODAY, self.log))

    def test_overview(self):
        self.add("2026-10-22 07:00 | vikt | 80,0\n"     # 34 dagar innan
                 "2026-10-25 07:00 | vikt | 80,0\n"     # 31 dagar innan
                 "2026-11-24 07:00 | vikt | 78,5\n"
                 "2026-11-25 07:00 | vikt | 78,1\n2026-11-25 07:00 | fett | 18,2 %\n")
        o = weight.overview(TODAY, self.log)
        self.assertEqual(o["senaste"], {"datum": "2026-11-25", "kg": 78.1, "fett": 18.2})
        self.assertEqual(o["snitt_vecka"], 78.3)
        self.assertEqual(o["andring_4v"], -1.7)
        self.assertEqual(o["veckor"][0]["kg"], 78.3)
        self.assertEqual(len(o["kurva"]), 4)

    def test_empty(self):
        self.assertEqual(weight.overview(TODAY, self.log), {"senaste": None})



if __name__ == "__main__":
    unittest.main()
