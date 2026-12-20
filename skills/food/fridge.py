"""
skills/food/fridge.py – Kylen: det jag köpt, hur mycket som finns kvar och när det går ut.

Så fungerar det (se avsnittet Kylen i skills/food/CLAUDE.md):
  - Varorna kommer från kvittona från Hemköp (skills/food/hemkop.py) eller läggs in för
    hand på sidan Kyl. Kvitton äldre än en vecka läggs inte in.
  - Bäst före uppskattas av vanlig kod från en fast lista (SHELF_LIFE), aldrig av AI,
    och märks "uppskattat" tills jag ändrar det.
  - Dagen innan något går ut kommer en notis (efter kl. 9, en gång per dag). När datumet
    passerats flyttas varan till "Gått ut?", där jag kan behålla den några dagar till
    eller slänga den. Efter en vecka där tas den bort.
  - En vara kan kopplas till en sparad rätt eller ett livsmedel (t.ex. "Garant Kvarg").
    När jag lägger in den i matdagboken dras mängden av från kylen; tar jag bort raden
    eller ändrar mängden ställs kylen tillbaka. Kopplingen sparas på kvittonamnet, så
    nästa köp av samma vara kopplas av sig själv.
  - Äter jag en rätt med recept dras ingredienserna av från varor som liknar dem (namnet,
    i gram), t.ex. "175 g kycklingkebab" från "Kycklingkebab 700g". Varor kopplade till en
    rätt räknas bara där.

Lagras i data/kyl.json (ignoreras av git). Inget går till Gemini härifrån; receptprojektet
i Claude kan läsa namn, mängd och bäst före via interfaces/mcp_mat.py (lista_kylen).
"""

import json
import re
import threading
import uuid
from datetime import date, datetime, timedelta
from difflib import SequenceMatcher
from pathlib import Path

DATA_FILE = Path(__file__).resolve().parents[2] / "data" / "kyl.json"
MAX_RECEIPT_AGE = timedelta(days=7)
KEEP_EXPIRED = timedelta(days=7)     # så länge en vara står under "Gått ut?"
KEEP_FINISHED = timedelta(days=14)   # så länge en slut vara kan ångras
NOTIFY_AFTER = 9                     # notisen om morgondagen kommer efter kl. 9
DEFAULT_DAYS = 7
LOCK = threading.Lock()              # sidan och minutslingan skriver i samma fil

# Hur länge en vara håller, i dagar. Första träffen i listan gäller, så det mer
# specifika står först ("RISGRÖT" före "RIS", flingor före "OST" så att FROST FLAKES
# inte blir ost, "MJÖLK" före "MJÖL"). Korta ord som kan sitta inne i andra står med
# mellanslag (" ESL " så att COLESLAW inte blir mjölk); namnet får ett mellanslag på varje sida.
SHELF_LIFE = [
    (("FRYST", "FRYS"), 180),
    (("RISGRÖT",), 14),
    ((" ESL ",), 14),
    (("KYCKLING", "FÄRS", "SALSICCIA", "FISK", "LAX", "TORSK", "RÄKOR", "BURGARE", "KEBAB", "FILÉ", "FILE "), 3),
    (("BACON", "SKINKA", "PÅLÄGG", "KORV", "SALAMI"), 7),
    (("MJÖLK", " FIL "), 7),
    (("KVARG", "YOGHURT", "YOGURT", "KESELLA", "SKYR", "KESO"), 14),
    (("GRÄDDE", "CRÈME", "CREME", "MASCARPONE", "CREAM CHEESE", "FRAICHE"), 10),
    ((" ÄGG",), 28),
    (("SMÖR", "BREGOTT"), 60),
    (("BRÖD", "BRIOCHE", "BAGEL", "TORTILLA", "BULLE", "LIMPA"), 5),
    (("COLESLAW", "SALLAD", "SPENAT", "RUCCOLA", "BÄR", "HALLON", "JORDGUBB"), 4),
    (("TOMAT", "AVOKADO", "GURKA", "PAPRIKA", "BANAN", "BROCCOLI", "ZUCCHINI", "SVAMP", "CHAMPINJON"), 5),
    (("ÄPPLE", "PÄRON", "CITRON", "LIME", "APELSIN"), 14),
    (("LÖK", "POTATIS", "MOROT", "INGEFÄRA"), 21),
    (("SÅS", "SENAP", "KETCHUP", "DRESSING", "MAJONNÄS", "PESTO", "SYLT"), 60),
    (("RIS", "PASTA", "SPAGHETTI", "GRYN", "FLINGOR", "FLAKES", "MÜSLI", "GRANOLA", "MJÖL", "SOCKER",
      "KRYDD", "BULJONG", "KONSERV", "KROSSADE", "BÖNOR", "LINSER", "NÖTTER", "HAVRE"), 365),
    ((" OST", "OST ", "PARMESAN", "MOZZARELLA", "HALLOUMI", "FETA", "GOUDA", "CHEDDAR"), 30),
    (("MONSTER", "LÄSK", "DRYCK", "COLA", "JUICE", "CL "), 120),
    (("CHOKLAD", "KEX", "CHIPS", "GODIS"), 90),
]

