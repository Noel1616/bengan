"""
tests/test_server.py - Avbockning på sidan Studiecoach via servern.
"""

import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from interfaces import server

MEKANIK = """---
kurs: TFYA93
---
## Deadlines
- [ ] UPG1 kontrolluppgift på Le 2, bonus (grupp B 12/11, grupp A 13/11) – deadline: 2026-11-12
"""


class TestTickLongRow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        folder = Path(self.tmp.name) / "Kurser"
        folder.mkdir()
        self.file = folder / "TFYA93.md"
        self.file.write_text(MEKANIK, encoding="utf-8")
        # Riktiga valvet, schemat och loggen rörs inte
        self.patches = [mock.patch.dict(os.environ, {"JARVIS_VAULT": self.tmp.name}),
                        mock.patch.object(server, "load_overview", return_value={}),
                        mock.patch.object(server, "log_event")]
        for p in self.patches:
            p.start()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.JarvisRequestHandler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def post(self, payload: dict) -> int:
        port = self.httpd.server_address[1]
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/studier/klar", data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{port}",
                     "X-Jarvis-Token": server.SESSION_TOKEN})
        try:
            with urllib.request.urlopen(req) as resp:
                return resp.status
        except urllib.error.HTTPError as e:
            return e.code

    def test_long_row_can_be_ticked(self):
        rad = "UPG1 kontrolluppgift på Le 2, bonus (grupp B 12/11, grupp A 13/11)"
        self.assertEqual(self.post({"kurs": "TFYA93", "rad": rad, "klar": True}), 200)
        self.assertIn("- [x] UPG1", self.file.read_text(encoding="utf-8"))

    def test_too_long_row_is_refused(self):
        self.assertEqual(self.post({"kurs": "TFYA93", "rad": "x" * 201, "klar": True}), 400)


if __name__ == "__main__":
    unittest.main()
