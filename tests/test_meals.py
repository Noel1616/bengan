"""
test_meals.py – Tester för matcoachen (skills/food/meals.py).

Använder påhittade rätter och en matdagbok i en tillfällig mapp.
Kör från projektroten med:  python -m unittest discover tests -v
"""

import os
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from skills.food import meals

TODAY = date(2026, 11, 12)

CURRY = """---
namn: Kycklingcurry med ris
alias: curry, kycklingcurry
portioner: 4
kcal: 650   # per portion
protein: 42 g
kolhydrater: 70
fett: 18,5
---
Receptet här.
"""

GROT = """---
namn: Havregrynsgröt
kcal: 350
protein: 12
---
"""


class MealsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.vault = Path(self.tmp.name)
        (self.vault / "Mat").mkdir()
        (self.vault / "Mat" / "Curry.md").write_text(CURRY, encoding="utf-8")
        (self.vault / "Mat" / "Gröt.md").write_text(GROT, encoding="utf-8")
        (self.vault / "Mat" / "Utan kcal.md").write_text("---\nnamn: Trasig\n---\n", encoding="utf-8")
        self.log = self.vault / "mat.json"
        os.environ.pop("KCAL_MAL", None)
        os.environ.pop("PROTEIN_MAL", None)

    def test_move_entry(self):
        day = date(2026, 11, 25)
        meals.add_custom("Kexchoklad", 285, day, "frukost", path=self.log)
        entry = meals.load_log(self.log)[0]
        moved = meals.move_entry(entry["id"], "mellanmål", path=self.log)
        self.assertEqual((moved["maltid"], moved["datum"], moved["kcal"]), ("mellanmål", "2026-11-25", 285))
        self.assertEqual(meals.load_log(self.log)[0]["maltid"], "mellanmål")
        # Till en annan dag också
        meals.move_entry(entry["id"], "lunch", date(2026, 11, 26), path=self.log)
        self.assertEqual(meals.day_overview(date(2026, 11, 26), path=self.log)["totals"]["kcal"], 285)
        self.assertIsNone(meals.move_entry("finns-inte", "lunch", path=self.log))
        with self.assertRaises(ValueError):
            meals.move_entry(entry["id"], "nattamat", path=self.log)

    def test_categories(self):
        dishes = {d.name: d for d in meals.load_dishes(self.vault)}
        # Utan kategori: flera portioner/recept blir Rätter, annars Livsmedel
        self.assertEqual(dishes["Kycklingcurry med ris"].category, "Rätter")
        self.assertEqual(dishes["Havregrynsgröt"].category, "Livsmedel")
        # Flytta gröten till en ny, egen flik – receptet och siffrorna behålls
        grot = dishes["Havregrynsgröt"]
        meals.update_dish(grot, grot.name, {n: getattr(grot, n) for n in meals.NUTRIENTS}, grot.grams,
                          "  Frukost  ")
        again = {d.name: d for d in meals.load_dishes(self.vault)}
        self.assertEqual(again["Havregrynsgröt"].category, "Frukost")
        self.assertEqual(again["Havregrynsgröt"].body, grot.body)
        self.assertEqual(meals.categories(list(again.values())),
                         ["Rätter", "Frukost och mellanmål", "Livsmedel", "Frukost"])
        # Ändras inget annat behålls kategorin
        meals.update_dish(again["Havregrynsgröt"], "Gröt", {"kcal": 300}, None)
        self.assertEqual(meals.find_dish(meals.load_dishes(self.vault), "gröt").category, "Frukost")
        with self.assertRaises(ValueError):
            meals.update_dish(again["Kycklingcurry med ris"], "Kycklingcurry med ris", {"kcal": 500}, None, "x" * 31)

    def test_same_dish_again_becomes_one_row(self):
        dishes = meals.load_dishes(self.vault)
        grot = meals.find_dish(dishes, "gröt")
        grot.grams = 250
        for _ in range(3):
            meals.add_dish(grot, TODAY, "frukost", path=self.log, merge=True)
        log = meals.load_log(self.log)
        self.assertEqual(len(log), 1)
        self.assertEqual((log[0]["portioner"], log[0]["kcal"], log[0]["gram"]), (3, 1050, 750))
        # En annan måltid, eller utan merge (som från mobilen), blir en egen rad
        meals.add_dish(grot, TODAY, "mellanmål", path=self.log, merge=True)
        meals.add_dish(grot, TODAY, "frukost", path=self.log)
        self.assertEqual(len(meals.load_log(self.log)), 3)
        # En rad med ändrade siffror slås inte ihop: nästa går till den andra frukostraden
        meals.update_entry(log[0]["id"], {"kcal": 1000, "protein": 30, "kolhydrater": 0, "fett": 0}, path=self.log)
        meals.add_dish(grot, TODAY, "frukost", path=self.log, merge=True)
        frukost = [e for e in meals.load_log(self.log) if e["maltid"] == "frukost"]
        self.assertEqual(sorted(e["kcal"] for e in frukost), [700, 1000])

    def test_frequent(self):
        dishes = meals.load_dishes(self.vault)
        curry, grot = meals.find_dish(dishes, "curry"), meals.find_dish(dishes, "gröt")
        meals.add_dish(grot, TODAY, "frukost", days=1, path=self.log)
        meals.add_dish(grot, date(2026, 11, 10), "frukost", path=self.log)
        meals.add_dish(curry, date(2026, 11, 11), "lunch", days=5, path=self.log)   # bara 2 dagar har varit
        meals.add_dish(curry, date(2026, 9, 1), "lunch", path=self.log)             # för länge sedan
        meals.add_custom("Kebab", 900, TODAY, "middag", path=self.log)               # inte sparad
        self.assertEqual(meals.frequent(TODAY, path=self.log), ["havregrynsgröt", "kycklingcurry med ris"])

    def test_adjust_part_of_a_dish(self):
        curry = meals.find_dish(meals.load_dishes(self.vault), "curry")
        curry.grams = 400
        entry = meals.add_dish(curry, TODAY, "lunch", portions=2, path=self.log)[0]
        chicken = {"kcal": 110, "protein": 24, "kolhydrater": 0, "fett": 1.5}
        more = [{"nyckel": "kyckling", "namn": "kyckling", "gram": 50, "per100": chicken, "livsmedel": "Filé"}]
        e = meals.adjust_entry(entry["id"], more, path=self.log)
        self.assertEqual((e["kcal"], e["protein"], e["gram"]), (1300 + 110, 84 + 24, 900))
        # Ändras igen räknas det från rätten, inte från förra justeringen
        more[0]["gram"] = 100
        e = meals.adjust_entry(entry["id"], more, path=self.log)
        self.assertEqual((e["kcal"], e["gram"]), (1300 + 220, 1000))
        # − och + efteråt skalar allt, och tillbaka till receptet blir som förut
        e = meals.resize_entry(entry["id"], 1, path=self.log)
        self.assertEqual(e["kcal"], 760)
        e = meals.adjust_entry(entry["id"], [], path=self.log)
        self.assertEqual((e["kcal"], e["protein"], e["gram"]), (650, 42, 400))
        self.assertNotIn("justering", e)
        self.assertIsNone(meals.adjust_entry("finns-inte", [], path=self.log))

    def test_ingredients_and_food_items(self):
        (self.vault / "Mat" / "Filé.md").write_text(
            "---\nnamn: Garant Kycklinginnerfilé\nkcal: 253\nprotein: 55\ngram: 230\n---\n", encoding="utf-8")
        (self.vault / "Mat" / "Wok.md").write_text(
            "---\nnamn: Wok\nportioner: 1\nkcal: 600\n---\n## Ingredienser (1 portion)\n"
            "- 150 g kycklinginnerfilé\n- 80 g nudlar\n", encoding="utf-8")
        dishes = meals.load_dishes(self.vault)
        wok, filet = meals.find_dish(dishes, "wok"), meals.find_dish(dishes, "kycklinginnerfilé")
        self.assertTrue(meals.is_food_item(filet))
        self.assertFalse(meals.is_food_item(wok))
        self.assertEqual(meals.per_100g(filet)["kcal"], 110)
        self.assertEqual(meals.dish_ingredients(wok, dishes), [
            {"nyckel": "kycklinginnerfilé", "namn": "kycklinginnerfilé", "gram": 150, "livsmedel": "Filé.md"},
            {"nyckel": "nudlar", "namn": "nudlar", "gram": 80, "livsmedel": None}])

    def tearDown(self):
        self.tmp.cleanup()

    def test_parse_dish(self):
        d = meals.parse_dish(CURRY)
        self.assertEqual(d.name, "Kycklingcurry med ris")
        self.assertEqual((d.kcal, d.protein, d.fett, d.portions), (650, 42, 18.5, 4))
        self.assertEqual(d.aliases, ["curry", "kycklingcurry"])

    def test_dishes_without_kcal_are_skipped(self):
        names = [d.name for d in meals.load_dishes(self.vault)]
        self.assertEqual(names, ["Havregrynsgröt", "Kycklingcurry med ris"])

    def test_find_dish(self):
        dishes = meals.load_dishes(self.vault)
        self.assertEqual(meals.find_dish(dishes, "Curry").name, "Kycklingcurry med ris")
        self.assertEqual(meals.find_dish(dishes, "gröt").name, "Havregrynsgröt")
        self.assertIsNone(meals.find_dish(dishes, "pizza"))
        self.assertIsNone(meals.find_dish(dishes, ""))

    def test_meal_prep_for_three_days(self):
        curry = meals.find_dish(meals.load_dishes(self.vault), "curry")
        meals.add_dish(curry, TODAY, "lunch", days=3, path=self.log)
        week = meals.upcoming(TODAY, days=4, path=self.log)
        self.assertEqual([d["kcal"] for d in week], [650, 650, 650, 0])
        self.assertEqual(week[0]["names"], ["Kycklingcurry med ris"])

    def test_day_totals_and_goal(self):
        os.environ["KCAL_MAL"] = "2000"
        dishes = meals.load_dishes(self.vault)
        meals.add_dish(meals.find_dish(dishes, "gröt"), TODAY, "frukost", path=self.log)
        meals.add_dish(meals.find_dish(dishes, "curry"), TODAY, "lunch", portions=1.5, path=self.log)
        meals.add_custom("Kebab", 900, TODAY, "middag", protein=40, path=self.log)
        data = meals.day_overview(TODAY, TODAY, path=self.log)
        self.assertEqual(data["totals"]["kcal"], 350 + 975 + 900)
        self.assertEqual(data["left"], 2000 - 2225)
        self.assertEqual([m["name"] for m in data["meals"]], meals.MEALS)
        self.assertIn("Över: 225 kcal", meals.spoken_summary(TODAY, TODAY, path=self.log))

    def test_remove_entry(self):
        entry = meals.add_custom("Banan", 100, TODAY, "mellanmål", path=self.log)
        self.assertEqual(meals.remove_entry(entry["id"], path=self.log)["namn"], "Banan")
        self.assertIsNone(meals.remove_entry(entry["id"], path=self.log))
        self.assertEqual(meals.load_log(self.log), [])

    def test_unknown_meal_is_rejected(self):
        with self.assertRaises(ValueError):
            meals.add_custom("X", 100, TODAY, "brunch", path=self.log)

    def test_save_dish(self):
        text = "---\nnamn: Lax/potatis\nportioner: 2\nkcal: 720\nprotein: 38\n---"
        dish = meals.save_dish(text, self.vault)
        self.assertEqual(dish.path.name, "Laxpotatis.md")
        self.assertIn("Lax/potatis", [d.name for d in meals.load_dishes(self.vault)])
        with self.assertRaises(ValueError):
            meals.save_dish(text, self.vault)          # finns redan

    def test_save_dish_rejects_bad_blocks(self):
        for text in ["namn: X\nkcal: 100", "---\nkcal: 100\n---", "---\nnamn: X\n---",
                     "---\nnamn: X\nkcal: 65000\n---"]:
            with self.assertRaises(ValueError, msg=text):
                meals.save_dish(text, self.vault)


    # --- Vikt, ändra, ta bort och ändra mängd ---

    def test_grams_in_old_names(self):
        (self.vault / "Mat" / "Kvarg 300 g.md").write_text(
            "---\nnamn: Garant Kvarg 300 g\nportioner: 1\nkcal: 180\n---\n", encoding="utf-8")
        d = meals.find_by_id("Kvarg 300 g.md", self.vault)
        self.assertEqual((d.name, d.grams), ("Garant Kvarg", 300))
        # En rätt med flera portioner behåller namnet som det är
        self.assertIsNone(meals.find_by_id("Curry.md", self.vault).grams)

    def test_resize_by_grams(self):
        kvarg = meals.from_per_100g("Kvarg", {"kcal": 60, "protein": 10}, 300)
        entry = meals.add_dish(kvarg, TODAY, "mellanmål", path=self.log)[0]
        self.assertEqual((entry["gram"], entry["kcal"]), (300, 180))
        new = meals.resize_entry(entry["id"], 200 / 300, path=self.log)   # 200 g i stället
        self.assertEqual((new["gram"], new["kcal"], new["protein"]), (200, 120, 20))
        self.assertIsNone(meals.resize_entry("finns-inte", 1, path=self.log))
        with self.assertRaises(ValueError):
            meals.resize_entry(entry["id"], 0, path=self.log)

    def test_update_dish_keeps_recipe_and_alias(self):
        curry = meals.find_by_id("Curry.md", self.vault)
        new = meals.update_dish(curry, "Curry  med ris", {"kcal": 600, "protein": 45}, 450)
        self.assertEqual((new.name, new.kcal, new.grams, new.portions), ("Curry med ris", 600, 450, 4))
        text = (self.vault / "Mat" / "Curry.md").read_text(encoding="utf-8")
        self.assertIn("alias: curry, kycklingcurry", text)
        self.assertIn("Receptet här.", text)
        with self.assertRaises(ValueError):          # namnet finns redan
            meals.update_dish(new, "Havregrynsgröt", {"kcal": 300}, None)
        with self.assertRaises(ValueError):          # orimliga kalorier
            meals.update_dish(new, "Curry", {"kcal": 0}, None)

    def test_delete_dish_goes_to_trash(self):
        home = self.vault / "hem"
        (home / ".Trash").mkdir(parents=True)
        with mock.patch.object(Path, "home", return_value=home):
            meals.delete_dish(meals.find_by_id("Gröt.md", self.vault))
            meals.save_dish(GROT, self.vault)                        # samma namn igen
            meals.delete_dish(meals.find_by_id("Havregrynsgröt.md", self.vault))
        self.assertEqual(sorted(p.name for p in (home / ".Trash").iterdir()),
                         ["Gröt.md", "Havregrynsgröt.md"])
        self.assertIsNone(meals.find_by_id("Gröt.md", self.vault))

    def test_update_entry_nutrients(self):
        e = meals.add_estimate("Ägg", {"kcal": 70, "protein": 6}, TODAY, "frukost", "text", "medel",
                               path=self.log)
        new = meals.update_entry(e["id"], {"kcal": 80, "protein": 7.5, "kolhydrater": 0, "fett": 5},
                                 path=self.log)
        self.assertEqual((new["kcal"], new["protein"], new["andrad"]), (80, 7.5, True))
        self.assertIsNone(meals.update_entry("finns-inte", {}, path=self.log))
        for bad in [{"kcal": 0, "protein": 1, "kolhydrater": 0, "fett": 0},
                    {"kcal": 80, "protein": -1, "kolhydrater": 0, "fett": 0},
                    {"kcal": 80, "protein": "mycket", "kolhydrater": 0, "fett": 0}]:
            with self.assertRaises(ValueError):
                meals.update_entry(e["id"], bad, path=self.log)

    def test_save_dish_rejects_same_name_as_existing(self):
        with self.assertRaises(ValueError):
            meals.save_dish("---\nnamn: havregrynsgröt\nkcal: 300\n---", self.vault)


if __name__ == "__main__":
    unittest.main()
