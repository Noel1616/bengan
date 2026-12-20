"""
skills/finance/income.py – Planerad inkomst som inte syns i kontoutdraget.

Varför:
  CSN betalas ut till ett annat konto och förs sedan över i omgångar.
  Överföringarna räknas som "egen överföring" (varken inkomst eller utgift),
  så själva CSN-beloppet läggs i stället till här, den månad det betalas ut.

Data (i memory/profile.json, som bara ligger lokalt):
  "planned_income": {
    "csn": {
      "default_monthly": 13500,          # gissning för månader utan känt belopp
      "months_without_payout": [6, 7, 8], # sommaruppehåll
      "payouts": { "2026-11": 13592, ... } # kända utbetalningar från csn.se
    }
  }

Utbetalningar från banken:
  CSN kommer till Konto 2 med texten "STUDSTÖD" eller "STUDIESTÖD". load_plan()
  läser dem ur de hämtade köpen (alla konton) och lägger dem i planen som
  "bank_payouts". För månader som banken täcker är banken facit:
    - tidigare månader: det som faktiskt kom in, eller 0 om inget kom
    - innevarande månad: bankens belopp om det kommit, annars planen
    - kommande månader: planen ("payouts" eller "default_monthly")
"""

import calendar
import re
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal

CSN_TEXT = re.compile(r"stud(ie)?stöd|\bcsn\b", re.IGNORECASE)


def csn_from_bank() -> tuple[dict[str, Decimal], str | None]:
    """
    ({"ÅÅÅÅ-MM": belopp}, första månaden banken täcker) ur de hämtade köpen.
    Tomt om inget hämtats eller om filen inte går att låsa upp.
    """
    from skills.finance import bank_store
    try:
        records = bank_store.load()
    except bank_store.StoreError:
        return {}, None
    if not records:
        return {}, None
    payouts: dict[str, Decimal] = defaultdict(Decimal)
    for r in records:
        amount = Decimal(r["amount"])
        if amount > 0 and CSN_TEXT.search(r["text"]):
            payouts[r["date"][:7]] += amount
    return dict(payouts), min(r["date"] for r in records)[:7]


def load_plan() -> dict:
    """Den planerade inkomsten från profilen, med CSN-utbetalningar från banken. Tomt dict om den saknas."""
    try:
        from memory.memory_manager import MemoryManager
        plan = dict(MemoryManager().data.get("planned_income", {}))
    except Exception:
        return {}
    if "csn" in plan:
        payouts, first_month = csn_from_bank()
        if first_month:
            plan["csn"] = {**plan["csn"], "bank_payouts": payouts, "bank_from": first_month,
                           "bank_until": date.today().strftime("%Y-%m")}
    return plan


def planned_income_for_month(month_key: str, plan: dict | None = None) -> Decimal:
    """
    Returnerar planerad inkomst för en månad, t.ex. "2026-11".

    Ett känt belopp i "payouts" vinner. Annars används "default_monthly",
    utom under månader i "months_without_payout".
    """
    if plan is None:
        plan = load_plan()

    total = Decimal("0")
    for source in plan.values():
        bank = source.get("bank_payouts", {})
        if source.get("bank_from", "9999") <= month_key < source.get("bank_until", ""):
            total += Decimal(str(bank.get(month_key, 0)))   # passerad månad: banken är facit
            continue
        if month_key in bank:
            total += Decimal(str(bank[month_key]))           # innevarande månad, redan utbetalt
            continue
        payouts = source.get("payouts", {})
        if month_key in payouts:
            total += Decimal(str(payouts[month_key]))
            continue
        month = int(month_key.split("-")[1])
        if month not in source.get("months_without_payout", []):
            total += Decimal(str(source.get("default_monthly", 0)))
    return total


def planned_income_between(start: datetime, end: datetime, plan: dict | None = None) -> Decimal:
    """
    Planerad inkomst för perioden start–end, fördelad per dag.

    Används för "senaste 90 dagarna", som sällan börjar och slutar
    på en månadsgräns. Varje dag får sin månads belopp delat med
    antalet dagar i månaden.
    """
    if plan is None:
        plan = load_plan()

    total = Decimal("0")
    day = start
    while day <= end:
        days_in_month = calendar.monthrange(day.year, day.month)[1]
        total += planned_income_for_month(day.strftime("%Y-%m"), plan) / days_in_month
        day += timedelta(days=1)
    return total
