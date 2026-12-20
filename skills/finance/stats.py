"""
skills/finance/stats.py – Beräknar månadsstatistik.

Vad den gör:
  1. Grupperar transaktioner per år-månad (t.ex. "2025-03")
  2. Per månad: summerar inkomst, fasta kostnader, rörliga kostnader
  3. Räknar sedan ut snittvärden och överskott över alla månader

Definitioner:
  inkomst      -> pengar in som är inkomst eller okända, plus planerad inkomst (t.ex. CSN)
  fasta         -> kategorierna i FIXED_CATEGORIES (boende, prenumerationer)
  rörliga      -> alla andra utgifter; pengar in i en utgiftskategori
                  (t.ex. Swish tillbaka från en vän) minskar dem
  överskott    -> inkomst minus alla kostnader
  egen överföring -> hoppas över helt (pengar mellan egna konton)

Alla siffror är Decimal – aldrig float.
"""

from collections import defaultdict
from decimal import Decimal
from typing import Callable

from skills.finance.categorizer import OWN_TRANSFER, FIXED_CATEGORIES, counts_as_income


def group_by_month(transactions: list[dict]) -> dict[str, list[dict]]:
    """
    Delar upp transaktionslistan i ett dict grupperat per månad.

    Nyckel: "ÅÅÅÅ-MM" (t.ex. "2025-03")
    Värde:  lista med transaktioner den månaden
    """
    groups: dict[str, list[dict]] = defaultdict(list)

    for tx in transactions:
        # datetime.strftime ger oss "2025-03" som nyckel
        key = tx["date"].strftime("%Y-%m")
        groups[key].append(tx)

    return dict(groups)


def summarise_month(transactions: list[dict]) -> dict[str, Decimal]:
    """
    Summerar en månads transaktioner.

    Returnerar ett dict med:
      "inkomst"  -> summa av alla positiva belopp
      "fast"     -> summa av fasta kostnader (som positivt tal)
      "rorlig"   -> summa av alla övriga utgifter, minus återbetalningar

    Notera: utgifter sparas som positiva värden här för läsbarhetens skull.
    Det ursprungliga negativa beloppet i CSV omvandlas med abs().
    """
    inkomst = Decimal("0")
    fast = Decimal("0")
    rorlig = Decimal("0")

    for tx in transactions:
        amount: Decimal = tx["amount"]
        category: str = tx.get("category", "okänd")

        if category == OWN_TRANSFER:
            continue

        if counts_as_income(tx):
            inkomst += amount
            continue

        # Utgift blir positiv; en återbetalning (positivt belopp) blir negativ
        expense = -amount
        if category in FIXED_CATEGORIES:
            fast += expense
        else:
            rorlig += expense

    return {"inkomst": inkomst, "fast": fast, "rorlig": rorlig}


def monthly_summaries(
    transactions: list[dict],
    planned_income: Callable[[str], Decimal] | None = None,
) -> dict[str, dict[str, Decimal]]:
    """
    Kör summarise_month() för varje månad.

    planned_income är en valfri funktion som tar en månad ("2025-03") och
    returnerar inkomst som inte syns i kontoutdraget, t.ex. CSN
    (se income.planned_income_for_month). Den läggs till i "inkomst".

    Returnerar ett dict:
      {
        "2025-03": {"inkomst": Decimal("25000"), "fast": ..., "rorlig": ...},
        "2025-04": {...},
        ...
      }
    """
    groups = group_by_month(transactions)
    summaries = {month: summarise_month(txs) for month, txs in sorted(groups.items())}

    if planned_income:
        for month, summary in summaries.items():
            summary["inkomst"] += planned_income(month)

    return summaries


def average_stats(summaries: dict[str, dict[str, Decimal]]) -> dict[str, Decimal]:
    """
    Räknar ut genomsnittliga månadstal över hela perioden.

    Returnerar:
      {
        "snitt_inkomst":  Decimal – genomsnittlig inkomst per månad
        "snitt_fast":     Decimal – genomsnittliga fasta kostnader per månad
        "snitt_rorlig":   Decimal – genomsnittliga rörliga kostnader per månad
        "snitt_overskott": Decimal – inkomst minus fasta och rörliga kostnader
      }
    """
    if not summaries:
        # Inga månader alls – returnera nollor
        return {
            "snitt_inkomst": Decimal("0"),
            "snitt_fast": Decimal("0"),
            "snitt_rorlig": Decimal("0"),
            "snitt_overskott": Decimal("0"),
        }

    num_months = Decimal(len(summaries))

    total_inkomst = sum((s["inkomst"] for s in summaries.values()), Decimal("0"))
    total_fast    = sum((s["fast"]    for s in summaries.values()), Decimal("0"))
    total_rorlig  = sum((s["rorlig"]  for s in summaries.values()), Decimal("0"))

    snitt_inkomst = total_inkomst / num_months
    snitt_fast    = total_fast    / num_months
    snitt_rorlig  = total_rorlig  / num_months

    # Beräkna genomsnittligt överskott (inkomst minus fasta och rörliga kostnader)
    snitt_overskott = snitt_inkomst - (snitt_fast + snitt_rorlig)

    return {
        "snitt_inkomst":   snitt_inkomst,
        "snitt_fast":      snitt_fast,
        "snitt_rorlig":    snitt_rorlig,
        "snitt_overskott": snitt_overskott,
    }
