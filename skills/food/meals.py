"""
skills/food/meals.py - Matcoachen: mina vanliga rätter och vad jag äter varje dag.

Rätterna
--------
En Markdown-fil per rätt i Obsidian, t.ex.
  ~/Documents/Obsidian Vault/Jarvis/Mat/Kyckling med ris.md

    ---
    namn: Kyckling med ris och currysås
    alias: kycklingcurry, curry     (valfritt: andra namn att säga till Bengan)
    portioner: 4
    kcal: 650                       (per portion)
    protein: 42                     (gram per portion, valfritt)
    kolhydrater: 70                 (valfritt)
    fett: 18                        (valfritt)
    gram: 300                       (valfritt: hur mycket en portion väger)
    ---
    (receptet, om jag vill ha det kvar)

  - Siffrorna gäller EN portion. Bengan räknar bara med det som står i filen,
    så jag kan alltid rätta direkt i Obsidian.
  - Mitt receptprojekt i Claude avslutar varje recept med ett sådant block,
    och "Ny rätt" på sidan Mat sparar det som en fil här.
  - "gram" används för t.ex. kvarg: då kan jag skriva 200 g i stället för en portion.
    Äldre rätter med vikten sist i namnet ("Garant Kvarg 300 g") läses som gram: 300.
  - Rätter kan ändras och tas bort på sidan Mat. Borttagna rätter läggs i Papperskorgen.

Matdagboken
-----------
Det jag äter (och matlådor jag planerat) sparas i data/mat.json (ignoreras av git).
Varje rad har en egen kopia av siffrorna, så gamla dagar ändras inte om jag
rättar en rätt i efterhand.

Dagsmålet ställs in i .env: KCAL_MAL (standard 2500) och PROTEIN_MAL (valfritt).
När Garmin-klockan kopplas in läggs dagens träning till här.
"""

import json
import os
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from skills.study.course_notes import vault_dir

LOG_FILE = Path(__file__).parent.parent.parent / "data" / "mat.json"
MEALS = ["frukost", "lunch", "middag", "mellanmål"]
NUTRIENTS = ["kcal", "protein", "kolhydrater", "fett"]
DEFAULT_KCAL_GOAL = 2500
MAX_DAYS = 14            # som mest så här många dagar matlådor i taget
MAX_NAME_LENGTH = 80
MAX_KCAL = 5000          # per portion – allt över det är nästan säkert ett skrivfel
MAX_PORTIONS = 20        # på en rad i matdagboken

# Flikarna bland rätterna. Egna kategorier går också, de visas efter dessa.
CATEGORIES = ["Rätter", "Frukost och mellanmål", "Livsmedel"]
MAX_CATEGORY_LENGTH = 30

_BAD_FILENAME_CHARS = re.compile(r'[\\/:*?"<>|#^\[\]]')


@dataclass
class Dish:
    name: str
    kcal: float
    protein: float = 0
    kolhydrater: float = 0
    fett: float = 0
    portions: int = 1
    grams: float | None = None     # hur mycket en portion väger, om det står
    aliases: list[str] = field(default_factory=list)
    path: Path = Path("")
    body: str = ""                 # receptet under blocket
    category: str = ""             # fliken på sidan, t.ex. "Rätter" eller "Livsmedel"

    @property
    def id(self) -> str:
        """Filnamnet – används av sidan Mat för att peka ut en rätt."""
        return self.path.name


# Vikten sist i ett namn, t.ex. "Garant Hallon Kvarg 300 g"
_GRAMS_IN_NAME = re.compile(r"^(.*\S)\s+(\d+(?:[.,]\d+)?)\s*g$")


# ---------- Rätterna i Obsidian ----------

def dishes_dir(folder: Path | None = None) -> Path:
    return (folder or vault_dir()) / "Mat"


def _number(value: str) -> float | None:
    """'650', '650 kcal' eller '42,5 g' blir ett tal. None om det inte går."""
    m = re.search(r"\d+(?:[.,]\d+)?", value or "")
    return float(m.group().replace(",", ".")) if m else None


def split_file(text: str) -> tuple[dict[str, str], str]:
    """Delar en fil i inställningarna mellan --- och --- och texten under."""
    lines = text.strip().splitlines()
    meta: dict[str, str] = {}
    if not lines or lines[0].strip() != "---":
        return meta, text
    for i, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            return meta, "\n".join(lines[i + 1:]).strip()
        if ":" in line:
            key, value = line.split(":", 1)
            # Kommentarer efter # tas bort, t.ex. "kcal: 650   # per portion"
            meta[key.strip().lower()] = value.split(" #", 1)[0].strip()
    return meta, ""


