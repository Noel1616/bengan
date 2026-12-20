"""
skills/finance/trips.py – Resor: vad de kostar och hur mycket som behöver sparas.

En resa har namn, första och sista dag och en budget. Den sparas i profilen
under "trips": [{"id", "name", "start", "end", "budget"}].

Köpen under resan:
  Alla köp mellan start och slut (köpdagen) räknas som kategorin "resor",
  utom fasta kostnader (hyra, prenumerationer), inkomst och egna
  överföringar. Köp före resan (flyg, hotell) flyttas till resan för hand
  ("trip_purchases" i profilen). Ett köp som Noel gett en egen kategori
  ("Bara detta köp") vinner alltid, så ett Ica-köp hemma kan flyttas tillbaka.

Före resan:
  Det som är kvar av budgeten (budget minus det som redan är köpt till resan)
  läggs i prognosen den månad resan börjar, och sparbehovet räknas ut per
  månad fram till dess.

Förslag på gamla resor (suggestions):
  Bortrest handlar man i butiker man aldrig handlar i annars. Dagar där minst
  hälften av köpen (och minst två) är i "engångsbutiker" – butiker som bara
  finns inom ONE_OFF_DAYS dagar i hela historiken – slås ihop till perioder.
  Noel bekräftar varje förslag; "Inte en resa" döljer det för gott.

Allt räknas lokalt. Chatten får bara summary_text(): namn, datum och totaler.
"""

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

TRIP_CATEGORY = "resor"
NEARBY_BEFORE_DAYS = 60     # flyg och hotell köps ofta långt innan
NEARBY_AFTER_DAYS = 7       # och en del dras efter hemkomsten
NEARBY_MIN_AMOUNT = 200     # små köp hemma är sällan en del av resan
NEARBY_MAX = 15
MONTHS = ["jan", "feb", "mar", "apr", "maj", "jun", "jul", "aug", "sep", "okt", "nov", "dec"]


def load_trips(profile: dict | None = None) -> list[dict]:
    """Resorna i profilen, sorterade efter startdag."""
    if profile is None:
        try:
            from memory.memory_manager import MemoryManager
            profile = MemoryManager().data
        except Exception:
            return []
    return sorted(profile.get("trips", []), key=lambda t: t["start"])


def load_trip_purchases(profile: dict | None = None) -> dict[str, str]:
    """Köp som flyttats till en resa för hand: { köp-id: resans id }."""
    if profile is None:
        try:
            from memory.memory_manager import MemoryManager
            profile = MemoryManager().data
        except Exception:
            return {}
    return dict(profile.get("trip_purchases", {}))


def trip_on(day: date, trips: list[dict]) -> dict | None:
    """Resan som pågick den dagen, om någon."""
    iso = day.isoformat()
    for trip in trips:
        if trip["start"] <= iso <= trip["end"]:
            return trip
    return None


def _months_between(this_month: str, start_month: str) -> int:
    """Hela månader att spara på före resan: från denna månad till månaden före resan."""
    y1, m1 = map(int, this_month.split("-"))
    y2, m2 = map(int, start_month.split("-"))
    return max(0, (y2 - y1) * 12 + (m2 - m1))


def _label(trip: dict) -> str:
    s, e = date.fromisoformat(trip["start"]), date.fromisoformat(trip["end"])
    if s == e:
        return f"{s.day} {MONTHS[s.month - 1]}"
    if s.month == e.month:
        return f"{s.day}–{e.day} {MONTHS[s.month - 1]}"
    return f"{s.day} {MONTHS[s.month - 1]} – {e.day} {MONTHS[e.month - 1]}"


def overview(cat_txs: list[dict], trips: list[dict], today: date) -> list[dict]:
    """
    Varje resa med status, vad den kostat hittills (uppdelat på vad köpen
    annars hade varit), vad som är kvar av budgeten och sparbehovet per månad.
    cat_txs ska komma från categorize_all, som sätter "trip" på resans köp.
    """
    from skills.finance.categorizer import (FIXED_CATEGORIES, INCOME, OWN_TRANSFER,
                                            counts_as_income, merchant_name, purchase_ids)

    result = []
    this_month = today.strftime("%Y-%m")
    ids = purchase_ids(cat_txs)
    for trip in trips:
        # Köp strax före och efter resan som inte hör till någon resa, störst först
        first = date.fromisoformat(trip["start"]) - timedelta(days=NEARBY_BEFORE_DAYS)
        last = date.fromisoformat(trip["end"]) + timedelta(days=NEARBY_AFTER_DAYS)
        nearby = [
            {"id": pid, "date": t["date"].strftime("%Y-%m-%d"), "text": t["description"],
             "amount": float(t["amount"]), "category": t["category"]}
            for t, pid in zip(cat_txs, ids)
            if first <= t["date"].date() <= last and not t.get("trip")
            and t["amount"] <= -NEARBY_MIN_AMOUNT and not counts_as_income(t)
            and t["category"] not in FIXED_CATEGORIES | {INCOME, OWN_TRANSFER}
        ]
        nearby = sorted(nearby, key=lambda p: p["amount"])[:NEARBY_MAX]

        spent = Decimal("0")
        by_category: dict[str, Decimal] = {}
        purchases = []
        for t, pid in zip(cat_txs, ids):
            if t.get("trip") != trip["id"]:
                continue
            spent -= t["amount"]
            original = t.get("trip_category", TRIP_CATEGORY)
            by_category[original] = by_category.get(original, Decimal("0")) - t["amount"]
            purchases.append({
                "id": pid, "date": t["date"].strftime("%Y-%m-%d"), "text": t["description"],
                "merchant": merchant_name(t["description"]), "amount": float(t["amount"]),
                "category": original,
            })

        budget = Decimal(str(trip.get("budget") or 0))
        left = max(Decimal("0"), budget - spent)
        if today.isoformat() < trip["start"]:
            status = "kommande"
        elif today.isoformat() <= trip["end"]:
            status = "pågår"
        else:
            status = "klar"
        months = _months_between(this_month, trip["start"][:7]) if status == "kommande" else 0
        per_month = (left / months) if months else (left if status == "kommande" else Decimal("0"))

        result.append({
            **trip,
            "label": _label(trip),
            "days": (date.fromisoformat(trip["end"]) - date.fromisoformat(trip["start"])).days + 1,
            "status": status,
            "spent": round(float(spent)),
            "left": round(float(left)),
            "over": round(float(spent - budget)) if budget and spent > budget else 0,
            "months_to_save": months,
            "per_month": round(float(per_month)),
            "by_category": sorted(([c, round(float(v))] for c, v in by_category.items()), key=lambda x: -x[1]),
            "purchases": sorted(purchases, key=lambda p: p["date"], reverse=True),
            "nearby": nearby,
        })
    return result