# Var varan står. Status "kylen" betyder att den finns kvar (på någon av platserna).
PLACES = {"kyl": "Kyl", "frys": "Frys", "skafferi": "Torrvaror"}
FROZEN_DAYS = 90         # så länge något håller i frysen, räknat från dagen det flyttas dit
THAWED_DAYS = 2          # tinat kött och fisk; annat får sin vanliga tid, högst THAWED_MAX
THAWED_MAX = 4


def guess_place(name: str) -> str:
    """Frys om det står fryst, torrvaror om det håller länge (ris, flingor, burkar), annars kyl."""
    upper = name.upper()
    if "FRYST" in upper or "FRYS" in upper:
        return "frys"
    return "skafferi" if shelf_days(name) >= 90 else "kyl"


SIZE = re.compile(r"(\d+(?:[.,]\d+)?)\s*(KG|G|L|DL|CL|ML)\b", re.IGNORECASE)
GRAMS_PER = {"KG": 1000, "G": 1, "L": 1000, "DL": 100, "CL": 10, "ML": 1}   # 1 ml räknas som 1 g


# ---------- Läsa och spara ----------

def load(path: Path | None = None) -> dict:
    path = path or DATA_FILE
    if path.exists():
        state = json.loads(path.read_text(encoding="utf-8"))
        for v in state["varor"]:          # varor från innan platserna fanns
            v.setdefault("plats", guess_place(v.get("kvittonamn") or v["namn"]))
        return state
    return {"varor": [], "kvitton": [], "kopplingar": {}, "avdrag": {}, "start": date.today().isoformat()}


def save(state: dict, path: Path | None = None) -> None:
    path = path or DATA_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def find(state: dict, item_id: str) -> dict | None:
    return next((v for v in state["varor"] if v["id"] == item_id), None)


# ---------- Uppskattningar (vanlig kod) ----------

def shelf_days(name: str) -> int:
    upper = f" {name.upper()} "
    for words, days in SHELF_LIFE:
        if any(w in upper for w in words):
            return days
    return DEFAULT_DAYS


def amount(item: dict) -> tuple[float, str]:
    """Mängden från kvittot: (gram, "g") om vikten går att läsa ut, annars (antal, "st")."""
    if item.get("kg"):
        return round(item["kg"] * 1000), "g"
    count = item.get("antal", 1)
    m = SIZE.search(item["namn"])
    if m:
        return round(float(m[1].replace(",", ".")) * GRAMS_PER[m[2].upper()] * count), "g"
    return count, "st"


def nice_name(receipt_name: str) -> str:
    """'KVARG 900G NAT 0,2%' blir 'Kvarg 900g nat 0,2%'. Kan ändras på sidan."""
    text = receipt_name.strip().lower()
    return text[:1].upper() + text[1:]


def _norm(text: str) -> str:
    text = SIZE.sub(" ", text.lower())
    return " ".join(re.sub(r"[^a-zåäöé ]", " ", text).split())


