"""Tester för serverns hälsa (skills/server/): mätningen från påhittade kopior av /sys,
/proc och smartctl -j i tests/server_data/, gränserna, notiserna och historiken."""

import json
import os
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from skills.server import matning, halsa

DATA = Path(__file__).parent / "server_data"
SYS, PROC, SMART = DATA / "sys", DATA / "proc", DATA / "smart.json"
NOW = datetime(2026, 12, 19, 12, 0)


def read_fixture(now=None):
    return matning.read_all(SYS, PROC, SMART, now=now or datetime.fromtimestamp(SMART.stat().st_mtime))


def reading(**changes) -> dict:
    """En frisk mätning som testerna ändrar en del i."""
    r = {"temp": {"cpu": 52.0}, "flaktar": [{"namn": "Left side", "rpm": 2160, "max": 6156}],
         "batteri": {"laddning": 100, "status": "Full", "laddare": True, "cykler": 1161, "halsa": 57},
         "disk": {"procent": 12, "ledigt_gb": 220, "total_gb": 250},
         "minne": {"total_gb": 15.5, "ledigt_procent": 93}, "upptid": 1000,
         "smart": {"ok": True, "fel": 0, "slitage": 7, "timmar": 18342, "temp": 38, "modell": "", "alder_h": 0.5},
         "fel": []}
    for key, value in changes.items():
        r[key] = value if value is None or not isinstance(r[key], dict) else {**r[key], **value}
    return r


class MatningTest(unittest.TestCase):
    def test_temperatures_from_coretemp_only(self):
        t = matning.temperatures(SYS)
        self.assertEqual(t["cpu"], 52.0)                 # "Package id 0", inte acpitz (40)
        self.assertEqual(t["givare"]["Core 1"], 51.0)

    def test_fans(self):
        f = matning.fans(SYS)
        self.assertEqual([x["namn"] for x in f], ["Left side", "Right side"])
        self.assertEqual(f[0]["rpm"], 2160)

    def test_battery(self):
        b = matning.battery(SYS)
        self.assertEqual(b, {"laddning": 100, "status": "Full", "laddare": True, "cykler": 1161, "halsa": 57})

    def test_battery_without_mains_guesses_from_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            bat = Path(tmp) / "class" / "power_supply" / "BAT0"
            bat.mkdir(parents=True)
            (bat / "type").write_text("Battery\n")
            (bat / "status").write_text("Discharging\n")
            (bat / "capacity").write_text("80\n")
            b = matning.battery(Path(tmp))
        self.assertFalse(b["laddare"])
        self.assertIsNone(b["halsa"])

    def test_memory_and_uptime(self):
        self.assertEqual(matning.memory(PROC), {"total_gb": 15.5, "ledigt_procent": 93})
        self.assertEqual(matning.uptime(PROC), 273615)

    def test_smart(self):
        s = matning.smart(SMART, now=datetime.fromtimestamp(SMART.stat().st_mtime) + timedelta(hours=2))
        self.assertTrue(s["ok"])
        self.assertEqual(s["fel"], 0)
        self.assertEqual(s["slitage"], 7)                # Wear_Leveling_Count 93 kvar
        self.assertEqual(s["alder_h"], 2.0)

    def test_smart_nvme_and_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "smart.json"
            path.write_text(json.dumps({"smart_status": {"passed": False},
                                        "nvme_smart_health_information_log": {"media_errors": 3, "percentage_used": 12}}))
            s = matning.smart(path)
        self.assertEqual((s["ok"], s["fel"], s["slitage"]), (False, 3, 12))

    def test_missing_files_give_none(self):
        empty = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, empty)
        r = matning.read_all(empty, empty, empty / "smart.json")
        self.assertIsNone(r["temp"])
        self.assertIsNone(r["batteri"])
        self.assertIsNone(r["smart"])
        self.assertEqual(r["flaktar"], [])

    def test_read_all(self):
        r = read_fixture()
        self.assertEqual(r["fel"], [])
        self.assertEqual(r["batteri"]["halsa"], 57)
        problems = halsa.problems(r)
        problems.pop("disk", None)   # disken är den här datorns egen, och kan vara full
        self.assertEqual(problems, {})


class GranserTest(unittest.TestCase):
    def test_healthy(self):
        self.assertEqual(halsa.problems(reading()), {})

    def test_each_limit(self):
        self.assertIn("varm", halsa.problems(reading(temp={"cpu": 86})))
        self.assertNotIn("varm", halsa.problems(reading(temp={"cpu": 85})))   # över 85, inte vid 85
        self.assertIn("batteri", halsa.problems(reading(batteri={"laddare": False})))
        self.assertIn("slitet", halsa.problems(reading(batteri={"halsa": 49})))
        self.assertIn("disk", halsa.problems(reading(disk={"procent": 86})))
        self.assertIn("minne", halsa.problems(reading(minne={"ledigt_procent": 9})))
        self.assertIn("smart", halsa.problems(reading(smart={"ok": False})))
        self.assertIn("smart_gammal", halsa.problems(reading(smart={"alder_h": 3.5})))
        self.assertNotIn("smart_gammal", halsa.problems(reading(smart=None)))   # rollen inte påslagen än