def parse_meta(text: str) -> dict[str, str]:
    """Inställningarna mellan --- och --- överst i en fil."""
    return split_file(text)[0]


def parse_dish(text: str, path: Path = Path("")) -> Dish | None:
    """Läser en rätt. None om kcal saknas, för då går den inte att räkna med."""
    meta, body = split_file(text)
    kcal = _number(meta.get("kcal", ""))
    if kcal is None:
        return None
    aliases = [a.strip().lower() for a in meta.get("alias", "").split(",") if a.strip()]
    name = meta.get("namn") or path.stem
    grams = _number(meta.get("gram", ""))
    m = _GRAMS_IN_NAME.match(name)
    if m and int(_number(meta.get("portioner", "")) or 1) == 1:
        # Äldre sparade livsmedel har vikten i namnet
        name = m.group(1)
        grams = grams or _number(m.group(2))
    portions = int(_number(meta.get("portioner", "")) or 1)
    return Dish(
        name=name,
        category=meta.get("kategori", "").strip() or guess_category(portions, body),
        grams=grams or None,
        body=body,
        kcal=kcal,
        protein=_number(meta.get("protein", "")) or 0,
        kolhydrater=_number(meta.get("kolhydrater", "")) or 0,
        fett=_number(meta.get("fett", "")) or 0,
        portions=portions,
        aliases=aliases,
        path=path,
    )


def guess_category(portions: int, body: str) -> str:
    """För rätter utan kategori: ett recept eller flera portioner är en rätt, annars ett livsmedel."""
    return "Rätter" if portions > 1 or "ingrediens" in body.lower() else "Livsmedel"


def clean_category(category: str) -> str:
    """En kategori från sidan: en rad, högst 30 tecken. Kastar ValueError annars."""
    category = " ".join(str(category).split())
    if not 0 < len(category) <= MAX_CATEGORY_LENGTH:
        raise ValueError("Kategorin måste vara 1–30 tecken.")
    return category


def categories(dishes: list[Dish]) -> list[str]:
    """Flikarna: de vanliga först, sedan egna kategorier i bokstavsordning."""
    extra = sorted({d.category for d in dishes} - set(CATEGORIES), key=str.lower)
    return CATEGORIES + extra


def load_dishes(folder: Path | None = None) -> list[Dish]:
    """Alla rätter i Mat-mappen, i bokstavsordning."""
    d = dishes_dir(folder)
    if not d.exists():
        return []
    dishes = [parse_dish(p.read_text(encoding="utf-8"), p) for p in sorted(d.glob("*.md"))]
    return sorted((x for x in dishes if x), key=lambda x: x.name.lower())


def find_dish(dishes: list[Dish], wanted: str) -> Dish | None:
    """Hittar en rätt på namn eller alias: först exakt, sedan som del av namnet."""
    w = wanted.strip().lower()
    if not w:
        return None
    for d in dishes:
        if w == d.name.lower() or w in d.aliases:
            return d
    matches = [d for d in dishes if w in d.name.lower() or any(w in a for a in d.aliases)]
    return matches[0] if len(matches) == 1 else None


def dish_block(name: str, portions: int, values: dict, recipe: str = "", alias: str = "",
               grams: float | None = None, category: str = "") -> str:
    """Bygger filen för en rätt. values har kcal, protein, kolhydrater och fett per portion."""
    name, alias = " ".join(name.split()), " ".join(alias.split())   # inga radbrytningar
    block = "---\n" f"namn: {name}\n" + (f"alias: {alias}\n" if alias else "")
    block += f"portioner: {int(portions)}\n"
    block += "".join(f"{n}: {round(values.get(n, 0))}\n" for n in NUTRIENTS)
    if grams:
        block += f"gram: {grams:g}\n"
    if category:
        block += f"kategori: {' '.join(category.split())}\n"
    block += "---\n"
    if recipe.strip():
        block += "\n" + recipe.strip() + "\n"
    return block


def from_per_100g(name: str, per_100g: dict, grams: float) -> Dish:
    """En portion av ett livsmedel, t.ex. 250 g kvarg, räknat från värdena per 100 g."""
    factor = grams / 100
    return Dish(name=name, grams=grams, **{n: round(per_100g.get(n, 0) * factor, 1) for n in NUTRIENTS})


