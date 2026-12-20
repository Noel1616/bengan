"""
test_bank.py – Tester för bankkopplingen (Enable Banking).

Inget riktigt anrop görs och Nyckelringen rörs inte: API:t är ett påhittat
objekt, nycklarna ligger i en vanlig dict och filerna i en tillfällig mapp.

Testar:
  TestJwt          – biljetten är signerad med rätt nyckel och rätt uppgifter
  TestClient       – sidor hämtas tills de tar slut, fel blir rätt sorts fel,
                     och felmeddelanden innehåller aldrig bankens svar
  TestRecords      – bara bokförda köp och bara fyra uppgifter sparas, dubbletter hoppas över
  TestStore        – krypteringen fungerar åt båda hållen och filen är oläsbar utan nyckel
  TestRedirect     – koden plockas ur adressen och state kontrolleras
  TestFetch        – daglig hämtning, utgånget samtycke, misslyckanden och loggens innehåll
  TestAnalysisUsesFetched – analysen läser hämtade köp + äldre från kontoutdraget,
                     ekonomisidan sparas aldrig som fil, och chatten får bara antalet okända köp
"""

import json
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from unittest import mock

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from skills.finance import bank, bank_store
from skills.finance.enable_banking import BankError, ConsentExpired, EnableBanking, RateLimited, make_jwt


def _new_key() -> tuple[str, object]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()
    return pem, key.public_key()


PEM, PUBLIC_KEY = _new_key()
APP_ID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"


class FakeResponse:
    def __init__(self, status_code: int, data: dict):
        self.status_code = status_code
        self._data = data

    def json(self):
        return self._data


class FakeHttp:
    """Svarar med en lista av förberedda svar, och sparar varje anrop."""

    def __init__(self, responses: list[FakeResponse]):
        self.responses = list(responses)
        self.calls = []

    def request(self, method, url, headers=None, params=None, json=None, timeout=None):
        self.calls.append({"method": method, "url": url, "headers": headers, "params": dict(params or {}), "json": json})
        return self.responses.pop(0)


def tx(ref, amount, indicator="DBIT", day="2026-11-10", text="K*ICA NARA", status="BOOK"):
    """Ett påhittat köp i Enable Bankings format, med uppgifter som inte ska sparas."""
    return {
        "entry_reference": ref,
        "transaction_amount": {"currency": "SEK", "amount": amount},
        "credit_debit_indicator": indicator,
        "status": status,
        "booking_date": day,
        "remittance_information": [text],
        "creditor": {"name": "Anna Andersson"},
        "creditor_account": {"iban": "SE4550000000058398257466"},
        "balance_after_transaction": {"currency": "SEK", "amount": "1234.00"},
    }


class TestJwt(unittest.TestCase):
    def test_signed_with_right_claims(self):
        token = make_jwt(APP_ID, PEM, now=1_700_000_000)
        claims = jwt.decode(token, PUBLIC_KEY, algorithms=["RS256"], audience="api.enablebanking.com",
                            options={"verify_exp": False})
        self.assertEqual(claims["iss"], "enablebanking.com")
        self.assertEqual(claims["exp"] - claims["iat"], 3600)
        self.assertEqual(jwt.get_unverified_header(token)["kid"], APP_ID)


