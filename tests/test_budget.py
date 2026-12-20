"""
test_budget.py – Månadsbudgeten (skills/finance/budget.py) och stora okända köp (review.large_unknowns).

Använder ENBART påhittade köp.

Testar:
  TestStatus        – lagt per rad, övrigt, i fas/före/över, hyran kan inte ligga "före"
  TestExplain       – förklaringen: fler köp eller dyrare köp än vanligt
  TestReportBudget  – rapporten visar budgeten omräknad till periodens längd
  TestSummary       – chatten får bara budgetrader och totaler
  TestLargeUnknowns – stora okända köp, störst först, överhoppade döljs
  TestAnalysisStart – köp före ANALYS_FRAN räknas inte
"""

import unittest
from datetime import date, datetime
from decimal import Decimal

from skills.finance import budget, review
from skills.finance.reports import build_report

BUDGET = {"boende": 5000, "alkohol & uteliv": 1000, "övrigt": 1000}
TODAY = date(2026, 11, 15)   # halva månaden


def tx(day: str, amount: str, category: str, text: str = "K*NAGON BUTIK") -> dict:
    return {"date": datetime.fromisoformat(day), "description": text, "amount": Decimal(amount), "category": category}


class TestStatus(unittest.TestCase):
    def test_lines_and_other(self):
        txs = [tx("2026-11-01", "-5000", "boende"), tx("2026-11-03", "-300", "alkohol & uteliv"),
               tx("2026-11-04", "-200", "nöje"), tx("2026-11-05", "-900", "resor"),
               tx("2026-11-05", "-1000", "egen överföring")]
        s = budget.status(txs, BUDGET, TODAY, income=Decimal("13600"))
        lines = {l["category"]: l for l in s["lines"]}
        self.assertEqual(lines["övrigt"]["spent"], 200)            # nöje, inte resor eller överföring
        self.assertEqual(lines["boende"]["status"], "i fas")        # hyran dras en gång
        self.assertEqual(lines["alkohol & uteliv"]["status"], "i fas")
        self.assertEqual((s["spent"], s["limit"], s["surplus_if_kept"]), (5500, 7000, 6600))
        self.assertEqual(s["flexible_left"], 1500)                  # hyran räknas inte som pengar att handla för
        self.assertEqual(s["expected"], 5000 + 1000)                # dragen hyra + halva rörliga budgeten

    def test_ahead_and_over(self):
        s = budget.status([tx("2026-11-02", "-800", "alkohol & uteliv"), tx("2026-11-03", "-1200", "nöje")],
                          BUDGET, TODAY)
        lines = {l["category"]: l for l in s["lines"]}
        self.assertEqual(lines["alkohol & uteliv"]["status"], "före")
        self.assertEqual((lines["övrigt"]["status"], lines["övrigt"]["left"]), ("över", -200))


class TestExplain(unittest.TestCase):
    def test_more_purchases_than_usual(self):
        txs = [tx(f"2026-{m:02d}-10", "-100", "alkohol & uteliv") for m in (8, 9, 10) for _ in range(4)]
        txs += [tx("2026-11-0" + str(d), "-100", "alkohol & uteliv") for d in range(1, 9)]
        line = next(l for l in budget.status(txs, BUDGET, TODAY)["lines"] if l["category"] == "alkohol & uteliv")
        self.assertIn("fler köp", line["why"])
        self.assertNotIn("dyrare", line["why"])

    def test_more_expensive_than_usual(self):
        txs = [tx(f"2026-{m:02d}-10", "-100", "alkohol & uteliv") for m in (8, 9, 10) for _ in range(4)]
        txs += [tx("2026-11-02", "-400", "alkohol & uteliv"), tx("2026-11-04", "-400", "alkohol & uteliv")]
        line = next(l for l in budget.status(txs, BUDGET, TODAY)["lines"] if l["category"] == "alkohol & uteliv")
        self.assertIn("dyrare köp", line["why"])


class TestReportBudget(unittest.TestCase):
    def test_week_budget_is_scaled(self):
        r = build_report([tx("2026-11-10", "-300", "alkohol & uteliv")], "vecka", today=date(2026, 11, 16),
                         planned_income=lambda m: Decimal("0"), budget=BUDGET)
        row = r["categories"][0]
        self.assertEqual(row["budget"], round(1000 / 30.44 * 7))


class TestSummary(unittest.TestCase):
    def test_no_merchants(self):
        s = budget.status([tx("2026-11-02", "-1500", "alkohol & uteliv", "K*HEMLIGBAR")], BUDGET, TODAY)
        text = budget.summary_text(s)
        self.assertIn("alkohol & uteliv", text)
        self.assertNotIn("HEMLIGBAR", text)


class TestLargeUnknowns(unittest.TestCase):
    def test_biggest_first_and_skipped_hidden(self):
        txs = [tx("2025-05-01", "-450", "okänd"), tx("2025-05-02", "-2400", "okänd", "K*FLYG"),
               tx("2025-05-03", "-900", "okänd", "K*HOTELL"), tx("2025-05-04", "-3000", "shopping")]
        rows = review.large_unknowns(txs, set())
        self.assertEqual([r["text"] for r in rows], ["K*FLYG", "K*HOTELL"])
        self.assertEqual(review.large_unknowns(txs, {rows[0]["id"]})[0]["text"], "K*HOTELL")



class TestAnalysisStart(unittest.TestCase):
    def test_purchases_before_start_are_left_out(self):
        import os
        from unittest import mock
        from skills.finance import transactions
        txs = [tx("2025-09-01", "-100", "okänd"), tx("2025-07-31", "-100", "okänd")]
        with mock.patch.object(transactions, "_load_all", return_value=txs), \
             mock.patch.dict(os.environ, {"ANALYS_FRAN": "2025-08-01"}):
            self.assertEqual([t["date"].month for t in transactions.load_transactions()], [9])


if __name__ == "__main__":
    unittest.main()
