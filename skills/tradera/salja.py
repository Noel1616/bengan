"""
skills/tradera/salja.py – Sälja på Tradera: utkast, Noels godkännande, upplägg och notis vid försäljning.

Flödet (sidan Sälja i appen, interfaces/salja.html):
  1. Noel väljer bilder. Mobilen gör dem mindre innan de skickas (och då försvinner platsen
     som kameran sparat i bilden). Bilderna sparas i data/tradera/bilder/<id>/.
  2. utkast.py gör ett förslag: text från Gemini, kategori och pris från Tradera.
  3. Noel ändrar det som behövs och trycker "Lägg upp" två gånger. Först då skickas annonsen
     till Tradera (create → bilder → commit), och Bengan kollar att Tradera tog emot den.
  4. Några gånger om dagen (scripts/tradera.sh) kollar Bengan om något sålts och skickar en notis
     till mobilen: "Såld: Hoodie 250 kr". Köparens namn och adress läses aldrig ut.

Inget publiceras, ändras eller tas bort på Tradera utan att Noel tryckt på just den annonsen.
Loggen får titel, pris och resultat, aldrig nycklar eller köpare. Allt sparas i data/tradera.json
(ignoreras av git).
"""

import json
import shutil
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from core.logger import log_event
from skills.tradera import api, utkast

ROOT = Path(__file__).resolve().parents[2]
STATE_FILE = ROOT / "data" / "tradera.json"
IMAGE_DIR = ROOT / "data" / "tradera" / "bilder"
MAX_IMAGE_BYTES = 4 * 1024 * 1024
TYPES = {"auktion": 1, "kopnu": 3}
EDITABLE = ("titel", "beskrivning", "skick", "typ", "pris", "kopnu_pris", "dagar", "vikt", "frakt", "egenskapsval")


# ---------- Sparat läge ----------

def load_state() -> dict:
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"utkast": {}, "salda": []}


def save_state(state: dict) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    STATE_FILE.chmod(0o600)


def get_draft(state: dict, draft_id: str) -> dict:
    d = state.get("utkast", {}).get(str(draft_id))
    if not d:
        raise ValueError("Utkastet finns inte längre.")
    return d


def round5(x) -> int:
    return max(5, int(5 * round(float(x) / 5)))


# ---------- Utkast ----------

def save_images(draft_id: str, images: list[tuple[bytes, str]]) -> list[str]:
    folder = IMAGE_DIR / draft_id
    folder.mkdir(parents=True, exist_ok=True)
    names = []
    for i, (data, ext) in enumerate(images[:utkast.MAX_IMAGES], 1):
        ext = ext.lower() if ext.lower() in (".jpg", ".jpeg", ".png") else None
        if not ext or not data or len(data) > MAX_IMAGE_BYTES:
            raise ValueError("Bilderna måste vara jpg eller png och högst 4 MB var.")
        (folder / f"{i}{ext}").write_bytes(data)
        names.append(f"{i}{ext}")
    return names


def image_path(draft_id: str, name: str) -> Path | None:
    """Sökvägen till en bild i ett utkast – bara filer som utkastet själv har."""
    state = load_state()
    d = state.get("utkast", {}).get(str(draft_id))
    if not d or name not in d.get("bilder", []):
        return None
    return IMAGE_DIR / str(draft_id) / name


def new_draft(images: list[tuple[bytes, str]], tradera=None, gemini=utkast.ask_gemini) -> dict:
    if not images:
        raise ValueError("Välj minst en bild.")
    draft_id = uuid.uuid4().hex[:10]
    names = save_images(draft_id, images)
    try:
        made = utkast.build([IMAGE_DIR / draft_id / n for n in names], tradera, gemini)
    except Exception:
        shutil.rmtree(IMAGE_DIR / draft_id, ignore_errors=True)
        raise
    price = made.get("pris") or {}
    suggested = price.get("suggested")
    draft = {**made, "id": draft_id, "bilder": names, "status": "utkast",
             "skapad": datetime.now().isoformat(timespec="minutes"),
             "typ": "kopnu", "pris": round5(suggested) if suggested else None, "kopnu_pris": None,
             "dagar": 7, "vikt": 0.5, "frakt": None, "egenskapsval": {}, "prisforslag": made.get("pris")}
    state = load_state()
    state.setdefault("utkast", {})[draft_id] = draft
    save_state(state)
    log_event("tradera utkast", titel=draft["titel"], bilder=len(names))
    return draft