class TestClient(unittest.TestCase):
    def test_follows_continuation_key_until_empty(self):
        http = FakeHttp([
            FakeResponse(200, {"transactions": [tx("1", "10.00")], "continuation_key": "a"}),
            FakeResponse(200, {"transactions": [], "continuation_key": "b"}),   # tom sida men mer finns
            FakeResponse(200, {"transactions": [tx("2", "20.00")], "continuation_key": None}),
        ])
        client = EnableBanking(APP_ID, PEM, http=http)
        result = client.transactions("uid-1", date_from=date(2026, 11, 1))
        self.assertEqual([t["entry_reference"] for t in result], ["1", "2"])
        self.assertEqual(http.calls[0]["params"], {"date_from": "2026-11-01"})
        self.assertEqual(http.calls[2]["params"]["continuation_key"], "b")
        self.assertTrue(http.calls[0]["headers"]["Authorization"].startswith("Bearer "))

    def test_no_psu_headers_are_sent(self):
        http = FakeHttp([FakeResponse(200, {"transactions": [], "continuation_key": None})])
        EnableBanking(APP_ID, PEM, http=http).transactions("uid-1", longest=True)
        self.assertEqual(set(http.calls[0]["headers"]), {"Authorization"})
        self.assertEqual(http.calls[0]["params"], {"strategy": "longest"})

    def test_expired_session(self):
        http = FakeHttp([FakeResponse(401, {"error": "EXPIRED_SESSION", "message": "x"})])
        with self.assertRaises(ConsentExpired):
            EnableBanking(APP_ID, PEM, http=http).transactions("uid-1")

    def test_rate_limit(self):
        http = FakeHttp([FakeResponse(429, {"error": "ASPSP_RATE_LIMIT_EXCEEDED"})])
        with self.assertRaises(RateLimited):
            EnableBanking(APP_ID, PEM, http=http).transactions("uid-1")

    def test_exact_bank_name_wins(self):
        http = FakeHttp([FakeResponse(200, {"aspsps": [
            {"name": "SEB Kort", "country": "SE"}, {"name": "SEB", "country": "SE"}]})])
        self.assertEqual(EnableBanking(APP_ID, PEM, http=http).find_aspsp("SEB")["name"], "SEB")

    def test_error_message_never_contains_response(self):
        http = FakeHttp([FakeResponse(500, {"error": "Saldo 1234 kr hos ICA", "detail": "SE455000"})])
        with self.assertRaises(BankError) as cm:
            EnableBanking(APP_ID, PEM, http=http).transactions("uid-1")
        self.assertEqual(str(cm.exception), "HTTP 500")

    def test_session_keeps_only_what_is_needed(self):
        http = FakeHttp([FakeResponse(200, {
            "session_id": "s-1",
            "access": {"valid_until": "2027-05-15T10:00:00+00:00"},
            "accounts": [
                {"uid": "u-1", "identification_hash": "h-1", "name": "ANNA ANDERSSON", "product": "Privatkonto",
                 "account_id": {"iban": "SE4550000000058398257466"}, "details": "Anna Andersson"},
                {"uid": "u-2", "identification_hash": "h-2", "name": "ANNA ANDERSSON"},
            ],
        })])
        session = EnableBanking(APP_ID, PEM, http=http).create_session("kod")
        self.assertEqual(session["accounts"], [
            {"uid": "u-1", "hash": "h-1", "namn": "Konto 1 (Privatkonto)"},
            {"uid": "u-2", "hash": "h-2", "namn": "Konto 2"},
        ])
        for secret in ("SE455", "ANNA", "Anna"):
            self.assertNotIn(secret, json.dumps(session))


