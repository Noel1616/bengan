"""
test_drinks.py – Tester för dryckerna från widgeten (skills/food/drinks.py).

Använder en tillfällig matdagbok och påhittade filer, som från widgeten på iPhonen.
Kör från projektroten med:  python -m unittest discover tests -v
"""

import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

from skills.food import drinks


class ParseTest(unittest.TestCase):
    def test_codes(self):
        self.assertEqual(drinks.parse_code("öl50"), "öl50")
        self.assertEqual(drinks.parse_code("dryck shot 2026-11-27 23.14.05"), "shot")
        self.assertEqual(drinks.parse_code("ol33"), "öl33")          # utan prickar
        self.assertEqual(drinks.parse_code("dryck angra"), "ångra")
        self.assertIsNone(drinks.parse_code("en kexchoklad"))
        self.assertEqual(drinks.parse_code("dryck o\u0308l40"), "öl40")   # filnamn från iCloud

    def test_time_in_name(self):
        p = Path("dryck öl50 2026-11-27 23.14.05.txt")
        self.assertEqual(drinks.file_time(p), datetime(2026, 11, 27, 23, 14, 5))

    def test_after_midnight_is_evening_before(self):
        self.assertEqual(drinks.evening_of(datetime(2026, 11, 28, 1, 30)), date(2026, 11, 27))
        self.assertEqual(drinks.evening_of(datetime(2026, 11, 28, 5, 0)), date(2026, 11, 28))
        self.assertEqual(drinks.evening_of(datetime(2026, 11, 27, 22, 0)), date(2026, 11, 27))


class FolderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.inbox = self.dir / "Dryck"
        self.inbox.mkdir()
        self.log = self.dir / "mat.json"

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name: str, text: str = "") -> None:
        (self.inbox / name).write_text(text, encoding="utf-8")

    def test_drinks_are_added_and_moved(self):
        self.write("dryck öl50 2026-11-27 22.10.00.txt", "öl50")
        self.write("dryck shot 2026-11-28 01.30.00.txt", "shot")
        result = drinks.process_folder(self.inbox, self.log)
        self.assertEqual(result, {"tillagda": 2, "angrade": 0})
        rows = drinks.drinks_on(date(2026, 11, 27), self.log)
        self.assertEqual(sorted(r["namn"] for r in rows), ["Shot 4 cl", "Öl 50 cl"])
        self.assertTrue(all(r["maltid"] == "mellanmål" and r["dryck"] for r in rows))
        self.assertEqual(sum(r["kcal"] for r in rows), 215 + 95)
        self.assertEqual(len(list((self.inbox / "Inlagda").iterdir())), 2)

    def test_undo_removes_latest_drink(self):
        self.write("dryck öl50 2026-11-27 22.10.00.txt", "öl50")
        self.write("dryck vin 2026-11-27 23.00.00.txt", "vin")
        self.write("dryck ångra 2026-11-27 23.01.00.txt", "ångra")
        result = drinks.process_folder(self.inbox, self.log)
        self.assertEqual(result, {"tillagda": 2, "angrade": 1})
        rows = drinks.drinks_on(date(2026, 11, 27), self.log)
        self.assertEqual([r["namn"] for r in rows], ["Öl 50 cl"])

    def test_undo_without_drinks_does_nothing(self):
        self.write("dryck ångra 2026-11-27 23.01.00.txt", "ångra")
        self.assertEqual(drinks.process_folder(self.inbox, self.log), {"tillagda": 0, "angrade": 0})

    def test_files_from_shortcuts_move_to_main_folder(self):
        other = self.dir / "Shortcuts"
        other.mkdir()
        (other / "dryck shot 2026-11-27 23.00.00.txt").write_text("shot", encoding="utf-8")
        drinks.process_folder(other, self.log, done_to=self.inbox)
        self.assertEqual(len(list((self.inbox / "Inlagda").iterdir())), 1)
        self.assertFalse((other / "Inlagda").exists())

    def test_start_file_adds_nothing(self):
        self.write("dryck start 2026-11-27 20.00.00.txt", "start")
        self.assertEqual(drinks.process_folder(self.inbox, self.log), {"tillagda": 0, "angrade": 0})
        self.assertEqual(len(list((self.inbox / "Inlagda").iterdir())), 1)

    def test_unknown_file_goes_to_failed(self):
        self.write("något 2026-11-27 23.01.00.txt", "hej")
        drinks.process_folder(self.inbox, self.log)
        self.assertTrue((self.inbox / "Kunde inte läsas").is_dir())


class ReceiveTest(unittest.TestCase):
    """Claude-widgeten skickar direkt (POST /api/dryck)."""
    NOW = datetime(2026, 11, 28, 1, 45)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.log = Path(self.tmp.name) / "mat.json"
        self.seen = Path(self.tmp.name) / "mottagna.json"

    def send(self, *events):
        return drinks.receive({"handelser": list(events)}, self.NOW, self.log, self.seen)

    def event(self, event_id, code, when=datetime(2026, 11, 28, 1, 30), **extra):
        return {"id": event_id, "kod": code, "tid": when.timestamp() * 1000, **extra}

    def names(self):
        return [e["namn"] for e in drinks.drinks_on(date(2026, 11, 27), self.log)]

    def test_resent_drink_counts_once(self):
        beer = self.event("aaaaaaaa", "öl50")
        self.assertEqual(self.send(beer)["tillagda"], 1)
        self.assertEqual(self.send(beer, self.event("bbbbbbbb", "shot"))["tillagda"], 1)
        self.assertEqual(sorted(self.names()), ["Shot 4 cl", "Öl 50 cl"])

    def test_undo_takes_the_right_drink_and_it_stays_gone(self):
        beer, shot = self.event("aaaaaaaa", "öl50"), self.event("bbbbbbbb", "shot")
        self.send(beer, shot)
        self.assertEqual(self.send(self.event("cccccccc", "ångra", galler="aaaaaaaa"))["angrade"], 1)
        self.send(beer)
        self.assertEqual(self.names(), ["Shot 4 cl"])

    def test_undo_before_the_drink_arrives(self):
        self.send(self.event("cccccccc", "ångra", galler="aaaaaaaa"))
        self.send(self.event("aaaaaaaa", "öl50"))
        self.assertEqual(self.names(), [])

    def test_test_event_saves_nothing(self):
        self.assertEqual(self.send(self.event("aaaaaaaa", "test")),
                         {"mottagna": 1, "tillagda": 0, "angrade": 0})
        self.assertFalse(self.log.exists() or self.seen.exists())

    def test_one_bad_event_stops_the_whole_batch(self):
        good = self.event("aaaaaaaa", "öl50")
        for bad in (self.event("bbbbbbbb", "saft"), self.event("x", "shot"), "hej",
                    self.event("bbbbbbbb", "ångra"), self.event("bbbbbbbb", ["shot"]),
                    self.event("bbbbbbbb", "shot", datetime(2026, 11, 1)),
                    self.event("bbbbbbbb", "shot", datetime(2026, 11, 29)),
                    {"id": "bbbbbbbb", "kod": "shot", "tid": float("nan")}):
            with self.assertRaises(ValueError):
                self.send(good, bad)
        self.assertFalse(self.log.exists())
        for payload in ([], {}, {"handelser": []}, None):
            with self.assertRaises(ValueError):
                drinks.receive(payload, self.NOW, self.log, self.seen)


if __name__ == "__main__":
    unittest.main()
