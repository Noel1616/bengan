"""
skills/finance/review.py – Genomgången av okända köp på ekonomisidan.

Okända utgifter grupperas per butik, störst belopp först. Du väljer
kategori en gång per butik, och det blir en regel (memory/profile.json)
som gäller alla köp där, även framtida.

  - "Klar för i dag" sparar dagens datum. Efter det visas bara okända köp
    från dagarna efter, så det du inte hann med (eller inte vet vad det
    var) försvinner ur listan. Första gången döljer det alla gamla köp.
  - "Hoppa över" döljer en butik för gott utan att spara någon regel, t.ex.
    när samma text betyder olika saker.
  - Dolda köp räknas fortfarande som okända i analysen, men visas inte i
    listan och inte i antalet okända som chatten får.

Stora okända köp (large_unknowns): enskilda okända köp över LARGE_AMOUNT kr
i hela historiken, även före "Klar för i dag". Varje köp kan få en kategori
eller läggas i en resa (bara det köpet), eller hoppas över för gott.

Allt räknas här, lokalt. AI-förslagen (bara butiksnamnen) läggs till av
suggester.add_suggestions().
"""

from datetime import date

from skills.finance.categorizer import UNKNOWN, merchant_name, purchase_ids

LARGE_AMOUNT = 500
LARGE_MAX = 40


def load_state() -> tuple[set[str], date | None]:
    """(överhoppade butiker i gemener, dag för senaste genomgång eller None)."""
    try:
        from memory.memory_manager import MemoryManager
        review = MemoryManager().data.get("review", {})
    except Exception:
        return set(), None
    skipped = {name.lower().strip() for name in review.get("skipped", [])}
    try:
        seen = date.fromisoformat(review["seen"])
    except (KeyError, TypeError, ValueError):
        seen = None
    return skipped, seen


def _open_unknowns(cat_txs: list[dict], skipped: set[str], seen: date | None):
    """Okända utgifter efter senaste genomgången, vars butik inte är överhoppad, med butiksnamnet."""
    for t in cat_txs:
        if t["category"] != UNKNOWN or t["amount"] >= 0:
            continue
        if seen is not None and t["date"].date() <= seen:
            continue
        merchant = merchant_name(t["description"])
        if merchant.lower().strip() not in skipped:
            yield merchant, t


def unknown_merchants(cat_txs: list[dict], skipped: set[str], seen: date | None) -> list[dict]:
    """
    En rad per okänd butik med köp efter senaste genomgången: namn, totalt
    belopp, antal köp och senaste köpet. Störst belopp först.
    """
    groups: dict[str, dict] = {}
    for merchant, t in _open_unknowns(cat_txs, skipped, seen):
        day = t["date"].strftime("%Y-%m-%d")
        g = groups.setdefault(merchant, {"merchant": merchant, "total_amt": 0.0, "count": 0, "latest": day})
        g["total_amt"] += float(abs(t["amount"]))
        g["count"] += 1
        g["latest"] = max(g["latest"], day)

    rows = list(groups.values())
    for row in rows:
        row["total_amt"] = round(row["total_amt"], 2)
    return sorted(rows, key=lambda r: -r["total_amt"])


def count_open(cat_txs: list[dict], skipped: set[str], seen: date | None = None) -> int:
    """Antal okända utgifter kvar att gå igenom (dolda köp räknas inte)."""
    return sum(1 for _ in _open_unknowns(cat_txs, skipped, seen))


def load_skipped_purchases() -> set[str]:
    """Stora okända köp som Noel hoppat över (köp-id)."""
    try:
        from memory.memory_manager import MemoryManager
        return set(MemoryManager().data.get("review", {}).get("skipped_purchases", []))
    except Exception:
        return set()


def large_unknowns(cat_txs: list[dict], skipped_ids: set[str], min_amount: int = LARGE_AMOUNT) -> list[dict]:
    """
    Okända köp på minst min_amount kr, störst först. cat_txs ska vara hela
    listan från categorize_all, så att köp-id:na blir desamma som när de sparas.
    """
    rows = [
        {"id": pid, "date": t["date"].strftime("%Y-%m-%d"), "text": t["description"],
         "merchant": merchant_name(t["description"]), "amount": float(t["amount"])}
        for t, pid in zip(cat_txs, purchase_ids(cat_txs))
        if t["category"] == UNKNOWN and t["amount"] <= -min_amount and pid not in skipped_ids
    ]
    return sorted(rows, key=lambda r: r["amount"])[:LARGE_MAX]