def update_draft(draft_id: str, changes: dict) -> dict:
    state = load_state()
    d = get_draft(state, draft_id)
    if d["status"] != "utkast":
        raise ValueError("Annonsen är redan upplagd.")
    for key in EDITABLE:
        if key not in changes:
            continue
        v = changes[key]
        if key in ("titel", "beskrivning", "skick"):
            v = str(v or "").strip()[: 80 if key == "titel" else 3000]
        elif key == "typ":
            if v not in TYPES:
                raise ValueError("Välj auktion eller Köp nu.")
        elif key in ("pris", "kopnu_pris"):
            v = int(v) if v not in (None, "") else None
            if v is not None and not 1 <= v <= 1_000_000:
                raise ValueError("Priset verkar fel.")
        elif key == "dagar":
            v = int(v)
            if not 1 <= v <= 30:
                raise ValueError("1–30 dagar.")
        elif key == "vikt":
            v = float(v)
            if not 0 < v <= 30:
                raise ValueError("Vikten ska vara 0–30 kg.")
        elif key == "frakt":
            v = check_shipping(v)
        elif key == "egenskapsval":
            v = {str(k): str(x) for k, x in (v or {}).items()}
        d[key] = v
    save_state(state)
    return d


def change_category(draft_id: str, category_id: int, tradera=None) -> dict:
    state = load_state()
    d = get_draft(state, draft_id)
    t = tradera or api.Tradera(need_user=False)
    leaves = api.leaf_paths(t.categories())
    if int(category_id) not in leaves:
        raise ValueError("Välj en kategori längst ner i trädet.")
    own_price = d.get("pris")
    details = utkast.category_details(t, int(category_id), d.get("skick", ""), d.get("sokord") or d["titel"])
    d["prisforslag"] = details.pop("pris")
    d.update(details)
    d["pris"] = round5(d["prisforslag"]["suggested"]) if d["prisforslag"] else own_price
    d["kategori"], d["kategorinamn"], d["egenskapsval"] = int(category_id), leaves[int(category_id)], {}
    save_state(state)
    return d


def delete_draft(draft_id: str) -> None:
    state = load_state()
    d = get_draft(state, draft_id)
    if d["status"] == "upplagd":
        raise ValueError("Annonsen ligger ute på Tradera – avsluta den där.")
    del state["utkast"][str(draft_id)]
    save_state(state)
    shutil.rmtree(IMAGE_DIR / str(draft_id), ignore_errors=True)


# ---------- Frakt ----------

def shipping_choices(weight: float, tradera=None) -> list[dict]:
    """Fraktsätt från Tradera som klarar vikten, billigast först."""
    t = tradera or api.Tradera(need_user=False)
    out = {}
    for span in (t.shipping_options() or {}).get("productsPerWeightSpan", []):
        if (span.get("weight") or 0) < weight:
            continue
        for p in span.get("products", []):
            key = p.get("id")
            # "Alternative" (6) är eget fraktsätt utan pris från Tradera – visas inte
            if key in out or p.get("shippingProviderId") == 6 or p.get("toCountry") not in (None, "SE", "Sverige"):
                continue
            out[key] = {"produkt_id": p["id"], "leverantor_id": p["shippingProviderId"],
                        "namn": f"{p.get('shippingProvider', '')} {p.get('name', '')}".strip(),
                        "kostnad": int(p.get("price") or 0), "vikt": span.get("weight")}
    return sorted(out.values(), key=lambda p: p["kostnad"])


