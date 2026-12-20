"""
test_finance.py – Enhetstester för ekonomidelen (skills/finance/).

Använder ENBART påhittad testdata – inga riktiga bankfiler läses.
Kör från projektroten med:  python -m unittest discover tests -v

Testar:
  TestCsvReader      – läsning, parsning, felhantering
  TestCategorizer    – nyckelordsmatchning, okänd kategori
  TestStats          – månadsgruppering, summering, snittberäkning
  TestWishlist       – månadsberäkning, avrundning uppåt
  TestAiScrubber     – att känsliga siffror rensas bort
  TestIncome         – planerad inkomst (CSN) per månad och period
  TestSuggester      – att AI-svar valideras och att bara butiksnamn skickas
  TestForecast       – vanlig månad, kvar denna månad, saldo och sommarbuffert
"""

import os
import tempfile
import unittest
from decimal import Decimal
from datetime import datetime

from skills.finance.csv_reader import read_csv
from skills.finance.categorizer import (
    categorize, categorize_all, counts_as_income, is_swish_person, merchant_name,
    OWN_TRANSFER, SWISH_SHARED,
)
from skills.finance.suggester import parse_reply, is_sendable
from skills.finance.forecast import add_months, typical_month, latest_account_balance, build_forecast
from skills.finance.stats import group_by_month, summarise_month, average_stats, monthly_summaries
from skills.finance.income import planned_income_for_month, planned_income_between
from skills.finance.wishlist import months_to_afford, analyse_wishlist
from skills.finance.ai_client import _scrub_numbers


# ---------------------------------------------------------------------------
# Hjälpfunktion: skapa en CSV-sträng och låt read_csv läsa den via en fil
# ---------------------------------------------------------------------------

def _make_temp_csv(content: str, tmp_path: str) -> str:
    """Skriver content till en temporär fil och returnerar sökvägen."""
    with open(tmp_path, "w", encoding="utf-8") as f:
        f.write(content)
    return tmp_path


# ---------------------------------------------------------------------------
# Testdata – transaktioner med blandade kategorier
# ---------------------------------------------------------------------------

FAKE_TRANSACTIONS = [
    {"date": datetime(2025, 3, 1),  "description": "ICA Maxi",        "amount": Decimal("-450.00"), "category": "mat"},
    {"date": datetime(2025, 3, 5),  "description": "Spotify",         "amount": Decimal("-99.00"),  "category": "prenumerationer"},
    {"date": datetime(2025, 3, 10), "description": "SL Månadskortet", "amount": Decimal("-890.00"), "category": "transport"},
    {"date": datetime(2025, 3, 15), "description": "Arbetsgivare AB", "amount": Decimal("22000.00"),"category": "inkomst"},
    {"date": datetime(2025, 3, 20), "description": "Okänd butik XYZ", "amount": Decimal("-200.00"), "category": "okänd"},
    # April
    {"date": datetime(2025, 4, 1),  "description": "Willys",          "amount": Decimal("-320.00"), "category": "mat"},
    {"date": datetime(2025, 4, 15), "description": "Arbetsgivare AB", "amount": Decimal("22000.00"),"category": "inkomst"},
    {"date": datetime(2025, 4, 20), "description": "Elgiganten",      "amount": Decimal("-1500.00"),"category": "pryl"},
]