class NotiserTest(unittest.TestCase):
    def run_steps(self, *readings):
        state, out = {}, []
        for r in readings:
            state, notices = halsa.step(state, r)
            out.append(notices)
        return state, out

    def test_hot_needs_two_in_a_row(self):
        hot = reading(temp={"cpu": 90})
        _, out = self.run_steps(hot, reading(), hot, hot, hot, reading())
        self.assertEqual(out[0], [])                   # en topp: ingen notis
        self.assertEqual(out[2], [])
        self.assertEqual(out[3], ["Servern är varm: 90 °C."])
        self.assertEqual(out[4], [])                   # samma problem: ingen ny notis
        self.assertEqual(out[5], ["Servern har svalnat."])

    def test_disk_at_once_and_ok(self):
        _, out = self.run_steps(reading(disk={"procent": 90}), reading())
        self.assertEqual(out, [["Serverns disk är 90 % full."], ["Serverns disk har plats igen."]])

    def test_worn_battery_only_once(self):
        worn = reading(batteri={"halsa": 48})
        state, out = self.run_steps(worn, worn, worn)
        self.assertEqual(sum(len(n) for n in out), 1)
        self.assertIn("slitet", state["aktiva"])

    def test_smart_errors_increase(self):
        _, out = self.run_steps(reading(smart={"fel": 2}), reading(smart={"fel": 2}), reading(smart={"fel": 5}))
        self.assertEqual(out[0], [])                   # gamla fel: bara utgångsläget
        self.assertEqual(out[1], [])
        self.assertEqual(out[2], ["Disken har fått nya fel (2 → 5). Se sidan Servern."])


class TickTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        self.state, self.history = self.dir / "halsa.json", self.dir / "historik.jsonl"
        self.sent = []

    def tick(self, now, r):
        with mock.patch("core.logger.log_event"):
            return halsa.tick(now, read=lambda now: r, notify=lambda text, vy: self.sent.append((text, vy)),
                              state_file=self.state, history_file=self.history)

    def test_history_once_per_hour_and_notice(self):
        self.tick(NOW, reading(disk={"procent": 90}))
        self.tick(NOW + timedelta(minutes=5), reading(disk={"procent": 90}))
        self.tick(NOW + timedelta(hours=1), reading())
        rows = halsa.load_history(self.history)
        self.assertEqual([r["disk"] for r in rows], [90, 12])
        self.assertEqual(rows[0]["batteri_halsa"], 57)
        self.assertEqual(self.sent, [("Serverns disk är 90 % full.", "servern"), ("Serverns disk har plats igen.", "servern")])
        self.assertEqual(halsa.warnings(halsa.load_state(self.state)), [])

    def test_warnings_for_idag(self):
        self.tick(NOW, reading(disk={"procent": 90}))
        self.assertEqual(halsa.warnings(halsa.load_state(self.state)), ["Serverns disk är 90 % full."])

    def test_broken_history_line_skipped(self):
        self.history.write_text('{"tid": "2026-12-19T10:00", "cpu": 50}\n{"tid": "2026-12\n')
        self.assertEqual(len(halsa.load_history(self.history)), 1)


class SidanTest(unittest.TestCase):
    def test_by_month(self):
        rows = [{"tid": "2026-12-19T10:00", "cpu": 50, "disk": 10, "batteri_halsa": 58, "cykler": 1160},
                {"tid": "2026-12-31T23:00", "cpu": 70, "disk": 11, "batteri_halsa": 57, "cykler": 1170},
                {"tid": "2027-01-02T08:00", "cpu": 49, "disk": 11, "batteri_halsa": 57, "cykler": 1172}]
        months = halsa.by_month(rows)
        self.assertEqual([m["manad"] for m in months], ["2027-01", "2026-12"])
        self.assertEqual((months[1]["cpu_max"], months[1]["batteri_halsa"], months[1]["cykler"]), (70, 57, 1170))

    def test_page_data_on_server(self):
        with mock.patch.object(halsa.sys, "platform", "linux"), \
             mock.patch.object(halsa, "load_state", return_value={"aktiva": {"disk": "Serverns disk är 90 % full."}}), \
             mock.patch.object(halsa, "load_history", return_value=[]):
            data = halsa.page_data(read=lambda now: read_fixture())
        json.dumps(data)                                  # servern skickar det som JSON
        self.assertEqual(data["varningar"], ["Serverns disk är 90 % full."])
        self.assertEqual(data["nu"]["batteri"]["cykler"], 1161)
        self.assertEqual(data["granser"]["cpu"], 85)

    def test_phone_reaches_the_page(self):
        from interfaces import mobil
        self.assertIn("/servern", mobil.REMOTE_PATHS)
        self.assertIn("/api/servern", mobil.REMOTE_PATHS)

    def test_mac_has_no_values(self):
        with mock.patch.object(halsa.sys, "platform", "darwin"):
            self.assertEqual(halsa.page_data(), {"server": False})
            self.assertIn("inte på servern", halsa.chat_summary())

    def test_chat_summary_short(self):
        with mock.patch.object(halsa.sys, "platform", "linux"), \
             mock.patch.object(halsa, "warnings", return_value=[]):
            text = halsa.chat_summary(read=lambda: reading())
        self.assertEqual(text, "Servern: processorn 52 °C, batteriet 100 %, laddaren i, rymmer 57 % av nytt, "
                               "disken 12 % full, 93 % ledigt minne, SMART ok. Inga problem.")


if __name__ == "__main__":
    unittest.main()
