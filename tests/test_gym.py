"""
test_gym.py – Tester för styrkepassen från openGym (skills/food/gym.py).

Använder en påhittad openGym-fil och en tillfällig traning.json.
Kör från projektroten med:  python -m unittest discover tests -v
"""

import json
import os
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

from skills.food import gym, training

BENCH, SQUAT = "0025", "0043"
NAMES = {BENCH: "bänkpress med skivstång", SQUAT: "knäböj med skivstång"}


def ms(day: str, hh: int, mm: int) -> int:
    return int(datetime.fromisoformat(f"{day}T{hh:02d}:{mm:02d}").timestamp() * 1000)


def workout(wid, day, start=(17, 0), end=(18, 0), bench=60, squat=None):
    entries = [{"id": BENCH, "sets": [
        {"w": 20, "r": 10, "done": True, "warmup": True},    # uppvärmning räknas inte
        {"w": bench, "r": 5, "done": True},
        {"w": bench, "r": 5, "done": True},
        {"w": bench + 10, "r": 5, "done": False},            # inte gjort räknas inte
    ]}]
    if squat:
        entries.append({"id": SQUAT, "sets": [{"w": squat, "r": 3, "done": True}]})
    return {"id": wid, "d": day, "name": "Push", "start": ms(day, *start),
            "end": ms(day, *end) if end else None, "entries": entries}


class GymTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.log = Path(self.tmp.name) / "traning.json"
        os.environ.pop("VIKT_KG", None)
        training.set_weight(75, self.log)

    def tearDown(self):
        self.tmp.cleanup()

    def state(self, *ws, unit="kg"):
        return {"unit": unit, "workouts": list(ws), "customEx": []}

    def test_e1rm(self):
        self.assertEqual(gym.e1rm(60, 5), 70.0)       # 60 × (1 + 5/30)
        self.assertEqual(gym.e1rm(100, 1), 100)        # en rep är maxet
        self.assertIsNone(gym.e1rm(40, 15))            # för många reps

    def test_state_file_reads_newest_profile(self):
        folder = Path(self.tmp.name) / "data"
        folder.mkdir()
        (folder / "db.json").write_text("{}")
        self.assertIsNone(gym.state_file(folder))
        f = folder / "state-abc.json"
        f.write_text(json.dumps(self.state(workout("w1", "2026-11-20"))))
        self.assertEqual(gym.state_file(folder), f)
        self.assertEqual(len(gym.workouts(gym.load_state(f))), 1)
        self.assertIsNone(gym.load_state(folder / "saknas.json"))

    def test_sync_adds_session_once(self):
        state = self.state(workout("w1", "2026-11-20"))
        added = gym.sync_sessions(state, self.log)
        self.assertEqual(len(added), 1)
        s = added[0]
        self.assertEqual((s["datum"], s["start"], s["minuter"], s["typ"]), ("2026-11-20", "17:00", 60, "gym"))
        self.assertEqual(s["kcal"], 300)               # (5 − 1) × 75 kg × 1 h
        self.assertEqual(s["kalla"], "opengym")
        self.assertEqual(gym.sync_sessions(state, self.log), [])
        self.assertEqual(len(training.load(self.log)["pass"]), 1)

    def test_sync_links_to_manual_session_instead_of_double(self):
        training.add_session(date(2026, 11, 20), "gym", 75, "16:50", path=self.log)
        added = gym.sync_sessions(self.state(workout("w1", "2026-11-20")), self.log)
        self.assertEqual(added, [])
        sessions = training.load(self.log)["pass"]
        self.assertEqual(len(sessions), 1)
        self.assertEqual(sessions[0]["opengym"], "w1")

    def test_removed_session_does_not_come_back(self):
        state = self.state(workout("w1", "2026-11-20"))
        s = gym.sync_sessions(state, self.log)[0]
        training.remove_session(s["id"], self.log)
        self.assertEqual(gym.sync_sessions(state, self.log), [])
        self.assertEqual(training.load(self.log)["pass"], [])

    def test_unfinished_workout_waits(self):
        self.assertEqual(gym.sync_sessions(self.state(workout("w1", "2026-11-20", end=None)), self.log), [])
        self.assertNotIn("w1", training.load(self.log).get("opengym_sedda", []))

    def test_progress(self):
        state = self.state(workout("w1", "2026-11-10", bench=60),
                           workout("w2", "2026-11-17", bench=62.5, squat=100),
                           workout("w3", "2026-11-24", bench=65))
        p = gym.progress(state, date(2026, 11, 24), names=NAMES)
        self.assertEqual([x["namn"] for x in p], ["Bänkpress med skivstång", "Knäböj med skivstång"])
        bench = p[0]
        self.assertEqual([x["vikt"] for x in bench["pass"]], [60, 62.5, 65])
        self.assertEqual(bench["senast"]["set"], 2)
        self.assertEqual(bench["senast"]["volym"], 650)
        self.assertEqual(bench["andring"], 5.8)        # 75,8 − 70,0
        self.assertIsNone(p[1]["andring"])             # bara ett pass

    def test_pounds_become_kg(self):
        p = gym.progress(self.state(workout("w1", "2026-11-20", bench=135), unit="lb"),
                         date(2026, 11, 24), names=NAMES)
        self.assertEqual(p[0]["senast"]["vikt"], 61.2)

    def test_custom_exercise_name(self):
        state = self.state(workout("w1", "2026-11-20"))
        state["customEx"] = [{"id": BENCH, "n": "Min bänk", "custom": True}]
        self.assertEqual(gym.exercise_name(BENCH, state, NAMES), "Min bänk")
        self.assertEqual(gym.exercise_name("9999", state, NAMES), "Övning 9999")

    def test_last_workout(self):
        last = gym.last_workout(self.state(workout("w1", "2026-11-20", squat=100)), NAMES)
        self.assertEqual(last["datum"], "2026-11-20")
        self.assertEqual(last["ovningar"][0], {"namn": "Bänkpress med skivstång", "set": 2, "vikt": 60, "reps": 5})

    def test_no_server_means_nothing(self):
        self.assertEqual(gym.progress({}, date(2026, 11, 24)), [])
        self.assertIsNone(gym.last_workout({}))
        self.assertEqual(gym.sync_sessions({}, self.log), [])


if __name__ == "__main__":
    unittest.main()