def remaining_budget_for_month(month_key: str, trips_overview: list[dict], this_month: str) -> Decimal:
    """
    Det som är kvar av budgeten för resor som börjar den månaden (en resa som
    redan har börjat räknas på denna månad). Det som redan är köpt syns i
    köpen, så det räknas inte två gånger i prognosen.
    """
    return sum(
        (Decimal(t["left"]) for t in trips_overview
         if t["status"] != "klar" and max(t["start"][:7], this_month) == month_key),
        Decimal("0"),
    )


ONE_OFF_DAYS = 10        # en butik som bara finns inom så här många dagar
ONE_OFF_MAX_PURCHASES = 6
MAX_GAP_DAYS = 2         # dagar utan sådana köp som ändå räknas till samma resa


def suggestion_key(s: dict) -> str:
    return f"{s['start']}|{s['end']}"


def suggestions(cat_txs: list[dict], trips: list[dict], dismissed: list[str]) -> list[dict]:
    """Perioder som ser ut som resor, nyaste först. Redan inlagda och bortvalda tas inte med."""
    from skills.finance.categorizer import (FIXED_CATEGORIES, INCOME, OWN_TRANSFER,
                                            is_swish_person, merchant_name)

    purchases = []
    for t in cat_txs:
        category = t.get("trip_category", t["category"])
        if (t["amount"] >= 0 or category in FIXED_CATEGORIES | {INCOME, OWN_TRANSFER}
                or is_swish_person(t["description"])):
            continue
        purchases.append((t["date"].date(), merchant_name(t["description"]).lower()))

    seen_on = defaultdict(list)
    for day, merchant in purchases:
        seen_on[merchant].append(day)
    one_off = {m for m, days in seen_on.items()
               if (max(days) - min(days)).days <= ONE_OFF_DAYS and len(days) <= ONE_OFF_MAX_PURCHASES}

    per_day = defaultdict(lambda: [0, 0])     # dag: [köp i engångsbutiker, alla köp]
    for day, merchant in purchases:
        per_day[day][1] += 1
        if merchant in one_off:
            per_day[day][0] += 1
    days = sorted(d for d, (odd, total) in per_day.items() if odd >= 2 and odd / total >= 0.5)

    groups, current = [], []
    for day in days:
        if current and (day - current[-1]).days > MAX_GAP_DAYS + 1:
            groups.append(current)
            current = []
        current.append(day)
    if current:
        groups.append(current)

    result = []
    for group in groups:
        if len(group) < 2:
            continue
        s = {"start": group[0].isoformat(), "end": group[-1].isoformat()}
        if suggestion_key(s) in dismissed:
            continue
        if any(t["start"] <= s["end"] and s["start"] <= t["end"] for t in trips):
            continue   # överlappar en resa som redan är inlagd
        odd = sum(per_day[d][0] for d in group)
        total = sum(per_day[d][1] for d in group)
        s.update(label=_label(s), days=(group[-1] - group[0]).days + 1,
                 odd=odd, total=total)
        result.append(s)
    return sorted(result, key=lambda s: s["start"], reverse=True)


def load_overview(today: date | None = None) -> list[dict]:
    """Resorna räknade på samma köp som analysen."""
    from skills.finance.categorizer import categorize_all
    from skills.finance.transactions import load_transactions
    return overview(categorize_all(load_transactions()), load_trips(), today or date.today())


def _kr(value) -> str:
    return f"{round(value):,}".replace(",", " ") + " kr"


def summary_text(trips_overview: list[dict]) -> str:
    """Kort sammanfattning för chatten: namn, datum och totaler, aldrig enskilda köp."""
    if not trips_overview:
        return "Inga resor är inlagda. Lägg in dem under Resor på ekonomisidan."
    parts = []
    for t in trips_overview:
        text = f"{t['name']} ({t['label']}, {t['status']}): budget {_kr(t['budget'])}, hittills {_kr(t['spent'])}"
        if t["over"]:
            text += f", {_kr(t['over'])} över budget"
        if t["status"] == "kommande" and t["left"]:
            text += (f", lägg undan {_kr(t['per_month'])} i månaden i {t['months_to_save']} månader"
                     if t["months_to_save"] else f", {_kr(t['left'])} kvar att betala denna månad")
        parts.append(text)
    return "Resor: " + "; ".join(parts) + "."
