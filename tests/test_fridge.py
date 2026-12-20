"""
test_fridge.py – Enhetstester för kylen (skills/food/fridge.py).

Inget läses från riktiga filer: kylen och matdagboken är påhittade.
Kör från projektroten med:  python -m unittest discover tests -v
"""

import unittest
from datetime import date, datetime

from skills.food import fridge as f

TODAY = date(2026, 12, 14)


def empty() -> dict:
    return {"varor": [], "kvitton": [], "kopplingar": {}, "avdrag": {}, "start": "2026-12-01"}


def receipt(day: str, *items) -> dict:
    return {"datum": day + "T18:06", "butik": "Hemköp", "varor": list(items)}


def entry(eid: str, name: str, day: str = "2026-12-14", gram: float | None = None, portions: float = 1) -> dict:
    e = {"id": eid, "datum": day, "maltid": "lunch", "namn": name, "portioner": portions}
    if gram:
        e["gram"] = gram
    return e


class TestEstimates(unittest.TestCase):
    def test_amount_from_the_receipt(self):
        self.assertEqual(f.amount({"namn": "KVARG 900G NAT 0,2%", "antal": 2}), (1800, "g"))
        self.assertEqual(f.amount({"namn": "MELLANMJÖLK ESL 1,5L", "antal": 1}), (1500, "g"))
        self.assertEqual(f.amount({"namn": "SENAP SÖTSTARK500G", "antal": 1}), (500, "g"))
        self.assertEqual(f.amount({"namn": "LÖK RÖD", "kg": 0.15}), (150, "g"))
        self.assertEqual(f.amount({"namn": "AVOKADO", "antal": 3}), (3, "st"))

    def test_shelf_life_most_specific_first(self):
        self.assertEqual(f.shelf_days("MELLANMJÖLK ESL 1,5L"), 14)
        self.assertEqual(f.shelf_days("MELLANMJÖLK 1L"), 7)
        self.assertEqual(f.shelf_days("KYCKLINGBURGARE 440G"), 3)
        self.assertEqual(f.shelf_days("RISGRÖT 500G"), 14)
        self.assertEqual(f.shelf_days("JASMINRIS 2KG"), 365)
        self.assertEqual(f.shelf_days("NÅGOT HELT OKÄNT"), f.DEFAULT_DAYS)
        self.assertEqual(f.shelf_days("COLESLAW"), 4)            # inte mjölk (ESL)
        self.assertEqual(f.shelf_days("FROST FLAKES 500G"), 365)  # inte ost
        self.assertEqual(f.shelf_days("PRÄSTOST 700G"), 30)
        self.assertEqual(f.shelf_days("MONSTER ULTRA 50CL"), 120)
        self.assertEqual(f.shelf_days("ÄGG 12P"), 28)

    def test_suggestions(self):
        dishes = ["Garant Naturell Kvarg 250 g", "Kycklingcurry", "Havregrynsgröt"]
        self.assertEqual(f.suggest("KVARG 900G NAT 0,2%", dishes)[0], "Garant Naturell Kvarg 250 g")


class TestImport(unittest.TestCase):
    def test_new_receipts_once_and_not_too_old(self):
        state = empty()
        receipts = {"a": receipt("2026-12-12", {"namn": "KYCKLINGBURGARE 440G", "antal": 1}),
                    "gammal": receipt("2026-11-26", {"namn": "KVARG 900G NAT 0,2%", "antal": 1})}
        self.assertEqual(f.import_receipts(state, receipts, TODAY), 1)
        self.assertEqual(f.import_receipts(state, receipts, TODAY), 0)
        item = state["varor"][0]
        self.assertEqual((item["namn"], item["mangd"], item["enhet"]), ("Kycklingburgare 440g", 440, "g"))
        self.assertEqual(item["basta_fore"], "2026-12-15")
        self.assertTrue(item["uppskattat"])

    def test_link_is_remembered_for_the_next_purchase(self):
        state = empty()
        f.import_receipts(state, {"a": receipt("2026-12-12", {"namn": "KVARG 900G NAT 0,2%", "antal": 1})}, TODAY)
        f.update(state, state["varor"][0]["id"], dish="Garant Kvarg")
        f.import_receipts(state, {"b": receipt("2026-12-13", {"namn": "KVARG 900G NAT 0,2%", "antal": 1})}, TODAY)
        self.assertEqual(state["varor"][1]["ratt"], "Garant Kvarg")


