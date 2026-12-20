"""
skills/finance/reports.py – Dags-, vecko- och månadsrapport för ekonomin.

Allt räknas med vanlig kod på datorn, av samma köp som analysen använder
(transactions.load_transactions(), alltså Konto 1). Rapporterna visas bara
på ekonomisidan. I chatten ("Hur gick veckan?") får Gemini bara
summary_text(): totaler per kategori, aldrig butiker, belopp per köp eller datum.

Perioder (offset = hur många perioder bakåt, 0 = den senaste hela):
  dag    senaste dagen före i dag med köp (dagar utan köp hoppas över).
         Datumet är köpdagen, men ett köp syns först när det bokförts (1–3 dagar).
  vecka  förra veckan, måndag–söndag
  manad  förra månaden

"Vanligt" är snittet de 90 dagarna före perioden, omräknat till periodens
längd. Det jämförs per kategori, så att man ser vad som stack ut.
Månadsrapporten räknar med CSN (income.planned_income_for_month).
"""

from datetime import date, timedelta
from decimal import Decimal

from skills.finance.categorizer import INCOME, OWN_TRANSFER, categorize_all, counts_as_income, merchant_name, purchase_ids
from skills.finance.income import planned_income_for_month

KINDS = ("dag", "vecka", "manad")
BASELINE_DAYS = 90
MONTHS = ["januari", "februari", "mars", "april", "maj", "juni", "juli",
          "augusti", "september", "oktober", "november", "december"]
WEEKDAYS = ["mån", "tis", "ons", "tors", "fre", "lör", "sön"]


