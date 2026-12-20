"""
skills/finance/forecast.py – Månaden hittills, prognos framåt och sommarvarning.

Begrepp:
  Vanlig månad   Medianen per kategori av de senaste tolv hela månaderna.
                 Median i stället för snitt, så att en enstaka dyr månad
                 inte drar upp allt. Tolv månader så att sommarens resor
                 (med många okända köp utomlands) inte väger för tungt.
  Ojämna kostnader
                 Resor och Swish & delat svänger för mycket för att gissas.
                 Resor läggs i stället in under Resor (skills/finance/trips.py):
                 det som är kvar av budgeten räknas på månaden resan börjar.
  Kvar denna månad
                 Månadens inkomst (CSN + annan inkomst) minus fasta kostnader
                 minus det som redan är lagt och det som är planerat.
  Känt saldo     Senaste saldot i kontoutdraget plus saldon Noel har lagt in
                 för hand (t.ex. CSN-kontot och Avanza).
  Sommarbuffert  Hur mycket som behövs den 1 juni för att klara juni–augusti
                 utan CSN, och hur mycket som behöver läggas undan per månad.

"Idag" är sista dagen i kontoutdraget, inte dagens datum – prognosen kan
aldrig veta mer än banken har visat.
"""

import calendar
from collections import defaultdict
from decimal import Decimal
from statistics import median

from skills.finance.categorizer import (
    categorize_all, counts_as_income, FIXED_CATEGORIES, OWN_TRANSFER, SWISH_SHARED,
)
from skills.finance.transactions import load_transactions
from skills.finance.income import load_plan, planned_income_for_month
from skills.finance import trips as trip_module

HISTORY_MONTHS = 12
MIN_FORECAST_MONTHS = 6
LUMPY_CATEGORIES = {"resor", SWISH_SHARED}
SUMMER_MONTHS = (6, 7, 8)


# ---------------------------------------------------------------------------
# Små hjälpfunktioner
# ---------------------------------------------------------------------------

def add_months(month_key: str, n: int) -> str:
    """add_months("2026-11", 3) -> "2027-02"."""
    year, month = map(int, month_key.split("-"))
    total = year * 12 + (month - 1) + n
    return f"{total // 12:04d}-{total % 12 + 1:02d}"


def _load_profile() -> dict:
    try:
        from memory.memory_manager import MemoryManager
        return MemoryManager().data
    except Exception:
        return {}


def planned_expenses_for_month(month_key: str, profile: dict) -> Decimal:
    """Summan av planerade utgifter (t.ex. resor) som Noel lagt in för en månad."""
    return sum(
        (Decimal(str(e["amount"])) for e in profile.get("planned_expenses", []) if e["month"] == month_key),
        Decimal("0"),
    )


def spending_by_category(transactions: list[dict]) -> dict[str, Decimal]:
    """Utgifter per kategori (återbetalningar drar av). Inkomst och egna överföringar räknas inte."""
    sums: dict[str, Decimal] = defaultdict(Decimal)
    for t in transactions:
        if t["category"] == OWN_TRANSFER or counts_as_income(t):
            continue
        sums[t["category"]] += -t["amount"]
    return dict(sums)


# ---------------------------------------------------------------------------
# Byggstenar
# ---------------------------------------------------------------------------

def typical_month(transactions: list[dict], current_month: str) -> dict[str, Decimal]:
    """
    Vanlig månad: medianen per kategori av de senaste HISTORY_MONTHS hela
    månaderna före current_month. Ojämna kostnader är inte med.
    """
    months = [add_months(current_month, -i) for i in range(HISTORY_MONTHS, 0, -1)]
    per_month = {m: spending_by_category([t for t in transactions if t["date"].strftime("%Y-%m") == m]) for m in months}

    categories = {c for sums in per_month.values() for c in sums} - LUMPY_CATEGORIES
    return {
        c: Decimal(str(median([per_month[m].get(c, Decimal("0")) for m in months]))).quantize(Decimal("1"))
        for c in categories
    }


