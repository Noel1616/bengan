"""
test_study.py – Enhetstester för studiecoachens kursanteckningar (skills/study/).

Använder en tillfällig mapp med påhittade kurser – Noels riktiga Obsidian-valv rörs inte.
Kör från projektroten med:  python -m unittest discover tests -v
"""

import os
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from skills.study.course_notes import (
    parse_course, load_courses, week_overview, mark_done, estimate_goals, find_course, extra_types,
)
from skills.study.timeedit import parse_ics, relevant_events

MATTE = """---
kurs: TATA24
namn: Linjär algebra
alias: matte
slut: 2026-12-10
---
## Lektioner
- [x] Le 1 – 1.2: 1b
- [ ] Le 2 – 2.2: 2,3
- [ ] Le 3 – 2.8: 1
- [ ] Le 4 – 3.2: 1
- [ ] Le 5 – 3.5: 1
## Deadlines
- [ ] Inlämning 1 – deadline: 2026-11-13
- [ ] Tentamen – deadline: 2027-01-12
"""

PROG = """---
kurs: TDDE44
namn: Programmering
slut: 2026-12-10
---
## Labbar
- [x] Labb 1
- [ ] Labb 2
- [ ] Labb 3 – mål: 2026-11-15
- [ ] Labb 4
"""

TODAY = date(2026, 11, 10)