def suggest(name: str, dish_names: list[str], n: int = 4) -> list[str]:
    """Sparade rätter som liknar varan mest, för valet "Koppla till" på sidan."""
    wanted = _norm(name)
    words = set(wanted.split())

    def score(d: str) -> float:
        other = _norm(d)
        overlap = len(words & set(other.split()))
        return overlap + SequenceMatcher(None, wanted, other).ratio()

    ranked = sorted(dish_names, key=score, reverse=True)
    return [d for d in ranked[:n] if score(d) > 0.45]


# ---------- Lägga in ----------

def new_item(name: str, qty: float, unit: str, bought: date, best_before: date | None = None,
             receipt_name: str = "", source: str = "egen", dish: str | None = None,
             place: str | None = None) -> dict:
    if unit not in ("g", "st"):
        raise ValueError("Enheten måste vara g eller st.")
    if not name.strip():
        raise ValueError("Skriv vad det är.")
    if not 0 < qty <= 100_000:
        raise ValueError("Ogiltig mängd.")
    place = place or guess_place(receipt_name or name)
    if place not in PLACES:
        raise ValueError("Okänd plats.")
    guessed = best_before is None
    days = FROZEN_DAYS if place == "frys" else shelf_days(receipt_name or name)
    best_before = best_before or bought + timedelta(days=max(days, shelf_days(receipt_name or name)))
    return {
        "id": uuid.uuid4().hex[:8],
        "namn": name.strip()[:80],
        "kvittonamn": receipt_name,
        "mangd": qty,
        "start_mangd": qty,
        "enhet": unit,
        "kopt": bought.isoformat(),
        "basta_fore": best_before.isoformat(),
        "uppskattat": guessed,
        "status": "kylen",
        "plats": place,
        "ratt": dish,
        "kalla": source,
    }


def import_receipts(state: dict, receipts: dict, today: date) -> int:
    """Lägger in varorna från nya kvitton. Returnerar hur många varor som lades till."""
    added = 0
    for ref, receipt in sorted(receipts.items(), key=lambda kv: kv[1]["datum"]):
        if ref in state["kvitton"]:
            continue
        state["kvitton"].append(ref)
        bought = date.fromisoformat(receipt["datum"][:10])
        if today - bought > MAX_RECEIPT_AGE:
            continue                    # för gammalt: troligen redan uppätet
        for v in receipt["varor"]:
            qty, unit = amount(v)
            item = new_item(nice_name(v["namn"]), qty, unit, bought, receipt_name=v["namn"],
                            source="hemköp", dish=state["kopplingar"].get(v["namn"]))
            state["varor"].append(item)
            added += 1
    return added


# ---------- Ändra från sidan ----------

def update(state: dict, item_id: str, name: str | None = None, best_before: date | None = None,
           qty: float | None = None, dish: str | None = None, unlink: bool = False,
           per_portion: float | None = None, clear_per_portion: bool = False) -> dict | None:
    item = find(state, item_id)
    if item is None:
        return None
    if name is not None:
        if not name.strip():
            raise ValueError("Namnet får inte vara tomt.")
        item["namn"] = name.strip()[:80]
    if best_before is not None:
        item["basta_fore"] = best_before.isoformat()
        item["uppskattat"] = False
        if item["status"] == "gatt_ut" and best_before >= date.today():
            item["status"] = "kylen"
    if qty is not None:
        if not 0 <= qty <= 100_000:
            raise ValueError("Ogiltig mängd.")
        item["mangd"] = qty
        item["start_mangd"] = max(item["start_mangd"], qty)
        if qty > 0 and item["status"] == "slut":
            item["status"] = "kylen"
    if per_portion is not None:
        if not 0 < per_portion <= 10_000:
            raise ValueError("Ogiltig mängd per portion.")
        item["per_portion"] = per_portion
    elif clear_per_portion:
        item.pop("per_portion", None)
    if dish is not None or unlink:
        item["ratt"] = None if unlink else dish
        if item.get("kvittonamn"):      # kom ihåg till nästa köp av samma vara
            if unlink:
                state["kopplingar"].pop(item["kvittonamn"], None)
            else:
                state["kopplingar"][item["kvittonamn"]] = dish
    return item