# ===========================================================================
class TestCsvReader(unittest.TestCase):
    """Testar csv_reader.read_csv() – SEB:s semikolonformat"""

    HDR = "Bokföringsdatum;Valutadatum;Verifikationsnummer;Text;Belopp;Saldo\n"

    def setUp(self):
        # Egen temporär mapp per test som städas bort automatiskt
        self._tmpdir = tempfile.TemporaryDirectory()
        self.TMP = os.path.join(self._tmpdir.name, "test.csv")

    def tearDown(self):
        self._tmpdir.cleanup()

    def test_reads_valid_csv(self):
        """Ska returnera korrekt antal rader och rätt Decimal-belopp."""
        content = (
            self.HDR
            + "2025-03-01;2025-03-01;1111111111;HEMKOP LINKO/25-03-01;-450.500;1000.000\n"
            + "2025-03-05;2025-03-05;2222222222;SPOTIFY;-99.000;550.000\n"
        )
        path = _make_temp_csv(content, self.TMP)
        result = read_csv(path)

        self.assertEqual(len(result), 2)
        self.assertEqual(result[0]["amount"], Decimal("-450.500"))
        self.assertEqual(result[1]["description"], "SPOTIFY")
        self.assertIsInstance(result[0]["date"], datetime)

    def test_missing_column_raises(self):
        """Ska kasta ValueError om en obligatorisk kolumn saknas."""
        content = "Bokföringsdatum;Text;Saldo\n2025-03-01;ICA;1000\n"
        path = _make_temp_csv(content, self.TMP)
        with self.assertRaises(ValueError):
            read_csv(path)

    def test_bad_date_raises(self):
        """Ska kasta ValueError vid felaktigt datumformat."""
        content = self.HDR + "13/03/2025;2025-03-13;000;ICA;-100.000;900.000\n"
        path = _make_temp_csv(content, self.TMP)
        with self.assertRaises(ValueError):
            read_csv(path)

    def test_bad_amount_raises(self):
        """Ska kasta ValueError om beloppet inte är ett tal."""
        content = self.HDR + "2025-03-01;2025-03-01;000;ICA;hundra;900.000\n"
        path = _make_temp_csv(content, self.TMP)
        with self.assertRaises(ValueError):
            read_csv(path)

    def test_missing_file_raises(self):
        """Ska kasta FileNotFoundError om filen inte finns."""
        with self.assertRaises(FileNotFoundError):
            read_csv(os.path.join(self._tmpdir.name, "finns_inte.csv"))

    def test_strips_trailing_date_from_description(self):
        """Bankens '/26-10-10'-suffix ska klippas bort från beskrivningen."""
        content = self.HDR + "2025-03-01;2025-03-01;000;HEMKOP LINKO/25-03-01;-67.000;500.000\n"
        path = _make_temp_csv(content, self.TMP)
        result = read_csv(path)
        self.assertEqual(result[0]["description"], "HEMKOP LINKO")

    def test_positive_amount_income(self):
        """Positivt belopp ska läsas korrekt (inkomst)."""
        content = self.HDR + "2025-03-15;2025-03-15;000;NOEL HOFLIN;22000.000;22000.000\n"
        path = _make_temp_csv(content, self.TMP)
        result = read_csv(path)
        self.assertEqual(result[0]["amount"], Decimal("22000.000"))

    def test_reads_balance(self):
        """Saldot ska läsas in när kolumnen finns."""
        content = self.HDR + "2025-03-01;2025-03-01;000;ICA;-100.000;900.500\n"
        path = _make_temp_csv(content, self.TMP)
        self.assertEqual(read_csv(path)[0]["balance"], Decimal("900.500"))



