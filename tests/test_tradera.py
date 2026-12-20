import tempfile
import unittest
from pathlib import Path
from unittest import mock

from skills.tradera import api, salja, utkast

CATEGORIES = [{"id": 1, "name": "Kläder", "childCategories": [
    {"id": 10, "name": "Herr", "childCategories": [
        {"id": 101, "name": "Tröjor", "childCategories": []},
        {"id": 102, "name": "Jackor", "childCategories": []}]}]}]
DEFS = [{"id": 7, "name": "Skick", "minNumberOfValues": 1,
         "possibleTermValues": ["Oanvänt", "Mycket gott skick", "Gott skick"]},
        {"id": 8, "name": "Storlek", "minNumberOfValues": 1, "possibleTermValues": ["S", "M", "L"]},
        {"id": 9, "name": "Färg", "minNumberOfValues": 0, "possibleTermValues": ["Grå"]}]
SHIPPING = {"productsPerWeightSpan": [
    {"weight": 1, "products": [{"id": 55, "shippingProviderId": 12, "shippingProvider": "PostNord",
                                "name": "Ombud", "price": 69, "toCountry": "SE"}]},
    {"weight": 0.25, "products": [{"id": 56, "shippingProviderId": 12, "shippingProvider": "PostNord",
                                   "name": "Brev", "price": 39, "toCountry": "SE"}]}]}


class FakeTradera:
    def __init__(self):
        self.calls = []
        self.result_code = 1
        self.transactions = []

    def categories(self):
        return CATEGORIES

    def attribute_definitions(self, cid):
        return DEFS

    def search(self, q):
        return {"items": [{"categoryId": 101}, {"categoryId": 101}, {"categoryId": 102}, {"categoryId": 1}]}

    def price_suggestion(self, q, cid):
        return {"low": 150, "high": 400, "suggested": 248, "currency": "SEK"}

    def shipping_options(self):
        return SHIPPING

    def create_item(self, body):
        self.calls.append(("create", body))
        return {"requestId": 900, "itemId": 12345}

    def add_image(self, rid, path):
        self.calls.append(("image", rid, path.name))

    def commit(self, rid):
        self.calls.append(("commit", rid))

    def request_results(self, ids):
        return [{"requestId": 900, "resultCode": self.result_code, "message": "Fel kategori"}]

    def seller_transactions(self, since):
        return self.transactions


def fake_gemini(images, conditions):
    return {"titel": "Nike hoodie grå", "beskrivning": "Fin hoodie.", "sokord": "nike hoodie",
            "skick": "mycket gott skick", "saknas": ["storlek"]}


class TestUtkast(unittest.TestCase):
    def test_slutkategorier(self):
        self.assertEqual(api.leaf_paths(CATEGORIES), {101: "Kläder › Herr › Tröjor", 102: "Kläder › Herr › Jackor"})

    def test_vanligaste_kategorin_forst(self):
        cats = utkast.guess_categories(FakeTradera().search("x"), api.leaf_paths(CATEGORIES))
        self.assertEqual([c["id"] for c in cats], [101, 102])    # 1 är ingen slutkategori

    def test_skick_bara_bland_traderas_alternativ(self):
        self.assertEqual(utkast.pick_condition("mycket gott skick", DEFS[0]["possibleTermValues"]), "Mycket gott skick")
        self.assertIsNone(utkast.pick_condition("Nyskick", DEFS[0]["possibleTermValues"]))

    def test_obligatoriska_egenskaper_utom_skick(self):
        self.assertEqual([e["namn"] for e in utkast.required_attributes(DEFS)], ["Storlek"])