def move(state: dict, item_id: str, place: str, today: date) -> dict | None:
    """Flyttar en vara mellan kyl, frys och torrvaror.

    In i frysen: håller FROZEN_DAYS från idag (om det inte redan stod längre).
    Ut ur frysen till kylen: tinat, så THAWED_DAYS för kött och fisk, annars den vanliga
    tiden men högst THAWED_MAX dagar. Datumet märks då "uppskattat" igen.
    """
    if place not in PLACES:
        raise ValueError("Okänd plats.")
    item = find(state, item_id)
    if item is None or item.get("plats") == place:
        return item
    name = item.get("kvittonamn") or item["namn"]
    before = date.fromisoformat(item["basta_fore"])
    if place == "frys":
        new = max(before, today + timedelta(days=FROZEN_DAYS))
    elif item.get("plats") == "frys":
        days = shelf_days(name)
        new = today + timedelta(days=THAWED_DAYS if days <= 3 else min(days, THAWED_MAX))
    else:
        new = before
    if new != before:
        item["basta_fore"], item["uppskattat"] = new.isoformat(), True
    item["plats"] = place
    if item["status"] == "gatt_ut" and new >= today:
        item["status"] = "kylen"
    return item


def set_status(state: dict, item_id: str, status: str, today: date) -> dict | None:
    """slut (uppäten eller slängd), kylen (ångra) eller behall (gått ut men är fortfarande bra)."""
    item = find(state, item_id)
    if item is None:
        return None
    if status == "slut":
        item["status"], item["andrad"] = "slut", today.isoformat()
    elif status == "kylen":
        item["status"] = "kylen"
        if item["mangd"] <= 0:
            item["mangd"] = item["start_mangd"]
        if date.fromisoformat(item["basta_fore"]) < today:
            item["basta_fore"] = today.isoformat()
    elif status == "behall":
        item["status"] = "kylen"
        item["basta_fore"] = (today + timedelta(days=2)).isoformat()
    else:
        raise ValueError("Okänt läge.")
    return item


# ---------- Avdrag när jag loggar mat ----------

def _wanted(entry: dict, item_unit: str, per_portion: float | None = None) -> float:
    """Hur mycket en rad i matdagboken tar av en vara med den enheten.

    per_portion är hur mycket en portion av rätten tar av varan, när varan bara är en del
    av rätten (t.ex. 220 g burgare i "Kycklingburgare med bacon och coleslaw"). Annars hela
    vikten på raden (gram) eller antalet portioner (st)."""
    if per_portion:
        return float(entry.get("portioner") or 0) * per_portion
    if item_unit == "g":
        return float(entry.get("gram") or 0)
    return float(entry.get("portioner") or 0)


# Ingredienser i receptet under en rätt, t.ex. "- 175 g kycklingkebab" eller "- 2 dl mellanmjölk".
# Bara rader med vikt eller volym räknas (1 ml = 1 g); "½ gullök" och "1 msk olja" hoppas över.
INGREDIENT_AMOUNT = re.compile(r"(\d+(?:[.,]\d+)?)\s*(kg|g|l|dl|cl|ml)\b", re.IGNORECASE)
RECIPE_PORTIONS = re.compile(r"ingredienser\s*\((\d+)\s*port", re.IGNORECASE)
# Ord i ingredienserna som inte säger vad varan är
NOT_NAMES = {"ca", "cirka", "gärna", "okokt", "kokt", "vikt", "utan", "med", "och", "eller", "efter",
             "smak", "tunt", "lager", "liten", "stor", "näve", "skiva", "skivor", "riven", "färsk",
             "halv", "burk", "msk", "tsk", "kcal", "per", "portion", "macka", "knappt", "drygt", "till", "eventuellt"}


def _words(text: str) -> set[str]:
    return {w for w in _norm(text).split() if len(w) >= 3 and w not in NOT_NAMES}


