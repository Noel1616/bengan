"""
test_trips.py – Resor (skills/finance/trips.py och resorna i categorize_all och prognosen).

Använder ENBART påhittade köp och resor.

Testar:
  TestCategorize  – köp under resan blir "resor", utom hyra; flyttade köp och egna val
  TestOverview    – kostnad hittills, uppdelning, status och sparbehov
  TestForecast    – det som är kvar av budgeten ligger i prognosen, utan att räknas två gånger
  TestSummary     – chatten får bara namn, datum och totaler
  TestSuggestions – förslag på gamla resor: engångsbutiker, inlagda och bortvalda
"""

import unittest
from datetime import date, datetime, timedelta
from decimal import Decimal
from unittest import mock

from skills.finance import categorizer, trips
from skills.finance.forecast import build_forecast

TRIP = {"id": "t1", "name": "Barcelona", "start": "2026-11-06", "end": "2026-11-09", "budget": 5000}


def tx(day: str, amount: str, text: str) -> dict:
    return {"date": datetime.fromisoformat(day), "description": text, "amount": Decimal(amount), "balance": None}


def categorize(txs, trip_list=(TRIP,), moved=None, overrides=None):
    with mock.patch.object(trips, "load_trips", return_value=list(trip_list)), \
         mock.patch.object(trips, "load_trip_purchases", return_value=moved or {}), \
         mock.patch.object(categorizer, "load_overrides", return_value=overrides or {}), \
         mock.patch.object(categorizer, "load_learned_rules", return_value={}):
        return categorizer.categorize_all(txs)


class TestCategorize(unittest.TestCase):
    def test_purchases_during_trip_become_trip(self):
        cats = categorize([tx("2026-11-07", "-300", "K*ICA NARA"), tx("2026-11-10", "-200", "K*ICA NARA")])
        self.assertEqual((cats[0]["category"], cats[0]["trip"], cats[0]["trip_category"]), ("resor", "t1", "mat hemma"))
        self.assertNotEqual(cats[1]["category"], "resor")      # dagen efter hemkomsten

    def test_rent_during_trip_is_not_trip(self):
        cats = categorize([tx("2026-11-07", "-5000", "HYRA STUDENTBOSTÄDER")])
        self.assertEqual(cats[0]["category"], categorizer.categorize("HYRA STUDENTBOSTÄDER",
                                                                     categorizer.load_keywords(), {}))
        self.assertNotIn("trip", cats[0])

    def test_flight_bought_before_can_be_moved(self):
        t = tx("2026-09-01", "-1800", "K*FLYGBOLAG")
        pid = categorizer.purchase_ids([t])[0]
        cats = categorize([t], moved={pid: "t1"})
        self.assertEqual((cats[0]["category"], cats[0]["trip"]), ("resor", "t1"))

    def test_own_choice_wins_over_trip(self):
        t = tx("2026-11-07", "-300", "K*ICA NARA")
        pid = categorizer.purchase_ids([t])[0]
        cats = categorize([t], overrides={pid: "mat hemma"})
        self.assertEqual(cats[0]["category"], "mat hemma")
        self.assertNotIn("trip", cats[0])