def period(kind: str, offset: int, today: date) -> tuple[date, date, str]:
    """(första dag, sista dag, rubrik) för perioden."""
    if kind == "dag":
        day = today - timedelta(days=1 + offset)
        return day, day, f"{WEEKDAYS[day.weekday()]} {day.day} {MONTHS[day.month - 1][:3]}"
    if kind == "vecka":
        start = today - timedelta(days=today.weekday() + 7 * (offset + 1))
        end = start + timedelta(days=6)
        return start, end, (f"vecka {start.isocalendar().week} "
                            f"({start.day} {MONTHS[start.month - 1][:3]} – {end.day} {MONTHS[end.month - 1][:3]})")
    if kind == "manad":
        year, month = today.year, today.month - 1 - offset
        while month < 1:
            year, month = year - 1, month + 12
        start = date(year, month, 1)
        end = (date(year + month // 12, month % 12 + 1, 1)) - timedelta(days=1)
        return start, end, f"{MONTHS[month - 1]} {year}"
    raise ValueError(f"okänd rapport: {kind}")


def _spend_per_category(txs: list[dict]) -> dict[str, Decimal]:
    """Utgift per kategori. Pengar in i en utgiftskategori (t.ex. en retur) minskar den."""
    spend: dict[str, Decimal] = {}
    for t in txs:
        if t["category"] in (OWN_TRANSFER, INCOME) or counts_as_income(t):
            continue
        spend[t["category"]] = spend.get(t["category"], Decimal("0")) - t["amount"]
    return spend


def build_report(cat_txs: list[dict], kind: str, offset: int = 0, today: date | None = None,
                 planned_income=planned_income_for_month, budget: dict | None = None) -> dict:
    """Rapporten för en period, med kategorier sorterade efter belopp."""
    today = today or date.today()
    start, end, label = period(kind, offset, today)
    if kind == "dag":
        # Dagar utan köp (eller där inget hunnit bokföras än)
        # hoppas över: offset 0 är senaste dagen före i dag som har köp.
        booked = sorted({t["date"].date() for t in cat_txs if t["date"].date() < today}, reverse=True)
        if offset < len(booked):
            start = end = booked[offset]
            label = f"{WEEKDAYS[start.weekday()]} {start.day} {MONTHS[start.month - 1][:3]}"
    days = (end - start).days + 1

    def between(a: date, b: date) -> list[dict]:
        return [t for t in cat_txs if a <= t["date"].date() <= b]

    txs = between(start, end)

    # Köpen per kategori, så att sidan kan visa dem och kategorin kan ändras.
    # Bara för sidan – summary_text() tar aldrig med dem.
    purchases: dict[str, list[dict]] = {}
    for t, pid in zip(cat_txs, purchase_ids(cat_txs)):
        if not start <= t["date"].date() <= end or t["category"] in (OWN_TRANSFER, INCOME) or counts_as_income(t):
            continue
        purchases.setdefault(t["category"], []).append({
            "id": pid,
            "date": t["date"].strftime("%Y-%m-%d"),
            "text": t["description"],
            "merchant": merchant_name(t["description"]),
            "amount": float(t["amount"]),
        })
    spend = _spend_per_category(txs)
    income = sum((t["amount"] for t in txs if counts_as_income(t) and t["category"] != OWN_TRANSFER), Decimal("0"))
    if kind == "manad":
        income += planned_income(start.strftime("%Y-%m"))

    # Snittet före perioden, men aldrig före det första köpet vi har
    first = min((t["date"].date() for t in cat_txs), default=start)
    base_start = max(start - timedelta(days=BASELINE_DAYS), first)
    base_days = (start - base_start).days
    usual = {}
    if base_days >= 7:
        for category, amount in _spend_per_category(between(base_start, start - timedelta(days=1))).items():
            usual[category] = amount / base_days * days

    # Budgeten omräknad till periodens längd (bara kategorier med egen rad i budgeten)
    from skills.finance.budget import OTHER, for_period
    period_budget = for_period(budget, days) if budget else {}

    rows = []
    for category in set(spend) | set(usual):
        amount, normal = spend.get(category, Decimal("0")), usual.get(category)
        if abs(amount) < 1 and (normal is None or normal < 1):
            continue
        rows.append({
            "category": category,
            "amount": round(float(amount)),
            "usual": round(float(normal)) if normal is not None else None,
            "diff": round(float(amount - normal)) if normal is not None else None,
            "purchases": sorted(purchases.get(category, []), key=lambda x: x["date"], reverse=True),
            "budget": round(period_budget[category]) if category in period_budget and category != OTHER else None,
        })
    rows.sort(key=lambda r: -r["amount"])

    total_out = sum(spend.values(), Decimal("0"))
    total_usual = sum(usual.values(), Decimal("0")) if usual else None
    latest = max((t["date"].date() for t in cat_txs), default=None)
    return {
        "kind": kind,
        "offset": offset,
        "label": label,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "out": round(float(total_out)),
        "usual_out": round(float(total_usual)) if total_usual is not None else None,
        "in": round(float(income)),
        "count": sum(1 for t in txs if t["category"] != OWN_TRANSFER),
        "categories": rows,
        "budget": round(sum(period_budget.values())) if period_budget else None,
        "data_until": latest.isoformat() if latest else None,
    }


def load_report(kind: str, offset: int = 0) -> dict:
    """Rapporten byggd av de köp analysen använder."""
    from skills.finance.budget import load_budget
    from skills.finance.transactions import load_transactions
    return build_report(categorize_all(load_transactions()), kind, offset, budget=load_budget())


def _kr(value: int) -> str:
    return f"{value:,.0f}".replace(",", " ") + " kr"


def summary_text(report: dict, top: int = 6) -> str:
    """
    Den korta sammanfattningen som chatten får skicka till Gemini: periodens
    namn, totaler och de största kategorierna. Inga butiker, datum eller enskilda köp.
    """
    names = {"dag": "Dagen", "vecka": "Veckan", "manad": "Månaden"}
    text = f"{names[report['kind']]}, {report['label']}: ut {_kr(report['out'])}"
    if report["usual_out"] is not None:
        text += f" (vanligt {_kr(report['usual_out'])})"
    text += f", in {_kr(report['in'])}."
    parts = []
    for row in report["categories"][:top]:
        part = f"{row['category']} {_kr(row['amount'])}"
        if row["diff"] is not None and abs(row["diff"]) >= 50:
            part += f" ({'+' if row['diff'] > 0 else '−'}{_kr(abs(row['diff']))} mot vanligt)"
        parts.append(part)
    if parts:
        text += " Största kategorierna: " + "; ".join(parts) + "."
    if report["kind"] == "dag":
        text += " Kortköp bokförs ofta 1–3 dagar senare, så dagen kan vara ofullständig."
    return text
