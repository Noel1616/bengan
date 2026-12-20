"""
skills/finance/savings_plan.py – Sparplan: konkreta råd ur dina egna köp.

Varje råd räknas fram med vanlig kod ur de tre senaste hela månaderna
(resor räknas inte, de har egen budget). Ett råd har:
  facts    vad datan visar, med butiksnamn (bara på sidan, aldrig till AI:n)
  action   vad du kan göra
  saving   ungefär hur mycket det sparar per månad
  goal     ett mätbart mål för månaden, t.ex. "högst 9 kvällar ute"

"Gör det här" sparar målet i profilen (savings_plan.chosen) med gränsen som
gällde när du valde, så att målet inte flyttar sig. Sedan följs det upp
under månaden. "Inte för mig" döljer rådet (savings_plan.hidden).

Råden:
  uteliv       dagar per månad med köp i alkohol & uteliv (krog och Systembolaget)
  matbutik     vändor till matbutiken (dagar med köp i mat hemma)
  fika         små köp på café och restaurang
  sparkcykel   turer med elsparkcykel
  shopping     stora köp: 48-timmarsregeln och ett tak per månad
  prenumerationer  dragningar som återkommer, att gå igenom

summary_text() är det enda chatten får: mål, utfall och totaler, inga butiker.
"""

import calendar
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal
from statistics import median

BASE_MONTHS = 3
SCOOTER_WORDS = ("voi", "ryde", "tier", "bolt", "lime")


def _months_before(today: date, n: int) -> list[str]:
    year, month, result = today.year, today.month, []
    for _ in range(n):
        year, month = (year, month - 1) if month > 1 else (year - 1, 12)
        result.append(f"{year}-{month:02d}")
    return result


def _expenses(cat_txs: list[dict]) -> list[dict]:
    from skills.finance.categorizer import INCOME, OWN_TRANSFER
    return [t for t in cat_txs if t["amount"] < 0 and t["category"] not in (INCOME, OWN_TRANSFER, "resor")]


def _kr(value) -> str:
    return f"{round(value):,}".replace(",", " ") + " kr"


def _top_merchant(txs: list[dict]) -> tuple[str, float] | None:
    """Butiken med störst belopp och dess andel."""
    from skills.finance.categorizer import merchant_name
    per = defaultdict(Decimal)
    for t in txs:
        per[merchant_name(t["description"])] -= t["amount"]
    total = sum(per.values(), Decimal("0"))
    if not per or not total:
        return None
    name, amount = max(per.items(), key=lambda x: x[1])
    return name, float(amount / total)


def _is_scooter(t: dict) -> bool:
    text = t["description"].lower()
    return any(w in text for w in SCOOTER_WORDS)


# Varje mått räknar månadens utfall för ett mål: (txs i en månad) -> tal
MEASURES = {
    "kvallar": lambda txs: len({t["date"].date() for t in txs if t["category"] == "alkohol & uteliv"}),
    "vandor": lambda txs: len({t["date"].date() for t in txs if t["category"] == "mat hemma"}),
    "fika": lambda txs: sum(1 for t in txs if t["category"] == "restaurang & café" and t["amount"] > -100),
    "turer": lambda txs: sum(1 for t in txs if _is_scooter(t)),
    "shopping_kr": lambda txs: round(float(sum((-t["amount"] for t in txs if t["category"] == "shopping"), Decimal("0")))),
}
UNITS = {"kvallar": "dagar", "vandor": "vändor", "fika": "köp", "turer": "turer", "shopping_kr": "kr"}