class TestRecords(unittest.TestCase):
    def test_only_four_fields_are_kept(self):
        record = bank_store.to_record(tx("1", "49.90"), "Privatkonto", "h-1")
        self.assertEqual(record, {"key": "h-1:1", "date": "2026-11-10", "amount": "-49.90",
                                  "text": "K*ICA NARA", "konto": "Privatkonto"})
        self.assertNotIn("Anna", json.dumps(record))

    def test_income_is_positive(self):
        record = bank_store.to_record(tx("2", "13000.00", indicator="CRDT", text="CSN"), "Privatkonto", "h-1")
        self.assertEqual(record["amount"], "13000.00")

    def test_pending_is_skipped(self):
        self.assertIsNone(bank_store.to_record(tx(None, "10.00", status="PDNG"), "Privatkonto", "h-1"))

    def test_same_purchase_twice_without_id_is_kept_apart(self):
        records = bank_store.to_records([tx(None, "25.00"), tx(None, "25.00")], "Privatkonto", "h-1")
        self.assertEqual(len({r["key"] for r in records}), 2)
        again = bank_store.to_records([tx(None, "25.00"), tx(None, "25.00")], "Privatkonto", "h-1")
        _, added = bank_store.merge(records, again)
        self.assertEqual(added, 0)

    def test_reconnect_keeps_names_when_bank_changes_order(self):
        records = [
            {"key": "h-kort:1", "date": "2026-12-01", "amount": "-10", "text": "A", "konto": "Konto 1"},
            {"key": "h-kort:2", "date": "2026-12-02", "amount": "-10", "text": "B", "konto": "Konto 1"},
            {"key": "h-kort:3", "date": "2026-12-03", "amount": "-10", "text": "C", "konto": "Konto 2 (Privatkonto)"},
            {"key": "h-csn:1", "date": "2026-11-25", "amount": "5000", "text": "CSN", "konto": "Konto 2"},
        ]
        # Ny koppling: banken ger kontona i en annan ordning, plus ett helt nytt konto.
        accounts = [
            {"uid": "u-1", "hash": "h-ny", "namn": "Konto 1 (Sparkonto)"},
            {"uid": "u-2", "hash": "h-kort", "namn": "Konto 2 (Privatkonto)"},
            {"uid": "u-3", "hash": "h-csn", "namn": "Konto 3 (Privatkonto)"},
        ]
        named = bank_store.keep_names(accounts, records)
        self.assertEqual([a["namn"] for a in named], ["Konto 3", "Konto 1", "Konto 2"])
        self.assertEqual([a["uid"] for a in named], ["u-1", "u-2", "u-3"])

        self.assertEqual(bank_store.rename(records, named), 1)
        self.assertEqual({r["konto"] for r in records if r["key"].startswith("h-kort:")}, {"Konto 1"})

    def test_merge_skips_duplicates(self):
        first = bank_store.to_records([tx("1", "10.00")], "Privatkonto", "h-1")
        merged, added = bank_store.merge(first, bank_store.to_records([tx("1", "10.00"), tx("2", "20.00")], "Privatkonto", "h-1"))
        self.assertEqual((len(merged), added), (2, 1))

    def test_purchase_day_comes_from_value_date(self):
        raw = dict(tx("1", "89.00", day="2026-11-16"), value_date="2026-11-14")   # köpt lördag, bokfört måndag
        self.assertEqual(bank_store.to_record(raw, "P", "h")["date"], "2026-11-14")

    def test_merge_gives_saved_purchase_the_new_day(self):
        old = bank_store.to_records([tx("1", "89.00", day="2026-11-16")], "P", "h")
        new = bank_store.to_records([dict(tx("1", "89.00", day="2026-11-16"), value_date="2026-11-14")], "P", "h")
        merged, added = bank_store.merge(old, new)
        self.assertEqual((added, merged[0]["date"]), (0, "2026-11-14"))

    def test_same_format_as_csv_reader(self):
        records = bank_store.to_records([tx("1", "10.00", day="2026-11-01"), tx("2", "20.00", day="2026-11-05")], "P", "h")
        txs = bank_store.as_transactions(records)
        self.assertEqual(txs[0]["date"], datetime(2026, 11, 5))
        self.assertEqual(txs[0]["amount"], Decimal("-20.00"))
        self.assertEqual(set(txs[0]), {"date", "description", "amount", "balance"})


class FakeKeychain:
    """Ersätter bank_secrets under testerna, så att den riktiga Nyckelringen inte rörs."""

    def __init__(self):
        self.items = {}

    def patch(self):
        return mock.patch.multiple(
            "skills.finance.bank_secrets",
            read_secret=lambda n: self.items.get(n),
            save_secret=lambda n, v: self.items.__setitem__(n, v),
            delete_secret=lambda n: self.items.pop(n, None),
        )


class TestStore(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "bank" / "transaktioner.enc"
        self.keychain = FakeKeychain()
        self.patcher = self.keychain.patch()
        self.patcher.start()

    def tearDown(self):
        self.patcher.stop()
        self.dir.cleanup()

    def test_round_trip_and_encrypted_on_disk(self):
        records = bank_store.to_records([tx("1", "49.90")], "Privatkonto", "h-1")
        bank_store.save(records, self.path)
        self.assertEqual(bank_store.load(self.path), records)
        self.assertNotIn(b"ICA", self.path.read_bytes())
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.path.parent.stat().st_mode & 0o777, 0o700)

    def test_missing_key_does_not_create_new_one(self):
        bank_store.save([], self.path)
        self.keychain.items.clear()
        with self.assertRaises(bank_store.StoreError):
            bank_store.load(self.path)
        with self.assertRaises(bank_store.StoreError):
            bank_store.save([], self.path)


class TestRedirect(unittest.TestCase):
    def test_code_is_read(self):
        self.assertEqual(bank.parse_redirect("https://localhost/bengan-bank?state=abc&code=xyz", "abc"), "xyz")

    def test_wrong_state(self):
        with self.assertRaises(BankError):
            bank.parse_redirect("https://localhost/bengan-bank?state=annan&code=xyz", "abc")

    def test_cancelled(self):
        with self.assertRaises(BankError):
            bank.parse_redirect("https://localhost/bengan-bank?state=abc&error=access_denied", "abc")

    def test_consent_length_follows_bank(self):
        now = datetime(2026, 11, 16, tzinfo=timezone.utc)
        self.assertTrue(bank.consent_valid_until({}, now).startswith("2027-05-15"))
        self.assertTrue(bank.consent_valid_until({"maximum_consent_validity": 90 * 86400}, now).startswith("2027-02-14"))