class TestSalja(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        for p in [mock.patch.object(salja, "STATE_FILE", root / "tradera.json"),
                  mock.patch.object(salja, "IMAGE_DIR", root / "bilder"),
                  mock.patch.object(salja, "log_event"),
                  mock.patch.object(salja, "_notify")]:
            p.start()
            self.addCleanup(p.stop)
        self.t = FakeTradera()

    def tearDown(self):
        self.tmp.cleanup()

    def draft(self):
        return salja.new_draft([(b"\xff\xd8bild", ".jpg"), (b"\xff\xd8bild2", ".jpg")], self.t, fake_gemini)

    def test_utkast_far_kategori_skick_och_pris(self):
        d = self.draft()
        self.assertEqual(d["kategori"], 101)
        self.assertEqual(d["skick"], "Mycket gott skick")
        self.assertEqual(d["pris"], 250)                      # 248 avrundat till 5 kr
        self.assertEqual(d["status"], "utkast")
        self.assertEqual(self.t.calls, [])                   # inget skickat till Tradera

    def test_kan_inte_laggas_upp_med_luckor(self):
        d = self.draft()
        with self.assertRaises(ValueError) as e:
            salja.publish(d["id"], self.t, wait=lambda s: None)
        self.assertIn("storlek", str(e.exception))
        self.assertIn("frakt", str(e.exception))
        self.assertEqual(self.t.calls, [])

    def ready(self):
        d = self.draft()
        frakt = salja.shipping_choices(0.5, self.t)[0]
        self.assertEqual(frakt["kostnad"], 69)               # brevet klarar bara 0,25 kg
        salja.update_draft(d["id"], {"frakt": frakt, "egenskapsval": {"8": "M"}})
        return d

    def test_lagg_upp_bilder_fore_commit(self):
        d = self.ready()
        text = salja.publish(d["id"], self.t, wait=lambda s: None)
        self.assertIn("ligger ute", text)
        kinds = [c[0] for c in self.t.calls]
        self.assertEqual(kinds, ["create", "image", "image", "commit"])
        body = self.t.calls[0][1]
        self.assertEqual(body["itemType"], 3)
        self.assertEqual(body["buyItNowPrice"], 250)
        self.assertEqual(body["attributeValues"]["terms"], [{"id": 7, "values": ["Mycket gott skick"]},
                                                           {"id": 8, "values": ["M"]}])
        self.assertFalse(body.get("autoCommit"))
        with self.assertRaises(ValueError):                  # kan inte läggas upp två gånger
            salja.publish(d["id"], self.t, wait=lambda s: None)

    def test_auktion_med_kopnu(self):
        d = self.ready()
        salja.update_draft(d["id"], {"typ": "auktion", "pris": 100, "kopnu_pris": 300, "dagar": 7})
        body = salja.listing_body(salja.get_draft(salja.load_state(), d["id"]))
        self.assertEqual((body["itemType"], body["startPrice"], body["buyItNowPrice"], body["duration"]), (1, 100, 300, 7))

    def test_nekad_blir_utkast_igen(self):
        d = self.ready()
        self.t.result_code = 4
        text = salja.publish(d["id"], self.t, wait=lambda s: None)
        self.assertIn("Fel kategori", text)
        self.assertEqual(salja.get_draft(salja.load_state(), d["id"])["status"], "utkast")

    def test_sald_ger_en_notis_utan_kopare(self):
        d = self.ready()
        salja.publish(d["id"], self.t, wait=lambda s: None)
        self.t.transactions = [{"id": 1, "amount": 250, "buyer": {"firstName": "Anna", "alias": "anna1"},
                                "item": {"title": "Nike hoodie grå", "ownReferences": [f"bengan-{d['id']}"]}}]
        with mock.patch.object(api, "token_expiry", return_value=None):
            self.assertEqual(salja.check(self.t, notify=False), ["Såld: Nike hoodie grå 250 kr"])
            self.assertEqual(salja.check(self.t, notify=False), [])       # samma försäljning igen: inget nytt
        self.assertEqual(salja.get_draft(salja.load_state(), d["id"])["status"], "sald")
        self.assertNotIn("Anna", salja.STATE_FILE.read_text())

    def test_bild_bara_fran_utkastet(self):
        d = self.draft()
        self.assertIsNotNone(salja.image_path(d["id"], "1.jpg"))
        self.assertIsNone(salja.image_path(d["id"], "../../tradera.json"))

    def test_upplagd_kan_inte_tas_bort_har(self):
        d = self.ready()
        salja.publish(d["id"], self.t, wait=lambda s: None)
        with self.assertRaises(ValueError):
            salja.delete_draft(d["id"])


if __name__ == "__main__":
    unittest.main()