def check_shipping(v) -> dict | None:
    if not v:
        return None
    try:
        return {"produkt_id": int(v["produkt_id"]), "leverantor_id": int(v["leverantor_id"]),
                "namn": str(v.get("namn", ""))[:80], "kostnad": int(v["kostnad"]), "vikt": float(v["vikt"])}
    except (KeyError, TypeError, ValueError):
        raise ValueError("Välj ett fraktsätt.")


# ---------- Lägga upp ----------

def missing(d: dict) -> list[str]:
    """Det som saknas innan annonsen kan läggas upp."""
    out = []
    if not d.get("titel"):
        out.append("titel")
    if not d.get("beskrivning"):
        out.append("beskrivning")
    if not d.get("kategori"):
        out.append("kategori")
    if d.get("skick_id") and d.get("skick") not in (d.get("skick_alternativ") or []):
        out.append("skick")
    for e in d.get("egenskaper", []):
        if e["namn"] and not (d.get("egenskapsval") or {}).get(str(e["id"])):
            out.append(e["namn"].lower())
    if not d.get("pris"):
        out.append("pris")
    if not d.get("frakt"):
        out.append("frakt")
    return out


def listing_body(d: dict) -> dict:
    typ = TYPES[d["typ"]]
    body = {"title": d["titel"], "description": d["beskrivning"].replace("\n", "<br>"),
            "categoryId": int(d["kategori"]), "itemType": typ, "acceptedBidderId": 1,
            "duration": 30 if typ == 3 else int(d.get("dagar") or 7),
            "startPrice": int(d["pris"]), "ownReferences": [f"bengan-{d['id']}"],
            "shippingOptions": [{"shippingProviderId": d["frakt"]["leverantor_id"],
                                 "shippingProductId": d["frakt"]["produkt_id"],
                                 "cost": d["frakt"]["kostnad"], "shippingWeight": d["frakt"]["vikt"]}]}
    if typ == 3:
        body["buyItNowPrice"] = int(d["pris"])
    elif d.get("kopnu_pris"):
        if int(d["kopnu_pris"]) <= int(d["pris"]):
            raise ValueError("Köp nu-priset måste vara högre än utropet.")
        body["buyItNowPrice"] = int(d["kopnu_pris"])
    terms = []
    if d.get("skick_id"):
        terms.append({"id": int(d["skick_id"]), "values": [d["skick"]]})
    for k, v in (d.get("egenskapsval") or {}).items():
        terms.append({"id": int(k), "values": [v]})
    if terms:
        body["attributeValues"] = {"terms": terms}
    return body


def publish(draft_id: str, tradera=None, wait=time.sleep) -> str:
    """
    Lägger upp annonsen. Anropas bara när Noel tryckt "Lägg upp" (andra trycket) på just
    det här utkastet. Bilderna läggs till före commit; utan commit publiceras inget.
    """
    state = load_state()
    d = get_draft(state, draft_id)
    if d["status"] != "utkast":
        raise ValueError("Annonsen är redan skickad.")
    gaps = missing(d)
    if gaps:
        raise ValueError("Fyll i " + ", ".join(gaps) + " först.")
    body = listing_body(d)

    t = tradera or api.Tradera()
    queued = t.create_item(body)
    request_id, item_id = queued["requestId"], queued.get("itemId")
    for name in d["bilder"]:
        t.add_image(request_id, IMAGE_DIR / d["id"] / name)
    t.commit(request_id)

    d.update({"status": "skickad", "request_id": request_id, "item_id": item_id,
              "skickad": datetime.now().isoformat(timespec="minutes")})
    save_state(state)
    log_event("tradera upplagd", titel=d["titel"], pris=d["pris"], typ=d["typ"])

    # Tradera tar emot annonsen i en kö: titta några gånger (högst ~20 s), annars tar kollen det sen
    for delay in (2, 3, 5, 10):
        wait(delay)
        result = follow_up(draft_id, t)
        if result:
            return result
    return "Skickad till Tradera – den syns när Tradera är klar (oftast inom några minuter)."