class TestDeduct(unittest.TestCase):
    def setUp(self):
        self.state = empty()
        a = f.new_item("Kvarg", 900, "g", date(2026, 12, 10), date(2026, 12, 20), dish="Garant Kvarg")
        b = f.new_item("Kvarg", 900, "g", date(2026, 12, 12), date(2026, 12, 25), dish="Garant Kvarg")
        self.state["varor"] = [b, a]
        self.a, self.b = a, b

    def test_takes_from_what_expires_first_and_gives_back(self):
        log = [entry("e1", "Garant Kvarg", gram=300)]
        self.assertTrue(f.sync_with_log(self.state, log, TODAY))
        self.assertEqual((self.a["mangd"], self.b["mangd"]), (600, 900))
        self.assertFalse(f.sync_with_log(self.state, log, TODAY))    # inget dras två gånger
        log[0]["gram"] = 200                                          # ändrad mängd
        f.sync_with_log(self.state, log, TODAY)
        self.assertEqual(self.a["mangd"], 700)
        f.sync_with_log(self.state, [], TODAY)                        # raden borttagen
        self.assertEqual(self.a["mangd"], 900)
        self.assertEqual(self.state["avdrag"], {})

    def test_overflows_to_the_next_and_marks_finished(self):
        f.sync_with_log(self.state, [entry("e1", "garant kvarg", gram=1000)], TODAY)
        self.assertEqual((self.a["mangd"], self.a["status"]), (0, "slut"))
        self.assertEqual(self.b["mangd"], 800)
        f.sync_with_log(self.state, [], TODAY)
        self.assertEqual((self.a["mangd"], self.a["status"]), (900, "kylen"))

    def test_ignores_future_old_and_unlinked(self):
        log = [entry("framtid", "Garant Kvarg", day="2026-12-16", gram=300),
               entry("fore_kopet", "Garant Kvarg", day="2026-12-09", gram=300),
               entry("annat", "Kycklingcurry", gram=300)]
        self.assertFalse(f.sync_with_log(self.state, log, TODAY))

    def test_part_of_a_dish_uses_amount_per_portion(self):
        burger = f.new_item("Kycklingburgare", 440, "g", date(2026, 12, 12), dish="Burgare med bacon och coleslaw")
        burger["per_portion"] = 110
        self.state["varor"].append(burger)
        f.sync_with_log(self.state, [entry("e1", "Burgare med bacon och coleslaw", gram=450, portions=2)], TODAY)
        self.assertEqual(burger["mangd"], 220)

    def test_pieces_use_portions(self):
        egg = f.new_item("Ägg", 12, "st", date(2026, 12, 12), dish="Ägg")
        self.state["varor"].append(egg)
        f.sync_with_log(self.state, [entry("e1", "Ägg", portions=3)], TODAY)
        self.assertEqual(egg["mangd"], 9)


RECIPE = """## Ingredienser (2 portioner)
- 150 g ris (okokt)
- 200 g naturell kvarg
- 2 dl mellanmjölk
- ½ gullök
- 1 msk olja
- Salt och peppar

## Gör så här
1. Koka 150 g ris."""


