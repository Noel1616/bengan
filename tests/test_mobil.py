"""Tester för mobilen via Tailscale: adress, parkoppling, låst ekonomi (interfaces/mobil.py)."""

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from interfaces import mobil


class MobilTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        patcher = mock.patch.object(mobil, "STORE", Path(self.tmp.name) / "mobiler.json")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)
        mobil._code = None
        mobil._unlocked.clear()
        mobil._pin_fails.update(antal=0, last_till=0.0)

    # --- Adressen ---

    def test_remote_host_off_without_env(self):
        with mock.patch.dict(os.environ, {"MOBIL_ADRESS": ""}):
            self.assertIsNone(mobil.remote_host())
            self.assertFalse(mobil.is_remote_host("localhost:8080"))

    def test_remote_host_cleans_address(self):
        with mock.patch.dict(os.environ, {"MOBIL_ADRESS": "https://Bengan.tail1.ts.net/"}):
            self.assertEqual(mobil.remote_host(), "bengan.tail1.ts.net")
            self.assertTrue(mobil.is_remote_host("bengan.tail1.ts.net"))
            self.assertTrue(mobil.is_remote_host("bengan.tail1.ts.net:443"))
            self.assertFalse(mobil.is_remote_host("evil.example.com"))
            self.assertFalse(mobil.is_remote_host("localhost:8080"))

    def test_remote_allows_only_listed_paths_when_locked(self):
        self.assertTrue(mobil.remote_allows("/plan", unlocked=False))
        self.assertTrue(mobil.remote_allows("/api/mat/lagg_in", unlocked=False))
        for path in ("/api/data", "/api/rapport", "/api/budget", "/api/log", "/api/purchase_category"):
            self.assertFalse(mobil.remote_allows(path, unlocked=False), path)
        self.assertTrue(mobil.remote_allows("/api/data", unlocked=True))

    def test_mobiles_never_manage_mobiles(self):
        for unlocked in (False, True):
            self.assertFalse(mobil.remote_allows("/api/mobil", unlocked))
            self.assertFalse(mobil.remote_allows("/api/mobil/kod", unlocked))

    # --- Parkoppling ---

    def test_pair_with_code_once(self):
        code = mobil.new_code()
        token = mobil.pair(code, "iPhone")
        self.assertIsNotNone(token)
        self.assertEqual(mobil.device_for(token)["namn"], "iPhone")
        self.assertIsNone(mobil.pair(code, "Någon annan"))   # koden gäller bara en gång

    def test_wrong_code_and_too_many_attempts(self):
        code = mobil.new_code()
        wrong = "000000" if code != "000000" else "111111"
        for _ in range(mobil.CODE_ATTEMPTS):
            self.assertIsNone(mobil.pair(wrong, "x"))
        self.assertIsNone(mobil.pair(code, "x"))   # spärrad efter fem fel
        self.assertIsNone(mobil.active_code())

    def test_old_code_expires(self):
        code = mobil.new_code()
        with mock.patch.object(mobil.time, "time", return_value=time.time() + mobil.CODE_SECONDS + 1):
            self.assertIsNone(mobil.pair(code, "x"))

    def test_only_hash_is_stored(self):
        token = mobil.pair(mobil.new_code(), "iPhone")
        self.assertNotIn(token, mobil.STORE.read_text(encoding="utf-8"))
        self.assertIsNone(mobil.device_for("fel-nyckel"))
        self.assertIsNone(mobil.device_for(None))

    def test_remove_device(self):
        token = mobil.pair(mobil.new_code(), "iPhone")
        device = mobil.device_for(token)
        self.assertTrue(mobil.remove(device["id"]))
        self.assertIsNone(mobil.device_for(token))
        self.assertEqual(mobil.list_devices(), [])

    # --- PIN och upplåst ekonomi ---

    def test_pin_unlocks_for_five_minutes(self):
        self.assertEqual(mobil.unlock("a", "1234"), "ingen_pin")
        self.assertFalse(mobil.set_pin("12"))
        self.assertTrue(mobil.set_pin("1234"))
        self.assertEqual(mobil.unlock("a", "9999"), "fel")
        self.assertFalse(mobil.is_unlocked("a"))
        self.assertEqual(mobil.unlock("a", "1234"), "ok")
        self.assertTrue(mobil.is_unlocked("a"))
        self.assertFalse(mobil.is_unlocked("b"))   # gäller bara den mobilen
        with mock.patch.object(mobil.time, "time", return_value=time.time() + mobil.UNLOCK_SECONDS + 1):
            self.assertFalse(mobil.is_unlocked("a"))

    def test_pin_locks_after_many_failures(self):
        mobil.set_pin("1234")
        for _ in range(mobil.PIN_ATTEMPTS - 1):
            self.assertEqual(mobil.unlock("a", "0000"), "fel")
        self.assertEqual(mobil.unlock("a", "0000"), "spärrad")
        self.assertEqual(mobil.unlock("a", "1234"), "spärrad")   # även rätt kod får vänta

    def test_new_pin_locks_everyone(self):
        mobil.set_pin("1234")
        mobil.unlock("a", "1234")
        mobil.set_pin("5678")
        self.assertFalse(mobil.is_unlocked("a"))

    def test_inbox_key_only_hash_stored_and_replaceable(self):
        self.assertIsNone(mobil.inbox_key_info())
        first = mobil.new_inbox_key()
        self.assertNotIn(first, mobil.STORE.read_text())
        self.assertTrue(mobil.inbox_key_ok(first))
        self.assertFalse(mobil.inbox_key_ok("fel"))
        self.assertFalse(mobil.inbox_key_ok(None))
        second = mobil.new_inbox_key()          # byt: den gamla slutar gälla
        self.assertFalse(mobil.inbox_key_ok(first))
        self.assertTrue(mobil.inbox_key_ok(second))
        self.assertIsNotNone(mobil.inbox_key_info()["senast"])
        self.assertTrue(mobil.remove_inbox_key())
        self.assertFalse(mobil.inbox_key_ok(second))

    def test_cookie_is_secure(self):
        header = mobil.cookie_header("abc")
        for part in ("Secure", "HttpOnly", "SameSite=Strict", "Path=/"):
            self.assertIn(part, header)


