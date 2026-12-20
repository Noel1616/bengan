"""
test_inbox.py – Tester för mat från mobilen (skills/food/inbox.py).

Gemini byts ut mot en påhittad funktion, så inget skickas ut på nätet.
Kör från projektroten med:  python -m unittest discover tests -v
"""

import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from skills.food import inbox, meals


def fake_estimate(item, dishes=None):
    """Låtsas-Gemini: svarar utifrån texten, och på bilder med en kebab."""
    if item.image:
        return {"namn": "Kebabtallrik", "kcal": 950, "protein": 45, "kolhydrater": 90,
                "fett": 42, "sakerhet": "låg"}
    if "nätfel" in item.text:
        raise ConnectionError("inget nät")
    if "fel" in item.text:
        return {"namn": "Konstigt", "kcal": 99999, "protein": 0, "kolhydrater": 0, "fett": 0}
    return {"namn": "Kexchoklad", "kcal": 285, "protein": 4, "kolhydrater": 33,
            "fett": 15, "sakerhet": "hög"}


class InboxTest(unittest.TestCase):
    def setUp(self):
        # Testerna ska inte skriva i den riktiga loggen
        from unittest import mock
        patcher = mock.patch.object(inbox, "log_event")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name) / "Inkorg"
        self.dir.mkdir()
        self.log = Path(self.tmp.name) / "mat.json"

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, content=b""):
        p = self.dir / name
        p.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
        return p

    def run_inbox(self, estimate=fake_estimate):
        return inbox.process_inbox(self.dir, estimate=estimate, log_path=self.log, vault=self.vault)

    @property
    def vault(self):
        """Ett påhittat Obsidian-valv med en sparad kvarg på 300 g."""
        v = Path(self.tmp.name) / "valv"
        if not v.exists():
            (v / "Mat").mkdir(parents=True)
            (v / "Mat" / "Kvarg.md").write_text(
                "---\nnamn: Garant Hallon Kvarg\nportioner: 1\nkcal: 180\nprotein: 29\n"
                "kolhydrater: 13\nfett: 1\ngram: 300\n---\n", encoding="utf-8")
        return v

    def test_several_things_and_saved_dish(self):
        seen = {}

        def split(item, dishes):
            seen["dishes"] = [d.name for d in dishes]
            thing = {"sakerhet": "medel", "portioner": 0}
            return {"saker": [
                {**thing, "text": "kvarg", "namn": "Kvarg", "ratt": "garant hallon kvarg", "gram": 150,
                 "kcal": 90, "protein": 15, "kolhydrater": 6, "fett": 0},
                {**thing, "text": "levainbröd", "namn": "Levainbröd", "ratt": "", "gram": 40,
                 "kcal": 100, "protein": 4, "kolhydrater": 19, "fett": 1},
                {**thing, "text": "ägg", "namn": "Ägg", "ratt": "Finns inte", "gram": 0,
                 "kcal": 70, "protein": 6, "kolhydrater": 0, "fett": 5},
                {**thing, "text": "konstigt", "namn": "X", "ratt": "", "gram": 0,
                 "kcal": 99999, "protein": 0, "kolhydrater": 0, "fett": 0},
            ]}

        self.write("mat 2026-11-15 08.00.00.txt", "kvarg levainbröd och ägg")
        added = self.run_inbox(split)
        self.assertEqual(seen["dishes"], ["Garant Hallon Kvarg"])
        self.assertEqual([e["namn"] for e in added], ["Garant Hallon Kvarg", "Levainbröd", "Ägg"])
        kvarg, bread, egg = added
        # Kvargen tas från den sparade rätten: 150 av 300 g = en halv portion
        self.assertEqual((kvarg["gram"], kvarg["kcal"], kvarg["protein"]), (150, 90, 14.5))
        self.assertTrue(kvarg["fran_mobilen"])
        self.assertNotIn("uppskattad", kvarg)
        self.assertEqual(kvarg["notering"], "kvarg")
        # Resten är uppskattningar, med vikt om den finns
        self.assertTrue(bread["uppskattad"] and egg["uppskattad"])
        self.assertEqual((bread.get("gram"), egg.get("gram")), (40, None))
        self.assertTrue(all(e["maltid"] == "frukost" for e in added))

    def test_meal_and_time_from_name(self):
        p = self.write("mat 2026-11-15 15.04.12.txt", "en kexchoklad")
        self.assertEqual(inbox.logged_at(p), datetime(2026, 11, 15, 15, 4))
        self.assertEqual([inbox.meal_for(datetime(2026, 1, 1, h)) for h in (7, 12, 15, 19, 23)],
                         ["frukost", "lunch", "mellanmål", "middag", "mellanmål"])

    def test_text_is_added_and_moved(self):
        self.write("mat 2026-11-15 15.04.12.txt", "en kexchoklad")
        added = self.run_inbox()
        self.assertEqual(len(added), 1)
        e = added[0]
        self.assertEqual((e["namn"], e["kcal"], e["datum"], e["maltid"]),
                         ("Kexchoklad", 285, "2026-11-15", "mellanmål"))
        self.assertTrue(e["uppskattad"])
        self.assertEqual((e["kalla"], e["sakerhet"], e["notering"]), ("text", "hög", "en kexchoklad"))
        self.assertTrue((self.dir / "Inlagda" / "mat 2026-11-15 15.04.12.txt").exists())
        self.assertEqual(self.run_inbox(), [])          # inget läggs in två gånger

    def test_image_with_caption_is_one_meal(self):
        self.write("mat 2026-11-15 19.30.00.jpg", b"\xff\xd8bild")
        self.write("mat 2026-11-15 19.30.00.txt", "kebab på stan")
        added = self.run_inbox()
        self.assertEqual([(e["namn"], e["kalla"], e["maltid"]) for e in added],
                         [("Kebabtallrik", "bild", "middag")])
        self.assertEqual(len(list((self.dir / "Inlagda").iterdir())), 2)

    def test_bad_answers_are_set_aside(self):
        self.write("mat 2026-11-15 12.00.00.txt", "något fel")
        self.write("mat 2026-11-15 12.01.00.pdf", b"%PDF")
        self.assertEqual(self.run_inbox(), [])
        failed = sorted(p.name for p in (self.dir / "Kunde inte läsas").iterdir())
        self.assertEqual(failed, ["mat 2026-11-15 12.00.00.txt", "mat 2026-11-15 12.01.00.pdf"])
        self.assertEqual(meals.load_log(self.log), [])

    def test_network_error_keeps_file_for_later(self):
        self.write("mat 2026-11-15 12.00.00.txt", "nätfel")
        self.assertEqual(self.run_inbox(), [])
        self.assertTrue((self.dir / "mat 2026-11-15 12.00.00.txt").exists())

    def test_check_estimate(self):
        ok = inbox.check_estimate({"namn": " Kex\nchoklad ", "kcal": "285", "protein": 4,
                                   "kolhydrater": 33, "fett": 15, "sakerhet": "okänd"})
        self.assertEqual((ok["namn"], ok["kcal"], ok["sakerhet"]), ("Kex choklad", 285, "låg"))
        for bad in [{"namn": "", "kcal": 100}, {"namn": "X", "kcal": 0, "protein": 0, "kolhydrater": 0, "fett": 0},
                    {"namn": "X", "kcal": 100, "protein": -1, "kolhydrater": 0, "fett": 0}]:
            with self.assertRaises(ValueError):
                inbox.check_estimate(bad)




