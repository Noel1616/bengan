"""
test_planner.py – Tester för veckoplanen (skills/study/planner.py): förslag, missade kort,
dålig dag och avbockning. Påhittade kurser och schema, inget sparas på riktigt.

Kör från projektroten med:  python -m unittest discover tests -v
"""

import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

from skills.study import planner as pl
from skills.study.course_notes import parse_course
from skills.study.timeedit import Event

MONDAY = date(2026, 11, 23)

MATTE = """---
kurs: TATA24
namn: Linjär algebra
alias: matte
---
## Lektioner
- [x] Le 12 – Avbildningar
- [ ] Le 13 – Mer avbildningar
- [ ] Le 14 – Nollrum
## Deadlines
- [ ] Tentamen – deadline: 2027-01-16
"""

MEK = """---
kurs: TFYA93
namn: Mekanik
alias: mekanik
---
## Lektioner
- [ ] Le 4 – Energi
## Röda
- [ ] Efter MJ6: röda 14.5 – mål: 2026-11-25
## Inför lektionerna
- [ ] Inför Le 4: häftet L4 1–6 – mål: 2026-11-25
## Deadlines
- [ ] Inlämning uppsats – deadline: 2026-11-27
"""


def lesson(course: str, info: str, day: date, hour: int = 10) -> Event:
    return Event(course=course, course_name="", kind="Lektion", info=info,
                 start=datetime(day.year, day.month, day.day, hour, 15))


def card(title: str, day: date, slot: str = "fm", minutes: int = 60, **kw) -> dict:
    return pl.new_card(title, day, slot, minutes, **kw)