# ===========================================================================
class TestCategorizer(unittest.TestCase):
    """Testar categorizer.categorize() och categorize_all()"""

    # Minimal nyckelordslista för testerna – oberoende av categories.json
    KEYWORDS = {
        "mat":       ["ica", "willys", "coop"],
        "fast":      ["spotify", "hyra"],
        "transport": ["sl ", "uber"],
        "inkomst":   ["lön", "arbetsgivare"],
        "okänd":     [],  # okänd är fallback, behöver inga nyckelord
    }

    def test_known_keyword_matches(self):
        self.assertEqual(categorize("ICA Maxi", self.KEYWORDS), "mat")

    def test_case_insensitive(self):
        self.assertEqual(categorize("SPOTIFY PREMIUM", self.KEYWORDS), "fast")

    def test_partial_match(self):
        """Nyckelord ska matcha som delsträngar."""
        self.assertEqual(categorize("Willys Hemma AB", self.KEYWORDS), "mat")

    def test_unknown_returns_okand(self):
        self.assertEqual(categorize("Mystisk Butik 42", self.KEYWORDS), "okänd")

    def test_trailing_space_keyword_is_whole_word(self):
        """'el ' (elräkning) får inte träffa mitt i 'Noel Hoflin'."""
        keywords = {"fast": ["el "]}
        self.assertEqual(categorize("NOEL HOFLIN", keywords), "okänd")
        self.assertEqual(categorize("EL VATTENFALL", keywords), "fast")

    def test_keyword_matches_start_of_word_only(self):
        """'ica' ska träffa 'ICA Maxi' men inte 'Musica'."""
        self.assertEqual(categorize("MUSICA AB", self.KEYWORDS), "okänd")
        self.assertEqual(categorize("K*ICA NARA", self.KEYWORDS), "mat")

    def test_learned_rule_wins_over_keywords(self):
        """Inlärda regler ska gälla även om en standardkategori också matchar."""
        learned = {"ica maxi": "pryl"}
        self.assertEqual(categorize("ICA Maxi", self.KEYWORDS, learned), "pryl")

    def test_merchant_name_strips_card_prefix(self):
        self.assertEqual(merchant_name("K*SUPER  COLB"), "SUPER COLB")
        self.assertEqual(merchant_name("Vinted"), "VINTED")

    def test_rule_from_clean_name_matches_prefixed_text(self):
        """En regel sparad som 'super colb' ska träffa 'K*SUPER COLB'."""
        self.assertEqual(categorize("K*SUPER COLB", {}, {"super colb": "matbutik"}), "matbutik")

    def test_rule_matches_text_with_double_spaces(self):
        """Regeln sparas med ett mellanslag, men banken kan skriva två."""
        rules = {"anthropic claude sub": "prenumerationer"}
        self.assertEqual(categorize("ANTHROPIC  CLAUDE SUB", {}, rules), "prenumerationer")

    def test_swish_person_goes_to_shared(self):
        self.assertEqual(categorize("46701234567", self.KEYWORDS), SWISH_SHARED)

    def test_swish_contact_category_wins(self):
        """En namngiven kontakt med egen kategori ska gälla före standard."""
        self.assertEqual(categorize("46701234567", self.KEYWORDS, {"46701234567": "mat"}), "mat")

    def test_swish_company_is_not_person(self):
        """123-nummer är företag och föreningar, inte privatpersoner."""
        self.assertFalse(is_swish_person("1236673685"))
        self.assertTrue(is_swish_person("46701234567"))

    def test_categorize_all_adds_field(self):
        """categorize_all ska lägga till 'category' på varje transaktion."""
        txs = [
            {"date": datetime(2025, 3, 1), "description": "ICA", "amount": Decimal("-100")},
            {"date": datetime(2025, 3, 2), "description": "Lön",  "amount": Decimal("20000")},
        ]
        result = categorize_all(txs)  # använder riktiga categories.json
        self.assertIn("category", result[0])
        self.assertIn("category", result[1])

    def test_categorize_all_does_not_mutate(self):
        """Originallistan ska inte modifieras."""
        txs = [{"date": datetime(2025, 3, 1), "description": "ICA", "amount": Decimal("-100")}]
        original_keys = set(txs[0].keys())
        categorize_all(txs)
        self.assertEqual(set(txs[0].keys()), original_keys)