class TestRecipe(unittest.TestCase):
    def setUp(self):
        self.state = empty()
        self.state["recept_start"] = "2026-12-01"
        self.rice = f.new_item("Jasminris 2kg", 2000, "g", date(2026, 12, 10), date(2027, 12, 10))
        self.quark = f.new_item("Kvarg 900g nat 0,2%", 900, "g", date(2026, 12, 10), date(2026, 12, 20))
        self.milk = f.new_item("Mellanmjölk esl 1,5l", 1500, "g", date(2026, 12, 10), date(2026, 12, 24))
        self.state["varor"] = [self.rice, self.quark, self.milk]
        self.recipes = {"kycklingcurry": f.recipe_ingredients(RECIPE, 2)}

    def test_reads_the_ingredients_per_portion(self):
        self.assertEqual(f.recipe_ingredients(RECIPE, 2),
                         [("ris", 75), ("kvarg naturell", 100), ("mellanmjölk", 100)])
        per = "## Ingredienser (9 portioner)\n- Ris, 75 g okokt per portion\n- 720 g pasta (80 g per portion)"
        self.assertEqual(f.recipe_ingredients(per, 9), [("ris", 75), ("pasta", 80)])

    def test_matching_words(self):
        items = [self.rice, self.quark, f.new_item("Kvarg hallon 0,2% 500g", 500, "g", TODAY),
                 f.new_item("Lök röd", 150, "g", TODAY), f.new_item("Tomat runda", 150, "g", TODAY)]
        self.assertEqual(f._matching("ris", items), [self.rice])                 # Jasminris
        self.assertEqual(f._matching("kvarg naturell", items), [self.quark])     # "nat"
        self.assertEqual(f._matching("hallonkvarg", items)[0]["namn"], "Kvarg hallon 0,2% 500g")
        self.assertEqual(f._matching("gul lök", items), [])                      # inte rödlök
        self.assertEqual(f._matching("linser röda", items), [])
        self.assertEqual(f._matching("finkrossade tomater", items), [])          # inte färska

    def test_eating_the_dish_takes_the_ingredients_and_gives_back(self):
        log = [{**entry("e1", "Kycklingcurry", gram=900, portions=2), "ratt": True}]
        self.assertTrue(f.sync_with_log(self.state, log, TODAY, self.recipes))
        self.assertEqual((self.rice["mangd"], self.quark["mangd"], self.milk["mangd"]), (1850, 700, 1300))
        self.assertFalse(f.sync_with_log(self.state, log, TODAY, self.recipes))
        log[0]["portioner"] = 1
        f.sync_with_log(self.state, log, TODAY, self.recipes)
        self.assertEqual(self.rice["mangd"], 1925)
        f.sync_with_log(self.state, [], TODAY, self.recipes)
        self.assertEqual((self.rice["mangd"], self.quark["mangd"]), (2000, 900))
        self.assertEqual(self.state["avdrag"], {})

    def test_not_before_it_was_turned_on_and_not_linked_items(self):
        self.state["recept_start"] = "2026-12-14"
        self.quark["ratt"] = "Garant Kvarg"          # kopplad vara: dras bara av för sin rätt
        log = [{**entry("gammal", "Kycklingcurry", day="2026-12-13"), "ratt": True},
               {**entry("ny", "Kycklingcurry"), "ratt": True}]
        f.sync_with_log(self.state, log, TODAY, self.recipes)
        self.assertEqual((self.rice["mangd"], self.quark["mangd"]), (1925, 900))

    def test_labels_for_the_page(self):
        lines = f.recipe_lines("- 75 g ris (okokt), knappt 1 dl\n- 1 skiva 38 g Östras vörtbröd\n", 1)
        self.assertEqual([(label, grams) for _, label, grams in lines], [("ris", 75), ("Östras vörtbröd", 38)])

    def test_adjusted_ingredient_and_extra_are_taken_too(self):
        # Mer ris (+25 g per portion) och en extra kycklingfilé som är kopplad till livsmedlet
        chicken = f.new_item("Kycklinginnerfile 1kg", 1000, "g", date(2026, 12, 10), date(2026, 12, 18))
        chicken["ratt"] = "Garant Kycklinginnerfilé"
        self.state["varor"].append(chicken)
        log = [{**entry("e1", "Kycklingcurry", portions=2), "ratt": True, "justering": [
            {"nyckel": "ris", "gram": 25, "livsmedel": "Jasminris"},
            {"nyckel": "garant kycklinginnerfilé", "gram": 100, "livsmedel": "Garant Kycklinginnerfilé"}]}]
        f.sync_with_log(self.state, log, TODAY, self.recipes)
        self.assertEqual((self.rice["mangd"], chicken["mangd"]), (2000 - 200, 800))
        log[0]["justering"] = []                       # tillbaka till receptet
        f.sync_with_log(self.state, log, TODAY, self.recipes)
        self.assertEqual((self.rice["mangd"], chicken["mangd"]), (1850, 1000))


