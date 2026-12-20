"""
test_savings_plan.py – Sparplanen (skills/finance/savings_plan.py).

Använder ENBART påhittade köp.

Testar:
  TestAdvice   – råden räknas fram ur köpen: kvällar ute, matbutiken, sparkcykel, shopping
  TestPlan     – valda mål följs upp under månaden; dolda råd visas inte som förslag
  TestBudget   – budgetraden för ett mål
  TestSummary  – chatten får bara mål och totaler, aldrig butiker
"""

import unittest
from datetime import date, datetime, timedelta
from decimal import Decimal

from skills.finance import savings_plan

TODAY = date(2026, 11, 15)


def tx(day: date, amount: str, category: str, text: str) -> dict:
    return {"date": datetime.combine(day, datetime.min.time()), "description": text,
            "amount": Decimal(amount), "category": category}


def history() -> list[dict]:
    txs = []
    for month in (8, 9, 10):
        for i in range(8):           # 8 kvällar ute à 250 kr
            txs.append(tx(date(2026, month, 1 + i * 3), "-250", "alkohol & uteliv", "K*HEMLIGBAR"))
        for i in range(20):          # 20 småköp i matbutiken
            txs.append(tx(date(2026, month, 1 + i), "-60", "mat hemma", "K*ICA NARA"))
        for i in range(9):           # 9 sparkcykelturer
            txs.append(tx(date(2026, month, 2 + i), "-40", "transport", "VOI TECHNOLOGY"))
        txs.append(tx(date(2026, month, 20), "-1500", "shopping", "K*KLADBUTIK"))
    return txs


class TestAdvice(unittest.TestCase):
    def setUp(self):
        self.advice = {a["id"]: a for a in savings_plan.build_advice(history(), TODAY)}

    def test_nights_out(self):
        a = self.advice["uteliv"]
        self.assertEqual((a["saving"], a["goal"]["limit"]), (250, 7))
        self.assertIn("8 dagar", a["facts"])

    def test_grocery_and_scooter(self):
        self.assertEqual(self.advice["matbutik"]["goal"]["measure"], "vandor")
        self.assertEqual(self.advice["sparkcykel"]["goal"]["limit"], 3)
        self.assertEqual(self.advice["sparkcykel"]["saving"], 240)   # 360 kr/mån, 2/3 av turerna

    def test_shopping_cap(self):
        self.assertEqual(self.advice["shopping"]["goal"], {"measure": "shopping_kr", "limit": 900})


class TestPlan(unittest.TestCase):
    def test_goal_progress_this_month(self):
        txs = history() + [tx(date(2026, 11, d), "-250", "alkohol & uteliv", "K*HEMLIGBAR") for d in (1, 2, 3, 4, 5, 6)]
        state = {"chosen": {"uteliv": {"title": "En kväll ute färre", "measure": "kvallar", "limit": 7,
                                       "saving": 250, "since": "2026-11-01"}}, "hidden": ["sparkcykel"]}
        p = savings_plan.plan(txs, state, TODAY)
        [g] = p["goals"]
        self.assertEqual((g["value"], g["status"]), (6, "före"))     # halva månaden, 6 av 7
        ids = [a["id"] for a in p["suggestions"]]
        self.assertNotIn("uteliv", ids)
        self.assertNotIn("sparkcykel", ids)
        self.assertEqual(p["saving"], 250)


class TestBudget(unittest.TestCase):
    def test_budget_line_lowered_by_saving(self):
        a = {a["id"]: a for a in savings_plan.build_advice(history(), TODAY)}
        self.assertEqual(savings_plan.budget_limit_for(a["uteliv"]), 1800)   # 2000 − 250, avrundat
        self.assertEqual(savings_plan.budget_limit_for(a["shopping"]), 900)

    def test_choosing_only_lowers_budget(self):
        import tempfile
        from pathlib import Path
        from memory.memory_manager import MemoryManager
        a = {a["id"]: a for a in savings_plan.build_advice(history(), TODAY)}
        with tempfile.TemporaryDirectory() as d:
            mem = MemoryManager(Path(d) / "profil.json")
            mem.data["budget"] = {"alkohol & uteliv": 1000, "shopping": 2000}
            mem.choose_savings_goal(a["uteliv"], "2026-11-15", 1800)
            mem.choose_savings_goal(a["shopping"], "2026-11-15", 900)
            self.assertEqual(mem.data["budget"], {"alkohol & uteliv": 1000, "shopping": 900})
            self.assertEqual(mem.data["savings_plan"]["chosen"]["uteliv"]["limit"], 7)


class TestSummary(unittest.TestCase):
    def test_no_merchants(self):
        p = savings_plan.plan(history(), {"chosen": {}, "hidden": []}, TODAY)
        text = savings_plan.summary_text(p)
        self.assertIn("Förslag", text)
        for secret in ("HEMLIGBAR", "ICA", "VOI", "KLADBUTIK"):
            self.assertNotIn(secret, text)


if __name__ == "__main__":
    unittest.main()
