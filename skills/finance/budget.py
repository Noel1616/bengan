"""
skills/finance/budget.py – Månadsbudget för en pluggmånad.

Budgeten är en gräns per kategori, sparad i profilen under "budget":
  {"boende": 5400, "mat hemma": 1800, ..., "övrigt": 1500}
"övrigt" är alla andra utgiftskategorier tillsammans. Resor räknas inte här
(de planeras med egen budget under Resor), inte heller inkomst och egna
överföringar.

Allt räknas lokalt av vanlig kod:
  status()    hur månaden går: lagt, kvar, i fas (lagt mot hur långt
              månaden har kommit) och en förklaring när en kategori ligger
              före: fler köp eller dyrare köp än vanligt
  for_period  budgeten omräknad till en rapports längd (vecka, dag, månad)
  summary_text()  det enda chatten får: kategorier och totaler, aldrig köp

Köp syns först när de bokförts (1–3 dagar), så de sista dagarna kan saknas.
"""

import calendar
from datetime import date
from decimal import Decimal

from skills.finance.categorizer import FIXED_CATEGORIES

OTHER = "övrigt"
# Utkastet från genomgången i november 2026 (snittet för en pluggmånad var ca 17 200 kr)
DEFAULT_BUDGET = {
    "boende": 5400,
    "mat hemma": 1800,
    "alkohol & uteliv": 1000,
    "restaurang & café": 500,
    "shopping": 600,
    "transport": 900,
    OTHER: 1500,
}
NOT_IN_BUDGET = {"resor"}
COMPARE_MONTHS = 3          # "vanligt" = snittet av de tre senaste hela månaderna
DAYS_PER_MONTH = Decimal("30.44")


def load_budget(profile: dict | None = None) -> dict[str, int]:
    """Budgeten i profilen, eller utkastet om ingen är sparad."""
    if profile is None:
        try:
            from memory.memory_manager import MemoryManager
            profile = MemoryManager().data
        except Exception:
            profile = {}
    return dict(profile.get("budget") or DEFAULT_BUDGET)


def line_for(category: str, budget: dict) -> str | None:
    """Vilken budgetrad en kategori hör till, eller None om den inte räknas."""
    from skills.finance.categorizer import INCOME, OWN_TRANSFER
    if category in NOT_IN_BUDGET | {INCOME, OWN_TRANSFER}:
        return None
    return category if category in budget else OTHER


def _spend(cat_txs: list[dict], budget: dict, start: date, end: date) -> tuple[dict, dict]:
    """(belopp per budgetrad, antal köp per budgetrad) mellan start och end."""
    from skills.finance.categorizer import counts_as_income
    amount = {line: Decimal("0") for line in budget}
    count = {line: 0 for line in budget}
    for t in cat_txs:
        if not start <= t["date"].date() <= end or counts_as_income(t):
            continue
        line = line_for(t["category"], budget)
        if line is None or line not in amount:
            continue
        amount[line] -= t["amount"]
        if t["amount"] < 0:
            count[line] += 1
    return amount, count


def _month_bounds(year: int, month: int) -> tuple[date, date]:
    return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])


def _previous_months(today: date, n: int) -> list[tuple[date, date]]:
    result = []
    year, month = today.year, today.month
    for _ in range(n):
        year, month = (year, month - 1) if month > 1 else (year - 1, 12)
        result.append(_month_bounds(year, month))
    return result


def _explain(spent: Decimal, n: int, usual_amount: Decimal, usual_count: Decimal, share: Decimal) -> str:
    """Varför en kategori ligger före: fler köp eller dyrare köp än vanligt så här långt in i månaden."""
    expected_count = usual_count * share
    expected_avg = usual_amount / usual_count if usual_count else None
    avg = spent / n if n else None
    parts = []
    if expected_count >= 1 and n >= expected_count * Decimal("1.3"):
        parts.append(f"fler köp än vanligt ({n} mot ca {round(expected_count)} så här långt)")
    if avg is not None and expected_avg and avg >= expected_avg * Decimal("1.3"):
        parts.append(f"dyrare köp än vanligt (snitt {round(avg)} kr mot {round(expected_avg)} kr)")
    if not parts and n == 1:
        parts.append("ett enda stort köp")
    return " och ".join(parts)