# ===========================================================================
class TestStats(unittest.TestCase):
    """Testar stats.py: gruppering, summering, snitt"""

    def test_group_by_month_correct_keys(self):
        groups = group_by_month(FAKE_TRANSACTIONS)
        self.assertIn("2025-03", groups)
        self.assertIn("2025-04", groups)
        self.assertEqual(len(groups), 2)

    def test_group_by_month_count(self):
        groups = group_by_month(FAKE_TRANSACTIONS)
        self.assertEqual(len(groups["2025-03"]), 5)
        self.assertEqual(len(groups["2025-04"]), 3)

    def test_summarise_month_inkomst(self):
        """Inkomst ska summeras korrekt (22 000 kr)."""
        march = [tx for tx in FAKE_TRANSACTIONS if tx["date"].month == 3]
        summary = summarise_month(march)
        self.assertEqual(summary["inkomst"], Decimal("22000.00"))

    def test_summarise_month_fast(self):
        """Fasta kostnader: bara Spotify (99 kr) i mars."""
        march = [tx for tx in FAKE_TRANSACTIONS if tx["date"].month == 3]
        summary = summarise_month(march)
        self.assertEqual(summary["fast"], Decimal("99.00"))

    def test_summarise_month_rorlig(self):
        """Rörliga kostnader: ICA (450) + SL (890) + Okänd (200) = 1540."""
        march = [tx for tx in FAKE_TRANSACTIONS if tx["date"].month == 3]
        summary = summarise_month(march)
        self.assertEqual(summary["rorlig"], Decimal("1540.00"))

    def test_average_stats_two_months(self):
        """Snittinkomst över 2 månader med 22 000 kr vardera = 22 000."""
        summaries = monthly_summaries(FAKE_TRANSACTIONS)
        avg = average_stats(summaries)
        self.assertEqual(avg["snitt_inkomst"], Decimal("22000.00"))

    def test_own_transfer_is_ignored(self):
        """Överföringar mellan egna konton ska varken vara inkomst eller utgift."""
        txs = [
            {"date": datetime(2025, 3, 1), "description": "Eget konto", "amount": Decimal("5000"), "category": OWN_TRANSFER},
            {"date": datetime(2025, 3, 2), "description": "Eget konto", "amount": Decimal("-2000"), "category": OWN_TRANSFER},
        ]
        summary = summarise_month(txs)
        self.assertEqual(summary, {"inkomst": Decimal("0"), "fast": Decimal("0"), "rorlig": Decimal("0")})

    def test_swish_back_from_friend_reduces_spending(self):
        """Swish in från en vän är återbetalning, inte inkomst."""
        txs = [
            {"date": datetime(2025, 3, 1), "description": "Restaurang", "amount": Decimal("-600"), "category": "restaurang & café"},
            {"date": datetime(2025, 3, 1), "description": "46701234567", "amount": Decimal("200"), "category": SWISH_SHARED},
            {"date": datetime(2025, 3, 2), "description": "46701234567", "amount": Decimal("-100"), "category": SWISH_SHARED},
        ]
        summary = summarise_month(txs)
        self.assertEqual(summary["inkomst"], Decimal("0"))
        self.assertEqual(summary["rorlig"], Decimal("500"))   # 600 - 200 + 100

    def test_counts_as_income(self):
        self.assertTrue(counts_as_income({"amount": Decimal("100"), "category": "inkomst"}))
        self.assertTrue(counts_as_income({"amount": Decimal("100"), "category": "okänd"}))
        self.assertFalse(counts_as_income({"amount": Decimal("100"), "category": "shopping"}))   # retur
        self.assertFalse(counts_as_income({"amount": Decimal("-100"), "category": "inkomst"}))

    def test_planned_income_added_per_month(self):
        """Planerad inkomst (t.ex. CSN) ska läggas till i månadens inkomst."""
        summaries = monthly_summaries(FAKE_TRANSACTIONS, lambda month: Decimal("13500"))
        self.assertEqual(summaries["2025-03"]["inkomst"], Decimal("35500.00"))

    def test_average_stats_overskott(self):
        """Överskott = inkomst - (fast + rörlig), i snitt per månad.

        Mars: 22000 - (99 + 1540) = 20361
        April: 22000 - (0 + 1820) = 20180
        Snitt: (20361 + 20180) / 2 = 20270.50
        """
        summaries = monthly_summaries(FAKE_TRANSACTIONS)
        avg = average_stats(summaries)
        self.assertEqual(avg["snitt_overskott"], Decimal("20270.50"))

    def test_average_stats_empty(self):
        """Tom lista ska ge nollor utan krasch."""
        avg = average_stats({})
        self.assertEqual(avg["snitt_inkomst"], Decimal("0"))
        self.assertEqual(avg["snitt_fast"], Decimal("0"))