class TestFetch(unittest.TestCase):
    NOW = datetime(2026, 11, 16, 7, 0, tzinfo=timezone.utc)

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        base = Path(self.dir.name) / "bank"
        self.keychain = FakeKeychain()
        self.keychain.items["session"] = json.dumps({
            "session_id": "s-1", "valid_until": "2027-05-15T10:00:00+00:00",
            "accounts": [{"uid": "u-1", "hash": "h-1", "namn": "Privatkonto"}],
        })
        self.log = []
        self.notices = []
        self.patchers = [
            self.keychain.patch(),
            mock.patch.object(bank_store, "BANK_DIR", base),
            mock.patch.object(bank_store, "STORE_FILE", base / "transaktioner.enc"),
            mock.patch.object(bank, "STATUS_FILE", base / "status.json"),
            mock.patch.object(bank, "log_event", lambda kind, **f: self.log.append({"kind": kind, **f})),
            mock.patch.object(bank, "notify", self.notices.append),
        ]
        for p in self.patchers:
            p.start()

    def tearDown(self):
        for p in self.patchers:
            p.stop()
        self.dir.cleanup()

    def client(self, *responses):
        return EnableBanking(APP_ID, PEM, http=FakeHttp(list(responses)))

    def test_new_purchases_are_saved_and_log_says_only_count(self):
        bank.fetch(self.client(FakeResponse(200, {"transactions": [tx("1", "49.90"), tx("2", "120.00")],
                                                  "continuation_key": None})), now=self.NOW)
        self.assertEqual(len(bank_store.load()), 2)
        self.assertEqual(self.log, [{"kind": "bank", "status": "ok", "nya": 2}])
        self.assertEqual(bank.load_status()["misslyckade"], 0)

    def test_next_fetch_starts_a_few_days_before_last(self):
        bank.save_status({"kopdag": True})
        bank_store.save(bank_store.to_records([tx("1", "10.00", day="2026-11-10")], "Privatkonto", "h-1"))
        client = self.client(FakeResponse(200, {"transactions": [tx("1", "10.00", day="2026-11-10")],
                                                "continuation_key": None}))
        bank.fetch(client, now=self.NOW)
        self.assertEqual(client.http.calls[0]["params"], {"date_from": "2026-11-05"})
        self.assertEqual(self.log[-1]["nya"], 0)

    def test_first_fetch_after_update_goes_back_to_redate(self):
        bank_store.save(bank_store.to_records([tx("1", "10.00", day="2026-11-10")], "Privatkonto", "h-1"))
        raw = dict(tx("1", "10.00", day="2026-11-10"), value_date="2026-11-08")
        client = self.client(FakeResponse(200, {"transactions": [raw], "continuation_key": None}))
        bank.fetch(client, now=self.NOW)
        self.assertEqual(client.http.calls[0]["params"], {"date_from": "2026-08-19"})
        self.assertEqual(bank_store.load()[0]["date"], "2026-11-08")
        self.assertTrue(bank.load_status()["kopdag"])

    def test_redate_falls_back_if_bank_refuses_old_dates(self):
        bank_store.save(bank_store.to_records([tx("1", "10.00", day="2026-11-10")], "Privatkonto", "h-1"))
        client = self.client(FakeResponse(400, {"error": "WRONG_TRANSACTIONS_PERIOD"}),
                             FakeResponse(200, {"transactions": [], "continuation_key": None}))
        bank.fetch(client, now=self.NOW)
        self.assertEqual(client.http.calls[1]["params"], {"date_from": "2026-11-05"})
        self.assertTrue(bank.load_status()["kopdag"])

    def test_expired_consent_notifies_once_and_stops(self):
        client = self.client(FakeResponse(401, {"error": "EXPIRED_SESSION"}))
        bank.fetch(client, now=self.NOW)
        bank.fetch(client, now=self.NOW)   # andra gången: inget anrop alls
        self.assertEqual(len(client.http.calls), 1)
        self.assertEqual(len(self.notices), 1)
        self.assertTrue(bank.load_status()["utgatt"])

    def test_past_valid_until_does_not_call_bank(self):
        client = self.client()
        bank.fetch(client, now=datetime(2027, 6, 1, tzinfo=timezone.utc))
        self.assertEqual(client.http.calls, [])
        self.assertTrue(bank.load_status()["utgatt"])

    def test_notice_after_three_failures(self):
        for _ in range(3):
            bank.fetch(self.client(FakeResponse(503, {"error": "ASPSP_ERROR"})), now=self.NOW)
        self.assertEqual(self.notices, ["Bengan har inte kunnat hämta köp tre gånger i rad."])
        self.assertEqual(self.log[-1], {"kind": "bank", "status": "fel", "orsak": "HTTP 503 ASPSP_ERROR"})

    def test_warning_a_week_before_expiry(self):
        bank.fetch(self.client(FakeResponse(200, {"transactions": [], "continuation_key": None})),
                   now=datetime(2027, 5, 10, tzinfo=timezone.utc))
        self.assertEqual(len(self.notices), 1)
        self.assertIn("går ut om", self.notices[0])

    def empty(self):
        return FakeResponse(200, {"transactions": [], "continuation_key": None})

    def test_auto_skips_when_already_fetched_today(self):
        bank.fetch(self.client(self.empty()), now=self.NOW, auto=True)
        later = self.client()   # inga svar förberedda: ett anrop skulle krascha testet
        bank.fetch(later, now=self.NOW + timedelta(hours=3), auto=True)
        self.assertEqual(later.http.calls, [])

    def test_auto_runs_again_next_day(self):
        bank.fetch(self.client(self.empty()), now=self.NOW, auto=True)
        tomorrow = self.client(self.empty())
        bank.fetch(tomorrow, now=self.NOW + timedelta(days=1), auto=True)
        self.assertEqual(len(tomorrow.http.calls), 1)

    def test_auto_retries_after_a_failure_same_day(self):
        bank.fetch(self.client(FakeResponse(503, {"error": "ASPSP_ERROR"})), now=self.NOW, auto=True)
        retry = self.client(self.empty())
        bank.fetch(retry, now=self.NOW + timedelta(hours=3), auto=True)
        self.assertEqual(len(retry.http.calls), 1)

    def test_manual_fetch_ignores_today_check(self):
        bank.fetch(self.client(self.empty()), now=self.NOW)
        again = self.client(self.empty())
        bank.fetch(again, now=self.NOW + timedelta(hours=1))
        self.assertEqual(len(again.http.calls), 1)

    def page_fetch(self, client, now):
        with mock.patch.object(bank, "LOG_FILE", Path(self.dir.name) / "hamtning.log"):
            bank.fetch_if_due(client, now=now)

    def test_page_fetches_when_morning_failed(self):
        bank.fetch(self.client(FakeResponse(503, {"error": "ASPSP_ERROR"})), now=self.NOW, auto=True)
        page = self.client(self.empty())
        self.page_fetch(page, self.NOW + timedelta(hours=3))
        self.assertEqual(len(page.http.calls), 1)
        line = (Path(self.dir.name) / "hamtning.log").read_text(encoding="utf-8")
        self.assertIn("(ekonomisidan) Nya köp: 0.", line)

    def test_page_does_not_fetch_when_done_today(self):
        bank.fetch(self.client(self.empty()), now=self.NOW, auto=True)
        page = self.client()   # ett anrop skulle krascha testet
        self.page_fetch(page, self.NOW + timedelta(hours=3))
        self.assertEqual(page.http.calls, [])

    def test_page_tries_at_most_every_half_hour(self):
        self.page_fetch(self.client(FakeResponse(503, {"error": "ASPSP_ERROR"})), self.NOW)
        reload = self.client()
        self.page_fetch(reload, self.NOW + timedelta(minutes=10))
        self.assertEqual(reload.http.calls, [])
        later = self.client(self.empty())
        self.page_fetch(later, self.NOW + timedelta(minutes=31))
        self.assertEqual(len(later.http.calls), 1)

    def test_page_does_not_fetch_after_expired_consent(self):
        bank.save_status({"utgatt": True})
        page = self.client()
        self.page_fetch(page, self.NOW)
        self.assertEqual(page.http.calls, [])

    def test_nothing_sensitive_in_log_or_notices(self):
        bank.fetch(self.client(FakeResponse(200, {"transactions": [tx("1", "49.90")], "continuation_key": None})),
                   now=self.NOW)
        bank.fetch(self.client(FakeResponse(500, {"error": "x", "detail": "K*ICA NARA 49.90"})), now=self.NOW)
        text = json.dumps(self.log + self.notices, ensure_ascii=False)
        for secret in ("ICA", "49.90", "Anna", "SE455", "Privatkonto"):
            self.assertNotIn(secret, text)


