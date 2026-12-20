"""Tester för core/notis.py: mobilen alltid, Macen bara på macOS, fel stoppar aldrig."""

import unittest
from unittest import mock

from core import notis


class NotisTest(unittest.TestCase):
    def test_linux_only_phone(self):
        with mock.patch.object(notis.sys, "platform", "linux"), \
             mock.patch("interfaces.push.send") as send, \
             mock.patch.object(notis.subprocess, "run") as run:
            notis.notify("Checka in i K3 nu", "studiecoach")
        send.assert_called_once_with("Bengan", "Checka in i K3 nu", "/?vy=studiecoach")
        run.assert_not_called()

    def test_mac_phone_and_mac(self):
        with mock.patch.object(notis.sys, "platform", "darwin"), \
             mock.patch("interfaces.push.send") as send, \
             mock.patch.object(notis.subprocess, "run") as run:
            notis.notify("Hej")
        send.assert_called_once_with("Bengan", "Hej", "/")
        self.assertEqual(run.call_args.args[0][-1], "Hej")   # texten är ett argument, inte kod

    def test_phone_error_does_not_stop(self):
        with mock.patch.object(notis.sys, "platform", "linux"), \
             mock.patch("interfaces.push.send", side_effect=RuntimeError("https://hemlig-adress")), \
             mock.patch("builtins.print") as out:
            notis.notify("Hej")
        self.assertNotIn("hemlig", str(out.call_args))


if __name__ == "__main__":
    unittest.main()