# "ca", "1 skiva", "2 paket" först i en ingrediens säger hur mycket, inte vad
LEADING_COUNT = re.compile(r"^(?:(?:ca|cirka|knappt|drygt)\s+)?(?:[\d½¼¾]+\s*(?:st|skiva|skivor|paket|burk|burkar)?\s+)?",
                           re.IGNORECASE)


def recipe_lines(body: str, portions: int) -> list[tuple[str, str, float]]:
    """(nyckel, namn, gram per portion) för ingredienserna i ett recept. Utan AI.
    Nyckeln är orden i namnet i bokstavsordning; namnet är det som står i receptet,
    t.ex. "kycklingkebab" för "- 175 g kycklingkebab"."""
    m = RECIPE_PORTIONS.search(body)
    portions = int(m[1]) if m else max(1, portions)
    out = []
    for line in body.splitlines():
        line = line.strip()
        if not line.startswith("- "):
            continue
        amount = INGREDIENT_AMOUNT.search(line)
        if not amount:
            continue
        grams = float(amount[1].replace(",", ".")) * GRAMS_PER[amount[2].upper()]
        # "Ris, 75 g okokt per portion" räknas inte om, men "720 g ris (90 g per portion)" gör det
        if "per portion" not in line[amount.end():].split("(")[0].lower():
            grams /= portions
        name = re.sub(r"\([^)]*\)", " ", line[2:])      # "(2 × 89 kcal)" säger inget om varan
        if _words(name):
            # Det som syns på sidan: texten utan mängden, fram till första kommat
            label = (line[2:amount.start()] + line[amount.end():]).replace(" ", " ")
            label = re.sub(r"\([^)]*\)", " ", label)
            label = next((p.strip() for p in label.split(",") if p.strip()), "")
            label = LEADING_COUNT.sub("", label) or label    # "1 skiva Östras vörtbröd" -> "Östras vörtbröd"
            out.append((" ".join(sorted(_words(name))), " ".join(label.split()), grams))
    return out


def recipe_ingredients(body: str, portions: int) -> list[tuple[str, float]]:
    """(namn, gram per portion) för ingredienserna i ett recept. Utan AI."""
    return [(key, grams) for key, _, grams in recipe_lines(body, portions)]


# Smaker och sorter: står ett sådant ord i receptet eller på varan måste det stå i båda,
# så att "hallonkvarg" inte tas från naturell kvarg och "gul lök" inte från rödlök
VARIANTS = {"hallon", "jordgubb", "vanilj", "blåbär", "choklad", "mango", "persika", "citron",
            "päron", "kanel", "lime", "apelsin", "skogsbär", "röd", "gul", "vit", "krossad",
            "passerad"}


def _same_word(ingredient: str, item: str) -> bool:
    """Samma ord, sammansatta ord (varan "Jasminris" är ris, "hallonkvarg" i ett recept är
    kvarg) och kvittots förkortningar ("nat" är naturell, "russ" är russin)."""
    if ingredient == item or item.endswith(ingredient) or ingredient.startswith(item):
        return True
    return len(item) >= 4 and ingredient.endswith(item)


def _variants(words: set[str]) -> set[str]:
    return {v for v in VARIANTS for w in words if v in w}


def _only_variant(word: str) -> bool:
    """"röda" och "krossade" säger bara sorten; "hallonkvarg" säger också vad det är."""
    return any(v in word and len(word.replace(v, "")) < 3 for v in VARIANTS)


def _matching(ingredient: str, items: list[dict]) -> list[dict]:
    """Varorna som bäst liknar en ingrediens (flest gemensamma ord), eller inga."""
    wanted = set(ingredient.split())
    def score(v: dict) -> int:
        have = _words(v.get("kvittonamn") or v["namn"]) | _words(v["namn"])
        if _variants(wanted) != _variants(have):
            return 0
        return sum(any(_same_word(w, h) for h in have) for w in wanted if not _only_variant(w))
    best = max((score(v) for v in items), default=0)
    return [v for v in items if best and score(v) == best]


def _recipes() -> dict[str, list[tuple[str, float]]]:
    """Ingredienserna per rätt (namnet med små bokstäver), från rätterna i Obsidian."""
    from skills.food import meals
    out = {}
    for d in meals.load_dishes():
        found = recipe_ingredients(d.body, d.portions)
        if found:
            out[d.name.lower()] = found
    return out