def _t(day: str, amount: str, text: str = "K*ICA NARA") -> dict:
    """Ett köp i samma format som csv_reader.read_csv()."""
    return {"date": datetime.fromisoformat(day), "description": text, "amount": Decimal(amount), "balance": None}


class TestAnalysisUsesFetched(unittest.TestCase):
    def test_combine_adds_only_older_csv_rows(self):
        from skills.finance.transactions import combine
        fetched = [_t("2026-11-10", "-10"), _t("2026-09-01", "-20")]
        csv = [_t("2026-10-01", "-99"), _t("2026-08-31", "-30"), _t("2026-01-01", "-40")]
        result = combine(fetched, csv)
        self.assertEqual([str(t["amount"]) for t in result], ["-10", "-20", "-30", "-40"])

    def test_only_csv_when_nothing_fetched(self):
        from skills.finance.transactions import combine
        csv = [_t("2026-10-01", "-99")]
        self.assertEqual(combine([], csv), csv)

    def test_only_analysis_accounts_are_counted(self):
        from skills.finance import transactions
        records = [
            {"key": "h1:1", "date": "2026-11-10", "amount": "-49.90", "text": "K*ICA", "konto": "Konto 1"},
            {"key": "h4:1", "date": "2026-11-10", "amount": "5000", "text": "Överföring", "konto": "Konto 4"},
        ]
        with mock.patch.object(transactions.bank_store, "load", return_value=records), \
             mock.patch.object(transactions, "get_latest_csv_path", return_value=None):
            with mock.patch.dict("os.environ", {"BANK_ANALYSKONTON": "Konto 1"}):
                self.assertEqual([str(t["amount"]) for t in transactions.load_transactions()], ["-49.90"])
            with mock.patch.dict("os.environ", {"BANK_ANALYSKONTON": "Konto 1, Konto 4"}):
                self.assertEqual(len(transactions.load_transactions()), 2)

    def test_locked_store_falls_back_to_csv(self):
        from skills.finance import transactions
        csv = [_t("2026-10-01", "-99")]
        with mock.patch.object(transactions.bank_store, "load", side_effect=bank_store.StoreError("x")), \
             mock.patch.object(transactions, "get_latest_csv_path", return_value=Path("x.csv")), \
             mock.patch.object(transactions, "read_csv", return_value=csv):
            self.assertEqual(transactions.load_transactions(), csv)

    def test_economy_page_is_never_written_to_disk(self):
        from skills.finance import dashboard_generator
        self.assertFalse(hasattr(dashboard_generator, "DASHBOARD_FILE"))
        real_open = open

        def read_only_open(file, mode="r", *args, **kwargs):
            if any(c in mode for c in "wax+"):
                raise AssertionError("ingen fil får skrivas")
            return real_open(file, mode, *args, **kwargs)

        with mock.patch.object(dashboard_generator, "analyze_finances", return_value={}), \
             mock.patch("builtins.open", read_only_open):
            html = dashboard_generator.build_dashboard_html()
        self.assertIn("<html", html)

    def test_chat_gets_only_the_count(self):
        from core import orchestrator
        txs = [_t("2026-11-10", "-249", "K*HEMLIGBUTIK XYZ"), _t("2026-11-11", "-12", "K*ANNANBUTIK QQ"),
               _t("2026-11-12", "13000", "CSN")]
        with mock.patch("skills.finance.advisor.load_transactions", return_value=txs), \
             mock.patch("skills.finance.review.load_state", return_value=(set(), None)):
            answer = orchestrator.kolla_okanda_utgifter()
        self.assertIn("2 köp saknar kategori", answer)
        for secret in ("HEMLIGBUTIK", "249", "ANNANBUTIK", "nov"):
            self.assertNotIn(secret, answer)


if __name__ == "__main__":
    unittest.main()
