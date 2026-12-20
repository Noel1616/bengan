"""
Tester för core/nycklar.py: nyckelfilen som används på Linux-servern.
Testerna pekar BENGAN_NYCKLAR på en tillfällig fil, så att den riktiga Nyckelringen aldrig rörs.
"""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import nycklar


class TestKeyFile(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "bengan" / "nycklar.json"
        self.env = mock.patch.dict(os.environ, {"BENGAN_NYCKLAR": str(self.path)})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.dir.cleanup()

    def test_save_read_delete(self):
        self.assertIsNone(nycklar.read("Bengan bank", "session"))
        nycklar.save("Bengan bank", "session", "abc")
        nycklar.save("Bengan push", "vapid", "pem")
        self.assertEqual(nycklar.read("Bengan bank", "session"), "abc")
        nycklar.delete("Bengan bank", "session")
        nycklar.delete("Bengan bank", "session")          # finns inte längre: inget fel
        self.assertIsNone(nycklar.read("Bengan bank", "session"))
        self.assertEqual(json.loads(self.path.read_text()), {"Bengan push": {"vapid": "pem"}})

    def test_only_owner_can_read(self):
        nycklar.save("Bengan", nycklar.GEMINI, "hemlig")
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.path.parent.stat().st_mode & 0o777, 0o700)

    def test_refuses_file_others_can_read(self):
        nycklar.save("Bengan", nycklar.GEMINI, "hemlig")
        os.chmod(self.path, 0o644)
        with self.assertRaises(PermissionError):
            nycklar.read("Bengan", nycklar.GEMINI)

    def test_gemini_key_falls_back_to_environment(self):
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "fran-miljon"}):
            self.assertEqual(nycklar.gemini_key(), "fran-miljon")
            nycklar.save_gemini_key("  fran-filen \n")
            self.assertEqual(nycklar.gemini_key(), "fran-filen")

    def test_export_import_only_known_names(self):
        nycklar.save("Bengan bank", "lagringsnyckel", "k1")
        nycklar.save("Bengan TimeEdit", "session", "{}")
        exported = nycklar.export_all()
        self.assertEqual(exported, {"Bengan bank": {"lagringsnyckel": "k1"}, "Bengan TimeEdit": {"session": "{}"}})

        self.path.unlink()
        exported["Bengan bank"]["okand"] = "x"              # okända namn och tjänster tas inte emot
        exported["Någon annan"] = {"session": "y"}
        self.assertEqual(nycklar.import_all(exported), 2)
        self.assertEqual(nycklar.read("Bengan bank", "lagringsnyckel"), "k1")
        self.assertIsNone(nycklar.read("Bengan bank", "okand"))
        self.assertIsNone(nycklar.read("Någon annan", "session"))

    def test_bank_secrets_use_the_same_store(self):
        from skills.finance import bank_secrets
        bank_secrets.save_secret("app_id", "123")
        self.assertEqual(nycklar.read("Bengan bank", "app_id"), "123")
        bank_secrets.delete_secret("app_id")
        self.assertIsNone(bank_secrets.read_secret("app_id"))


if __name__ == "__main__":
    unittest.main()