class TestExpire(unittest.TestCase):
    def test_expired_then_removed_after_a_week(self):
        state = empty()
        item = f.new_item("Tomat", 1, "st", date(2026, 12, 8), date(2026, 12, 13))
        state["varor"].append(item)
        self.assertTrue(f.expire(state, TODAY))
        self.assertEqual(item["status"], "gatt_ut")
        self.assertFalse(f.expire(state, date(2026, 12, 21)))
        self.assertTrue(f.expire(state, date(2026, 12, 22)))
        self.assertEqual(state["varor"], [])

    def test_keep_gives_two_more_days(self):
        state = empty()
        item = f.new_item("Tomat", 1, "st", date(2026, 12, 8), date(2026, 12, 13))
        state["varor"].append(item)
        f.expire(state, TODAY)
        f.set_status(state, item["id"], "behall", TODAY)
        self.assertEqual((item["status"], item["basta_fore"]), ("kylen", "2026-12-16"))

    def test_notice_once_after_nine(self):
        state = empty()
        state["varor"] = [f.new_item("Kyckling", 440, "g", TODAY, date(2026, 12, 15)),
                          f.new_item("Tomat", 1, "st", TODAY, date(2026, 12, 15)),
                          f.new_item("Ris", 2000, "g", TODAY, date(2027, 6, 1))]
        self.assertIsNone(f.morning_notice(state, datetime(2026, 12, 14, 8, 30)))
        self.assertEqual(f.morning_notice(state, datetime(2026, 12, 14, 9, 5)), "Går ut imorgon: Kyckling och Tomat.")
        state["notis_dag"] = "2026-12-14"
        self.assertIsNone(f.morning_notice(state, datetime(2026, 12, 14, 12, 0)))


class TestPlaces(unittest.TestCase):
    def test_guessed_place(self):
        self.assertEqual(f.guess_place("KVARG 900G NAT 0,2%"), "kyl")
        self.assertEqual(f.guess_place("JASMINRIS 2KG"), "skafferi")
        self.assertEqual(f.guess_place("FROST FLAKES 500G"), "skafferi")
        self.assertEqual(f.guess_place("FRYST SPENAT 450G"), "frys")
        self.assertEqual(f.guess_place("SMÖR 500G"), "kyl")

    def test_freeze_and_thaw(self):
        state = empty()
        meat = f.new_item("Salsicciafärs", 500, "g", date(2026, 12, 12))
        bread = f.new_item("Vörtbröd 700g", 700, "g", date(2026, 12, 12))
        state["varor"] = [meat, bread]
        self.assertEqual(meat["plats"], "kyl")
        f.move(state, meat["id"], "frys", TODAY)
        self.assertEqual((meat["plats"], meat["basta_fore"]), ("frys", "2027-03-14"))
        f.move(state, meat["id"], "kyl", date(2027, 1, 10))
        self.assertEqual(meat["basta_fore"], "2027-01-12")      # tinat kött: två dagar
        f.move(state, bread["id"], "frys", TODAY)
        f.move(state, bread["id"], "kyl", date(2027, 1, 10))
        self.assertEqual(bread["basta_fore"], "2027-01-14")     # bröd: sin vanliga tid, högst fyra dagar
        with self.assertRaises(ValueError):
            f.move(state, bread["id"], "källaren", TODAY)

    def test_moving_to_the_pantry_keeps_the_date(self):
        state = empty()
        item = f.new_item("Senap", 1, "st", date(2026, 12, 12))
        state["varor"] = [item]
        before = item["basta_fore"]
        f.move(state, item["id"], "skafferi", TODAY)
        self.assertEqual((item["plats"], item["basta_fore"]), ("skafferi", before))


class TestApi(unittest.TestCase):
    def test_add_and_bad_input(self):
        import tempfile
        from pathlib import Path
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(f, "DATA_FILE", Path(tmp) / "kyl.json"):
            item = f.api("ny", {"namn": "Ägg", "mangd": "12", "enhet": "st"}, TODAY)
            self.assertEqual(item["basta_fore"], "2027-01-11")
            with self.assertRaises(ValueError):
                f.api("ny", {"namn": "", "mangd": 1, "enhet": "st"}, TODAY)
            with self.assertRaises(ValueError):
                f.api("andra", {"id": item["id"], "basta_fore": "inte ett datum"}, TODAY)
            with self.assertRaises(LookupError):
                f.api("slut", {"id": "finns-inte"}, TODAY)
            f.api("slut", {"id": item["id"]}, TODAY)
            self.assertEqual(f.load()["varor"][0]["status"], "slut")


if __name__ == "__main__":
    unittest.main()
