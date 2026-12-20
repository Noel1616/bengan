"""
test_sleep.py – Tester för sömnen från Hälsa (skills/food/sleep.py).

Använder en tillfällig fil och påhittade textfiler, som från genvägen på iPhonen.
Kör från projektroten med:  python -m unittest discover tests -v
"""

import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

from skills.food import sleep

NIGHT = date(2026, 11, 23)

# Bara tid i sängen från iPhonen: lade mig 23:40, tog upp mobilen 03:10–03:25, vaknade 07:05
IN_BED_ONLY = """2026-11-22 23:40 | 2026-11-23 03:10 | I sängen
2026-11-23 03:25 | 2026-11-23 07:05 | I sängen
"""


class ParseTest(unittest.TestCase):
    def test_iso_and_swedish_dates(self):
        self.assertEqual(sleep.parse_time("2026-11-23 07:05"), datetime(2026, 11, 23, 7, 5))
        self.assertEqual(sleep.parse_time("23 nov. 2026 kl. 07:05"), datetime(2026, 11, 23, 7, 5))
        self.assertEqual(sleep.parse_time("3 Nov 2026 at 7:05"), datetime(2026, 11, 3, 7, 5))
        self.assertIsNone(sleep.parse_time("igår"))

    def test_stages_in_both_languages(self):
        self.assertEqual(sleep.parse_stage("I sängen"), "sang")
        self.assertEqual(sleep.parse_stage("In Bed"), "sang")
        self.assertEqual(sleep.parse_stage("Kärnsömn"), "karn")
        self.assertEqual(sleep.parse_stage("Djupsömn"), "djup")
        self.assertEqual(sleep.parse_stage("REM"), "rem")
        self.assertEqual(sleep.parse_stage("Vaken"), "vaken")
        self.assertEqual(sleep.parse_stage("Asleep"), "sover")

    def test_bad_lines_are_skipped(self):
        rows = sleep.parse_text("hej\n" + IN_BED_ONLY + "2026-11-23 08:00 | 2026-11-23 07:00 | I sängen\n")
        self.assertEqual(len(rows), 2)      # slut före start räknas inte


class NightTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.log = Path(self.tmp.name) / "somn.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_in_bed_only_counts_gap_as_wakeup(self):
        sleep.add_samples(sleep.parse_text(IN_BED_ONLY), self.log, NIGHT)
        n = sleep.nights(NIGHT, path=self.log)[0]
        self.assertEqual(n["datum"], "2026-11-23")
        self.assertEqual((n["lade_mig"], n["vaknade"]), ("23:40", "07:05"))
        self.assertEqual(n["somn"], 7 * 60 + 10)     # 7 h 25 min i sängen minus 15 min vaken
        self.assertEqual((n["uppvak"], n["vaken"]), (1, 15))
        self.assertTrue(n["bara_sangen"])

    def test_phases_are_used_when_they_exist(self):
        text = IN_BED_ONLY + """2026-11-23 00:00 | 2026-11-23 01:00 | Djupsömn
2026-11-23 01:00 | 2026-11-23 03:00 | Kärnsömn
2026-11-23 03:30 | 2026-11-23 06:30 | Kärnsömn
2026-11-23 06:30 | 2026-11-23 07:00 | REM
"""
        sleep.add_samples(sleep.parse_text(text), self.log, NIGHT)
        n = sleep.nights(NIGHT, path=self.log)[0]
        self.assertEqual(n["somn"], 6 * 60 + 30)
        self.assertEqual(n["faser"], {"djup": 60, "karn": 300, "rem": 30})
        self.assertFalse(n["bara_sangen"])

    def test_duplicates_and_naps(self):
        self.assertEqual(sleep.add_samples(sleep.parse_text(IN_BED_ONLY), self.log, NIGHT), 2)
        self.assertEqual(sleep.add_samples(sleep.parse_text(IN_BED_ONLY), self.log, NIGHT), 0)
        sleep.add_samples(sleep.parse_text("2026-11-23 14:00 | 2026-11-23 14:40 | I sängen"), self.log, NIGHT)
        self.assertEqual(len(sleep.nights(NIGHT, path=self.log)), 1)    # tuppluren räknas inte

    def test_overview_average(self):
        sleep.add_samples(sleep.parse_text(IN_BED_ONLY + "2026-11-21 23:00 | 2026-11-22 07:00 | I sängen\n"),
                          self.log, NIGHT)
        o = sleep.overview(NIGHT, self.log)
        self.assertEqual([n["datum"] for n in o["nights"]], ["2026-11-23", "2026-11-22"])
        self.assertEqual(o["average"]["somn"], (430 + 480) // 2)



if __name__ == "__main__":
    unittest.main()