class ReceiveTest(unittest.TestCase):
    """Det genvägarna skickar direkt (POST /api/inkorg/<typ>, inbox.receive)."""

    vault = InboxTest.vault

    def setUp(self):
        InboxTest.setUp(self)
        self.addCleanup(self.tmp.cleanup)
        from unittest import mock
        patcher = mock.patch.object(inbox, "LOCAL_INBOX", self.dir)
        patcher.start()
        self.addCleanup(patcher.stop)

    def receive(self, kind, body, content_type="text/plain", estimate=fake_estimate):
        return inbox.receive(kind, body, content_type, now=datetime(2026, 12, 14, 12, 5),
                             estimate=estimate, log_path=self.log, vault=self.vault)

    def test_text_is_added_and_answered(self):
        self.assertEqual(self.receive("mat", "en kexchoklad".encode()),
                         "Inlagt: Kexchoklad, 285 kcal (uppskattat)")
        self.assertTrue((self.dir / inbox.DONE_DIR / "mat 2026-12-14 12.05.00.txt").exists())

    def test_json_text_like_the_shortcut(self):
        reply = self.receive("mat", b'{"text": "en kexchoklad"}', "application/json; charset=utf-8")
        self.assertTrue(reply.startswith("Inlagt: Kexchoklad"))

    def test_image(self):
        self.assertTrue(self.receive("mat", b"\xff\xd8bild", "image/jpeg").startswith("Inlagt: Kebabtallrik"))
        self.assertTrue((self.dir / inbox.DONE_DIR / "mat 2026-12-14 12.05.00.jpg").exists())

    def test_image_without_type_is_recognized(self):
        reply = self.receive("mat", b"\xff\xd8\xffbild", "application/octet-stream")
        self.assertTrue(reply.startswith("Inlagt: Kebabtallrik"))
        with self.assertRaises(ValueError):
            self.receive("mat", b"\x00\xff\xfe binary", "application/octet-stream")

    def test_gemini_down_keeps_it_for_later(self):
        reply = self.receive("mat", "nätfel".encode())
        self.assertIn("strax", reply)
        self.assertTrue((self.dir / "mat 2026-12-14 12.05.00.txt").exists())

    def test_two_at_the_same_second_both_kept(self):
        self.receive("mat", "nätfel".encode())
        self.receive("mat", "nätfel".encode())
        self.assertEqual(len(list(self.dir.glob("mat 2026-12-14 12.05.00*.txt"))), 2)

    def test_bad_input(self):
        for kind, body, ctype in [("mat", b"", "text/plain"), ("mat", b"x", "image/gif"),
                                  ("vikt", b"x", "image/jpeg"), ("okand", b"x", "text/plain"),
                                  ("vikt", "inget som går att läsa".encode(), "text/plain")]:
            with self.assertRaises(ValueError, msg=(kind, ctype)):
                self.receive(kind, body, ctype)

    def test_weight_and_sleep_without_ai(self):
        from unittest import mock
        from skills.food import sleep, weight
        with mock.patch.object(weight, "add_samples", return_value=2) as add_w, \
             mock.patch.object(sleep, "add_samples", return_value=0):
            self.assertEqual(self.receive("vikt", "2026-12-14 07:10 | vikt | 78,4\n".encode()), "2 nya")
            self.assertEqual(self.receive("somn", b""), "Inget nytt")
        self.assertEqual(add_w.call_args.args[0][0]["varde"], 78.4)


if __name__ == "__main__":
    unittest.main()
