"""
skills/finance/categorizer.py – Kategoriserar transaktioner med nyckelord.

Vad den gör:
  - Läser nyckelordslistan från categories.json
  - Läser Noels inlärda handlarregler från memory/profile.json
  - Kollar först de inlärda reglerna, sedan standardlistan
  - Returnerar kategori-strängen, eller "okänd" om inget matchar

Swish:
  Swish till och från privatpersoner (nummer som börjar på 467) hamnar i
  "swish & delat", om inte Noel har gett kontakten en egen kategori.
  Pengar in från en vän räknas som återbetalning, inte som inkomst
  (se counts_as_income).

Matchning:
  Nyckelord matchar bara i början av ett ord, så "ica" träffar "ICA Maxi"
  men inte "Musica". Ett nyckelord som slutar med mellanslag, t.ex. "el ",
  måste vara ett helt ord – annars skulle "el " träffa "noEL Hoflin".
  Flera mellanslag i bankens text räknas som ett.

Kategorierna definieras i categories.json. Okända transaktioner kan
skickas till AI för förslag via ai_client.py.
"""

import json
import re
from pathlib import Path


# Standardsökväg till config-filen (samma mapp som detta skript)
_DEFAULT_CONFIG = Path(__file__).parent / "categories.json"

# Transaktioner i den här kategorin är pengar mellan Noels egna konton.
# De räknas varken som inkomst eller utgift i statistiken.
OWN_TRANSFER = "egen överföring"

INCOME = "inkomst"
UNKNOWN = "okänd"

# Swish till och från privatpersoner som inte har en egen kategori
SWISH_SHARED = "swish & delat"

# Kategorier som räknas som fasta kostnader, resten är rörliga
FIXED_CATEGORIES = {"boende", "prenumerationer"}

# Svenska mobilnummer som Swish visar dem: 467 + 8 siffror
_SWISH_PERSON = re.compile(r"467\d{8}")


def load_keywords(config_path: str | Path = _DEFAULT_CONFIG) -> dict[str, list[str]]:
    """
    Läser categories.json och returnerar ett dict:
      { "matbutik": ["ica", "coop", ...], "fast": [...], ... }
    """
    with open(config_path, encoding="utf-8") as f:
        return json.load(f)


def category_choices() -> list[str]:
    """Alla utgiftskategorier i ordning, för listor i dashboarden."""
    return [c for c in load_keywords() if c != INCOME] + [SWISH_SHARED, OWN_TRANSFER]


def load_learned_rules() -> dict[str, str]:
    """
    Läser Noels inlärda regler från profilen: { "easypark": "transport", ... }.
    Handlarregler, Swish-regler och Swish-kontakter med egen kategori ingår.
    Saknas profilen blir det ett tomt dict.
    """
    try:
        from memory.memory_manager import MemoryManager
        data = MemoryManager().data
    except Exception:
        return {}

    rules = data.get("learned_rules", {})
    learned = {}
    for group in ("merchants", "swish"):
        for name, category in rules.get(group, {}).items():
            learned[name.lower().strip()] = category.lower().strip()

    for number, contact in data.get("swish_contacts", {}).items():
        if contact.get("category"):
            learned[number] = contact["category"].lower().strip()
    return learned


def is_swish_person(description: str) -> bool:
    """Sant om texten är ett Swish-nummer till en privatperson."""
    return _SWISH_PERSON.fullmatch(description.replace(" ", "")) is not None


def counts_as_income(tx: dict) -> bool:
    """
    Sant om transaktionen är inkomst.

    Bara pengar in som är inkomst eller okända räknas. Pengar in i en
    utgiftskategori är en återbetalning – t.ex. en vän som swishar tillbaka
    för middagen eller en retur – och minskar i stället den kategorin.
    """
    return tx["amount"] > 0 and tx.get("category", UNKNOWN) in (INCOME, UNKNOWN)


def merchant_name(description: str) -> str:
    """
    Gör ett snyggt butiksnamn av bankens text, för gruppering och visning.

    SEB sätter "K*" framför många kortköp, och samma butik kan ha
    olika antal mellanslag. "K*SUPER  COLB" blir "SUPER COLB".
    """
    name = description.strip()
    if name.upper().startswith("K*"):
        name = name[2:]
    return " ".join(name.split()).upper()


