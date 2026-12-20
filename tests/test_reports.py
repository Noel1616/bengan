"""
test_reports.py – Dags-, vecko- och månadsrapporten (skills/finance/reports.py).

Använder ENBART påhittade köp.

Testar:
  TestPeriod       – vilken dag, vecka och månad som visas, och bakåt
  TestBuildReport  – utgift per kategori, returer, egna överföringar, inkomst, "vanligt"
  TestDay          – dagar utan bokförda köp hoppas över
  TestSummary      – chatten får bara totaler, aldrig butiker
  TestPurchases    – köpen syns per kategori, och ett enskilt köp kan få en annan kategori
"""

import unittest
from datetime import date, datetime, timedelta
from decimal import Decimal

from skills.finance.categorizer import OWN_TRANSFER
from skills.finance.reports import build_report, period, summary_text

TODAY = date(2026, 11, 16)   # en måndag


def tx(day: str, amount: str, category: str, text: str = "K*NAGON BUTIK") -> dict:
    return {"date": datetime.fromisoformat(day), "description": text,
            "amount": Decimal(amount), "category": category}


def no_plan(month: str) -> Decimal:
    return Decimal("0")


class TestPeriod(unittest.TestCase):
    def test_week_is_last_full_week(self):
        start, end, label = period("vecka", 0, TODAY)
        self.assertEqual((start, end), (date(2026, 11, 9), date(2026, 11, 15)))
        self.assertIn("vecka 46", label)
        self.assertEqual(period("vecka", 1, TODAY)[0], date(2026, 11, 2))

    def test_month_is_last_full_month(self):
        self.assertEqual(period("manad", 0, TODAY)[:2], (date(2026, 10, 1), date(2026, 10, 31)))
        self.assertEqual(period("manad", 10, TODAY)[2], "december 2025")
        self.assertEqual(period("manad", 0, date(2026, 3, 5))[:2], (date(2026, 2, 1), date(2026, 2, 28)))


class TestBuildReport(unittest.TestCase):
    def setUp(self):
        self.txs = [
            tx("2026-11-10", "-300", "mat ute"),
            tx("2026-11-11", "-200", "mat ute"),
            tx("2026-11-12", "50", "mat ute", "K*RETUR"),       # retur minskar kategorin
            tx("2026-11-12", "-1000", OWN_TRANSFER),             # räknas inte
            tx("2026-11-13", "500", "inkomst", "LON"),
        ]
        # 90 dagar före veckan: 90 kr mat ute om dagen = 630 kr per vecka
        start = date(2026, 11, 9)
        for i in range(1, 91):
            self.txs.append(tx((start - timedelta(days=i)).isoformat(), "-90", "mat ute"))

    def test_week_totals_and_usual(self):
        r = build_report(self.txs, "vecka", today=TODAY, planned_income=no_plan)
        self.assertEqual(r["out"], 450)
        self.assertEqual(r["in"], 500)
        self.assertEqual(r["count"], 4)
        row = r["categories"][0]
        self.assertEqual((row["category"], row["amount"], row["usual"], row["diff"]), ("mat ute", 450, 630, -180))

    def test_month_adds_planned_income(self):
        r = build_report(self.txs, "manad", offset=0, today=date(2026, 12, 3),
                         planned_income=lambda m: Decimal("13592") if m == "2026-11" else Decimal("0"))
        self.assertEqual(r["in"], 500 + 13592)

    def test_no_usual_without_history(self):
        r = build_report(self.txs[:5], "vecka", today=TODAY, planned_income=no_plan)
        self.assertIsNone(r["usual_out"])
        self.assertIsNone(r["categories"][0]["usual"])


class TestDay(unittest.TestCase):
    def test_skips_days_without_bookings(self):
        txs = [tx("2026-11-13", "-100", "mat ute"), tx("2026-11-12", "-40", "transport")]
        r = build_report(txs, "dag", today=TODAY, planned_income=no_plan)   # lör/sön har inga köp
        self.assertEqual((r["start"], r["out"]), ("2026-11-13", 100))
        r = build_report(txs, "dag", offset=1, today=TODAY, planned_income=no_plan)
        self.assertEqual((r["start"], r["out"]), ("2026-11-12", 40))

    def test_today_is_not_included(self):
        txs = [tx("2026-11-16", "-999", "mat ute"), tx("2026-11-13", "-100", "mat ute")]
        self.assertEqual(build_report(txs, "dag", today=TODAY, planned_income=no_plan)["out"], 100)


class TestSummary(unittest.TestCase):
    def test_only_totals_never_merchants(self):
        txs = [tx("2026-11-10", "-249", "mat ute", "K*HEMLIGBUTIK"), tx("2026-11-11", "-12", "nöje", "K*ANNAN")]
        text = summary_text(build_report(txs, "vecka", today=TODAY, planned_income=no_plan))
        self.assertIn("ut 261 kr", text)
        self.assertIn("mat ute 249 kr", text)
        for secret in ("HEMLIGBUTIK", "ANNAN", "2026-11-10"):
            self.assertNotIn(secret, text)


class TestPurchases(unittest.TestCase):
    def test_purchases_listed_under_category(self):
        txs = [tx("2026-11-10", "-433.88", "mat hemma", "HEMKOP LINKO"), tx("2026-11-11", "-12", "nöje", "K*ANNAN")]
        r = build_report(txs, "vecka", today=TODAY, planned_income=no_plan)
        food = next(c for c in r["categories"] if c["category"] == "mat hemma")
        self.assertEqual([(p["text"], p["amount"], p["merchant"]) for p in food["purchases"]],
                         [("HEMKOP LINKO", -433.88, "HEMKOP LINKO")])
        self.assertEqual(food["purchases"][0]["id"], "2026-11-10|-433.88|HEMKOP LINKO|0")

    def test_override_changes_only_that_purchase(self):
        from unittest import mock
        from skills.finance import categorizer
        txs = [{"date": datetime(2026, 11, 10), "description": "HEMKOP LINKO", "amount": Decimal("-433.880")},
               {"date": datetime(2026, 11, 11), "description": "HEMKOP LINKO", "amount": Decimal("-86.24")}]
        with mock.patch.object(categorizer, "load_overrides", return_value={"2026-11-10|-433.88|HEMKOP LINKO|0": "nöje"}), \
             mock.patch.object(categorizer, "load_learned_rules", return_value={}):
            cats = [t["category"] for t in categorizer.categorize_all(txs)]
        self.assertEqual(cats[0], "nöje")
        self.assertNotEqual(cats[1], "nöje")

    def test_identical_purchases_get_different_ids(self):
        from skills.finance.categorizer import purchase_ids
        t = {"date": datetime(2026, 11, 10), "description": "K*KAFFE", "amount": Decimal("-35")}
        self.assertEqual(purchase_ids([t, t]), ["2026-11-10|-35.00|K*KAFFE|0", "2026-11-10|-35.00|K*KAFFE|1"])


if __name__ == "__main__":
    unittest.main()