def follow_up(draft_id: str, t) -> str | None:
    """Kollar hur det gick för en skickad annons. Svarar med en text när det är avgjort."""
    state = load_state()
    d = get_draft(state, draft_id)
    results = {r["requestId"]: r for r in t.request_results([d["request_id"]])}
    r = results.get(d["request_id"])
    if not r or r.get("resultCode") in (128, 256):
        return None
    if r["resultCode"] == 1:
        d["status"] = "upplagd"
        d["lank"] = f"https://www.tradera.com/item/{d['item_id']}" if d.get("item_id") else None
        text = f"{d['titel']} ligger ute på Tradera."
    else:
        d["status"] = "utkast"          # tillbaka som utkast, så att Noel kan rätta och prova igen
        d["fel"] = (r.get("message") or api.RESULT_CODES.get(r["resultCode"], "fel"))[:300]
        text = f"Tradera tog inte emot annonsen: {d['fel']}"
        log_event("tradera nekad", titel=d["titel"], fel=d["fel"])
    save_state(state)
    return text


# ---------- Kolla (scripts/tradera.sh) ----------

def check(tradera=None, notify=True) -> list[str]:
    """Följer upp skickade annonser och letar efter nya försäljningar. Svarar med notiserna."""
    state = load_state()
    notices = []
    try:
        t = tradera or api.Tradera()
    except api.NotConnected as e:
        if notify and not state.get("utloggad"):
            _notify("Koppla Tradera igen: ./jarvis tradera koppla")
        state["utloggad"] = True
        save_state(state)
        print(e)
        return []
    state.pop("utloggad", None)
    save_state(state)

    for d in list(load_state().get("utkast", {}).values()):
        if d["status"] == "skickad":
            text = follow_up(d["id"], t)
            if text:
                notices.append(text)

    state = load_state()
    since = (datetime.now() - timedelta(days=14)).strftime("%Y-%m-%d")
    seen = set(state.get("salda", []))
    titles = {f"bengan-{d['id']}": d for d in state.get("utkast", {}).values()}
    for tr in t.seller_transactions(since):
        if tr["id"] in seen:
            continue
        seen.add(tr["id"])
        item = tr.get("item") or {}
        title = item.get("title") or "En sak"
        notices.append(f"Såld: {title} {tr.get('amount', 0)} kr")
        for ref in item.get("ownReferences") or []:
            if ref in titles:
                titles[ref].update({"status": "sald", "salt_for": tr.get("amount")})
        log_event("tradera såld", titel=title, pris=tr.get("amount"))
    state["salda"] = sorted(seen)[-500:]

    expires = api.token_expiry()
    if expires and expires - datetime.now(timezone.utc) < timedelta(days=7) and not state.get("paminnt"):
        notices.append("Tradera-kopplingen går ut inom en vecka: ./jarvis tradera koppla")
        state["paminnt"] = True
    state["senast"] = datetime.now().isoformat(timespec="minutes")
    save_state(state)

    if notify:
        for n in notices:
            _notify(n)
    return notices


def _notify(text: str) -> None:
    from core import notis
    notis.notify(text, "salja")


def overview() -> dict:
    state = load_state()
    drafts = sorted(state.get("utkast", {}).values(), key=lambda d: d.get("skapad", ""), reverse=True)
    for d in drafts:
        d["saknas_nu"] = missing(d) if d["status"] == "utkast" else []
    return {"utkast": [d for d in drafts if d["status"] in ("utkast", "skickad")],
            "ute": [d for d in drafts if d["status"] in ("upplagd", "sald")][:20],
            "kopplad": api.read_app() is not None and api.token_expiry() is not None,
            "senast": state.get("senast")}


if __name__ == "__main__":
    if (sys.argv[1:] or [""])[0] == "kolla":
        found = check()
        print("\n".join(found) if found else "Inget nytt.")
    else:
        print(__doc__)