def build_advice(cat_txs: list[dict], today: date) -> list[dict]:
    """Råden för de tre senaste hela månaderna, störst besparing först."""
    months = _months_before(today, BASE_MONTHS)
    txs = [t for t in _expenses(cat_txs) if t["date"].strftime("%Y-%m") in months]
    n = len(months)
    if not txs:
        return []
    weekdays = ["måndagar", "tisdagar", "onsdagar", "torsdagar", "fredagar", "lördagar", "söndagar"]
    advice = []

    # --- Uteliv: kvällar per månad ---
    ute = [t for t in txs if t["category"] == "alkohol & uteliv"]
    nights = defaultdict(Decimal)
    for t in ute:
        nights[t["date"].date()] -= t["amount"]
    if len(nights) >= 2 * n:
        per_month = len(nights) / n
        per_night = sum(nights.values(), Decimal("0")) / len(nights)
        day, share = Counter(d.weekday() for d in nights).most_common(1)[0]
        facts = (f"{per_month:.0f} dagar i månaden med köp i alkohol & uteliv, i snitt {_kr(per_night)} per dag. "
                 f"Flest {weekdays[day]} ({share} av {len(nights)}).")
        top = _top_merchant(ute)
        if top and top[1] >= 0.3:
            facts += f" {top[0]} står för {top[1]:.0%} av utelivet."
        advice.append({
            "id": "uteliv", "category": "alkohol & uteliv", "title": "En dag med alkohol eller uteliv färre i månaden",
            "facts": facts,
            "action": "Välj vilka kvällar som är värda det, och bestäm ett tak innan du går ut eller handlar.",
            "saving": round(float(per_night)),
            "goal": {"measure": "kvallar", "limit": max(0, round(per_month) - 1)},
        })

    # --- Matbutiken: många små vändor ---
    food = [t for t in txs if t["category"] == "mat hemma"]
    visits = {t["date"].date() for t in food}
    if len(food) >= 10 * n:
        small = sum(1 for t in food if t["amount"] > -100) / len(food)
        monthly = float(sum((-t["amount"] for t in food), Decimal("0"))) / n
        if small >= 0.5:
            limit = max(4, round(len(visits) / n * 0.6))
            facts = (f"{len(visits) / n:.0f} vändor till matbutiken i månaden, {len(food) / n:.0f} köp. "
                     f"{small:.0%} av köpen är under 100 kr – många små extraköp.")
            top = _top_merchant(food)
            if top and top[1] >= 0.4:
                facts += f" Mest på {top[0]} ({top[1]:.0%})."
            advice.append({
                "id": "matbutik", "category": "mat hemma", "title": "Storhandla i stället för många småköp",
                "facts": facts,
                "action": "Handla efter en lista en eller två gånger i veckan och laga matlådor (Matcoach).",
                "saving": round(monthly * 0.15),
                "goal": {"measure": "vandor", "limit": limit},
            })

    # --- Fika: små köp på café och restaurang ---
    cafe = [t for t in txs if t["category"] == "restaurang & café" and t["amount"] > -100]
    if len(cafe) >= 4 * n:
        per_month = len(cafe) / n
        avg = float(sum((-t["amount"] for t in cafe), Decimal("0"))) / len(cafe)
        facts = f"{per_month:.0f} småköp på café och restaurang i månaden, i snitt {_kr(avg)}."
        top = _top_merchant(cafe)
        if top and top[1] >= 0.25:
            facts += f" Oftast {top[0]} ({top[1]:.0%})."
        limit = round(per_month * 0.5)
        advice.append({
            "id": "fika", "category": "restaurang & café", "title": "Ta med kaffe och mellanmål",
            "facts": facts,
            "action": "Ta med termos och mellanmål till campus de dagar du pluggar länge.",
            "saving": round((per_month - limit) * avg),
            "goal": {"measure": "fika", "limit": limit},
        })

    # --- Elsparkcykel ---
    rides = [t for t in txs if _is_scooter(t)]
    if len(rides) >= 3 * n:
        per_month = len(rides) / n
        cost = float(sum((-t["amount"] for t in rides), Decimal("0"))) / n
        limit = round(per_month / 3)
        advice.append({
            "id": "sparkcykel", "category": "transport", "title": "Cykla i stället för elsparkcykel",
            "facts": f"{per_month:.0f} turer med elsparkcykel i månaden, {_kr(cost)}, i snitt {_kr(cost / per_month)} per tur.",
            "action": "Cykla eller gå när det går; spara sparkcykeln till regn och bråttom.",
            "saving": round(cost * (1 - limit / per_month)),
            "goal": {"measure": "turer", "limit": limit},
        })

    # --- Shopping: stora köp ---
    shop = [t for t in txs if t["category"] == "shopping"]
    monthly = float(sum((-t["amount"] for t in shop), Decimal("0"))) / n
    if monthly >= 800:
        biggest = min(shop, key=lambda t: t["amount"])
        facts = (f"{_kr(monthly)} i månaden på {len(shop) / n:.0f} köp. "
                 f"Största köpet: {_kr(-biggest['amount'])} ({biggest['date'].strftime('%-d/%-m')}).")
        top = _top_merchant(shop)
        if top and top[1] >= 0.4:
            facts += f" {top[0]} står för {top[1]:.0%}."
        limit = int(round(monthly * 0.6, -2))
        advice.append({
            "id": "shopping", "category": "shopping", "title": "48-timmarsregeln för köp över 300 kr",
            "facts": facts,
            "action": "Lägg det du vill köpa på önskelistan och köp först efter två dagar, om du fortfarande vill.",
            "saving": round(monthly - limit),
            "goal": {"measure": "shopping_kr", "limit": limit},
        })

    # --- Prenumerationer: återkommande dragningar att gå igenom ---
    from skills.finance.categorizer import merchant_name
    subs = defaultdict(lambda: defaultdict(Decimal))
    for t in txs:
        if t["category"] == "prenumerationer":
            subs[merchant_name(t["description"])][t["date"].strftime("%Y-%m")] -= t["amount"]
    recurring = sorted(((name, float(sum(m.values(), Decimal("0"))) / n) for name, m in subs.items() if len(m) >= 2),
                       key=lambda x: -x[1])
    if recurring:
        total = sum(v for _, v in recurring)
        advice.append({
            "id": "prenumerationer", "category": "prenumerationer", "title": "Gå igenom prenumerationerna",
            "facts": f"{len(recurring)} återkommande dragningar, ca {_kr(total)} i månaden: "
                     + ", ".join(f"{name} {_kr(v)}" for name, v in recurring) + ".",
            "action": "Säg upp det du inte använt den senaste månaden. Det går att teckna igen senare.",
            "saving": 0,
            "goal": None,
        })

    # Snittet för rådets kategori, så att budgetraden kan sänkas med besparingen
    per_category = defaultdict(Decimal)
    for t in txs:
        per_category[t["category"]] -= t["amount"]
    for a in advice:
        a["monthly"] = round(float(per_category[a["category"]]) / n)
    return sorted(advice, key=lambda a: -a["saving"])