def split_fixed(typical: dict[str, Decimal]) -> tuple[Decimal, Decimal]:
    """Delar en vanlig månad i (fasta, rörliga)."""
    fixed = sum((v for c, v in typical.items() if c in FIXED_CATEGORIES), Decimal("0"))
    variable = sum((v for c, v in typical.items() if c not in FIXED_CATEGORIES), Decimal("0"))
    return fixed, variable


def latest_account_balance(transactions: list[dict]) -> tuple[Decimal | None, str | None]:
    """
    Senaste saldot i kontoutdraget och dess datum.
    Filen har nyaste först, så första raden med senaste datumet gäller.
    """
    dated = [t for t in transactions if t.get("balance") is not None]
    if not dated:
        return None, None
    latest = max(t["date"] for t in dated)
    first = next(t for t in dated if t["date"] == latest)
    return first["balance"], latest.strftime("%Y-%m-%d")


# ---------------------------------------------------------------------------
# Huvudfunktion
# ---------------------------------------------------------------------------

def build_forecast(transactions: list[dict] | None = None, profile: dict | None = None,
                   plan: dict | None = None) -> dict:
    """
    Räknar ut allt prognosrutan och rösten behöver.

    transactions/profile/plan kan skickas in i tester; annars läses
    köpen (hämtade och kontoutdraget), profilen och CSN-planen.
    """
    if transactions is None:
        transactions = categorize_all(load_transactions())
    if not transactions:
        return {}
    if profile is None:
        profile = _load_profile()
    if plan is None:
        plan = load_plan()

    today = max(t["date"] for t in transactions)
    this_month = today.strftime("%Y-%m")
    days_in_month = calendar.monthrange(today.year, today.month)[1]
    days_left = days_in_month - today.day

    typical = typical_month(transactions, this_month)
    typical_fixed, typical_variable = split_fixed(typical)

    # --- Månaden hittills ---
    month_txs = [t for t in transactions if t["date"].strftime("%Y-%m") == this_month]
    spent = spending_by_category(month_txs)
    fixed_spent = sum((v for c, v in spent.items() if c in FIXED_CATEGORIES), Decimal("0"))
    variable_spent = sum((v for c, v in spent.items() if c not in FIXED_CATEGORIES), Decimal("0"))
    other_income = sum((t["amount"] for t in month_txs if counts_as_income(t)), Decimal("0"))
    income_this_month = planned_income_for_month(this_month, plan) + other_income

    # Fasta kostnader som inte dragits än (t.ex. hyran i slutet av månaden)
    fixed_expected = max(typical_fixed, fixed_spent)
    # Resor: det som är kvar av budgeten läggs på månaden resan börjar
    trips = trip_module.overview(transactions, trip_module.load_trips(profile), today.date())
    planned_this_month = (planned_expenses_for_month(this_month, profile)
                          + trip_module.remaining_budget_for_month(this_month, trips, this_month))
    left = income_this_month - fixed_expected - variable_spent - planned_this_month

    by_category = [
        {"category": c, "spent": float(spent.get(c, Decimal("0"))), "typical": float(typical.get(c, Decimal("0")))}
        for c in sorted(set(spent) | set(typical), key=lambda c: -float(spent.get(c, typical.get(c, 0))))
    ]

    # --- Känt saldo ---
    account_balance, balance_date = latest_account_balance(transactions)
    manual = profile.get("manual_balances", {})
    known_balance = (account_balance or Decimal("0")) + sum(
        (Decimal(str(b["amount"])) for b in manual.values()), Decimal("0")
    )

    # --- Prognos från nästa månad till och med nästa sommar ---
    first = add_months(this_month, 1)
    next_august = f"{today.year + (1 if today.month >= SUMMER_MONTHS[0] else 0)}-08"
    months = []
    m = first
    cumulative = known_balance
    while m <= next_august or len(months) < MIN_FORECAST_MONTHS:
        income = planned_income_for_month(m, plan)
        planned = (planned_expenses_for_month(m, profile)
                   + trip_module.remaining_budget_for_month(m, trips, this_month))
        net = income - typical_fixed - typical_variable - planned
        cumulative += net
        months.append({
            "month": m, "income": float(income), "fixed": float(typical_fixed),
            "variable": float(typical_variable), "planned": float(planned),
            "net": float(net), "cumulative": float(cumulative),
        })
        m = add_months(m, 1)

    # --- Sommarbuffert ---
    summer = [r for r in months if int(r["month"][5:]) in SUMMER_MONTHS and r["month"][:4] == next_august[:4]]
    before_summer = [r for r in months if r["month"] < summer[0]["month"]] if summer else []
    summer_need = max(Decimal("0"), -sum((Decimal(str(r["net"])) for r in summer), Decimal("0")))
    at_june = known_balance + sum((Decimal(str(r["net"])) for r in before_summer), Decimal("0"))
    shortfall = max(Decimal("0"), summer_need - at_june)
    months_to_save = len(before_summer) or 1

    return {
        "as_of": today.strftime("%Y-%m-%d"),
        "this_month": {
            "month": this_month,
            "income": float(income_this_month),
            "fixed_expected": float(fixed_expected),
            "fixed_spent": float(fixed_spent),
            "variable_spent": float(variable_spent),
            "typical_variable": float(typical_variable),
            "planned": float(planned_this_month),
            "left": float(left),
            "days_left": days_left,
            "per_day": float(left / days_left) if days_left > 0 else float(left),
            "by_category": by_category,
        },
        "balances": {
            "account": float(account_balance) if account_balance is not None else None,
            "account_date": balance_date,
            "manual": manual,
            "known_total": float(known_balance),
        },
        "typical": {"fixed": float(typical_fixed), "variable": float(typical_variable)},
        "months": months,
        "summer": {
            "year": next_august[:4],
            "need": float(summer_need),
            "at_june": float(at_june),
            "shortfall": float(shortfall),
            "per_month": float((shortfall / months_to_save).quantize(Decimal("1"))),
            "months_to_save": len(before_summer),
        },
        "planned_expenses": profile.get("planned_expenses", []),
        "trips": trips,
        "trip_suggestions": trip_module.suggestions(
            transactions, trip_module.load_trips(profile), profile.get("trip_suggestions_dismissed", [])),
    }