class SuggestTest(unittest.TestCase):
    def setUp(self):
        self.courses = [parse_course(MATTE), parse_course(MEK)]
        self.events = [lesson("TATA24", "Le13", MONDAY + timedelta(days=2)),   # ons
                       lesson("TATA24", "Le14", MONDAY + timedelta(days=4)),   # fre
                       lesson("TFYA93", "Le 4", MONDAY + timedelta(days=3), 15)]

    def test_cards_land_before_they_are_due(self):
        plan = pl.empty_plan()
        pl.suggest(plan, self.courses, self.events, MONDAY, MONDAY)
        by_title = {c["title"]: c for c in plan["cards"]}
        self.assertEqual(by_title["Le 13 – Mer avbildningar"]["day"], "2026-11-24")   # dagen före
        self.assertEqual(by_title["Efter MJ6: röda 14.5"]["day"], "2026-11-25")      # målets dag
        uppsats = by_title["Inlämning uppsats"]
        self.assertEqual((uppsats["day"], uppsats["slot"]), ("2026-11-26", "em"))

    def test_skips_exams_and_lessons_with_own_prep_row(self):
        plan = pl.empty_plan()
        pl.suggest(plan, self.courses, self.events, MONDAY, MONDAY)
        titles = [c["title"] for c in plan["cards"]]
        self.assertNotIn("Tentamen", titles)
        self.assertNotIn("Le 4 – Energi", titles)          # "Inför Le 4" räcker
        self.assertIn("Inför Le 4: häftet L4 1–6", titles)

    def test_does_not_suggest_twice_or_what_was_removed(self):
        plan = pl.empty_plan()
        pl.suggest(plan, self.courses, self.events, MONDAY, MONDAY)
        removed = next(c for c in plan["cards"] if c["label"] == "Le 14")
        self.assertEqual(removed["key"], "TATA24|Le 14")
        pl.remove(plan, removed)
        self.assertEqual(pl.suggest(plan, self.courses, self.events, MONDAY, MONDAY), 0)

    def test_full_day_pushes_card_earlier(self):
        plan = pl.empty_plan()
        tuesday = MONDAY + timedelta(days=1)
        plan["cards"].append(card("Redan planerat", tuesday, minutes=pl.FM_MINUTES))
        pl.suggest(plan, self.courses, self.events, MONDAY, MONDAY)
        le13 = next(c for c in plan["cards"] if c["label"] == "Le 13")
        self.assertEqual(le13["day"], MONDAY.isoformat())

    def test_no_suggestions_on_sunday_afternoon(self):
        self.assertEqual(pl.capacity(MONDAY + timedelta(days=6), "em", []), 0)
        self.assertGreater(pl.capacity(MONDAY + timedelta(days=6), "em", [], use_buffer=True), 0)

    def test_passes_in_schedule_take_room(self):
        friday = MONDAY + timedelta(days=4)
        # 8–12 minus ett pass = 135 min kvar, mindre än taket på 180
        self.assertEqual(pl.capacity(friday, "fm", self.events), 240 - pl.PASS_MINUTES)
        # Ett pass på eftermiddagen lämnar ändå plats för hela taket (13–18)
        self.assertEqual(pl.capacity(MONDAY + timedelta(days=3), "em", self.events), pl.EM_MINUTES)


    def test_skipped_pass_takes_no_room(self):
        friday = MONDAY + timedelta(days=4)
        plan = pl.empty_plan()
        key = pl.fixed_passes(self.events, friday)[0]["key"]
        pl.skip_pass(plan, key, True)
        self.assertEqual(pl.capacity(friday, "fm", self.events, skipped=plan["skipped_passes"]), pl.FM_MINUTES)
        pl.skip_pass(plan, key, False)
        self.assertEqual(plan["skipped_passes"], [])


    def test_long_lesson_is_split_after_lecture_review(self):
        matte = parse_course(MATTE.replace("alias: matte", "alias: matte\nlektionstid: 180\ngenomgång: 60"))
        plan = pl.empty_plan()
        pl.suggest(plan, [matte], self.events, MONDAY, MONDAY)
        le13 = [c for c in plan["cards"] if c["key"].startswith("TATA24|Le 13")]
        self.assertEqual([c["title"] for c in le13],
                         ["Gå igenom föreläsningen till Le 13 – Mer avbildningar",
                          "Le 13 – Mer avbildningar (del 1 av 2)", "Le 13 – Mer avbildningar (del 2 av 2)"])
        self.assertEqual([c["minutes"] for c in le13], [60, 90, 90])
        days = [c["day"] for c in le13]
        self.assertEqual(days, sorted(days))                 # i ordning
        self.assertLess(le13[1]["day"], le13[2]["day"])      # del 2 dagen efter del 1
        self.assertEqual([c["label"] for c in le13], ["", "", "Le 13"])   # bara sista bockar av

    def test_review_card_before_red_tasks(self):
        mek = parse_course(MEK.replace("alias: mekanik", "alias: mekanik\ngenomgång: 90"))
        plan = pl.empty_plan()
        pl.suggest(plan, [mek], self.events, MONDAY, MONDAY)
        titles = [c["title"] for c in plan["cards"]]
        self.assertLess(titles.index("Gå igenom MJ6"), titles.index("Efter MJ6: röda 14.5"))


    def test_late_work_spreads_over_coming_days(self):
        late = "\n".join(f"- [ ] Efter MJ{n}: röda – mål: 2026-11-1{n}" for n in range(1, 6))
        mek = parse_course(MEK.replace("## Röda", "## Röda\n" + late))
        plan = pl.empty_plan()
        sunday = MONDAY + timedelta(days=6)
        pl.suggest(plan, [mek], [], MONDAY, sunday)          # veckan är nästan slut
        for day in {c["day"] for c in plan["cards"]}:
            self.assertLessEqual(pl.used(plan, date.fromisoformat(day), "fm"), pl.FM_MINUTES)
        self.assertGreater(max(c["day"] for c in plan["cards"]), sunday.isoformat())


    def test_control_task_puts_lecture_and_prep_first(self):
        mek = parse_course(MEK.replace("alias: mekanik", "alias: mekanik\ngenomgång: 90")
                           .replace("- [ ] Le 4 – Energi", "- [ ] Le 4 – Energi (MJ5)")
                           + "- [ ] UPG1 kontrolluppgift på Le 4, bonus – deadline: 2026-11-26\n")
        plan = pl.empty_plan()
        pl.suggest(plan, [mek], self.events, MONDAY, MONDAY)
        titles = [c["title"] for c in plan["cards"]]
        self.assertEqual(titles[:2], ["Gå igenom MJ5", "Inför Le 4: häftet L4 1–6 – kontrolluppgift (bonus)"])
        self.assertNotIn("UPG1 kontrolluppgift på Le 4, bonus", titles)
        review, prep = plan["cards"][:2]
        self.assertLessEqual(prep["day"], "2026-11-26")   # senast lektionsdagen (Le 4 kl 15.15)
        # Genomgången före häftet, även samma dag (förmiddag före eftermiddag)
        self.assertLessEqual((review["day"], review["slot"] == "em"), (prep["day"], prep["slot"] == "em"))