def load_state(profile: dict | None = None) -> dict:
    """{"chosen": {id: {"limit", "since", "saving", "title"}}, "hidden": [id]} ur profilen."""
    if profile is None:
        try:
            from memory.memory_manager import MemoryManager
            profile = MemoryManager().data
        except Exception:
            profile = {}
    state = profile.get("savings_plan", {})
    return {"chosen": dict(state.get("chosen", {})), "hidden": list(state.get("hidden", []))}


def plan(cat_txs: list[dict], state: dict, today: date) -> dict:
    """Råden, valda mål med månadens utfall och vad de valda ger tillsammans."""
    advice = build_advice(cat_txs, today)
    month = today.strftime("%Y-%m")
    this_month = [t for t in _expenses(cat_txs) if t["date"].strftime("%Y-%m") == month]
    days = calendar.monthrange(today.year, today.month)[1]

    goals = []
    for advice_id, chosen in state["chosen"].items():
        current = next((a for a in advice if a["id"] == advice_id), None)
        measure = chosen.get("measure")
        value = MEASURES[measure](this_month) if measure in MEASURES else None
        limit = chosen.get("limit")
        goals.append({
            "id": advice_id,
            "title": chosen.get("title") or (current or {}).get("title", advice_id),
            "facts": (current or {}).get("facts", ""),
            "action": (current or {}).get("action", ""),
            "saving": chosen.get("saving", 0),
            "since": chosen.get("since"),
            "measure": measure,
            "unit": UNITS.get(measure, ""),
            "limit": limit,
            "value": value,
            # I fas: utfallet mot hur långt månaden kommit
            "expected": round(limit * today.day / days, 1) if limit is not None else None,
            "status": (None if value is None or limit is None else
                       "över" if value > limit else
                       "före" if value > limit * today.day / days + 0.5 else "i fas"),
        })

    suggestions = [a for a in advice if a["id"] not in state["chosen"] and a["id"] not in state["hidden"]]
    hidden = [a for a in advice if a["id"] in state["hidden"]]
    saving = sum(g["saving"] for g in goals)
    june = date(today.year + (1 if today.month >= 6 else 0), 6, 1)
    months_to_summer = (june.year - today.year) * 12 + june.month - today.month
    return {
        "goals": goals,
        "suggestions": suggestions,
        "hidden": hidden,
        "saving": saving,
        "possible": saving + sum(a["saving"] for a in suggestions),
        "months_to_summer": months_to_summer,
        "base_months": _months_before(today, BASE_MONTHS)[::-1],
    }


def load_plan(today: date | None = None) -> dict:
    from skills.finance.categorizer import categorize_all
    from skills.finance.transactions import load_transactions
    return plan(categorize_all(load_transactions()), load_state(), today or date.today())


def find_advice(advice_id: str, today: date | None = None) -> dict | None:
    """Ett råd som det ser ut i dag (för att spara målet när det väljs)."""
    from skills.finance.categorizer import categorize_all
    from skills.finance.transactions import load_transactions
    advice = build_advice(categorize_all(load_transactions()), today or date.today())
    return next((a for a in advice if a["id"] == advice_id), None)


def budget_limit_for(advice: dict) -> int | None:
    """
    Budgetraden som passar målet: för shopping själva taket, annars snittet
    för kategorin minus besparingen, avrundat till hundratal. None = rör inte budgeten.
    """
    goal = advice.get("goal") or {}
    if goal.get("measure") == "shopping_kr":
        return goal["limit"]
    if not advice.get("saving") or "monthly" not in advice:
        return None
    return max(0, int(round(advice["monthly"] - advice["saving"], -2)))


def summary_text(p: dict) -> str:
    """Kort sammanfattning för chatten: målen och utfallet, inga butiker eller köp."""
    if not p["goals"]:
        text = "Inga sparmål är valda än."
        if p["suggestions"]:
            text += " Förslag: " + "; ".join(f"{a['title']} (ca {_kr(a['saving'])}/mån)" for a in p["suggestions"][:4]) + "."
        return text + " Välj mål under Sparplan på ekonomisidan."
    parts = []
    for g in p["goals"]:
        if g["limit"] is None:
            parts.append(g["title"])
        else:
            parts.append(f"{g['title']}: {g['value']} av högst {g['limit']} {g['unit']} hittills ({g['status']})")
    return (f"Sparplanen, denna månad: " + "; ".join(parts)
            + f". De valda målen sparar ca {_kr(p['saving'])} i månaden.")