# ---------------------------------------------------------------------------
# Korta svar för rösten (inga tusentalskommatecken – talsyntesen läser dem som decimaler)
# ---------------------------------------------------------------------------

def left_this_month_summary() -> str:
    """Röstsvar på "hur mycket har jag kvar den här månaden?"."""
    f = build_forecast()
    if not f:
        return "Jag saknar kontoutdrag att räkna på, sir."
    t = f["this_month"]
    if t["left"] < 0:
        return (f"Enligt kontoutdraget till {f['as_of']} ligger ni {abs(t['left']):.0f} kronor över månadens utrymme, sir, "
                f"med {t['days_left']} dagar kvar.")
    return (f"Enligt kontoutdraget till {f['as_of']} har ni cirka {t['left']:.0f} kronor kvar denna månad, sir – "
            f"ungefär {t['per_day']:.0f} kronor per dag i {t['days_left']} dagar.")


def summer_summary() -> str:
    """Röstsvar på "klarar jag sommaren?"."""
    f = build_forecast()
    if not f:
        return "Jag saknar kontoutdrag att räkna på, sir."
    s = f["summer"]
    if s["shortfall"] <= 0:
        return (f"Med nuvarande vanor klarar ni sommaren {s['year']}, sir. Ni behöver cirka {s['need']:.0f} kronor "
                f"och väntas ha {s['at_june']:.0f} kronor den första juni.")
    return (f"Sommaren {s['year']} saknar CSN och kostar cirka {s['need']:.0f} kronor, sir. Med nuvarande vanor "
            f"saknas {s['shortfall']:.0f} kronor, så lägg undan ungefär {s['per_month']:.0f} kronor i månaden fram till juni.")