# ===========================================================================
class TestWishlist(unittest.TestCase):
    """Testar wishlist.months_to_afford() och analyse_wishlist()"""

    def test_exact_division(self):
        """1000 kr / 500 kr pott = exakt 2 månader."""
        self.assertEqual(months_to_afford(Decimal("1000"), Decimal("500")), Decimal("2"))

    def test_rounds_up(self):
        """1001 kr / 500 kr pott = 3 månader (avrundat uppåt)."""
        self.assertEqual(months_to_afford(Decimal("1001"), Decimal("500")), Decimal("3"))

    def test_small_price_big_pot(self):
        """Om potten är större än priset: 1 månad."""
        self.assertEqual(months_to_afford(Decimal("200"), Decimal("500")), Decimal("1"))

    def test_zero_pot_raises(self):
        with self.assertRaises(ValueError):
            months_to_afford(Decimal("1000"), Decimal("0"))

    def test_negative_price_raises(self):
        with self.assertRaises(ValueError):
            months_to_afford(Decimal("-500"), Decimal("1000"))

    def test_analyse_wishlist_length(self):
        """Ska returnera lika många resultat som indata."""
        items = [
            {"name": "Cykel",    "type": "engång", "amount": Decimal("4500")},
            {"name": "Gymkort",  "type": "månad",  "amount": Decimal("299")},
        ]
        results = analyse_wishlist(items, Decimal("1000"))
        self.assertEqual(len(results), 2)

    def test_analyse_wishlist_months_field(self):
        """Varje resultat ska ha nyckeln 'months_needed'."""
        items = [{"name": "Test", "type": "engång", "amount": Decimal("2000")}]
        results = analyse_wishlist(items, Decimal("500"))
        self.assertIn("months_needed", results[0])
        self.assertEqual(results[0]["months_needed"], Decimal("4"))


# ===========================================================================
class TestAiScrubber(unittest.TestCase):
    """Testar att _scrub_numbers() rengör känsliga siffror."""

    def test_removes_long_number(self):
        text = "Kontonummer 12345678901234 betalar räkningar"
        result = _scrub_numbers(text)
        self.assertNotIn("12345678901234", result)
        self.assertIn("[REDACTED]", result)

    def test_removes_personnummer(self):
        text = "Kund 850312-1234 handlade idag"
        result = _scrub_numbers(text)
        self.assertNotIn("850312-1234", result)
        self.assertIn("[REDACTED]", result)

    def test_short_numbers_kept(self):
        """Korta siffror (t.ex. priser) ska inte rensas."""
        text = "Handlade för 249 kr hos ICA"
        result = _scrub_numbers(text)
        self.assertEqual(result, text)  # ingen förändring

    def test_multiple_occurrences(self):
        """Flera känsliga nummer i samma text ska alla rensas."""
        text = "Konto 12345678901 och person 19850312-1234"
        result = _scrub_numbers(text)
        self.assertNotIn("12345678901", result)
        self.assertNotIn("19850312-1234", result)


