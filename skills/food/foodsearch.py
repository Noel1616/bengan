"""
skills/food/foodsearch.py - Söker livsmedel i Open Food Facts, så att jag slipper läsa
näringsdeklarationen på t.ex. en kvarg.

Open Food Facts är en gratis, öppen databas med värden från förpackningarna
(https://se.openfoodfacts.org). Ingen nyckel och ingen AI behövs.

Det enda som skickas ut från datorn är söktexten. Svaren är data från internet:
de visas bara på sidan Mat (och escapas där), och skickas aldrig till AI:n.
"""

import time

import requests

# Den svenska sökningen ger bäst träffar på märken (t.ex. Garant) men svarar ofta 503
# när många söker. Då används den nyare sökningen, som är stabil men sämre på märken.
SEARCH_URL = "https://se.openfoodfacts.org/cgi/search.pl"
BACKUP_URL = "https://search.openfoodfacts.org/search"
ATTEMPTS = 3
# Open Food Facts vill att program säger vad de heter. Inget om mig skickas med.
USER_AGENT = "Bengan/1.0 (personlig matdagbok)"
TIMEOUT = 10
MAX_RESULTS = 10
MAX_QUERY_LENGTH = 60
FIELDS = "code,product_name,brands,quantity,nutriments"


def _num(value) -> float | None:
    try:
        return round(float(value), 1)
    except (TypeError, ValueError):
        return None


def parse_products(data: dict) -> list[dict]:
    """
    Gör om svaret från Open Food Facts till enkla rader med värden per 100 g.
    Produkter utan kcal hoppas över, och dubbletter (samma namn och värden) visas en gång.
    """
    results, seen = [], set()
    # Den svenska sökningen svarar med "products", den nyare med "hits"
    for p in data.get("products") or data.get("hits") or []:
        n = p.get("nutriments") or {}
        kcal = _num(n.get("energy-kcal_100g"))
        name = " ".join(str(p.get("product_name") or "").split())
        if kcal is None or not name or not 0 <= kcal <= 900:
            continue
        brands = p.get("brands") or ""
        if isinstance(brands, list):          # den nyare sökningen ger en lista
            brands = ",".join(brands)
        brand = str(brands).split(",")[0].strip()
        item = {
            "name": name,
            "brand": brand,
            "quantity": " ".join(str(p.get("quantity") or "").split()),
            "kcal": kcal,
            "protein": _num(n.get("proteins_100g")) or 0,
            "kolhydrater": _num(n.get("carbohydrates_100g")) or 0,
            "fett": _num(n.get("fat_100g")) or 0,
        }
        key = (name.lower(), brand.lower(), kcal, item["protein"])
        if key in seen:
            continue
        seen.add(key)
        results.append(item)
        if len(results) >= MAX_RESULTS:
            break
    return results


def search(query: str) -> list[dict]:
    """Söker efter produkter, t.ex. 'garant kvarg'. Kastar OSError om nätet inte svarar."""
    query = " ".join(query.split())[:MAX_QUERY_LENGTH]
    if not query:
        return []
    params = {"search_terms": query, "search_simple": 1, "action": "process",
              "json": 1, "page_size": 30, "fields": FIELDS}
    for _ in range(ATTEMPTS):
        try:
            return parse_products(_get(SEARCH_URL, params))
        except (requests.RequestException, ValueError):
            time.sleep(0.7)

    # Reserven: bara produkter som säljs i Sverige.
    # requests.RequestException ärver från OSError, så servern fångar nätfel härifrån.
    backup = {"q": f'{query} countries_tags:"en:sweden"', "page_size": 30, "fields": FIELDS}
    return parse_products(_get(BACKUP_URL, backup))


def _get(url: str, params: dict) -> dict:
    resp = requests.get(url, params=params, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)
    resp.raise_for_status()
    return resp.json()


def display_name(item: dict) -> str:
    """'Garant Naturell Kvarg' – märket först om det inte redan står i namnet."""
    name, brand = item["name"], item.get("brand", "")
    if brand and brand.lower() not in name.lower():
        return f"{brand} {name}"
    return name


if __name__ == "__main__":
    import sys
    for r in search(" ".join(sys.argv[1:]) or "garant kvarg"):
        print(f"{display_name(r)} ({r['quantity']}): {r['kcal']} kcal, {r['protein']} g protein per 100 g")