def _pools(state: dict, e: dict, recipes: dict) -> list[tuple[str, list[dict], str, float]]:
    """Vad en rad i matdagboken ska ta från kylen: (nyckel, varor, enhet, mängd).

    Först varor som är kopplade till rätten (nyckeln är radens id). Sedan ingredienserna i
    rättens recept (nyckeln "id#ingrediens"), från varor som inte är kopplade till någon
    rätt, räknat i gram och bara från dagen receptavdraget började."""
    pools = []
    bought = [v for v in state["varor"] if v["kopt"] <= e["datum"]]
    linked = [v for v in bought if v.get("ratt") and v["ratt"].lower() == e["namn"].lower()]
    if linked:
        unit = linked[0]["enhet"]
        pools.append((e["id"], linked, unit, _wanted(e, unit, linked[0].get("per_portion"))))
    recipe = recipes.get(e["namn"].lower()) if e.get("ratt") else None
    adjusted = e.get("justering") or []
    if (recipe or adjusted) and e["datum"] >= state.get("recept_start", e["datum"]):
        free = [v for v in bought if not v.get("ratt") and v["enhet"] == "g"]
        portions = float(e.get("portioner") or 0)
        # Gram per portion per ingrediens: receptet, plus eller minus det jag justerat på raden
        amounts = dict(recipe or [])
        for a in adjusted:
            amounts[a["nyckel"]] = amounts.get(a["nyckel"], 0) + a["gram"]
        for name, grams in amounts.items():
            grams = max(0.0, grams)          # 0 g: det som dragits av ställs tillbaka
            # Ett extra livsmedel (t.ex. mer kycklingfilé) tas först från varor kopplade till det
            food = next((a.get("livsmedel") for a in adjusted if a["nyckel"] == name and name not in dict(recipe or [])), None)
            mine = [v for v in bought if food and (v.get("ratt") or "").lower() == food.lower() and v["enhet"] == "g"]
            match = mine or _matching(name, free)
            if match:
                pools.append((f"{e['id']}#{name}", match, "g", grams * portions))
    return pools


def sync_with_log(state: dict, entries: list[dict], today: date,
                  recipes: dict | None = None) -> bool:
    """Drar av det jag ätit från kylen, och ställer tillbaka det som tagits bort.

    Varje rad i matdagboken minns vad den dragit av ("avdrag": nyckel -> {vara: mängd}).
    Raden jämförs varje gång, så att borttagna och ändrade rader rättas. Bara rader från
    dagen kylen började användas och fram till idag räknas, och bara på varor köpta samma
    dag eller förr. Tas en koppling bort ligger det som redan dragits av kvar (det är ju
    uppätet). Returnerar True om något ändrades.
    """
    changed = False
    deductions = state.setdefault("avdrag", {})
    by_id = {e["id"]: e for e in entries}
    start = state.get("start", today.isoformat())
    recipes = recipes or {}

    # Rader som tagits bort, eller ligger i framtiden nu: ge tillbaka
    for key in list(deductions):
        e = by_id.get(key.split("#")[0])
        if e is None or e["datum"] > today.isoformat():
            _give_back(state, deductions.pop(key))
            changed = True

    for e in entries:
        if not (start <= e["datum"] <= today.isoformat()):
            continue
        # En justering som tagits bort från raden (t.ex. extra kyckling): ge tillbaka
        parts = {n for n, _ in recipes.get(e["namn"].lower(), [])} | {a["nyckel"] for a in e.get("justering") or []}
        for key in [k for k in deductions if k.startswith(e["id"] + "#") and k.split("#", 1)[1] not in parts]:
            _give_back(state, deductions.pop(key))
            changed = True
        for key, items, unit, wanted in _pools(state, e, recipes):
            recorded = deductions.get(key, {})
            diff = wanted - sum(recorded.values())
            if abs(diff) < 0.01:
                continue
            if diff > 0:
                # Ta från den vara som går ut först
                for v in sorted(items, key=lambda v: v["basta_fore"]):
                    if v["status"] == "slut" or v["enhet"] != unit or v["mangd"] <= 0:
                        continue
                    take = min(diff, v["mangd"])
                    v["mangd"] = round(v["mangd"] - take, 2)
                    if v["mangd"] <= 0.01:
                        v["mangd"], v["status"], v["andrad"] = 0, "slut", today.isoformat()
                    recorded[v["id"]] = round(recorded.get(v["id"], 0) + take, 2)
                    diff -= take
                    if diff <= 0.01:
                        break
            else:
                _give_back(state, recorded, -diff)
            recorded = {k: v for k, v in recorded.items() if v > 0.01}
            if recorded:
                deductions[key] = recorded
            else:
                deductions.pop(key, None)
            changed = True
    return changed


