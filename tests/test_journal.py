"""
test_journal.py – Tester för månadsanteckningen i Obsidian (skills/food/journal.py).

Använder tillfälliga filer, aldrig det riktiga valvet.
Kör från projektroten med:  python -m unittest discover tests -v
"""

import os
import tempfile
import unittest
from datetime import date
from pathlib import Path

from skills.food import journal, meals, training

TODAY = date(2026, 11, 16)


class JournalTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.vault, self.food, self.train = root / "valv", root / "mat.json", root / "traning.json"
        os.environ["KCAL_MAL"] = "2500"
        values = {"kcal": 180, "protein": 30, "kolhydrater": 12, "fett": 2}
        meals.add_estimate("Kvarg | hallon", values, date(2026, 11, 15), "frukost", "text", "hög",
                           path=self.food, grams=300)
        meals.add_custom("Matlåda", 600, date(2026, 11, 18), "lunch", path=self.food)   # framåt
        training.set_weight(75, self.train)
        training.add_session(date(2026, 11, 16), "gym", 60, "17:05", path=self.train)
        meals.add_custom("Gröt", 400, date(2026, 10, 31), "frukost", protein=12, path=self.food)

    def tearDown(self):
        self.tmp.cleanup()
        os.environ.pop("KCAL_MAL", None)

    def write(self):
        return journal.write_all(self.vault, self.food, self.train, TODAY)

    def test_one_note_per_month(self):
        written = self.write()
        self.assertEqual([p.name for p in written], ["2026-10.md", "2026-11.md"])
        text = (self.vault / "Mat och träning" / "2026-11.md").read_text(encoding="utf-8")
        self.assertIn("# Mat och träning – november 2026", text)
        # Dag med mat, och dag med bara träning (målet ökar med träningen)
        self.assertIn("| sön 15 nov | 180 | 2 500 | 30 g | 12 g | 2 g | – |", text)
        self.assertIn("| mån 16 nov | – | 2 800 | – | – | – | Gym / styrka 60 min (300 kcal) |", text)
        self.assertIn("- **Frukost:** Kvarg | hallon, 300 g – 180 kcal, 30 g protein *(uppskattad)*", text)
        self.assertNotIn("Matlåda", text)       # dagar som inte varit än
        self.assertNotIn("2026-12", " ".join(p.name for p in self.vault.rglob("*.md")))

    def test_only_rewrites_when_changed(self):
        self.write()
        self.assertEqual(self.write(), [])
        meals.add_custom("Banan", 105, date(2026, 11, 16), "mellanmål", path=self.food)
        self.assertEqual([p.name for p in self.write()], ["2026-11.md"])


if __name__ == "__main__":
    unittest.main()
