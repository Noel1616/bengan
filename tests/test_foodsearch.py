"""
test_foodsearch.py – Tester för livsmedelssökningen (skills/food/foodsearch.py) och
uträkningen från värden per 100 g. Använder ett påhittat svar, så inget skickas ut på nätet.
Kör från projektroten med:  python -m unittest discover tests -v
"""

import tempfile
import unittest
from pathlib import Path

from skills.food import foodsearch, meals

ANSWER = {"products": [
    {"product_name": "Naturell Kvarg", "brands": "Garant,Axfood", "quantity": "500 g",
     "nutriments": {"energy-kcal_100g": 60, "proteins_100g": 10, "carbohydrates_100g": 4, "fat_100g": 0.3}},
    {"product_name": "Naturell  Kvarg", "brands": "Garant",                       # dubblett
     "nutriments": {"energy-kcal_100g": 60, "proteins_100g": 10}},
    {"product_name": "Utan kalorier", "brands": "X", "nutriments": {}},           # hoppas över
    {"product_name": "", "nutriments": {"energy-kcal_100g": 100}},                # inget namn
    {"product_name": "Proteinbar", "brands": "", "nutriments": {"energy-kcal_100g": "350"}},
]}


class FoodSearchTest(unittest.TestCase):
    def test_parse_products(self):
        hits = foodsearch.parse_products(ANSWER)
        self.assertEqual([h["name"] for h in hits], ["Naturell Kvarg", "Proteinbar"])
        self.assertEqual(hits[0]["brand"], "Garant")
        self.assertEqual((hits[0]["kcal"], hits[0]["protein"], hits[0]["fett"]), (60, 10, 0.3))
        self.assertEqual(hits[1]["protein"], 0)

    def test_parse_backup_answer(self):
        """Den nyare sökningen svarar med "hits" och märken som en lista."""
        hits = foodsearch.parse_products({"hits": [
            {"product_name": "Kvarg naturell", "brands": ["Lindahls"], "quantity": "900g",
             "nutriments": {"energy-kcal_100g": 65, "proteins_100g": 11}}]})
        self.assertEqual((hits[0]["brand"], hits[0]["kcal"]), ("Lindahls", 65))

    def test_display_name(self):
        self.assertEqual(foodsearch.display_name({"name": "Naturell Kvarg", "brand": "Garant"}),
                         "Garant Naturell Kvarg")
        self.assertEqual(foodsearch.display_name({"name": "Garant Kvarg", "brand": "Garant"}),
                         "Garant Kvarg")

    def test_from_per_100g(self):
        dish = meals.from_per_100g("Kvarg 250 g", {"kcal": 60, "protein": 10, "kolhydrater": 4, "fett": 0.3}, 250)
        self.assertEqual((dish.kcal, dish.protein, dish.kolhydrater, dish.fett), (150, 25, 10, 0.8))

    def test_dish_block_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            block = meals.dish_block("Garant\nKvarg 250 g", 1, {"kcal": 150, "protein": 25})
            dish = meals.save_dish(block, Path(tmp))
            # Vikten sist i namnet blir rättens vikt
            self.assertEqual((dish.name, dish.grams, dish.kcal, dish.protein), ("Garant Kvarg", 250, 150, 25))


if __name__ == "__main__":
    unittest.main()
