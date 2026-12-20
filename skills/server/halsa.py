"""
skills/server/halsa.py – Serverns hälsa: gränser, notiser och historik, utan AI.

Så fungerar det (se skills/server/CLAUDE.md):
  - Var 5:e minut (watch(), en tråd i servern, bara på Linux) läses mätvärdena
    (skills/server/matning.py) och jämförs med gränserna nedan.
  - En notis när ett problem börjar och en "åter ok" när det är över (beslutat av mig
    19 dec 2026). Temperatur, laddaren och minnet måste vara fel två mätningar i rad,
    så att en kort topp eller ett glapp i sladden inte ger någon notis.
  - Nya fel i diskens SMART ger en notis varje gång antalet ökar (det är ökningen som säger
    något, inte gamla fel).
  - En rad historik i timmen i data/server_historik.jsonl, sparas för alltid (cirka 1 MB per år),
    så att batteriets slitage syns över åren.
  - Läget (vilka problem som pågår) ligger i data/server_halsa.json, och Idag visar en
    varningsrad bara när något är fel.

Till Gemini går bara chat_summary(), och bara när jag frågar "hur mår servern?".
"""

import json
import sys
import time
from datetime import datetime
from pathlib import Path

from skills.server import matning

DATA = Path(__file__).resolve().parents[2] / "data"
STATE_FILE = DATA / "server_halsa.json"
HISTORY_FILE = DATA / "server_historik.jsonl"

# ---------- Gränserna (beslutade av mig 19 dec 2026) ----------
CPU_MAX = 85               # °C; processorn stryper sig själv vid 100
DISK_MAX = 85              # % full
MEMORY_MIN_FREE = 10       # % ledigt; 16 GB räcker gott, så lite ledigt betyder att något läcker
BATTERY_MIN_HEALTH = 50    # % av ny kapacitet (december 2026: cirka 57 %)
SMART_MAX_AGE = 3          # timmar; äldre SMART-fil = root-jobbet har slutat köras
CHECK_MINUTES = 5          # hur ofta watch() mäter

# Hur många mätningar i rad ett problem måste finnas innan notisen (övriga: 1)
IN_A_ROW = {"varm": 2, "batteri": 2, "minne": 2}

# Texten när problemet är över. Slitet batteri blir aldrig bättre, så det har ingen.
OK_TEXT = {
    "varm": "Servern har svalnat.",
    "batteri": "Servern har laddaren i igen.",
    "disk": "Serverns disk har plats igen.",
    "minne": "Serverns minne räcker igen.",
    "smart": "Diskens SMART säger PASSED igen.",
    "smart_gammal": "SMART-jobbet körs igen.",
}


def problems(r: dict) -> dict[str, str]:
    """Problemen i en mätning, som {nyckel: kort text}. Bara gränserna, inget "i rad" här."""
    out = {}
    temp, bat, disk, mem, smart = r.get("temp"), r.get("batteri"), r.get("disk"), r.get("minne"), r.get("smart")
    if temp and temp["cpu"] > CPU_MAX:
        out["varm"] = f"Servern är varm: {temp['cpu']:.0f} °C."
    if bat and bat.get("laddare") is False:
        out["batteri"] = f"Servern går på batteri ({bat.get('laddning')} %). Är laddaren ur?"
    if bat and bat.get("halsa") is not None and bat["halsa"] < BATTERY_MIN_HEALTH:
        out["slitet"] = f"Serverns batteri rymmer bara {bat['halsa']} % av nytt. Dags att se över det."
    if disk and disk["procent"] > DISK_MAX:
        out["disk"] = f"Serverns disk är {disk['procent']} % full."
    if mem and mem["ledigt_procent"] < MEMORY_MIN_FREE:
        out["minne"] = f"Servern har bara {mem['ledigt_procent']} % ledigt minne."
    # Ingen fil alls = rollen smart är inte påslagen än: det syns på sidan, men ingen notis
    if smart is not None and smart["alder_h"] > SMART_MAX_AGE:
        out["smart_gammal"] = "SMART-jobbet har inte körts på över tre timmar."
    elif smart is not None and smart["ok"] is False:
        out["smart"] = "Diskens SMART-test säger att något är fel."
    return out


def step(state: dict, r: dict) -> tuple[dict, list[str]]:
    """Ett varv: jämför mätningen med förra läget. Ger nya läget och notiserna att skicka."""
    now_problems = problems(r)
    counts = {k: state.get("i_rad", {}).get(k, 0) + 1 for k in now_problems}
    active = {k: text for k, text in now_problems.items() if counts[k] >= IN_A_ROW.get(k, 1)}
    before = state.get("aktiva", {})

    notices = [text for k, text in active.items() if k not in before]
    notices += [OK_TEXT[k] for k in before if k not in active and k in OK_TEXT]

    # SMART: en notis varje gång antalet fel ökar. Första gången sparas bara utgångsläget.
    new = dict(state, i_rad=counts, aktiva=active)
    smart = r.get("smart")
    if smart is not None:
        old = state.get("smart_fel")
        if old is not None and smart["fel"] > old:
            notices.append(f"Disken har fått nya fel ({old} → {smart['fel']}). Se sidan Servern.")
        new["smart_fel"] = smart["fel"]
    return new, notices


