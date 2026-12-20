"""
test_hemkop.py – Enhetstester för kvittona från Hemköp (skills/food/hemkop.py).

Inget går till Hemköp eller Nyckelringen: kvittot är påhittat och Hemköp-klassen
byts mot en låtsasversion.
Kör från projektroten med:  python -m unittest discover tests -v
"""

import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest import mock

from skills.food import hemkop as h

RECEIPT = """           Hemköp Exempelstad  
------------------------------------------
* PLASTKASSE VIT                      3,50
KVARG 900G NAT 0,2%   2st*31,95      63,90
TOMAT RUNDA SVERIGE
             0,150kg*39,95kr/kg       5,99
KYCKLINGBURGARE 440G                 65,95
  Klubbpris:KYCKLING 55/ST          -10,95
MONSTER ULTRA 50CL                   19,95
  Rabatt:DRYCK 12/ST                 -7,95
  +PANT ALUMINIUMBURK                 1,00
------------------------------------------
  Totalt 5 varor
 Totalt     150,84 SEK
MASTERCARD                ************1234
  Medlemsnummer:          1234567890
"""


class TestParseReceipt(unittest.TestCase):
    def test_items_counts_and_weights(self):
        self.assertEqual(h.parse_receipt(RECEIPT), [
            {"namn": "KVARG 900G NAT 0,2%", "antal": 2},
            {"namn": "TOMAT RUNDA SVERIGE", "kg": 0.15},
            {"namn": "KYCKLINGBURGARE 440G", "antal": 1},
            {"namn": "MONSTER ULTRA 50CL", "antal": 1},
        ])

    def test_nothing_after_the_items_is_read(self):
        names = " ".join(i["namn"] for i in h.parse_receipt(RECEIPT))
        self.assertNotIn("1234", names)
        self.assertNotIn("Totalt", names)

    def test_single_item_and_odd_text(self):
        text = "Hemköp\n-----\nBATTERIER AA 8P     35,95\nRISGRÖT 500G     16,04\n-----\n  Totalt 2 varor\n"
        self.assertEqual(h.parse_receipt(text), [{"namn": "RISGRÖT 500G", "antal": 1}])
        self.assertEqual(h.parse_receipt("inget kvitto här"), [])


class FakeHemkop:
    def __init__(self, purchases=None, logged_out=False):
        self._purchases = purchases or []
        self.logged_out = logged_out
        self.receipts_read = 0

    def purchases(self, since, until):
        if self.logged_out:
            raise h.NotLoggedIn("ute")
        return self._purchases

    def receipt_text(self, t):
        self.receipts_read += 1
        return RECEIPT

    def keep_fresh_cookies(self):
        pass


def purchase(ref, when):
    return {"digitalReceiptReference": ref, "bookingDate": int(when.timestamp() * 1000), "storeName": "Hemköp"}


class TestFetch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = mock.patch.object(h, "DATA_FILE", Path(self.tmp.name) / "kop.json")
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def test_known_receipts_are_not_read_again(self):
        hk = FakeHemkop([purchase("a", datetime(2026, 12, 12, 18, 6))])
        self.assertEqual(len(h.fetch_new(hk, date(2026, 12, 14))), 1)
        self.assertEqual(h.fetch_new(hk, date(2026, 12, 14)), [])
        self.assertEqual(hk.receipts_read, 1)
        saved = h.load_state()["kvitton"]["a"]
        self.assertEqual(saved["datum"], "2026-12-12T18:06")
        self.assertNotIn("1234", str(saved))      # inga kort- eller medlemsnummer sparas

    def test_logged_out_gives_one_notice(self):
        with mock.patch.object(h, "read_session", return_value={"kakor": []}), \
             mock.patch.object(h, "fetch_new", side_effect=h.NotLoggedIn("ute")), \
             mock.patch("core.notis.notify") as notify, mock.patch.object(h, "log_event"):
            h.auto(datetime(2026, 12, 14, 12, 0))
            h.auto(datetime(2026, 12, 14, 18, 0))
            h.auto(datetime(2026, 12, 15, 12, 0))
        notify.assert_called_once()
        self.assertIn("logga in igen", notify.call_args[0][0])

    def test_waits_three_hours_between_checks(self):
        h.save_state({"kvitton": {}, "kollad": "2026-12-14T12:00"})
        with mock.patch.object(h, "read_session", return_value={"kakor": []}), \
             mock.patch.object(h, "fetch_new", return_value=[]) as fetch:
            h.auto(datetime(2026, 12, 14, 14, 0))
            fetch.assert_not_called()
            h.auto(datetime(2026, 12, 14, 15, 1))
            fetch.assert_called_once()

    def test_never_logged_in_does_nothing(self):
        with mock.patch.object(h, "read_session", return_value=None), \
             mock.patch.object(h, "fetch_new") as fetch:
            h.auto(datetime(2026, 12, 14, 12, 0))
        fetch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