def _matches(keyword: str, desc_lower: str) -> bool:
    """Sant om nyckelordet finns i början av ett ord i beskrivningen."""
    kw = keyword.lower()
    pattern = r"(?<!\w)" + re.escape(kw.strip())
    if kw.endswith(" "):
        # Nyckelord med avslutande mellanslag ska vara ett helt ord
        pattern += r"(?!\w)"
    return re.search(pattern, desc_lower) is not None


def categorize(
    description: str,
    keywords: dict[str, list[str]],
    learned: dict[str, str] | None = None,
) -> str:
    """
    Returnerar kategorin för en transaktion.

    Logik:
      1. Inlärda regler kollas först – de är Noels egna beslut och vinner alltid
      2. Swish till/från privatpersoner -> "swish & delat"
      3. Sedan standardkategorierna i categories.json, i tur och ordning
      4. Hittas inget -> returnera "okänd"

    Parametrar:
      description  Butikens namn, t.ex. "ICA Maxi Göteborg"
      keywords     Dict från load_keywords()
      learned      Dict från load_learned_rules() (valfritt)
    """
    # Banken skriver ibland flera mellanslag ("ANTHROPIC  CLAUDE SUB"), men
    # reglerna sparas med butiksnamnet där de är ihopslagna till ett
    desc_lower = " ".join(description.lower().split())

    for name, category in (learned or {}).items():
        if _matches(name, desc_lower):
            return category

    if is_swish_person(description):
        return SWISH_SHARED

    for category, kw_list in keywords.items():
        for kw in kw_list:
            if _matches(kw, desc_lower):
                return category

    return UNKNOWN


def categorize_all(
    transactions: list[dict],
    config_path: str | Path = _DEFAULT_CONFIG,
) -> list[dict]:
    """
    Lägger till nyckeln 'category' på varje transaktion i listan.

    Modifierar INTE originallistan – returnerar en ny lista med kopior.

    Exempel på returnerat element:
      {
        "date": datetime(...),
        "description": "ICA Maxi",
        "amount": Decimal("-342.50"),
        "category": "matbutik"
      }
    """
    from skills.finance import trips as trip_module

    keywords = load_keywords(config_path)
    learned = load_learned_rules()
    overrides = load_overrides()
    trips = trip_module.load_trips()
    trips_by_id = {t["id"]: t for t in trips}
    moved_to_trip = trip_module.load_trip_purchases()
    result = []

    for tx, pid in zip(transactions, purchase_ids(transactions)):
        # Kopiera dict så att originalet inte ändras
        tx_with_cat = dict(tx)
        category = categorize(tx["description"], keywords, learned)
        tx_with_cat["category"] = category

        if pid in overrides:
            # Ett enskilt köp som Noel har ändrat vinner över allt annat
            tx_with_cat["category"] = overrides[pid]
        else:
            # Resor: köp som flyttats till en resa, eller köp under resans dagar
            trip = trips_by_id.get(moved_to_trip.get(pid)) or trip_module.trip_on(tx["date"].date(), trips)
            if trip and (pid in moved_to_trip or _belongs_to_trip(tx_with_cat)):
                tx_with_cat["trip"] = trip["id"]
                tx_with_cat["trip_category"] = category
                tx_with_cat["category"] = trip_module.TRIP_CATEGORY
        result.append(tx_with_cat)

    return result


def _belongs_to_trip(tx: dict) -> bool:
    """Köp under en resa räknas till resan, utom fasta kostnader, inkomst och egna överföringar."""
    return (tx["category"] not in FIXED_CATEGORIES | {INCOME, OWN_TRANSFER}
            and not counts_as_income(tx))


def purchase_ids(transactions: list[dict]) -> list[str]:
    """
    Ett id per köp, för att kunna ändra kategori på just det köpet:
    "dag|belopp|text|n". n skiljer på likadana köp samma dag (0, 1, ...).
    Samma köp får samma id oavsett om det kommer från banken eller kontoutdraget.
    """
    seen: dict[str, int] = {}
    ids = []
    for tx in transactions:
        base = f"{tx['date'].strftime('%Y-%m-%d')}|{tx['amount']:.2f}|{tx['description'].strip()}"
        n = seen.get(base, 0)
        seen[base] = n + 1
        ids.append(f"{base}|{n}")
    return ids


def load_overrides() -> dict[str, str]:
    """Kategorier som Noel har satt på enskilda köp: { köp-id: kategori }."""
    try:
        from memory.memory_manager import MemoryManager
        return dict(MemoryManager().data.get("category_overrides", {}))
    except Exception:
        return {}
