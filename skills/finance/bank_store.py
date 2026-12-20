"""
skills/finance/bank_store.py – Hämtade köp, krypterade i data/bank/transaktioner.enc.

Utöver FileVault krypteras filen med en nyckel i Nyckelringen ("lagringsnyckel").
Om filen hamnar i git, iCloud eller på ett USB-minne av misstag är den bara brus.

Spara lite: bara fyra uppgifter per köp sparas (plus en nyckel mot dubbletter):
  date    köpdag (bankens value_date), "ÅÅÅÅ-MM-DD"
  amount  belopp som text, negativt = utgift
  text    bankens text om köpet (t.ex. "K*ICA NARA LINKOPING")
  konto   vilket av dina konton (kontots namn, inte numret)
Motpartens namn och kontonummer, saldo och allt annat från banken kastas.

as_transactions() lämnar köpen i samma format som csv_reader.read_csv(),
så att analysen kan läsa dem utan att skrivas om.
"""

import hashlib
import json
import os
from collections import Counter
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from skills.finance import bank_secrets

BANK_DIR = Path(__file__).parent.parent.parent / "data" / "bank"
STORE_FILE = BANK_DIR / "transaktioner.enc"
KEY_NAME = "lagringsnyckel"


class StoreError(Exception):
    """Filen kan inte läsas, t.ex. för att nyckeln saknas."""


# --- Från bankens format till Bengans ---------------------------------------

def to_record(raw: dict, konto_namn: str, konto_hash: str, occurrence: int = 0) -> dict | None:
    """
    Gör ett köp från Enable Banking till en rad med bara det Bengan behöver.

    Bara bokförda köp (status BOOK) sparas. Reserverade köp ändras och har
    oftast inget id, så de tas med först när de är bokförda.

    occurrence används bara när banken inte skickar något id: då är nyckeln
    dag + belopp + text, och två likadana köp samma dag hålls isär med ett nummer.
    """
    if raw.get("status") != "BOOK":
        return None
    try:
        amount = abs(Decimal(raw["transaction_amount"]["amount"]))
    except (KeyError, TypeError, InvalidOperation):
        return None
    if raw.get("credit_debit_indicator") == "DBIT":
        amount = -amount

    # Köpdagen: SEB lägger den i value_date (bokföringsdagen kan vara 1–3 dagar
    # senare, och helgens kortköp bokförs på måndagen). transaction_date är tom.
    day = raw.get("value_date") or raw.get("transaction_date") or raw.get("booking_date")
    if not day:
        return None
    booked = raw.get("booking_date") or day

    text = " ".join(t.strip() for t in raw.get("remittance_information") or [] if t and t.strip())
    text = text or "Okänd text"

    ref = raw.get("entry_reference")
    if ref:
        key = f"{konto_hash}:{ref}"
    else:
        fingerprint = f"{booked}|{amount}|{text}|{occurrence}"   # samma nyckel som förut
        key = f"{konto_hash}:x{hashlib.sha256(fingerprint.encode()).hexdigest()[:16]}"

    return {"key": key, "date": day, "amount": str(amount), "text": text, "konto": konto_namn}


def to_records(raws: list[dict], konto_namn: str, konto_hash: str) -> list[dict]:
    """Som to_record, för en hel hämtning (räknar likadana köp utan id)."""
    seen = Counter()
    records = []
    for raw in raws:
        ident = (raw.get("booking_date"), str(raw.get("transaction_amount")), str(raw.get("remittance_information")))
        occurrence = seen[ident] if not raw.get("entry_reference") else 0
        seen[ident] += 1
        record = to_record(raw, konto_namn, konto_hash, occurrence)
        if record:
            records.append(record)
    return records