if __name__ == "__main__":
    unittest.main()


class RemoteServerTest(unittest.TestCase):
    """Servern på riktigt, med förfrågningar som om de kom från mobilen via Tailscale."""

    HOST = "bengan.tail1.ts.net"

    def setUp(self):
        import threading
        from http.server import ThreadingHTTPServer
        from interfaces import server
        self.server_mod = server
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for patcher in (mock.patch.object(mobil, "STORE", Path(self.tmp.name) / "mobiler.json"),
                        mock.patch.dict(os.environ, {"MOBIL_ADRESS": self.HOST})):
            patcher.start()
            self.addCleanup(patcher.stop)
        mobil._code = None
        mobil._unlocked.clear()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.JarvisRequestHandler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def request(self, method, path, cookie=None, token=True, body=None, form=False):
        import http.client
        conn = http.client.HTTPConnection("127.0.0.1", self.httpd.server_address[1])
        headers = {"Host": self.HOST}
        if cookie:
            headers["Cookie"] = f"{mobil.COOKIE}={cookie}"
        if token:
            headers["X-Jarvis-Token"] = self.server_mod.SESSION_TOKEN
        if body is not None:
            headers["Content-Type"] = "application/x-www-form-urlencoded" if form else "application/json"
            headers["Origin"] = f"https://{self.HOST}"
        conn.request(method, path, body=body, headers=headers)
        res = conn.getresponse()
        res.read()
        conn.close()
        return res

    def test_unpaired_phone_is_sent_to_pairing(self):
        res = self.request("GET", "/")
        self.assertEqual(res.status, 303)
        self.assertEqual(res.getheader("Location"), "/koppla")
        self.assertEqual(self.request("GET", "/api/plan").status, 403)
        self.assertEqual(self.request("GET", "/koppla").status, 200)
        # Offlinelägets kod (ingen data) måste gå att hämta, annars kan mobilen inte uppdatera den
        self.assertEqual(self.request("GET", "/sw.js").status, 200)
        self.assertEqual(self.request("GET", "/ko.js").status, 200)

    def test_pairing_sets_cookie_and_opens_app(self):
        res = self.request("POST", "/koppla", body=f"kod={mobil.new_code()}&namn=iPhone", form=True, token=False)
        self.assertEqual(res.status, 303)
        cookie = res.getheader("Set-Cookie")
        self.assertIn("Secure", cookie)
        token = cookie.split(";")[0].split("=", 1)[1]
        self.assertEqual(self.request("GET", "/", cookie=token).status, 200)

    def test_finance_is_locked_on_phone(self):
        token = mobil.pair(mobil.new_code(), "iPhone")
        self.assertEqual(self.request("GET", "/api/data", cookie=token).status, 403)
        self.assertEqual(self.request("GET", "/api/log", cookie=token).status, 403)
        self.assertEqual(self.request("GET", "/api/mobil", cookie=token).status, 403)
        self.assertEqual(self.request("POST", "/api/mobil/kod", cookie=token, body="{}").status, 403)

    def test_other_origin_is_stopped(self):
        import http.client
        token = mobil.pair(mobil.new_code(), "iPhone")
        conn = http.client.HTTPConnection("127.0.0.1", self.httpd.server_address[1])
        conn.request("GET", "/api/plan", headers={"Host": self.HOST, "Origin": "https://evil.example.com",
                                                   "Cookie": f"{mobil.COOKIE}={token}",
                                                   "X-Jarvis-Token": self.server_mod.SESSION_TOKEN})
        self.assertEqual(conn.getresponse().status, 403)
        conn.close()

    def inbox_post(self, kind, body, key, host=None, content_type="text/plain"):
        import http.client
        conn = http.client.HTTPConnection("127.0.0.1", self.httpd.server_address[1])
        headers = {"Host": host or self.HOST, "Content-Type": content_type}
        if key:
            headers[mobil.INBOX_HEADER] = key
        conn.request("POST", f"/api/inkorg/{kind}", body=body, headers=headers)
        res = conn.getresponse()
        text = res.read().decode("utf-8", "replace")
        conn.close()
        return res.status, text

    def test_shortcut_with_inbox_key(self):
        key = mobil.new_inbox_key()
        with mock.patch("skills.food.inbox.receive", return_value="2 nya") as receive:
            self.assertEqual(self.inbox_post("vikt", "x", key), (200, "2 nya"))
        receive.assert_called_once_with("vikt", b"x", "text/plain")

    def test_shortcut_key_only_opens_the_inbox(self):
        key = mobil.new_inbox_key()
        with mock.patch("skills.food.inbox.receive", return_value="ok") as receive:
            self.assertEqual(self.inbox_post("vikt", "x", "fel")[0], 403)
            self.assertEqual(self.inbox_post("vikt", "x", None)[0], 403)
            self.assertEqual(self.inbox_post("okand", "x", key)[0], 400)
            # Kakan räcker inte, och nyckeln öppnar inget annat
            phone = mobil.pair(mobil.new_code(), "iPhone")
            self.assertEqual(self.request("POST", "/api/inkorg/vikt", cookie=phone, body="{}").status, 403)
            import http.client
            conn = http.client.HTTPConnection("127.0.0.1", self.httpd.server_address[1])
            conn.request("GET", "/api/mat", headers={"Host": self.HOST, mobil.INBOX_HEADER: key})
            self.assertEqual(conn.getresponse().status, 403)
            conn.close()
            # Bara via Tailscale: inte på datorns egen adress
            local = f"localhost:{self.httpd.server_address[1]}"
            self.assertEqual(self.inbox_post("vikt", "x", key, host=local)[0], 403)
            receive.assert_not_called()

    def drink_post(self, login, method="POST", path="/api/dryck", host=None, origin=None, body="{}"):
        import http.client
        conn = http.client.HTTPConnection("127.0.0.1", self.httpd.server_address[1])
        headers = {"Host": host or self.HOST, "Content-Type": "application/json"}
        if login:
            headers[mobil.ACCOUNT_HEADER] = login
        if origin:
            headers["Origin"] = origin
        conn.request(method, path, body=body, headers=headers)
        status = conn.getresponse().status
        conn.close()
        return status

    def test_drink_widget_needs_my_tailscale_account(self):
        answer = {"mottagna": 1, "tillagda": 1, "angrade": 0}
        with mock.patch("skills.food.drinks.receive", return_value=answer) as receive, \
                mock.patch.object(self.server_mod, "log_event"):
            with mock.patch.dict(os.environ, {"MOBIL_KONTO": ""}):
                self.assertEqual(self.drink_post("jag@example.com"), 403)   # avslaget utan inställning
            with mock.patch.dict(os.environ, {"MOBIL_KONTO": "jag@example.com"}):
                self.assertEqual(self.drink_post(None), 403)
                self.assertEqual(self.drink_post("annan@example.com"), 403)
                self.assertEqual(self.drink_post("jag@example.com", origin="https://evil.example.com"), 403)
                self.assertEqual(self.drink_post("jag@example.com", method="GET"), 403)
                # Kontot öppnar inget annat, och inte datorns egen adress
                self.assertEqual(self.drink_post("jag@example.com", path="/api/mat"), 403)
                local = f"localhost:{self.httpd.server_address[1]}"
                self.assertEqual(self.drink_post("jag@example.com", host=local), 403)
                receive.assert_not_called()
                self.assertEqual(self.drink_post("Jag@example.com"), 200)
                receive.assert_called_once()

    def test_drink_widget_bad_body_gives_400(self):
        with mock.patch.dict(os.environ, {"MOBIL_KONTO": "jag@example.com"}):
            self.assertEqual(self.drink_post("jag@example.com", body="inte json"), 400)
            self.assertEqual(self.drink_post("jag@example.com", body="{}"), 400)

    def test_pairing_is_not_possible_on_localhost(self):
        import http.client
        conn = http.client.HTTPConnection("127.0.0.1", self.httpd.server_address[1])
        conn.request("POST", "/koppla", body=f"kod={mobil.new_code()}",
                     headers={"Host": f"localhost:{self.httpd.server_address[1]}",
                              "Content-Type": "application/x-www-form-urlencoded"})
        self.assertEqual(conn.getresponse().status, 404)
        conn.close()
