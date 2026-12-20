"""main.py ska gå att ladda på servern, där paketen bara för Macen saknas."""

import importlib
import sys
import unittest
from unittest import mock

# Paketen i requirements-mac.txt som inte finns på servern
BARA_MAC = ["numpy", "scipy", "sounddevice", "pynput", "keyring", "EventKit",
            "edge_tts", "pygame"]


class TestMainUtanMacPaket(unittest.TestCase):
    def test_main_laddas_utan_mac_paket(self):
        # None i sys.modules gör att "import numpy" ger ImportError, som på servern
        saknas = {namn: None for namn in BARA_MAC}
        with mock.patch.dict(sys.modules, saknas):
            for modul in ("main", "interfaces.voice_mac", "interfaces.speaker"):
                sys.modules.pop(modul, None)
            importlib.import_module("main")


if __name__ == "__main__":
    unittest.main()
