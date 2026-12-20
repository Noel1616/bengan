"""
skills/finance/savings_optimizer.py - Avancerad sparmodell och vaneanalysator för Bengan
Analyserar mikrokonsumtion, frekvens, tidsviktat rullande 3-månaderssnitt, sparpotential och ränta-på-ränta.
"""

from collections import defaultdict
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP, ROUND_CEILING
from pathlib import Path
from typing import Optional

from skills.finance.categorizer import categorize_all, counts_as_income, OWN_TRANSFER
from skills.finance.stats import monthly_summaries, group_by_month
from skills.finance.transactions import load_transactions
from skills.finance.income import load_plan, planned_income_for_month, planned_income_between
from skills.finance.swish import contacts_overview
from skills.finance import review

def analyze_finances(recent_window_days: int = 90) -> dict:
    """
    Kärnalgoritm för Bengan:
    - Delar upp i 'Senaste 3 månaderna' (aktuell baseline) och 'Historisk referens'.
    - Grupperar och analyserar samtliga kategorier, mikroläckor, trender och sparpotential.
    """
    txs = load_transactions()
    if not txs:
        return {}

    # Överföringar mellan egna konton är varken inkomst eller utgift
    cat_txs = [t for t in categorize_all(txs) if t["category"] != OWN_TRANSFER]
    plan = load_plan()

    # Hitta tidsintervall
    latest_date = max(t["date"] for t in cat_txs)
    cutoff_recent = latest_date - timedelta(days=recent_window_days)
    
    # Identifiera unika månader
    monthly_all = monthly_summaries(cat_txs)
    all_months_count = Decimal(len(monthly_all)) or Decimal(1)
    
    # Månadsmängder för senaste fönstret
    recent_months_count = Decimal(recent_window_days) / Decimal(30.41)  # ca 3 månader

    # Datastrukturer för kategorier och mikroläckor
    recent_cat_sums = defaultdict(Decimal)
    recent_cat_counts = defaultdict(int)
    all_cat_sums = defaultdict(Decimal)
    all_cat_counts = defaultdict(int)

    # Planerad inkomst som inte syns i kontoutdraget (CSN till ett annat konto)
    recent_income = planned_income_between(cutoff_recent, latest_date, plan)
    all_income = sum((planned_income_for_month(m, plan) for m in monthly_all), Decimal("0"))

    # Detaljerade mikroläckor
    leaks = {
        "scooters": {"name": "Elscootrar (Voi & Ryde)", "recent_amt": Decimal(0), "recent_cnt": 0, "all_amt": Decimal(0), "all_cnt": 0},
        "micro_grocery": {"name": "Småköp matbutik (<120 kr)", "recent_amt": Decimal(0), "recent_cnt": 0, "all_amt": Decimal(0), "all_cnt": 0},
        "pub_entertainment": {"name": "Alkohol & uteliv", "recent_amt": Decimal(0), "recent_cnt": 0, "all_amt": Decimal(0), "all_cnt": 0},
        "takeout_coffee": {"name": "Restaurang, café & snabbmat", "recent_amt": Decimal(0), "recent_cnt": 0, "all_amt": Decimal(0), "all_cnt": 0},
        "klarna_credit": {"name": "Klarna / Qliro / Delbetalning", "recent_amt": Decimal(0), "recent_cnt": 0, "all_amt": Decimal(0), "all_cnt": 0},
    }

    monthly_timeline = []
    month_groups = group_by_month(cat_txs)
    for m_key in sorted(month_groups.keys()):
        m_txs = month_groups[m_key]
        inc = sum((t["amount"] for t in m_txs if counts_as_income(t)), Decimal("0"))
        inc += planned_income_for_month(m_key, plan)
        # Utgifter minus återbetalningar (t.ex. Swish tillbaka från vänner)
        exp = sum((-t["amount"] for t in m_txs if not counts_as_income(t)), Decimal("0"))
        monthly_timeline.append({
            "month": m_key,
            "income": float(inc),
            "expense": float(exp),
            "net": float(inc - exp)
        })

    for t in cat_txs:
        amt = t["amount"]
        cat = t.get("category", "okänd")
        desc = t["description"].lower()
        is_recent = t["date"] >= cutoff_recent

        if counts_as_income(t):
            all_income += amt
            if is_recent:
                recent_income += amt
            continue

        # Utgift blir positiv; en återbetalning blir negativ och minskar kategorin
        cost = -amt
        all_cat_sums[cat] += cost
        if is_recent:
            recent_cat_sums[cat] += cost

        if amt > 0:
            # Återbetalningar räknas inte som köp eller läckor
            continue

        all_cat_counts[cat] += 1
        if is_recent:
            recent_cat_counts[cat] += 1

        def track(key: str):
            leaks[key]["all_amt"] += cost
            leaks[key]["all_cnt"] += 1
            if is_recent:
                leaks[key]["recent_amt"] += cost
                leaks[key]["recent_cnt"] += 1

        # Läckagespårning
        if "voi" in desc or "ryde" in desc:
            track("scooters")
        if cat == "mat hemma" and cost < 120:
            track("micro_grocery")
        if cat == "alkohol & uteliv":
            track("pub_entertainment")
        if cat == "restaurang & café":
            track("takeout_coffee")
        if cat == "klarna & delbetalning":
            track("klarna_credit")

    # Normalisera till månadssnitt
    recent_total_exp = sum(recent_cat_sums.values(), Decimal("0"))
    recent_monthly_exp = recent_total_exp / recent_months_count
    recent_monthly_inc = recent_income / recent_months_count
    recent_monthly_net = recent_monthly_inc - recent_monthly_exp

    all_total_exp = sum(all_cat_sums.values(), Decimal("0"))
    all_monthly_exp = all_total_exp / all_months_count
    all_monthly_inc = all_income / all_months_count
    all_monthly_net = all_monthly_inc - all_monthly_exp

    # Kategorisammanställning med trend (+/- jämfört med helår)
    category_report = []
    for cat in sorted(set(list(recent_cat_sums.keys()) + list(all_cat_sums.keys()))):
        r_sum = recent_cat_sums[cat]
        r_cnt = recent_cat_counts[cat]
        r_monthly = r_sum / recent_months_count
        
        a_sum = all_cat_sums[cat]
        a_cnt = all_cat_counts[cat]
        a_monthly = a_sum / all_months_count

        pct_of_spend = (r_monthly / recent_monthly_exp * 100) if recent_monthly_exp > 0 else Decimal(0)
        trend_diff = r_monthly - a_monthly

        category_report.append({
            "category": cat,
            "recent_monthly": float(r_monthly.quantize(Decimal("1"))),
            "hist_monthly": float(a_monthly.quantize(Decimal("1"))),
            "recent_count": r_cnt,
            "avg_transaction": float((r_sum / r_cnt).quantize(Decimal("1"))) if r_cnt > 0 else 0.0,
            "share_pct": float(pct_of_spend.quantize(Decimal("0.1"))),
            "trend_monthly_diff": float(trend_diff.quantize(Decimal("1")))
        })

    # Sortera efter högst månadskostnad i närtid
    category_report.sort(key=lambda x: x["recent_monthly"], reverse=True)

    # Detaljerade läckor i månadssiffror
    leaks_summary = {}
    for k, v in leaks.items():
        r_month_cost = v["recent_amt"] / recent_months_count
        r_month_count = Decimal(v["recent_cnt"]) / recent_months_count
        a_month_cost = v["all_amt"] / all_months_count
        leaks_summary[k] = {
            "name": v["name"],
            "recent_monthly_cost": float(r_month_cost.quantize(Decimal("1"))),
            "recent_monthly_count": float(r_month_count.quantize(Decimal("0.1"))),
            "hist_monthly_cost": float(a_month_cost.quantize(Decimal("1"))),
        }

    # Besparingsscenarier baserat på de tre senaste månaderna
    scooter_pot = Decimal(str(leaks_summary["scooters"]["recent_monthly_cost"]))
    micro_pot = Decimal(str(leaks_summary["micro_grocery"]["recent_monthly_cost"])) * Decimal("0.35")
    pub_pot = Decimal(str(leaks_summary["pub_entertainment"]["recent_monthly_cost"])) * Decimal("0.25")
    takeout_pot = Decimal(str(leaks_summary["takeout_coffee"]["recent_monthly_cost"])) * Decimal("0.30")

    pot_mild = (scooter_pot * Decimal("0.50")) + (micro_pot * Decimal("0.50")) + (takeout_pot * Decimal("0.50"))
    pot_target = scooter_pot + micro_pot + pub_pot + takeout_pot
    pot_aggressive = pot_target + (Decimal(str(leaks_summary["klarna_credit"]["recent_monthly_cost"])) * Decimal("0.50"))

    pot_mild_val = pot_mild.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    pot_target_val = pot_target.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    pot_aggressive_val = pot_aggressive.quantize(Decimal("1"), rounding=ROUND_HALF_UP)

    # Genomgången: alla okända butiker i hela historiken, nya sedan senast först
    skipped, seen = review.load_state()
    top_unknowns = review.unknown_merchants(cat_txs, skipped, seen)

    return {
        "analysis_date": latest_date.strftime("%Y-%m-%d"),
        "total_tx_count": len(cat_txs),
        "recent_window_days": recent_window_days,
        "recent_kpi": {
            "income": float(recent_monthly_inc.quantize(Decimal("1"))),
            "expense": float(recent_monthly_exp.quantize(Decimal("1"))),
            "net": float(recent_monthly_net.quantize(Decimal("1")))
        },
        "hist_kpi": {
            "income": float(all_monthly_inc.quantize(Decimal("1"))),
            "expense": float(all_monthly_exp.quantize(Decimal("1"))),
            "net": float(all_monthly_net.quantize(Decimal("1"))),
            "months_count": int(all_months_count)
        },
        "categories": category_report,
        "leaks": leaks_summary,
        "unknown_merchants": top_unknowns,
        "review_seen": seen.isoformat() if seen else None,
        "swish_contacts": contacts_overview(cat_txs),
        "savings_scenarios": {
            "mild": {"monthly_saving": float(pot_mild_val)},
            "target": {"monthly_saving": float(pot_target_val)},
            "aggressive": {"monthly_saving": float(pot_aggressive_val)}
        },
        "timeline": monthly_timeline
    }