class RollOverTest(unittest.TestCase):
    def test_missed_cards_move_to_first_day_with_room_nearest_deadline_first(self):
        plan = pl.empty_plan()
        today = MONDAY + timedelta(days=1)
        late = card("Utan deadline", MONDAY, minutes=120)
        urgent = card("Bråttom", MONDAY, minutes=120, due=today + timedelta(days=1))
        plan["cards"] += [late, urgent]
        self.assertTrue(pl.roll_over(plan, today, []))
        self.assertEqual(urgent["day"], today.isoformat())           # först på plats idag
        self.assertEqual(late["day"], (today + timedelta(days=1)).isoformat())
        self.assertEqual((late["moved"], urgent["moved"]), (1, 1))

    def test_missed_course_card_takes_next_pass_and_the_rest_shift(self):
        # Matte mån fm, tis fm, ons em, tor fm. Le 14 på måndagen blev inte gjord.
        plan = pl.empty_plan()
        days = [MONDAY + timedelta(days=i) for i in range(5)]
        le14 = card("Le 14", days[0], code="TATA24", label="Le 14")
        le15 = card("Le 15", days[1], code="TATA24", label="Le 15")
        gen16 = card("Gå igenom Le 16", days[2], "em", code="TATA24")
        le16 = card("Le 16", days[3], code="TATA24", label="Le 16")
        mek = card("Efter MJ7", days[1], code="TFYA93", label="Efter MJ7")
        plan["cards"] += [le14, le15, mek, gen16, le16]
        pl.roll_over(plan, days[1], [])
        place = lambda c: (c["day"], c["slot"])
        self.assertEqual(place(le14), (days[1].isoformat(), "fm"))      # nästa mattepass
        self.assertEqual(place(le15), (days[2].isoformat(), "em"))
        self.assertEqual(place(gen16), (days[3].isoformat(), "fm"))
        self.assertEqual(place(le16), (days[4].isoformat(), "fm"))      # efter sista passet
        self.assertEqual(place(mek), (days[1].isoformat(), "fm"))       # annan kurs rörs inte
        self.assertEqual((le14["moved"], le15["moved"]), (1, 0))        # bara det missade räknas

    def test_several_missed_keep_their_order(self):
        plan = pl.empty_plan()
        mon, tue, wed = (MONDAY + timedelta(days=i) for i in range(3))
        a = card("Le 13", mon, code="TATA24")
        b = card("Le 14", mon, "em", code="TATA24")
        c = card("Le 15", wed, code="TATA24")
        plan["cards"] += [a, b, c]
        pl.roll_over(plan, tue, [])
        self.assertEqual([x["title"] for x in sorted(plan["cards"], key=lambda x: (x["day"], x["slot"]))],
                         ["Le 13", "Le 14", "Le 15"])
        self.assertEqual(a["day"], wed.isoformat())                     # Le 13 tar Le 15:s pass
        self.assertGreater(b["day"], wed.isoformat())

    def test_reorder_course_puts_lessons_in_order(self):
        # Som i den riktiga planen: Le 13 (redan varit, utan datum) hamnade sist,
        # och genomgången av Le 14 efter Le 14 del 1
        plan = pl.empty_plan()
        d = [MONDAY + timedelta(days=i) for i in range(5)]
        due14, due15 = MONDAY - timedelta(days=5), MONDAY + timedelta(days=2)
        mk = lambda key, day, slot, due: card(key, day, slot, key=key, code="TATA24", due=due, manual=False)
        cards = [mk("TATA24|Le 14|1", d[0], "fm", due14), mk("TATA24|Le 15|genomgång", d[1], "em", due15),
                 mk("TATA24|Le 14", d[2], "fm", due14), mk("TATA24|Le 14|genomgång", d[2], "em", due14),
                 mk("TATA24|Le 13|1", d[4], "fm", None)]
        dragged = card("Eget mattekort", d[3], code="TATA24")          # dragit själv: rörs inte
        plan["cards"] += cards + [dragged]
        self.assertEqual(pl.reorder_course(plan, "TATA24", MONDAY), 5)
        in_order = sorted(cards, key=lambda c: (c["day"], c["slot"] == "em"))
        self.assertEqual([c["key"] for c in in_order],
                         ["TATA24|Le 13|1", "TATA24|Le 14|genomgång", "TATA24|Le 14|1",
                          "TATA24|Le 14", "TATA24|Le 15|genomgång"])
        self.assertEqual(dragged["day"], d[3].isoformat())

    def test_ticked_lesson_finishes_its_parts(self):
        plan = pl.empty_plan()
        part = card("Le 13 (del 1 av 2)", MONDAY, key="TATA24|Le 13|1", code="TATA24")
        other = card("Le 14 (del 1 av 2)", MONDAY, key="TATA24|Le 14|1", code="TATA24")
        plan["cards"] += [part, other]
        course = parse_course("---\nkurs: TATA24\n---\n## Lektioner\n- [x] Le 13 – A\n- [ ] Le 14 – B\n")
        self.assertTrue(pl.sync_from_notes(plan, [course]))
        self.assertEqual((part["done"], other["done"]), (True, False))

    def test_done_cards_stay(self):
        plan = pl.empty_plan()
        done = card("Klar", MONDAY)
        done["done"] = True
        plan["cards"].append(done)
        self.assertFalse(pl.roll_over(plan, MONDAY + timedelta(days=1), []))
        self.assertEqual(done["day"], MONDAY.isoformat())

    def test_day_with_nothing_done_gives_restart(self):
        plan = pl.empty_plan()
        plan["cards"] += [card("Stort", MONDAY, minutes=90), card("Litet", MONDAY, minutes=20)]
        tuesday = MONDAY + timedelta(days=1)
        pl.roll_over(plan, tuesday, [])
        self.assertTrue(pl.restart(plan, tuesday))
        view = pl.week_view(plan, MONDAY, tuesday, [])
        first = view["days"][1]["slots"]["fm"]["cards"][0]
        self.assertEqual(first["title"], "Litet")       # det minsta kortet först

    def test_day_with_something_done_is_not_missed(self):
        plan = pl.empty_plan()
        done = card("Klar", MONDAY)
        done["done"] = True
        plan["cards"] += [done, card("Inte klar", MONDAY)]
        pl.roll_over(plan, MONDAY + timedelta(days=1), [])
        self.assertFalse(pl.restart(plan, MONDAY + timedelta(days=1)))

    def test_bad_day_keeps_most_important_card(self):
        plan = pl.empty_plan()
        keep = card("Deadline imorgon", MONDAY, due=MONDAY + timedelta(days=1))
        other = card("Kan vänta", MONDAY)
        plan["cards"] += [other, keep]
        pl.set_bad_day(plan, MONDAY, True, [])
        self.assertEqual(keep["day"], MONDAY.isoformat())
        self.assertEqual(other["day"], (MONDAY + timedelta(days=1)).isoformat())
        # En dålig dag räknas inte som missad
        pl.roll_over(plan, MONDAY + timedelta(days=1), [])
        self.assertFalse(pl.restart(plan, MONDAY + timedelta(days=1)))