def status(cat_txs: list[dict], budget: dict, today: date, income: Decimal | None = None) -> dict:
    """Hur månaden går mot budgeten, rad för rad."""
    start, end = _month_bounds(today.year, today.month)
    days = (end - start).days + 1
    day = min(today.day, days)
    share = Decimal(day) / Decimal(days)
    spent, count = _spend(cat_txs, budget, start, today)

    # Vanligt: snittet av de senaste hela månaderna, för förklaringen
    usual_amount = {line: Decimal("0") for line in budget}
    usual_count = {line: Decimal("0") for line in budget}
    previous = _previous_months(today, COMPARE_MONTHS)
    for a, b in previous:
        amount, n = _spend(cat_txs, budget, a, b)
        for line in budget:
            usual_amount[line] += amount[line] / len(previous)
            usual_count[line] += Decimal(n[line]) / len(previous)

    lines = []
    for line, limit in budget.items():
        limit_d = Decimal(str(limit))
        used = spent[line]
        expected = limit_d * share
        # Hyra och prenumerationer dras en gång i månaden, så de kan inte ligga "före"
        ahead = line not in FIXED_CATEGORIES and used > expected + max(Decimal("50"), limit_d * Decimal("0.1"))
        lines.append({
            "category": line,
            "limit": round(limit),
            "spent": round(float(used)),
            "left": round(float(limit_d - used)),
            "pct": round(float(used / limit_d * 100)) if limit_d else 0,
            "expected": round(float(expected)),
            "status": "över" if used > limit_d else ("före" if ahead else "i fas"),
            "count": count[line],
            "why": _explain(used, count[line], usual_amount[line], usual_count[line], share)
                   if ahead or used > limit_d else "",
        })

    total_limit = sum((Decimal(str(v)) for v in budget.values()), Decimal("0"))
    total_spent = sum(spent.values(), Decimal("0"))
    # I fas: rörliga rader efter hur långt månaden kommit; hyra och prenumerationer
    # räknas som det som redan dragits. Kvar att handla för räknar bort fasta rader.
    expected_total = sum(
        (spent[line] if line in FIXED_CATEGORIES else Decimal(str(limit)) * share for line, limit in budget.items()),
        Decimal("0"))
    flexible_left = sum(
        (Decimal(str(limit)) - spent[line] for line, limit in budget.items() if line not in FIXED_CATEGORIES),
        Decimal("0"))
    result = {
        "month": start.strftime("%Y-%m"),
        "day": day,
        "days": days,
        "days_left": days - day,
        "lines": lines,
        "limit": round(float(total_limit)),
        "spent": round(float(total_spent)),
        "left": round(float(total_limit - total_spent)),
        "expected": round(float(expected_total)),
        "flexible_left": round(float(flexible_left)),
    }
    if income is not None:
        result["income"] = round(float(income))
        result["surplus_if_kept"] = round(float(income - total_limit))
    return result


def for_period(budget: dict, days: int) -> dict[str, float]:
    """Budgeten omräknad till en period med så här många dagar (för rapporterna)."""
    return {line: float(Decimal(str(limit)) / DAYS_PER_MONTH * days) for line, limit in budget.items()}


def load_status(today: date | None = None) -> dict:
    """Månadens status räknad på samma köp som analysen, med månadens CSN."""
    from skills.finance.categorizer import categorize_all
    from skills.finance.income import planned_income_for_month
    from skills.finance.transactions import load_transactions
    today = today or date.today()
    return status(categorize_all(load_transactions()), load_budget(), today,
                  planned_income_for_month(today.strftime("%Y-%m")))


def _kr(value) -> str:
    return f"{round(value):,}".replace(",", " ") + " kr"


def summary_text(s: dict) -> str:
    """Kort sammanfattning för chatten: bara budgetrader och totaler, aldrig butiker eller köp."""
    text = (f"Budgeten för månaden: {_kr(s['spent'])} av {_kr(s['limit'])} lagt efter {s['day']} av {s['days']} dagar "
            f"(i fas vore ca {_kr(s['expected'])}), {s['days_left']} dagar kvar. Kvar att handla för utom hyra och prenumerationer: {_kr(s['flexible_left'])}.")
    off = [l for l in s["lines"] if l["status"] != "i fas"]
    if off:
        text += " Före eller över: " + "; ".join(
            f"{l['category']} {_kr(l['spent'])} av {_kr(l['limit'])}" + (f" – {l['why']}" if l["why"] else "")
            for l in off) + "."
    else:
        text += " Alla kategorier ligger i fas."
    if "surplus_if_kept" in s:
        text += f" Håller budgeten blir det {_kr(s['surplus_if_kept'])} över av månadens inkomst."
    text += " Köp syns först när de bokförts, så de sista dagarna kan saknas."
    return text
