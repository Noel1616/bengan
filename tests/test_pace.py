"""
test_pace.py – Tester för "hur ligger jag i fas" (skills/study/pace.py) och avbockning från sidan.

Använder påhittade kurser och ett påhittat schema i en tillfällig mapp.
Kör från projektroten med:  python -m unittest discover tests -v
"""

import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

from skills.study.course_notes import parse_course, load_courses, set_done, update_lesson_dates
from skills.study.pace import overview, course_status, headline, when, spoken_summary, week_plan
from skills.study.timeedit import Event

TODAY = date(2026, 11, 10)   # en tisdag

MATTE = """---
kurs: TATA24
namn: Linjär algebra
alias: matte
---
## Lektioner
- [x] Le 10 – Vektorer: 1.2: 1b
- [ ] Le 11 – Determinanter: 4.1: 1
- [ ] Le 12 – Linjära avbildningar: 7.2: 1
- [ ] Le 13 – Mer avbildningar: 7.3: 7
"""

PROG = """---
kurs: TDDD86
namn: Datastrukturer
alias: proggen
slut: 2026-12-14
---
## Labbar
- [x] Labb 1
- [ ] Labb 2
- [ ] Labb 3
## Deadlines
- [ ] Gamla uppgiften – deadline: 2026-11-01
- [ ] Inlämning – deadline: 2026-11-12
"""


def lesson(info, day, course="TATA24"):
    return Event(course=course, course_name="", kind="Lektion", info=info, start=datetime(2026, 11, day, 8, 15))


def lab(day):
    return Event(course="TDDD86", course_name="", kind="Laboration", info="", start=datetime(2026, 11, day, 15, 15))