def find_by_id(dish_id: str, folder: Path | None = None) -> Dish | None:
    """En sparad rätt utifrån filnamnet. Bara filer direkt i Mat-mappen godtas."""
    return next((d for d in load_dishes(folder) if d.id == dish_id), None)


def update_dish(dish: Dish, name: str, values: dict, grams: float | None,
                category: str | None = None) -> Dish:
    """
    Ändrar en sparad rätt: namn, vikt, näringsvärden per portion och kategori.
    Alias, antal portioner och receptet under blocket behålls som de är.
    Filen behåller sitt namn, så länkar i Obsidian fungerar fortfarande.
    """
    name = " ".join(name.split())
    if not 0 < len(name) <= MAX_NAME_LENGTH:
        raise ValueError("Namnet måste vara 1–80 tecken.")
    if not 0 < values.get("kcal", 0) <= MAX_KCAL:
        raise ValueError("Kalorierna verkar fel – kolla siffran.")
    other = next((d for d in load_dishes(dish.path.parent.parent) if d.name.lower() == name.lower()
                  and d.id != dish.id), None)
    if other:
        raise ValueError(f"Det finns redan en rätt som heter '{name}'.")
    category = clean_category(category) if category is not None else dish.category
    text = dish_block(name, dish.portions, values, dish.body, ", ".join(dish.aliases), grams, category)
    dish.path.write_text(text, encoding="utf-8")
    return parse_dish(text, dish.path)


def delete_dish(dish: Dish) -> Path:
    """Lägger rättens fil i macOS Papperskorgen, så att den går att ta tillbaka."""
    trash = Path.home() / ".Trash"
    target = trash / dish.path.name
    n = 2
    while target.exists():
        target = trash / f"{dish.path.stem} {n}{dish.path.suffix}"
        n += 1
    dish.path.rename(target)
    return target


def save_dish(text: str, folder: Path | None = None) -> Dish:
    """
    Sparar en ny rätt från ett inklistrat block (som det från receptprojektet).
    Kastar ValueError med en begriplig förklaring om något saknas.
    """
    text = text.strip()
    if not text.startswith("---"):
        raise ValueError("Blocket ska börja med --- och ha namn, portioner och kcal.")
    meta = parse_meta(text)
    name = meta.get("namn", "").strip()
    if not name:
        raise ValueError("Raden 'namn:' saknas.")
    if len(name) > MAX_NAME_LENGTH:
        raise ValueError("Namnet är för långt.")
    dish = parse_dish(text)
    if dish is None:
        raise ValueError("Raden 'kcal:' saknas (kalorier per portion).")
    if not (0 < dish.kcal <= MAX_KCAL):
        raise ValueError(f"{dish.kcal:.0f} kcal per portion verkar fel – kolla siffran.")

    if any(x.name.lower() == dish.name.lower() for x in load_dishes(folder)):
        raise ValueError(f"Det finns redan en rätt som heter '{dish.name}'. Ändra den på sidan Mat i stället.")
    filename = _BAD_FILENAME_CHARS.sub("", name).strip(" .") or "Rätt"
    d = dishes_dir(folder)
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{filename}.md"
    if path.exists():
        raise ValueError(f"Det finns redan en rätt som heter '{name}'. Ändra den i Obsidian i stället.")
    path.write_text(text + "\n", encoding="utf-8")
    dish.path = path
    return dish


# ---------- Matdagboken ----------

def kcal_goal() -> int:
    try:
        return int(os.environ.get("KCAL_MAL", DEFAULT_KCAL_GOAL))
    except ValueError:
        return DEFAULT_KCAL_GOAL


def protein_goal() -> int | None:
    try:
        return int(os.environ["PROTEIN_MAL"])
    except (KeyError, ValueError):
        return None


def load_log(path: Path = LOG_FILE) -> list[dict]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return []