class EditTest(unittest.TestCase):
    def test_move_puts_card_before_other_and_marks_manual(self):
        plan = pl.empty_plan()
        a, b, c = card("A", MONDAY), card("B", MONDAY), card("C", MONDAY, manual=False)
        plan["cards"] += [a, b, c]
        pl.move(plan, c, MONDAY, "fm", before_id=a["id"])
        self.assertEqual([x["title"] for x in plan["cards"]], ["C", "A", "B"])
        self.assertTrue(c["manual"])

    def test_done_follows_course_note(self):
        courses = [parse_course(MATTE.replace("[ ] Le 13", "[x] Le 13"))]
        plan = pl.empty_plan()
        le13 = card("Le 13", MONDAY, code="TATA24", label="Le 13")
        plan["cards"].append(le13)
        self.assertTrue(pl.sync_from_notes(plan, courses))
        self.assertTrue(le13["done"])

    def test_save_and_load(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "plan.json"
            plan = pl.empty_plan()
            plan["cards"].append(card("Å ä ö", MONDAY))
            pl.save(plan, path)
            self.assertEqual(pl.load(path)["cards"][0]["title"], "Å ä ö")

    def test_markdown_lists_passes_and_cards(self):
        plan = pl.empty_plan()
        plan["cards"].append(card("Uppsats: disposition", MONDAY, "em", 30))
        text = pl.markdown(plan, MONDAY, [lesson("TATA24", "Le13", MONDAY)])
        self.assertIn("## Måndag 23 november", text)
        self.assertIn("- *10.15 Lektion Le13 (TATA24)*", text)
        self.assertIn("- [ ] Eftermiddag: Uppsats: disposition · 30 min", text)


if __name__ == "__main__":
    unittest.main()