class TestPace(unittest.TestCase):
    def test_lesson_before_schedule_counts_as_behind(self):
        # Schemat börjar på Le 12; Le 11 saknas i schemat och har alltså redan varit
        course = parse_course(MATTE)
        status = course_status(course, [lesson("Le12", 11), lesson("Le13", 13)], TODAY)
        self.assertEqual(status["behind"], ["Le 11"])
        self.assertEqual(status["status"], "efter")
        states = {l["label"]: l["state"] for l in status["lessons"]}
        self.assertEqual(states, {"Le 10": "klar", "Le 11": "efter", "Le 12": "kommande", "Le 13": "kommande"})

    def test_passed_lesson_in_schedule_is_behind_but_today_is_not(self):
        course = parse_course(MATTE.replace("[ ] Le 11", "[x] Le 11"))
        status = course_status(course, [lesson("Le12", 9), lesson("Le13", 10)], TODAY)
        self.assertEqual(status["behind"], ["Le 12"])
        self.assertEqual(status["lessons"][3]["state"], "idag")

    def test_earliest_group_decides_lesson_date(self):
        course = parse_course(MATTE.replace("[ ] Le 11", "[x] Le 11"))
        events = [lesson("Le 12", 12), lesson("Le 12", 9)]   # grupp A och grupp B
        self.assertEqual(course_status(course, events, TODAY)["behind"], ["Le 12"])

    def test_done_before_the_lesson_is_ahead(self):
        course = parse_course(MATTE.replace("[ ] Le 11", "[x] Le 11").replace("[ ] Le 12", "[x] Le 12"))
        status = course_status(course, [lesson("Le12", 11), lesson("Le13", 13)], TODAY)
        self.assertEqual(status["status"], "före")

    def test_topic_without_exercises(self):
        course = parse_course(MATTE)
        status = course_status(course, [lesson("Le12", 11)], TODAY)
        self.assertEqual(status["lessons"][2]["topic"], "Linjära avbildningar")
        self.assertNotIn("7.2", str(status["lessons"]))

    def test_labs_pace_and_sessions(self):
        course = parse_course(PROG)
        status = course_status(course, [lab(10), lab(13), lab(17), lesson("Le1", 12, "TFYA93")], TODAY)
        labs = status["labs"]
        self.assertEqual(labs["left"], 2)
        self.assertEqual(labs["sessions"], 3)
        self.assertEqual(labs["pace"], "en labb var 17:e dag")

    def test_overdue_deadline_puts_course_behind(self):
        status = course_status(parse_course(PROG), [], TODAY)
        self.assertEqual([e["text"] for e in status["overdue"]], ["Gamla uppgiften"])
        self.assertEqual(status["upcoming"][0]["when"], "på torsdag")
        self.assertEqual(status["status"], "efter")

    def test_dated_prep_row_shows_once(self):
        # "Inför Le 3 – mål: …" ska stå bland det som kommer, inte också som läsning
        text = MATTE + "## Inför lektion\n- [ ] Inför Le 12: röda 7.1 – mål: 2026-11-12\n## Läsning\n- [ ] Kap 7\n"
        status = course_status(parse_course(text), [], TODAY)
        self.assertEqual([e["label"] for e in status["upcoming"]], ["Inför Le 12: röda 7.1"])
        self.assertEqual(status["reading"], [{"section": "Läsning", "text": "Kap 7"}])

    def test_low_priority_rows_get_their_own_tab(self):
        # OpenDSA är "mindre viktigt": egen flik, och räknas inte som efter
        text = PROG.replace("slut: 2026-12-14\n", "slut: 2026-12-14\nmindre viktigt: OpenDSA\n") \
            + "## OpenDSA\n- [ ] OpenDSA 5.2 – mål: 2026-11-05\n- [ ] OpenDSA 6.2 – mål: 2026-11-11\n"
        course = parse_course(text)
        status = course_status(course, [], TODAY)
        self.assertNotIn("OpenDSA 5.2", [e["label"] for e in status["overdue"]])
        self.assertNotIn("OpenDSA 6.2", [e["label"] for e in status["upcoming"]])
        self.assertEqual(status["reading"], [])

        week = week_plan([course], [], TODAY)
        self.assertNotIn("OpenDSA 6.2", [it["label"] for d in week["days"] for it in d["items"]])
        extra = week_plan([course], [], TODAY, low=True)
        self.assertEqual([it["label"] for d in extra["days"] for it in d["items"]], ["OpenDSA 6.2"])
        self.assertEqual([it["label"] for it in extra["behind"]], ["OpenDSA 5.2"])

    def test_headline(self):
        self.assertEqual(headline([{"short": "matte", "behind": [], "overdue": []}]),
                         "Du ligger i fas i alla kurser.")
        self.assertEqual(headline([
            {"short": "matte", "behind": ["Le 11"], "overdue": []},
            {"short": "proggen", "behind": [], "overdue": [{}]},
            {"short": "mek", "behind": ["Le 1", "Le 2"], "overdue": []},
        ]), "Du ligger efter med en lektion i matte, en deadline i proggen och två lektioner i mek.")

    def test_spoken_summary_names_lessons_without_tasks_or_chapters(self):
        mek = MATTE.replace("Le 11 – Determinanter: 4.1: 1", "Le 11 – Determinanter (kap 4)")
        data = overview([parse_course(mek)], [lesson("Le12", 11)], TODAY)
        text = spoken_summary(data, subject="Ni")
        self.assertEqual(text, "Ni ligger efter med en lektion i matte. I matte: lektion 11, determinanter.")

    def test_spoken_summary_in_phase(self):
        data = overview([parse_course(MATTE.replace("[ ] Le 11", "[x] Le 11"))], [lesson("Le12", 11)], TODAY)
        self.assertEqual(spoken_summary(data), "Du ligger i fas i alla kurser.")

    def test_week_plan_puts_lessons_and_deadlines_on_their_day(self):
        courses = [parse_course(MATTE), parse_course(PROG)]
        events = [lesson("Le12", 9), lesson("Le13", 13), lesson("Le13", 20)]
        week = week_plan(courses, events, TODAY)
        self.assertEqual(week["title"], "Vecka 46")
        self.assertEqual(week["span"], "9–15 november")
        days = {d["date"]: d for d in week["days"]}
        monday = days["2026-11-09"]["items"]
        self.assertEqual([(i["text"], i["late"]) for i in monday], [("Le 12 Linjära avbildningar", True)])
        thursday = days["2026-11-12"]["items"]
        self.assertEqual(thursday[0]["text"], "Inlämning")
        self.assertEqual(thursday[0]["kind"], "deadline")
        self.assertEqual(days["2026-11-13"]["items"][0]["label"], "Le 13")   # tidigaste gruppen
        self.assertTrue(days["2026-11-10"]["today"])
        self.assertEqual((week["done"], week["total"]), (0, 3))

    def test_week_plan_next_week_and_done(self):
        courses = [parse_course(MATTE.replace("[ ] Le 13", "[x] Le 13"))]
        week = week_plan(courses, [lesson("Le13", 18)], TODAY, offset=1)
        self.assertEqual(week["title"], "Vecka 47")
        item = next(i for d in week["days"] for i in d["items"])
        self.assertTrue(item["done"])
        self.assertFalse(item["late"])
        self.assertEqual((week["done"], week["total"]), (1, 1))

    def test_when(self):
        self.assertEqual(when(date(2026, 11, 10), TODAY), "idag")
        self.assertEqual(when(date(2026, 11, 11), TODAY), "imorgon")
        self.assertEqual(when(date(2026, 11, 13), TODAY), "på fredag")
        self.assertEqual(when(date(2026, 11, 24), TODAY), "om 14 dagar")
        self.assertEqual(when(date(2026, 11, 7), TODAY), "för 3 dagar sedan")

    def test_overview_lists_near_deadlines_only(self):
        far = PROG + "- [ ] Tenta – deadline: 2027-01-20\n"
        data = overview([parse_course(far)], [], TODAY)
        self.assertEqual([e["text"] for e in data["upcoming"]], ["Inlämning"])
        self.assertEqual(data["next"]["course"], "proggen")
        self.assertTrue(data["date_text"].startswith("tisdag 10 november, vecka 46"))