# ===========================================================================
class TestIncome(unittest.TestCase):
    """Testar income.py med en påhittad CSN-plan."""

    PLAN = {
        "csn": {
            "default_monthly": 13500,
            "months_without_payout": [6, 7, 8],
            "payouts": {"2027-01": 20376},
        }
    }

    def test_known_payout_wins(self):
        self.assertEqual(planned_income_for_month("2027-01", self.PLAN), Decimal("20376"))

    def test_default_during_term(self):
        self.assertEqual(planned_income_for_month("2026-10", self.PLAN), Decimal("13500"))

    def test_nothing_in_summer(self):
        self.assertEqual(planned_income_for_month("2026-07", self.PLAN), Decimal("0"))

    def test_full_month_period_equals_month_amount(self):
        total = planned_income_between(datetime(2026, 10, 1), datetime(2026, 10, 31), self.PLAN)
        self.assertEqual(total.quantize(Decimal("1")), Decimal("13500"))

    def test_period_is_prorated(self):
        """Halva september = halva beloppet."""
        total = planned_income_between(datetime(2026, 9, 1), datetime(2026, 9, 15), self.PLAN)
        self.assertEqual(total.quantize(Decimal("1")), Decimal("6750"))

    # Utbetalningar från banken: hämtade från 2024-11, i dag är det november 2026
    BANK_PLAN = {
        "csn": {
            **PLAN["csn"],
            "payouts": {"2025-08": 13500, "2026-11": 13592, "2027-01": 20376},
            "bank_payouts": {"2025-08": Decimal("20100"), "2026-10": Decimal("13592")},
            "bank_from": "2024-11",
            "bank_until": "2026-11",
        }
    }

    def test_bank_wins_over_manual_for_past_months(self):
        self.assertEqual(planned_income_for_month("2025-08", self.BANK_PLAN), Decimal("20100"))
        self.assertEqual(planned_income_for_month("2026-10", self.BANK_PLAN), Decimal("13592"))

    def test_past_month_without_payout_is_zero(self):
        """Innan studierna började kom ingen CSN – ingen gissning ska läggas till."""
        self.assertEqual(planned_income_for_month("2025-03", self.BANK_PLAN), Decimal("0"))

    def test_current_and_future_months_use_plan(self):
        self.assertEqual(planned_income_for_month("2026-11", self.BANK_PLAN), Decimal("13592"))
        self.assertEqual(planned_income_for_month("2027-01", self.BANK_PLAN), Decimal("20376"))
        self.assertEqual(planned_income_for_month("2027-02", self.BANK_PLAN), Decimal("13500"))

    def test_current_month_uses_bank_once_paid(self):
        plan = {"csn": {**self.BANK_PLAN["csn"], "bank_payouts": {"2026-11": Decimal("13600")}}}
        self.assertEqual(planned_income_for_month("2026-11", plan), Decimal("13600"))

    def test_csn_text_matches_seb(self):
        from skills.finance.income import CSN_TEXT
        for text in ("STUDSTÖD", "STUDIESTÖD", "CSN"):
            self.assertTrue(CSN_TEXT.search(text), text)
        self.assertFalse(CSN_TEXT.search("K*ICA NARA"))


# ===========================================================================
class TestSuggester(unittest.TestCase):
    """Testar att AI-svaret valideras innan det används."""

    NAMES = ["VINTED", "OLSTUGAN UPP"]
    CATEGORIES = ["pryl", "utemat/utedryck"]

    def test_valid_reply(self):
        reply = '```json\n{"VINTED": "pryl", "OLSTUGAN UPP": "utemat/utedryck"}\n```'
        self.assertEqual(parse_reply(reply, self.NAMES, self.CATEGORIES),
                         {"VINTED": "pryl", "OLSTUGAN UPP": "utemat/utedryck"})

    def test_unknown_category_is_dropped(self):
        reply = '{"VINTED": "hemligt", "OLSTUGAN UPP": "okänd"}'
        self.assertEqual(parse_reply(reply, self.NAMES, self.CATEGORIES), {})

    def test_names_not_asked_are_dropped(self):
        """AI:n får inte hitta på regler för butiker vi inte frågade om."""
        reply = '{"VINTED": "pryl", "ICA": "pryl"}'
        self.assertEqual(parse_reply(reply, self.NAMES, self.CATEGORIES), {"VINTED": "pryl"})

    def test_garbage_reply(self):
        self.assertEqual(parse_reply("Jag vet inte", self.NAMES, self.CATEGORIES), {})

    def test_numbers_are_not_sent(self):
        """Swish- och kontonummer ska aldrig skickas till AI:n."""
        self.assertFalse(is_sendable("46701234567"))
        self.assertFalse(is_sendable("651348130540"))
        self.assertTrue(is_sendable("SUPER COLB"))


# ===========================================================================
def _tx(day: str, amount: str, category: str, balance: str | None = None) -> dict:
    return {"date": datetime.strptime(day, "%Y-%m-%d"), "description": category,
            "amount": Decimal(amount), "category": category,
            "balance": Decimal(balance) if balance else None}


