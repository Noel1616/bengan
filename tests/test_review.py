"""
test_review.py – Genomgången av okända köp (skills/finance/review.py).

Använder ENBART påhittade köp och en tillfällig profil.

Testar:
  TestUnknownMerchants – gruppering per butik, bara köp efter "Klar för i dag", överhoppade döljs
  TestCountOpen        – antalet okända som chatten får
  TestReviewMemory     – "Hoppa över" och "Klar för i dag" sparas i profilen
"""

import json
import tempfile
import unittest
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from memory.memory_manager import MemoryManager
from skills.finance.review import count_open, unknown_merchants


def tx(day: str, amount: str, text: str, category: str = "okänd") -> dict:
    return {"date": datetime.fromisoformat(day), "description": text,
            "amount": Decimal(amount), "category": category}


TXS = [
    tx("2026-11-15", "-100", "K*NYBUTIK"),
    tx("2026-03-01", "-900", "K*GAMMAL STOR"),
    tx("2026-04-01", "-100", "K*GAMMAL STOR"),
    tx("2026-05-01", "-50", "K*LITEN"),
    tx("2026-05-02", "-80", "ICA NARA", category="mat hemma"),   # har kategori
    tx("2026-05-03", "500", "K*RETUR"),                          # pengar in räknas inte
]


class TestUnknownMerchants(unittest.TestCase):
    def test_grouped_per_merchant_biggest_first(self):
        rows = unknown_merchants(TXS, skipped=set(), seen=None)
        self.assertEqual([r["merchant"] for r in rows], ["GAMMAL STOR", "NYBUTIK", "LITEN"])
        self.assertEqual((rows[0]["total_amt"], rows[0]["count"], rows[0]["latest"]), (1000.0, 2, "2026-04-01"))

    def test_done_for_today_hides_everything_up_to_that_day(self):
        rows = unknown_merchants(TXS, skipped=set(), seen=date(2026, 11, 1))
        self.assertEqual([r["merchant"] for r in rows], ["NYBUTIK"])
        self.assertEqual(unknown_merchants(TXS, skipped=set(), seen=date(2026, 11, 15)), [])

    def test_skipped_merchant_is_hidden(self):
        rows = unknown_merchants(TXS, skipped={"gammal stor"}, seen=None)
        self.assertNotIn("GAMMAL STOR", [r["merchant"] for r in rows])


class TestCountOpen(unittest.TestCase):
    def test_counts_unknown_expenses_not_skipped(self):
        self.assertEqual(count_open(TXS, set()), 4)
        self.assertEqual(count_open(TXS, {"gammal stor"}), 2)
        self.assertEqual(count_open(TXS, set(), seen=date(2026, 11, 1)), 1)


class TestReviewMemory(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "profile.json"

    def tearDown(self):
        self.dir.cleanup()

    def test_skip_and_seen_are_saved(self):
        mem = MemoryManager(self.path)
        mem.skip_merchant("  Gammal Stor ")
        mem.skip_merchant("gammal stor")        # inte två gånger
        mem.set_review_seen("2026-11-16")
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(data["review"], {"skipped": ["gammal stor"], "seen": "2026-11-16"})


if __name__ == "__main__":
    unittest.main()