def _give_back(state: dict, recorded: dict, how_much: float | None = None) -> None:
    """Lägger tillbaka det en rad dragit av (allt, eller how_much)."""
    left = sum(recorded.values()) if how_much is None else how_much
    for item_id in list(recorded):
        if left <= 0.01:
            break
        back = min(left, recorded[item_id])
        v = find(state, item_id)
        if v is not None:
            v["mangd"] = round(v["mangd"] + back, 2)
            if v["status"] == "slut" and v["mangd"] > 0:
                v["status"] = "kylen"
        recorded[item_id] = round(recorded[item_id] - back, 2)
        if recorded[item_id] <= 0.01:
            recorded.pop(item_id)
        left -= back


# ---------- Varje minut: kvitton, utgånget och notisen ----------

def tick(now: datetime | None = None, notify=None) -> None:
    """Körs av servern varje minut. Ingen AI."""
    from skills.food import hemkop, meals
    now = now or datetime.now()
    today = now.date()
    with LOCK:
        state = load()
        changed = import_receipts(state, hemkop.load_state()["kvitton"], today) > 0
        if "recept_start" not in state:      # recepten dras av från dagen det slogs på
            state["recept_start"] = today.isoformat()
            changed = True
        changed |= sync_with_log(state, meals.load_log(), today, _recipes())
        changed |= expire(state, today)
        message = morning_notice(state, now)
        if message:
            state["notis_dag"] = today.isoformat()
            changed = True
        if changed:
            save(state)
    if message:
        if notify is None:
            from core import notis
            notify = notis.notify
        notify(message, "kyl")


def expire(state: dict, today: date) -> bool:
    changed = False
    keep = []
    for v in state["varor"]:
        if v["status"] == "kylen" and date.fromisoformat(v["basta_fore"]) < today:
            v["status"], v["andrad"] = "gatt_ut", today.isoformat()
            changed = True
        since = date.fromisoformat(v.get("andrad", today.isoformat()))
        if (v["status"] == "gatt_ut" and today - since > KEEP_EXPIRED) or \
           (v["status"] == "slut" and today - since > KEEP_FINISHED):
            changed = True
            continue
        keep.append(v)
    if changed:
        live = {v["id"] for v in keep}
        state["varor"] = keep
        for eid, rec in list(state.get("avdrag", {}).items()):   # glöm avdrag på borttagna varor
            state["avdrag"][eid] = {k: a for k, a in rec.items() if k in live}
            if not state["avdrag"][eid]:
                state["avdrag"].pop(eid)
    return changed


def morning_notice(state: dict, now: datetime) -> str | None:
    """'Går ut imorgon: Kycklingburgare och Tomat', en gång per dag efter kl. 9."""
    today = now.date()
    if now.hour < NOTIFY_AFTER or state.get("notis_dag") == today.isoformat():
        return None
    tomorrow = (today + timedelta(days=1)).isoformat()
    names = [v["namn"] for v in state["varor"] if v["status"] == "kylen" and v["basta_fore"] == tomorrow]
    if not names:
        return None
    listed = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " och " + names[-1]
    return f"Går ut imorgon: {listed}."


# ---------- Ändringar från sidan (/api/kyl/<gor>) ----------

def _date(value) -> date | None:
    if value in (None, ""):
        return None
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        raise ValueError("Ogiltigt datum.")