class TestForecast(unittest.TestCase):
    """Testar forecast.py med påhittade transaktioner och en påhittad CSN-plan."""

    PLAN = {"csn": {"default_monthly": 10000, "months_without_payout": [6, 7, 8], "payouts": {}}}
    PROFILE = {"manual_balances": {"Sparkonto": {"amount": 5000, "date": "2026-10-01"}},
               "planned_expenses": [{"month": "2026-12", "name": "Resa", "amount": 3000}]}

    def _transactions(self):
        txs = []
        # Tolv hela månader: hyra 4000, mat 2000, en dyr resa en månad
        for i in range(12):
            month = add_months("2025-10", i)
            txs.append(_tx(f"{month}-25", "-4000", "boende"))
            txs.append(_tx(f"{month}-10", "-2000", "mat hemma"))
        txs.append(_tx("2026-07-15", "-20000", "resor"))
        # Innevarande månad (oktober 2026) till och med den 10:e, nyaste först som i banken
        txs.insert(0, _tx("2026-10-10", "-500", "mat hemma", balance="1200"))
        txs.insert(1, _tx("2026-10-05", "-300", "mat hemma", balance="1700"))
        return txs

    def test_add_months(self):
        self.assertEqual(add_months("2026-11", 3), "2027-02")
        self.assertEqual(add_months("2027-01", -1), "2026-12")

    def test_typical_month_excludes_trips(self):
        typical = typical_month(self._transactions(), "2026-10")
        self.assertEqual(typical["boende"], Decimal("4000"))
        self.assertEqual(typical["mat hemma"], Decimal("2000"))
        self.assertNotIn("resor", typical)

    def test_latest_balance_is_first_row_of_latest_day(self):
        balance, day = latest_account_balance(self._transactions())
        self.assertEqual((balance, day), (Decimal("1200"), "2026-10-10"))

    def test_left_this_month(self):
        """10000 CSN - 4000 hyra (ej dragen än) - 800 mat hittills = 5200 kvar."""
        f = build_forecast(self._transactions(), self.PROFILE, self.PLAN)
        self.assertEqual(f["this_month"]["left"], 5200.0)
        self.assertEqual(f["this_month"]["days_left"], 21)

    def test_known_balance_includes_manual(self):
        f = build_forecast(self._transactions(), self.PROFILE, self.PLAN)
        self.assertEqual(f["balances"]["known_total"], 6200.0)   # 1200 + 5000

    def test_forecast_runs_through_next_summer(self):
        f = build_forecast(self._transactions(), self.PROFILE, self.PLAN)
        self.assertEqual(f["months"][0]["month"], "2026-11")
        self.assertEqual(f["months"][-1]["month"], "2027-08")
        december = next(r for r in f["months"] if r["month"] == "2026-12")
        self.assertEqual(december["net"], 10000 - 4000 - 2000 - 3000)

    def test_summer_buffer(self):
        """Sommaren: 3 x 6000 = 18000. Till 1 juni: 6200 + 7 x 4000 - 3000 = 31200 -> klarar sig."""
        s = build_forecast(self._transactions(), self.PROFILE, self.PLAN)["summer"]
        self.assertEqual(s["need"], 18000.0)
        self.assertEqual(s["at_june"], 31200.0)
        self.assertEqual(s["shortfall"], 0.0)


# ===========================================================================
class TestServerSecurity(unittest.TestCase):
    """Testar att servern bara tar emot förfrågningar från Jarvis-appen själv."""

    def setUp(self):
        from interfaces import server
        self.server = server

    def test_only_local_host_names(self):
        self.assertTrue(self.server.is_allowed_host("localhost:8080", 8080))
        self.assertTrue(self.server.is_allowed_host("127.0.0.1:8080", 8080))
        self.assertFalse(self.server.is_allowed_host("evil.example:8080", 8080))   # DNS rebinding
        self.assertFalse(self.server.is_allowed_host("localhost:9999", 8080))

    def test_other_websites_are_blocked(self):
        self.assertTrue(self.server.is_allowed_origin(None, 8080))
        self.assertTrue(self.server.is_allowed_origin("http://localhost:8080", 8080))
        self.assertFalse(self.server.is_allowed_origin("https://evil.example", 8080))
        self.assertFalse(self.server.is_allowed_origin("null", 8080))

    def test_token_required(self):
        self.assertTrue(self.server.is_valid_token(self.server.SESSION_TOKEN))
        self.assertFalse(self.server.is_valid_token(None))
        self.assertFalse(self.server.is_valid_token("gissning"))


# ===========================================================================
if __name__ == "__main__":
    unittest.main(verbosity=2)