class TestCourseNotes(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.vault = Path(self.tmp.name)
        (self.vault / "Kurser").mkdir()
        (self.vault / "Kurser" / "TATA24.md").write_text(MATTE, encoding="utf-8")
        (self.vault / "Kurser" / "TDDE44.md").write_text(PROG, encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_parse(self):
        c = parse_course(MATTE)
        self.assertEqual(c.code, "TATA24")
        self.assertEqual(c.aliases, ["matte"])
        self.assertEqual(c.end, date(2026, 12, 10))
        self.assertEqual([i.label for i in c.items][:2], ["Le 1", "Le 2"])
        self.assertTrue(c.items[0].done)
        self.assertEqual(c.items[5].date, date(2026, 11, 13))
        self.assertEqual(c.items[5].date_kind, "deadline")

    def test_overview_shows_next_lessons_and_near_deadlines(self):
        text = week_overview(load_courses(self.vault), TODAY)
        self.assertIn("Le 2", text)
        self.assertIn("Le 4", text)
        self.assertNotIn("Le 5", text)        # bara de tre nästa
        self.assertNotIn("Le 1 ", text)       # redan klar
        self.assertIn("Inlämning 1", text)
        self.assertNotIn("Tentamen", text)    # för långt bort

    def test_labs_without_date_get_spread_out_goals(self):
        c = parse_course(PROG)
        estimate_goals(c, TODAY)
        labb2, labb3, labb4 = c.items[1], c.items[2], c.items[3]
        self.assertEqual(labb3.date, date(2026, 11, 15))   # eget mål ändras inte
        self.assertEqual(labb3.date_kind, "mål")
        self.assertEqual(labb2.date_kind, "uppskattat")
        self.assertEqual(labb4.date, date(2026, 12, 10))   # sista labben vid kursslut
        self.assertLess(labb2.date, labb4.date)

    def test_find_course_by_alias_and_name(self):
        courses = load_courses(self.vault)
        self.assertEqual(find_course(courses, "matte").code, "TATA24")
        self.assertEqual(find_course(courses, "programmering").code, "TDDE44")
        self.assertIsNone(find_course(courses, "kemi"))

    def test_mark_done_writes_file(self):
        result = mark_done(load_courses(self.vault), "matte", "lektion 2")
        self.assertIn("avbockad", result)
        text = (self.vault / "Kurser" / "TATA24.md").read_text(encoding="utf-8")
        self.assertIn("- [x] Le 2", text)
        self.assertIn("- [ ] Le 3", text)   # inget annat ändras

    def test_mark_done_unknown(self):
        courses = load_courses(self.vault)
        self.assertIn("Hittade inte", mark_done(courses, "matte", "Le 99"))
        self.assertIn("Hittade ingen kurs", mark_done(courses, "kemi", "Le 1"))

    def test_no_courses(self):
        self.assertIn("inga kursanteckningar", week_overview([], TODAY))

    def test_overview_with_schedule_links_lessons_and_shows_backlog(self):
        os.environ["TIMEEDIT_GRUPPER"] = "Grupp B"
        self.addCleanup(os.environ.pop, "TIMEEDIT_GRUPPER", None)
        events, skipped = relevant_events(TODAY, TODAY + timedelta(days=7), ICS)
        text = week_overview(load_courses(self.vault), TODAY, events, skipped)
        self.assertIn("Lektion Le4", text)
        self.assertNotIn("3.2: 1", text)                        # uppgifter visas inte
        self.assertIn("Ligger efter: Le 2\n", text)
        self.assertIn("Ligger efter: Le 3", text)
        self.assertNotIn("Le 5", text)                          # kommer senare, visas inte
        self.assertIn("TFYA93 Mekanik (ingen kursanteckning)", text)


# Ett litet påhittat TimeEdit-schema i samma format som riktiga .ics-filer
ICS = (
    "BEGIN:VCALENDAR\r\n"
    "BEGIN:VEVENT\r\nDTSTART:20261111T071500Z\r\nSUMMARY:TATA24\\, LE\\, D2\r\n"
    "LOCATION:Lokal: A1\r\nDESCRIPTION:Kurs: Linjär algebra \\nInformation: Le4 \\nUndervisningstyp: Lek\r\n tion \\nID 1\r\nEND:VEVENT\r\n"
    "BEGIN:VEVENT\r\nDTSTART:20261111T091500Z\r\nSUMMARY:TATA24\\, FÖ\\, D2\r\n"
    "DESCRIPTION:Kurs: Linjär algebra \\nUndervisningstyp: Föreläsning \\nID 2\r\nEND:VEVENT\r\n"
    "BEGIN:VEVENT\r\nDTSTART:20261112T071500Z\r\nSUMMARY:TFYA93\\, LE\\, D2\\, Grupp B\r\n"
    "DESCRIPTION:Kurs: Mekanik \\nInformation: Le 2 \\nUndervisningstyp: Lektion \\nID 3\r\nEND:VEVENT\r\n"
    "BEGIN:VEVENT\r\nDTSTART:20261112T091500Z\r\nSUMMARY:TFYA93\\, LE\\, D2\\, Grupp A\r\n"
    "DESCRIPTION:Kurs: Mekanik \\nInformation: Le 2 \\nUndervisningstyp: Lektion \\nID 4\r\nEND:VEVENT\r\n"
    "BEGIN:VEVENT\r\nDTSTART:20261202T224500Z\r\nSUMMARY:TDDD70\\, INL\\, D2\r\n"
    "DESCRIPTION:Kurs: Ingenjörsprofessionalism \\nInformation: Deadline inlämning \\nUndervisningstyp: Inlämning \\nID 5\r\nEND:VEVENT\r\n"
    "BEGIN:VEVENT\r\nDTSTART:20261208T121500Z\r\nSUMMARY:TDDD70\\, SE\\, OBL\r\n"
    "DESCRIPTION:Kurs: Ingenjörsprofessionalism \\nInformation: Dialogseminarium: obligatorisk närvaro - D06 \\nUndervisningstyp: Seminarium \\nID 6\r\nEND:VEVENT\r\n"
    "BEGIN:VEVENT\r\nDTSTART:20261209T121500Z\r\nSUMMARY:TDDD70\\, SE\\, OBL\r\n"
    "DESCRIPTION:Kurs: Ingenjörsprofessionalism \\nInformation: Dialogseminarium: obligatorisk närvaro - D07 \\nUndervisningstyp: Seminarium \\nID 7\r\nEND:VEVENT\r\n"
    "END:VCALENDAR\r\n"
)


class TestTimeEdit(unittest.TestCase):

    def setUp(self):
        self._old = os.environ.pop("TIMEEDIT_GRUPPER", None)

    def tearDown(self):
        os.environ.pop("TIMEEDIT_GRUPPER", None)
        if self._old is not None:
            os.environ["TIMEEDIT_GRUPPER"] = self._old

    def test_parse(self):
        events = parse_ics(ICS)
        self.assertEqual(len(events), 7)
        le = events[0]
        self.assertEqual((le.course, le.course_name, le.kind, le.info), ("TATA24", "Linjär algebra", "Lektion", "Le4"))
        self.assertEqual(le.location, "A1")
        self.assertEqual(events[2].groups, ["Grupp B"])
        self.assertEqual(events[5].groups, ["D06"])

    def test_filter_skips_lectures_and_other_groups(self):
        os.environ["TIMEEDIT_GRUPPER"] = "Grupp B, D06"
        events, skipped = relevant_events(date(2026, 11, 1), date(2026, 12, 31), ICS)
        infos = [(e.course, e.info) for e in events]
        self.assertIn(("TATA24", "Le4"), infos)
        self.assertNotIn("Föreläsning", [e.kind for e in events])
        self.assertEqual([e.groups for e in events if e.course == "TFYA93"], [["Grupp B"]])
        self.assertIn(("TDDD70", "Deadline inlämning"), infos)
        self.assertEqual(len([e for e in events if e.course == "TDDD70"]), 2)  # inlämning + D06
        self.assertEqual(skipped, 0)

    def test_without_groups_group_events_are_skipped_and_counted(self):
        events, skipped = relevant_events(date(2026, 11, 1), date(2026, 12, 31), ICS)
        self.assertTrue(all(not e.groups for e in events))
        self.assertEqual(skipped, 4)

    def test_course_can_show_extra_types(self):
        extra = {"TATA24": {"föreläsning"}}
        events, _ = relevant_events(date(2026, 11, 1), date(2026, 12, 31), ICS, extra_types=extra)
        self.assertIn("Föreläsning", [e.kind for e in events if e.course == "TATA24"])
        self.assertEqual(extra_types([parse_course("---\nkurs: X\nvisa: Föreläsning\n---\n")]),
                         {"X": {"föreläsning"}})

    def test_mandatory_items_shown_further_ahead_than_routine(self):
        os.environ["TIMEEDIT_GRUPPER"] = "Grupp B, D06"
        events, _ = relevant_events(date(2026, 11, 20), date(2026, 12, 11), ICS)
        text = week_overview([], date(2026, 11, 20), events)
        self.assertIn("Längre fram: ons 02/12", text)          # inlämning om 12 dagar
        self.assertIn("Längre fram: tis 08/12", text)          # obligatoriskt seminarium

    def test_reading_section_shows_next_item(self):
        c = parse_course("---\nkurs: X\n---\n## Läsning\n- [x] Kap 1\n- [ ] Kap 2\n- [ ] Kap 3\n")
        text = week_overview([c], TODAY)
        self.assertIn("Nästa i Läsning: Kap 2", text)
        self.assertNotIn("Kap 3", text)

    def test_utc_converted_to_local_time(self):
        ev = parse_ics(ICS)[0]
        expected = datetime(2026, 11, 11, 7, 15, tzinfo=timezone.utc).astimezone().replace(tzinfo=None)
        self.assertEqual(ev.start, expected)


if __name__ == "__main__":
    unittest.main()