def get_savings_advice_summary() -> str:
    """Returnerar en koncis röstsammanfattning för Jarvis."""
    data = analyze_finances(recent_window_days=90)
    if not data:
        return "Jag saknar tillräckligt med underlag i data/bank/ för att analysera era senaste tre månader, sir."

    rec_net = data["recent_kpi"]["net"]
    scooter_kr = data["leaks"]["scooters"]["recent_monthly_cost"]
    micro_kr = data["leaks"]["micro_grocery"]["recent_monthly_cost"]
    pot = data["savings_scenarios"]["target"]["monthly_saving"]

    status_net = f"ett överskott på {rec_net:,.0f} kr" if rec_net >= 0 else f"ett underskott på {abs(rec_net):,.0f} kr"

    return (
        f"Ser vi specifikt till de tre senaste månaderna landar ni på {status_net} per månad, sir. "
        f"Era mest påtagliga rörliga vanor är elsparkcyklar för {scooter_kr:,.0f} kronor och spontana småhandlingar för {micro_kr:,.0f} kronor. "
        f"Genom en balanserad justering frigör vi {pot:,.0f} kronor per månad."
    )

def get_detailed_savings_report() -> str:
    """Returnerar den strukturerade textrapporten för terminalen."""
    d = analyze_finances(recent_window_days=90)
    if not d:
        return "Inga transaktionsdata tillgängliga."

    lines = [
        "=" * 68,
        "  Bengan TIDSIKTAT EKONOMISYSTEM (SENASTE 3 MÅNADERNA)",
        "=" * 68,
        f"Analysfönster: Senaste 90 dagarna (till {d['analysis_date']}) jämfört med {d['hist_kpi']['months_count']} månader historik.",
        "",
        "📊 NYCKELTAL (MÅNADSSNITT):",
        f"• Inkomst senaste kvartalet:    {d['recent_kpi']['income']:>8,.0f} kr/mån  (Helårssnitt: {d['hist_kpi']['income']:>8,.0f} kr)",
        f"• Utgifter senaste kvartalet:   {d['recent_kpi']['expense']:>8,.0f} kr/mån  (Helårssnitt: {d['hist_kpi']['expense']:>8,.0f} kr)",
        f"• Netto kassaflöde:             {d['recent_kpi']['net']:>8,.0f} kr/mån",
        "",
        "📂 ALLA KATEGORIER (SENASTE 3 MÅNADERNA):",
        f"{'Kategori':<18} {'Närtid/mån':>12} {'Helår/mån':>11} {'Andel':>7} {'Trend vs helår':>15}",
        "-" * 68,
    ]

    for c in d["categories"]:
        trend_str = f"+{c['trend_monthly_diff']:,.0f} kr" if c['trend_monthly_diff'] >= 0 else f"{c['trend_monthly_diff']:,.0f} kr"
        lines.append(
            f"{c['category']:<18} {c['recent_monthly']:>10,.0f} kr {c['hist_monthly']:>9,.0f} kr {c['share_pct']:>6.1f}% {trend_str:>15}"
        )

    lines.extend([
        "-" * 68,
        "",
        "🔍 IDENTIFIERADE MIKROLÄCKOR (SENASTE 3 MÅN):",
        f"• {d['leaks']['scooters']['name']:<30}: {d['leaks']['scooters']['recent_monthly_cost']:>6,.0f} kr/mån ({d['leaks']['scooters']['recent_monthly_count']} turer/mån)",
        f"• {d['leaks']['micro_grocery']['name']:<30}: {d['leaks']['micro_grocery']['recent_monthly_cost']:>6,.0f} kr/mån ({d['leaks']['micro_grocery']['recent_monthly_count']} köp/mån)",
        f"• {d['leaks']['pub_entertainment']['name']:<30}: {d['leaks']['pub_entertainment']['recent_monthly_cost']:>6,.0f} kr/mån",
        f"• {d['leaks']['takeout_coffee']['name']:<30}: {d['leaks']['takeout_coffee']['recent_monthly_cost']:>6,.0f} kr/mån",
        f"• {d['leaks']['klarna_credit']['name']:<30}: {d['leaks']['klarna_credit']['recent_monthly_cost']:>6,.0f} kr/mån",
        "",
        "💡 BESPARINGSPOTENTIAL & SCENARIER (PER MÅNAD):",
        f"1. Mjuk optimering:             {d['savings_scenarios']['mild']['monthly_saving']:>8,.0f} kr/mån",
        f"2. Målmedveten optimering:      {d['savings_scenarios']['target']['monthly_saving']:>8,.0f} kr/mån",
        f"3. Aggressivt sparande:         {d['savings_scenarios']['aggressive']['monthly_saving']:>8,.0f} kr/mån",
        "=" * 68
    ])
    return "\n".join(lines)

if __name__ == "__main__":
    print(get_detailed_savings_report())
