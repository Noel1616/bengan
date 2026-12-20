"""
skills/finance/swish.py – Översikt över Swish till och från privatpersoner.

Används av dashboarden så att Noel kan ge de vanligaste numren ett namn
och, om han vill, en egen kategori. Namn och nummer sparas bara lokalt
i memory/profile.json och skickas aldrig till AI:n.
"""

from skills.finance.categorizer import is_swish_person, SWISH_SHARED


def load_contacts() -> dict[str, dict]:
    """Läser sparade Swish-kontakter: { "4670...": {"name": ..., "category": ...} }."""
    try:
        from memory.memory_manager import MemoryManager
        return MemoryManager().data.get("swish_contacts", {})
    except Exception:
        return {}


def contacts_overview(transactions: list[dict], limit: int = 20) -> list[dict]:
    """
    Sammanställer Swish per privatperson.

    Nummer utan sparat namn kommer först (de mest använda, högst limit
    stycken), sedan alla sparade kontakter. Varje rad: nummer, sparat namn,
    kategori, antal, summa in, summa ut, senaste datum och om den är sparad.
    """
    contacts = load_contacts()
    people: dict[str, dict] = {}

    for t in transactions:
        if not is_swish_person(t["description"]):
            continue
        number = t["description"].replace(" ", "")
        saved = contacts.get(number, {})
        p = people.setdefault(number, {
            "number": number,
            "name": saved.get("name", ""),
            "category": saved.get("category") or SWISH_SHARED,
            "count": 0,
            "total_in": 0.0,
            "total_out": 0.0,
            "last_date": "",
            "saved": number in contacts,
        })
        p["count"] += 1
        if t["amount"] > 0:
            p["total_in"] += float(t["amount"])
        else:
            p["total_out"] += float(-t["amount"])
        p["last_date"] = max(p["last_date"], t["date"].strftime("%Y-%m-%d"))

    ranked = sorted(people.values(), key=lambda p: (p["count"], p["last_date"]), reverse=True)
    unsaved = [p for p in ranked if not p["saved"]][:limit]
    return unsaved + [p for p in ranked if p["saved"]]