def history_row(r: dict, now: datetime) -> dict:
    """En rad i historiken: bara siffrorna som behövs för att se slitage och trender."""
    temp, bat, disk, mem, smart = r.get("temp"), r.get("batteri") or {}, r.get("disk"), r.get("minne"), r.get("smart")
    fans = [f["rpm"] for f in r.get("flaktar", []) if f.get("rpm") is not None]
    return {"tid": now.isoformat(timespec="minutes"),
            "cpu": temp["cpu"] if temp else None,
            "flakt": max(fans) if fans else None,
            "laddning": bat.get("laddning"), "laddare": bat.get("laddare"),
            "batteri_halsa": bat.get("halsa"), "cykler": bat.get("cykler"),
            "disk": disk["procent"] if disk else None,
            "minne_ledigt": mem["ledigt_procent"] if mem else None,
            "smart_fel": smart["fel"] if smart else None,
            "ssd_slitage": smart["slitage"] if smart else None}


# ---------- Filerna ----------

def load_state(path: Path | None = None) -> dict:
    try:
        return json.loads((path or STATE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(state: dict, path: Path | None = None) -> None:
    """Skriver till en tillfällig fil först, så att sidan aldrig läser en halvskriven fil."""
    path = path or STATE_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def load_history(path: Path | None = None) -> list[dict]:
    try:
        lines = (path or HISTORY_FILE).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            out.append(json.loads(line))
        except ValueError:
            continue   # en trasig rad (t.ex. strömavbrott mitt i) hoppas över
    return out


# ---------- Varje mätning ----------

def tick(now: datetime | None = None, read=matning.read_all, notify=None,
         state_file: Path | None = None, history_file: Path | None = None) -> list[str]:
    """Mäter, skickar notiser och sparar historiken en gång i timmen. Ger notiserna (för testerna)."""
    if notify is None:
        from core.notis import notify
    from core.logger import log_event

    now = now or datetime.now()
    r = read(now=now)
    state, notices = step(load_state(state_file), r)

    hour = now.strftime("%Y-%m-%dT%H")
    if state.get("senaste_timme") != hour:
        path = history_file or HISTORY_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(history_row(r, now), ensure_ascii=False) + "\n")
        state["senaste_timme"] = hour

    state["senast_matt"] = now.isoformat(timespec="seconds")
    save_state(state, state_file)
    for text in notices:
        notify(text, "servern")
        log_event("servernotis", text=text)
    return notices


def watch() -> None:
    """Tråden i servern (bara på Linux): mäter var 5:e minut. Ett fel stoppar aldrig tråden."""
    while True:
        try:
            tick()
        except Exception as e:
            print(f"Serverns hälsa kunde inte mätas: {type(e).__name__}: {e}")
        time.sleep(CHECK_MINUTES * 60)


def on_server() -> bool:
    """Mätningen finns bara på Linux; på Macen finns varken /sys eller root-jobbet."""
    return sys.platform.startswith("linux")


# ---------- Sidan, Idag och chatten ----------

def by_month(rows: list[dict]) -> list[dict]:
    """Historiken per månad, nyast först: batteriets hälsa och cykler i slutet av månaden,
    varmaste timmen och fullaste disken."""
    months: dict[str, dict] = {}
    for row in rows:
        m = months.setdefault(row["tid"][:7], {"manad": row["tid"][:7], "cpu_max": None, "disk_max": None})
        for key in ("batteri_halsa", "cykler", "ssd_slitage", "smart_fel"):
            if row.get(key) is not None:
                m[key] = row[key]
        if row.get("cpu") is not None:
            m["cpu_max"] = max(m["cpu_max"] or 0, row["cpu"])
        if row.get("disk") is not None:
            m["disk_max"] = max(m["disk_max"] or 0, row["disk"])
    return sorted(months.values(), key=lambda m: m["manad"], reverse=True)


def warnings(state: dict | None = None) -> list[str]:
    """Det som är fel just nu (för varningsraden på Idag). Tom lista när allt är bra."""
    state = load_state() if state is None else state
    return list(state.get("aktiva", {}).values())


def page_data(now: datetime | None = None, read=matning.read_all) -> dict:
    """Allt sidan Servern visar. Mätvärdena läses färska; på Macen finns inga."""
    if not on_server():
        return {"server": False}
    state = load_state()
    return {"server": True, "nu": read(now=now), "varningar": warnings(state),
            "senast_matt": state.get("senast_matt"),
            "manader": by_month(load_history()),
            "granser": {"cpu": CPU_MAX, "disk": DISK_MAX, "minne": MEMORY_MIN_FREE,
                        "batteri": BATTERY_MIN_HEALTH}}


def chat_summary(read=matning.read_all) -> str:
    """En kort mening till Gemini när jag frågar hur servern mår. Bara siffror, inga filer."""
    if not on_server():
        return "Bengan körs inte på servern än, så det finns inga mätvärden."
    r = read()
    parts = []
    if r["temp"]:
        parts.append(f"processorn {r['temp']['cpu']:.0f} °C")
    if r["batteri"]:
        b = r["batteri"]
        parts.append(f"batteriet {b['laddning']} %, {'laddaren i' if b['laddare'] else 'på batteri'}"
                     + (f", rymmer {b['halsa']} % av nytt" if b.get("halsa") is not None else ""))
    if r["disk"]:
        parts.append(f"disken {r['disk']['procent']} % full")
    if r["minne"]:
        parts.append(f"{r['minne']['ledigt_procent']} % ledigt minne")
    if r["smart"]:
        parts.append("SMART ok" if r["smart"]["ok"] else "SMART varnar")
    problems_now = warnings()
    return ("Servern: " + ", ".join(parts) + ". "
            + ("Problem: " + " ".join(problems_now) if problems_now else "Inga problem."))
