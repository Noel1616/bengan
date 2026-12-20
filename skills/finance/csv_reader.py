"""
skills/finance/csv_reader.py – Läser och validerar bankens CSV-fil.

Anpassad för SEB:s format med semikolon som separator:
  Bokföringsdatum;Valutadatum;Verifikationsnummer;Text;Belopp;Saldo

Vad den gör:
  - Öppnar CSV-filen och läser rätt kolumner oavsett ordning
  - Mappar bankens kolumnnamn till interna namn (date, description, amount)
  - Parsar datum och belopp; använder Decimal (aldrig float)
  - Kastar tydliga fel om filen har fel format

Returvärde från read_csv():
  En lista med dictionaries, t.ex.:
  [
    {"date": datetime(2026, 10, 13), "description": "HEMKOP LINKO", "amount": Decimal("-42.00")},
    ...
  ]
"""

import csv
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path


# Datumformat som SEB använder
DATE_FORMAT = "%Y-%m-%d"

# Mappning: bankens kolumnnamn → internt namn
# Ändra värdena här om din bank heter kolumnerna annorlunda
COLUMN_MAP = {
    "bokföringsdatum": "date",
    "text":            "description",
    "belopp":          "amount",
    # Dessa kolumner finns i filen men används inte av oss:
    # "valutadatum", "verifikationsnummer"
}

# Valfri kolumn: saldot efter transaktionen
BALANCE_COLUMN = "saldo"


def read_csv(filepath: str | Path) -> list[dict]:
    """
    Läser bankens semikolonseparerade CSV och returnerar en lista
    med transaktioner.

    Varje transaktion är ett dict med nycklarna:
      'date'        -> datetime-objekt  (från Bokföringsdatum)
      'description' -> sträng           (från Text)
      'amount'      -> Decimal          (från Belopp; negativt = utgift)
      'balance'     -> Decimal eller None (från Saldo, om kolumnen finns)

    Ordningen är samma som i filen – SEB lägger nyaste först.

    Kastar:
      FileNotFoundError  om filen inte finns
      ValueError         om obligatoriska kolumner saknas eller
                         en rad inte kan tolkas
    """
    path = Path(filepath)
    if not path.exists():
        raise FileNotFoundError(f"Hittar inte CSV-filen: {path}")

    transactions = []

    with open(path, newline="", encoding="utf-8-sig") as f:
        # delimiter=";" hanterar semikolonseparerad fil
        reader = csv.DictReader(f, delimiter=";")

        if reader.fieldnames is None:
            raise ValueError("CSV-filen verkar tom.")

        # Normalisera de faktiska kolumnnamnen till gemener
        actual_headers = {h.strip().lower() for h in reader.fieldnames}

        # Kontrollera att alla förväntade bankkolumner finns
        required_bank_cols = set(COLUMN_MAP.keys())
        missing = required_bank_cols - actual_headers
        if missing:
            raise ValueError(
                f"CSV-filen saknar kolumnerna: {missing}. "
                f"Hittade: {actual_headers}"
            )

        for line_num, raw_row in enumerate(reader, start=2):
            # Normalisera nycklar: ta bort BOM, mellanslag, gör gemener
            row = {k.strip().lower(): v.strip() for k, v in raw_row.items()
                   if k is not None}

            # --- Datum (Bokföringsdatum) ---
            try:
                date = datetime.strptime(row["bokföringsdatum"], DATE_FORMAT)
            except ValueError:
                raise ValueError(
                    f"Rad {line_num}: kan inte tolka datumet "
                    f"'{row['bokföringsdatum']}'. Förväntat format: {DATE_FORMAT}"
                )

            # --- Beskrivning (Text) ---
            # Klipp bort trailing-datum som banken lägger till, t.ex. "/26-10-10"
            description = row["text"].split("/")[0].strip()

            # --- Belopp (Belopp) ---
            try:
                # Banken skriver 1000.000 – tre decimaler, punkt som separator
                amount = Decimal(row["belopp"])
            except InvalidOperation:
                raise ValueError(
                    f"Rad {line_num}: kan inte tolka beloppet '{row['belopp']}'."
                )

            # --- Saldo (valfritt) ---
            try:
                balance = Decimal(row[BALANCE_COLUMN]) if row.get(BALANCE_COLUMN) else None
            except InvalidOperation:
                balance = None

            transactions.append({
                "date":        date,
                "description": description,
                "amount":      amount,
                "balance":     balance,
            })

    return transactions