def _qty(value) -> float | None:
    if value in (None, ""):
        return None
    try:
        q = float(str(value).replace(",", "."))
    except ValueError:
        raise ValueError("Ogiltig mängd.")
    return q


def api(action: str, payload: dict, today: date | None = None) -> dict:
    """En ändring som Noel gör själv på sidan Kyl. Returnerar varan. ValueError vid fel,
    LookupError om varan inte finns."""
    today = today or date.today()
    with LOCK:
        state = load()
        if action == "ny":
            qty = _qty(payload.get("mangd")) or 1
            item = new_item(str(payload.get("namn", "")), qty, str(payload.get("enhet", "st")), today,
                            _date(payload.get("basta_fore")), dish=payload.get("ratt") or None,
                            place=payload.get("plats") or None)
            state["varor"].append(item)
        elif action == "andra":
            dish = payload.get("ratt")
            item = update(state, str(payload.get("id", "")),
                          name=payload.get("namn"), best_before=_date(payload.get("basta_fore")),
                          qty=_qty(payload.get("mangd")),
                          dish=str(dish) if dish else None, unlink=dish == "",
                          per_portion=_qty(payload.get("per_portion")),
                          clear_per_portion=payload.get("per_portion") == "")
            if item and payload.get("plats") and not payload.get("basta_fore"):
                move(state, item["id"], str(payload["plats"]), today)
            elif item and payload.get("plats"):
                if payload["plats"] not in PLACES:
                    raise ValueError("Okänd plats.")
                item["plats"] = payload["plats"]       # eget datum: behåll det
        elif action == "flytta":
            item = move(state, str(payload.get("id", "")), str(payload.get("plats", "")), today)
        elif action in ("slut", "kylen", "behall"):
            item = set_status(state, str(payload.get("id", "")), action, today)
        else:
            raise ValueError("Okänd ändring.")
        if item is None:
            raise LookupError("Hittade inte varan.")
        if action == "andra" and (payload.get("ratt") or payload.get("per_portion")):
            from skills.food import meals
            sync_with_log(state, meals.load_log(), today)   # dra av direkt det som redan ätits idag
        save(state)
        return item


# ---------- Till sidan och receptprojektet ----------

def page_data(today: date | None = None) -> dict:
    from skills.food import meals
    today = today or date.today()
    state = load()
    dishes = [d.name for d in meals.load_dishes()]

    def show(v: dict) -> dict:
        days = (date.fromisoformat(v["basta_fore"]) - today).days
        out = {k: v[k] for k in ("id", "namn", "kvittonamn", "mangd", "start_mangd", "enhet", "kopt",
                                 "basta_fore", "uppskattat", "status", "plats", "ratt", "kalla")}
        out["per_portion"] = v.get("per_portion")
        out["dagar_kvar"] = days
        if not v.get("ratt"):
            out["forslag"] = suggest(v.get("kvittonamn") or v["namn"], dishes)
        return out

    items = sorted(state["varor"], key=lambda v: v["basta_fore"])
    return {
        "kylen": [show(v) for v in items if v["status"] == "kylen"],
        "gatt_ut": [show(v) for v in items if v["status"] == "gatt_ut"],
        "slut": [show(v) for v in sorted(items, key=lambda v: v.get("andrad", ""), reverse=True)
                 if v["status"] == "slut"][:10],
        "ratter": dishes,
        "platser": PLACES,
        "idag": today.isoformat(),
    }


def for_recipes(today: date | None = None) -> list[dict]:
    """Det som finns i kyl, frys och torrvaror, det som går ut först överst.
    Bara namn, plats, mängd och bäst före."""
    today = today or date.today()
    out = []
    for v in sorted(load()["varor"], key=lambda v: v["basta_fore"]):
        if v["status"] != "kylen":
            continue
        out.append({"vara": v["namn"], "plats": PLACES[v["plats"]], "mangd": f"{v['mangd']:g} {v['enhet']}",
                    "dagar_kvar": (date.fromisoformat(v["basta_fore"]) - today).days})
    return out