def merge(existing: list[dict], new: list[dict]) -> tuple[list[dict], int]:
    """
    Lägger till nya köp. Returnerar (alla köp, antal nya). Dubbletter hoppas
    över, men får bankens senaste datum (t.ex. köpdagen i stället för bokföringsdagen).
    """
    by_key = {r["key"]: r for r in existing}
    added = []
    for r in new:
        if r["key"] in by_key:
            by_key[r["key"]]["date"] = r["date"]
        else:
            by_key[r["key"]] = r
            added.append(r)
    merged = sorted(existing + added, key=lambda r: r["date"], reverse=True)
    return merged, len(added)


def account_hash(record: dict) -> str:
    """Kontots stabila nyckel (bankens identification_hash), första delen av köpets nyckel."""
    return record["key"].split(":", 1)[0]


def keep_names(accounts: list[dict], records: list[dict]) -> list[dict]:
    """
    Ger kontona samma namn som förut när banken kopplas om.

    Banken kan skicka kontona i en ny ordning vid varje koppling, så namnet
    följer kontots hash i stället för ordningen. Ett konto som redan har köp
    får namnet de flesta av dess köp har; ett nytt konto får nästa lediga
    "Konto N".
    """
    counts: dict[str, Counter] = {}
    for r in records:
        counts.setdefault(account_hash(r), Counter())[r["konto"]] += 1
    known = {h: c.most_common(1)[0][0] for h, c in counts.items()}

    used = {known[a["hash"]] for a in accounts if a["hash"] in known}
    named = []
    n = 1
    for acc in accounts:
        name = known.get(acc["hash"])
        if name is None:
            while f"Konto {n}" in used:
                n += 1
            name = f"Konto {n}"
            used.add(name)
        named.append({**acc, "namn": name})
    return named


def rename(records: list[dict], accounts: list[dict]) -> int:
    """Sätter kontots namn på alla dess köp. Returnerar hur många köp som ändrades."""
    names = {a["hash"]: a["namn"] for a in accounts}
    changed = 0
    for r in records:
        name = names.get(account_hash(r))
        if name and r["konto"] != name:
            r["konto"] = name
            changed += 1
    return changed


def last_date(records: list[dict], konto_hash: str) -> date | None:
    """Senaste köpdagen för ett konto, för att veta varifrån nästa hämtning ska börja."""
    days = [r["date"] for r in records if r["key"].startswith(f"{konto_hash}:")]
    return date.fromisoformat(max(days)) if days else None


def as_transactions(records: list[dict]) -> list[dict]:
    """Samma format som csv_reader.read_csv(): nyaste först, saldo saknas."""
    return [
        {
            "date": datetime.fromisoformat(r["date"]),
            "description": r["text"],
            "amount": Decimal(r["amount"]),
            "balance": None,
        }
        for r in sorted(records, key=lambda r: r["date"], reverse=True)
    ]


# --- Kryptering ---------------------------------------------------------------

def _fernet(create: bool) -> Fernet:
    """
    Nyckeln från Nyckelringen. En ny skapas bara när det inte finns någon fil än;
    annars skulle en ny nyckel göra den gamla filen oläslig.
    """
    key = bank_secrets.read_secret(KEY_NAME)
    if not key:
        if not create:
            raise StoreError("lagringsnyckeln saknas i Nyckelringen")
        key = Fernet.generate_key().decode()
        bank_secrets.save_secret(KEY_NAME, key)
    return Fernet(key.encode())


def load(path: Path | None = None) -> list[dict]:
    """Alla sparade köp. Tom lista om inget har hämtats än."""
    path = path or STORE_FILE
    if not path.exists():
        return []
    try:
        data = _fernet(create=False).decrypt(path.read_bytes())
    except InvalidToken:
        raise StoreError("filen går inte att låsa upp med nyckeln i Nyckelringen") from None
    return json.loads(data)


def save(records: list[dict], path: Path | None = None) -> None:
    """Krypterar och sparar. Mappen och filen får bara läsas av dig."""
    path = path or STORE_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    token = _fernet(create=not path.exists()).encrypt(json.dumps(records, ensure_ascii=False).encode())
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(token)
    os.chmod(tmp, 0o600)
    tmp.replace(path)   # byts i ett steg, så att en halvskriven fil aldrig blir kvar
