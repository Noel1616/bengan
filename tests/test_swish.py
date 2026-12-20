"""
test_swish.py – Swish-kontakterna på ekonomisidan (skills/finance/swish.py).

Använder ENBART påhittade nummer.

Testar:
  TestContactsOverview – nummer utan namn först, sparade kontakter sist och märkta
"""

import unittest
from datetime import datetime
from decimal import Decimal
from unittest import mock

from skills.finance import swish


def tx(number: str, amount: str, day: str = "2026-11-10") -> dict:
    return {"date": datetime.fromisoformat(day), "description": number, "amount": Decimal(amount)}


class TestContactsOverview(unittest.TestCase):
    def setUp(self):
        self.txs = [tx("46700000001", "-100")] * 5 + [tx("46700000002", "-50")] * 2 + [tx("46700000003", "200")]

    def test_saved_contacts_come_last(self):
        saved = {"46700000001": {"name": "Kompis", "category": ""}}
        with mock.patch.object(swish, "load_contacts", return_value=saved):
            rows = swish.contacts_overview(self.txs)
        self.assertEqual([r["number"] for r in rows], ["46700000002", "46700000003", "46700000001"])
        self.assertEqual([r["saved"] for r in rows], [False, False, True])
        self.assertEqual(rows[-1]["name"], "Kompis")

    def test_limit_only_applies_to_unsaved(self):
        saved = {"46700000001": {"name": "Kompis", "category": ""}}
        with mock.patch.object(swish, "load_contacts", return_value=saved):
            rows = swish.contacts_overview(self.txs, limit=1)
        self.assertEqual([r["number"] for r in rows], ["46700000002", "46700000001"])


if __name__ == "__main__":
    unittest.main()