class TestSetDone(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        folder = Path(self.tmp.name) / "Kurser"
        folder.mkdir()
        self.file = folder / "TATA24.md"
        self.file.write_text(MATTE, encoding="utf-8")
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_tick_and_untick(self):
        self.assertTrue(set_done(load_courses(self.root), "TATA24", "Le 11", True))
        self.assertIn("- [x] Le 11 – Determinanter", self.file.read_text(encoding="utf-8"))
        self.assertTrue(set_done(load_courses(self.root), "TATA24", "Le 10", False))
        text = self.file.read_text(encoding="utf-8")
        self.assertIn("- [ ] Le 10 – Vektorer", text)
        self.assertIn("- [ ] Le 12", text)   # andra rader rörs inte

    def test_lesson_dates_replace_exercises(self):
        course = load_courses(self.root)[0]
        events = [lesson("Le12", 13), lesson("Le 12", 11), lesson("Le13", 18)]
        self.assertTrue(update_lesson_dates(course, events))
        text = self.file.read_text(encoding="utf-8")
        self.assertIn("- [x] Le 10 – Vektorer\n", text)            # inget datum i schemat
        self.assertIn("- [ ] Le 11 – Determinanter\n", text)
        self.assertIn("- [ ] Le 12 – Linjära avbildningar · ons 11 nov\n", text)   # tidigaste gruppen
        self.assertIn("- [ ] Le 13 – Mer avbildningar · ons 18 nov\n", text)
        self.assertNotIn("7.2", text)

    def test_lesson_dates_are_kept_and_parsed(self):
        course = load_courses(self.root)[0]
        update_lesson_dates(course, [lesson("Le12", 11)])
        course = load_courses(self.root)[0]
        # Schemat har inte Le 12 längre: datumet står kvar, och inget ändras
        self.assertFalse(update_lesson_dates(course, []))
        self.assertIn("Le 12 – Linjära avbildningar · ons 11 nov", self.file.read_text(encoding="utf-8"))
        item = course.items[2]
        self.assertEqual(item.label, "Le 12")
        self.assertTrue(set_done([course], "TATA24", "Le 12", True))
        self.assertIn("- [x] Le 12 – Linjära avbildningar · ons 11 nov", self.file.read_text(encoding="utf-8"))

    def test_dots_between_exercises_are_not_a_date(self):
        self.file.write_text("---\nkurs: TATA24\n---\n## Lektioner\n"
                             "- [x] Le 2 – 2.2: 2,3 · 2.3: 1,2\n"
                             "- [ ] Le 11 – Determinanter: 4.1: 1 · 4.2: 1b\n", encoding="utf-8")
        update_lesson_dates(load_courses(self.root)[0], [])
        text = self.file.read_text(encoding="utf-8")
        self.assertIn("- [x] Le 2\n", text)
        self.assertIn("- [ ] Le 11 – Determinanter\n", text)

    def test_lesson_without_topic_gets_date(self):
        self.file.write_text("---\nkurs: TATA24\n---\n## Lektioner\n- [ ] Le 3 – 2.8: 1, 2\n", encoding="utf-8")
        update_lesson_dates(load_courses(self.root)[0], [lesson("Le3", 20)])
        self.assertIn("- [ ] Le 3 · fre 20 nov\n", self.file.read_text(encoding="utf-8"))
        self.assertEqual(load_courses(self.root)[0].items[0].label, "Le 3")

    def test_unknown_course_or_row(self):
        courses = load_courses(self.root)
        self.assertFalse(set_done(courses, "XXXX99", "Le 11", True))
        self.assertFalse(set_done(courses, "TATA24", "Le 99", True))
        self.assertEqual(self.file.read_text(encoding="utf-8"), MATTE)


if __name__ == "__main__":
    unittest.main()