def save_log(entries: list[dict], path: Path = LOG_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    entries = sorted(entries, key=lambda e: (e["datum"], MEALS.index(e["maltid"])))
    path.write_text(json.dumps(entries, ensure_ascii=False, indent=1), encoding="utf-8")


def _entry(day: date, meal: str, name: str, values: dict, portions: float, dish: bool,
           grams: float | None = None) -> dict:
    entry = {
        "id": uuid.uuid4().hex[:8],
        "datum": day.isoformat(),
        "maltid": meal,
        "namn": name,
        "portioner": portions,
        "ratt": dish,     # True om den kommer från en sparad rätt
        **{n: round(values.get(n, 0) * portions, 1) for n in NUTRIENTS},
    }
    if grams:
        entry["gram"] = round(grams * portions)   # hur mycket jag åt
    return entry


# Rader som inte slås ihop med en ny likadan: siffrorna är rättade, uppskattade,
# justerade eller kom från mobilen, och ska synas för sig
KEEP_APART = ("andrad", "uppskattad", "justering", "dryck", "fran_mobilen")


def _same_thing(e: dict, day: date, meal: str, name: str) -> bool:
    return (e["datum"] == day.isoformat() and e["maltid"] == meal and e.get("ratt")
            and e["namn"].lower() == name.lower() and not any(e.get(k) for k in KEEP_APART))


def add_dish(dish: Dish, day: date, meal: str, days: int = 1, portions: float = 1,
             path: Path = LOG_FILE, extra: dict | None = None, merge: bool = False) -> list[dict]:
    """
    Lägger in en rätt på en dag – eller samma måltid flera dagar i rad (matlådor).
    extra är fler fält på raden, t.ex. att den kom från mobilen.
    merge: finns samma rätt redan i måltiden den dagen ökas den raden i stället för att
    en ny läggs till (mjölk tre gånger blir en rad med 3 portioner).
    """
    if meal not in MEALS:
        raise ValueError(f"Okänd måltid: {meal}")
    days = max(1, min(MAX_DAYS, int(days)))
    values = {n: getattr(dish, n) for n in NUTRIENTS}
    entries = load_log(path)
    out = []
    for i in range(days):
        d = day + timedelta(days=i)
        new = _entry(d, meal, dish.name, values, portions, True, dish.grams)
        old = next((e for e in entries if _same_thing(e, d, meal, dish.name)), None) if merge else None
        if old is not None and (old.get("portioner") or 1) + portions <= MAX_PORTIONS:
            old["portioner"] = round((old.get("portioner") or 1) + portions, 3)
            for n in NUTRIENTS:
                old[n] = round(old.get(n, 0) + new[n], 1)
            if old.get("gram") or new.get("gram"):
                old["gram"] = round((old.get("gram") or 0) + (new.get("gram") or 0))
            out.append(old)
            continue
        new.update(extra or {})
        entries.append(new)
        out.append(new)
    save_log(entries, path)
    return out


def add_custom(name: str, kcal: float, day: date, meal: str, protein: float = 0,
               path: Path = LOG_FILE) -> dict:
    """Något jag åt en gång, t.ex. 'Kebab' 900 kcal, utan att spara det som en rätt."""
    if meal not in MEALS:
        raise ValueError(f"Okänd måltid: {meal}")
    new = _entry(day, meal, name, {"kcal": kcal, "protein": protein}, 1, False)
    save_log(load_log(path) + [new], path)
    return new


def add_estimate(name: str, values: dict, day: date, meal: str, source: str, certainty: str,
                 note: str = "", path: Path = LOG_FILE, grams: float | None = None) -> dict:
    """
    En måltid som Gemini har uppskattat från en text eller bild från mobilen.
    Märks "uppskattad", så att jag ser att siffrorna är en gissning och kan rätta dem.
    grams är vikten om den är känd, så att mängden kan ändras i gram på sidan Mat.
    """
    if meal not in MEALS:
        raise ValueError(f"Okänd måltid: {meal}")
    new = _entry(day, meal, name, values, 1, False, grams or None)
    new.update({"uppskattad": True, "kalla": source, "sakerhet": certainty})
    if note:
        new["notering"] = note[:200]
    save_log(load_log(path) + [new], path)
    return new


def remove_entry(entry_id: str, path: Path = LOG_FILE) -> dict | None:
    """Tar bort en rad. Returnerar den borttagna raden, eller None om den inte fanns."""
    entries = load_log(path)
    removed = next((e for e in entries if e["id"] == entry_id), None)
    if removed:
        save_log([e for e in entries if e["id"] != entry_id], path)
    return removed


def move_entry(entry_id: str, meal: str, day: date | None = None,
               path: Path = LOG_FILE) -> dict | None:
    """
    Flyttar en inlagd rad till en annan måltid (och dag, om den anges), t.ex. när
    frukosten egentligen var ett mellanmål. Siffrorna ändras inte.
    Returnerar raden, eller None om den inte fanns.
    """
    if meal not in MEALS:
        raise ValueError(f"Okänd måltid: {meal}")
    entries = load_log(path)
    entry = next((e for e in entries if e["id"] == entry_id), None)
    if entry:
        entry["maltid"] = meal
        if day:
            entry["datum"] = day.isoformat()
        save_log(entries, path)
    return entry


def update_entry(entry_id: str, values: dict, path: Path = LOG_FILE) -> dict | None:
    """
    Rättar näringsvärdena på något som redan är inlagt, t.ex. lite mer protein än
    Gemini uppskattade. Värdena gäller hela raden (det jag åt). Raden märks "ändrad".
    """
    entries = load_log(path)
    entry = next((e for e in entries if e["id"] == entry_id), None)
    if entry is None:
        return None
    for n in NUTRIENTS:
        v = values.get(n)
        if not isinstance(v, (int, float)) or isinstance(v, bool) or not 0 <= v <= MAX_KCAL:
            raise ValueError(f"Ogiltigt värde för {n}.")
        entry[n] = round(float(v), 1)
    if entry["kcal"] <= 0:
        raise ValueError("Kalorierna måste vara mer än 0.")
    entry["andrad"] = True
    save_log(entries, path)
    return entry


def resize_entry(entry_id: str, portions: float, path: Path = LOG_FILE) -> dict | None:
    """
    Ändrar hur mycket jag åt av något som redan är inlagt, t.ex. 200 g kvarg
    i stället för 300 g (= 2/3 portion). Siffrorna räknas om i samma proportion.
    """
    if not 0 < portions <= MAX_PORTIONS:
        raise ValueError("Ogiltig mängd.")
    entries = load_log(path)
    entry = next((e for e in entries if e["id"] == entry_id), None)
    if entry is None:
        return None
    old = entry.get("portioner") or 1
    factor = portions / old
    for n in NUTRIENTS:
        entry[n] = round(entry.get(n, 0) * factor, 1)
    if entry.get("gram"):
        entry["gram"] = round(entry["gram"] * factor)
    entry["portioner"] = round(portions, 3)
    save_log(entries, path)
    return entry


def frequent(today: date, days: int = 30, limit: int = 12, path: Path = LOG_FILE) -> list[str]:
    """
    Namnen (små bokstäver) på de sparade rätter jag lagt in flest gånger de senaste
    dagarna, vanligast först. Planerade matlådor framåt räknas inte. Till fliken Vanliga.
    """
    since = (today - timedelta(days=days)).isoformat()
    count: dict[str, int] = {}
    seen: set[tuple] = set()
    for e in load_log(path):
        if not (e.get("ratt") and since <= e["datum"] <= today.isoformat()):
            continue
        name = e["namn"].lower()
        if (name, e["datum"], e["maltid"]) in seen:   # samma måltid räknas en gång
            continue
        seen.add((name, e["datum"], e["maltid"]))
        count[name] = count.get(name, 0) + 1
    return sorted(count, key=lambda n: -count[n])[:limit]


# ---------- Justera en del av en rätt (t.ex. mer kyckling) ----------

def is_food_item(dish: Dish) -> bool:
    """Ett livsmedel med vikt (t.ex. "Garant Kycklinginnerfilé", 230 g), inte ett recept.
    Bara sådana kan räknas om per gram."""
    from skills.food import fridge
    return (bool(dish.grams) and dish.portions == 1 and dish.category != "Rätter"
            and "ingrediens" not in dish.body.lower() and not fridge.recipe_lines(dish.body, 1))


def per_100g(dish: Dish) -> dict:
    """Näringsvärdena per 100 g för ett livsmedel med vikt."""
    return {n: round(getattr(dish, n) * 100 / dish.grams, 2) for n in NUTRIENTS}


def dish_ingredients(dish: Dish, dishes: list[Dish]) -> list[dict]:
    """
    Ingredienserna i rättens recept som har vikt, med gram per portion och det sparade
    livsmedel som liknar dem mest (för att kunna räkna om en ändrad mängd). Utan AI.
    [{"nyckel", "namn", "gram", "livsmedel": id eller None}]
    """
    from skills.food import fridge
    foods = [{"namn": d.name, "id": d.id} for d in dishes if is_food_item(d)]
    out = []
    for key, label, grams in fridge.recipe_lines(dish.body, dish.portions):
        match = fridge._matching(key, foods)
        out.append({"nyckel": key, "namn": label, "gram": round(grams, 1),
                    "livsmedel": match[0]["id"] if match else None})
    return out


def adjust_entry(entry_id: str, changes: list[dict], path: Path = LOG_FILE) -> dict | None:
    """
    Justerar en del av en inlagd rätt, t.ex. 70 g mer kyckling per portion, utan att rätten
    i Obsidian ändras. changes ersätter tidigare justeringar på raden:
      [{"nyckel": "kycklingkebab", "namn": "Eldorado Kycklingkebab",
        "gram": 70 (per portion, minus för mindre), "per100": {kcal, protein, …}}]
    Rättens egna värden räknas fram genom att dra av de gamla justeringarna, så det går
    att ändra flera gånger. En tom lista tar bort justeringarna. Raden märks "justerad".
    """
    entries = load_log(path)
    entry = next((e for e in entries if e["id"] == entry_id), None)
    if entry is None:
        return None
    portions = entry.get("portioner") or 1

    def added(adjustments: list[dict], n: str) -> float:
        return sum(a["gram"] * a["per100"].get(n, 0) / 100 for a in adjustments)

    old = entry.get("justering", [])
    new_values = {}
    for n in NUTRIENTS:
        base = entry.get(n, 0) / portions - added(old, n)
        new_values[n] = round(max(0.0, base + added(changes, n)) * portions, 1)
    if new_values["kcal"] <= 0:
        raise ValueError("Då blir det ingenting kvar av rätten.")
    entry.update(new_values)
    if entry.get("gram"):
        base_g = entry["gram"] / portions - sum(a["gram"] for a in old)
        entry["gram"] = max(1, round((base_g + sum(a["gram"] for a in changes)) * portions))
    if changes:
        entry["justering"] = changes
    else:
        entry.pop("justering", None)
    save_log(entries, path)
    return entry


def totals(entries: list[dict]) -> dict:
    return {n: round(sum(e.get(n, 0) for e in entries)) for n in NUTRIENTS}


def day_overview(day: date, today: date | None = None, path: Path = LOG_FILE) -> dict:
    """Allt sidan Mat och rösten behöver om en dag."""
    today = today or date.today()
    entries = [e for e in load_log(path) if e["datum"] == day.isoformat()]
    sums = totals(entries)
    # Det jag bränt på träningen (uppskattat) läggs till dagens mål.
    # Bara för den riktiga matdagboken – tester med en egen fil ska inte läsa mina pass.
    from skills.food import training
    trained = round(training.kcal_on(day)) if path == LOG_FILE else 0
    goal = kcal_goal() + trained
    return {
        "date": day.isoformat(),
        "today": today.isoformat(),
        "meals": [{"name": m, "entries": [e for e in entries if e["maltid"] == m]} for m in MEALS],
        "totals": sums,
        "goal": {"kcal": goal, "base": kcal_goal(), "training": trained, "protein": protein_goal()},
        "left": goal - sums["kcal"],
    }


def upcoming(today: date, days: int = 7, path: Path = LOG_FILE) -> list[dict]:
    """Kalorier per dag framåt, så att jag ser vilka dagar som har matlådor."""
    log = load_log(path)
    result = []
    for i in range(days):
        d = today + timedelta(days=i)
        entries = [e for e in log if e["datum"] == d.isoformat()]
        result.append({"date": d.isoformat(), "kcal": totals(entries)["kcal"],
                       "names": sorted({e["namn"] for e in entries if e["ratt"]})})
    return result


def _day_word(day: date, today: date) -> str:
    if day == today:
        return "idag"
    if day == today + timedelta(days=1):
        return "imorgon"
    if day == today - timedelta(days=1):
        return "igår"
    return day.isoformat()


def spoken_summary(day: date, today: date | None = None, path: Path = LOG_FILE) -> str:
    """En kort text till Bengan: vad jag ätit och hur mycket som är kvar."""
    today = today or date.today()
    data = day_overview(day, today, path)
    when = _day_word(day, today)
    rows = [f"{m['name']}: " + ", ".join(f"{e['namn']} ({e['kcal']:.0f} kcal)" for e in m["entries"])
            for m in data["meals"] if m["entries"]]
    if not rows:
        return f"Inget inlagt {when}. Dagsmålet är {data['goal']['kcal']} kcal."
    t = data["totals"]
    text = f"{when.capitalize()}: {t['kcal']} av {data['goal']['kcal']} kcal, {t['protein']} g protein"
    if data["goal"]["protein"]:
        text += f" av {data['goal']['protein']} g"
    left = data["left"]
    text += f". {'Kvar' if left >= 0 else 'Över'}: {abs(left)} kcal.\n" + "\n".join(rows)
    return text


if __name__ == "__main__":
    from dotenv import load_dotenv
    load_dotenv()
    print("Rätter:", ", ".join(d.name for d in load_dishes()) or "inga")
    print(spoken_summary(date.today()))