class TestOverview(unittest.TestCase):
    def test_spent_split_and_finished(self):
        cats = categorize([tx("2026-11-07", "-300", "K*ICA NARA"), tx("2026-11-08", "-450", "K*RESTAURANG X"),
                           tx("2026-11-08", "50", "K*ICA NARA")])   # retur minskar resan
        [t] = trips.overview(cats, [TRIP], date(2026, 11, 19))
        self.assertEqual((t["status"], t["spent"], t["left"], t["days"]), ("klar", 700, 4300, 4))
        self.assertEqual(len(t["purchases"]), 3)

    def test_upcoming_trip_needs_saving_per_month(self):
        future = {**TRIP, "start": "2027-03-12", "end": "2027-03-18", "budget": 8000}
        t = categorize([tx("2026-11-15", "-2000", "K*FLYGBOLAG")], [future],
                       moved={categorizer.purchase_ids([tx("2026-11-15", "-2000", "K*FLYGBOLAG")])[0]: "t1"})
        [o] = trips.overview(t, [future], date(2026, 11, 19))
        # 6000 kvar, sparas nov, dec, jan, feb = 4 månader
        self.assertEqual((o["status"], o["left"], o["months_to_save"], o["per_month"]), ("kommande", 6000, 4, 1500))
        self.assertEqual(o["label"], "12–18 mar")

    def test_nearby_purchases_before_trip(self):
        cats = categorize([tx("2026-09-20", "-2400", "K*FLYG"), tx("2026-11-07", "-300", "K*ICA NARA"),
                           tx("2026-10-01", "-50", "K*KAFFE"), tx("2026-06-01", "-900", "K*GAMMALT")])
        [o] = trips.overview(cats, [TRIP], date(2026, 11, 19))
        self.assertEqual([p["text"] for p in o["nearby"]], ["K*FLYG"])   # inte små, gamla eller redan i resan

    def test_over_budget(self):
        small = {**TRIP, "budget": 500}
        [o] = trips.overview(categorize([tx("2026-11-07", "-800", "K*ICA NARA")], [small]), [small], date(2026, 11, 19))
        self.assertEqual((o["over"], o["left"]), (300, 0))


class TestForecast(unittest.TestCase):
    PLAN = {"csn": {"default_monthly": 10000, "months_without_payout": [6, 7, 8], "payouts": {}}}

    def test_remaining_budget_in_start_month_only_once(self):
        future = {**TRIP, "start": "2027-01-10", "end": "2027-01-15", "budget": 6000}
        flight = tx("2026-11-15", "-2000", "K*FLYGBOLAG")
        moved = {categorizer.purchase_ids([flight])[0]: "t1"}
        txs = categorize([flight, tx("2026-11-01", "-4000", "HYRA")], [future], moved=moved)
        f = build_forecast(txs, {"trips": [future]}, self.PLAN)
        january = next(m for m in f["months"] if m["month"] == "2027-01")
        self.assertEqual(january["planned"], 4000)            # 6000 budget − 2000 redan köpt
        self.assertEqual(f["trips"][0]["per_month"], 2000)    # nov + dec


class TestSummary(unittest.TestCase):
    def test_only_names_and_totals(self):
        cats = categorize([tx("2026-11-07", "-300", "K*HEMLIGBUTIK")])
        text = trips.summary_text(trips.overview(cats, [TRIP], date(2026, 11, 19)))
        self.assertIn("Barcelona", text)
        self.assertIn("hittills 300 kr", text)
        self.assertNotIn("HEMLIGBUTIK", text)

    def test_no_trips(self):
        self.assertIn("Inga resor", trips.summary_text([]))



class TestSuggestions(unittest.TestCase):
    def history(self):
        txs = []
        for i in range(30):   # vardag hemma: samma butiker hela tiden
            day = date(2026, 3, 1) + timedelta(days=i * 3)
            txs += [tx(day.isoformat(), "-100", "K*ICA NARA"), tx(day.isoformat(), "-40", "K*CAFE HEMMA")]
        for i, name in enumerate(["K*TAPAS A", "K*METRO B", "K*MUSEUM C", "K*BAR D", "K*HOTELL E", "K*TAPAS F"]):
            txs.append(tx(f"2026-04-{10 + i // 2:02d}", "-200", name))   # 10–12 april bortrest
        return categorize(txs, trip_list=())

    def test_finds_days_with_one_off_shops(self):
        [s] = trips.suggestions(self.history(), [], [])
        self.assertEqual((s["start"], s["end"], s["odd"]), ("2026-04-10", "2026-04-12", 6))

    def test_hides_dismissed_and_existing(self):
        cats = self.history()
        self.assertEqual(trips.suggestions(cats, [], ["2026-04-10|2026-04-12"]), [])
        self.assertEqual(trips.suggestions(cats, [{**TRIP, "start": "2026-04-09", "end": "2026-04-11"}], []), [])


if __name__ == "__main__":
    unittest.main()
