"""
interfaces/server.py - Lokal webbserver för Jarvis-appen: chatt, röst, ekonomi och logg.
Körs med standardbiblioteket.

Sidor:
  /          Jarvis-appen (interfaces/app.html)
  /idag      Idag: schemat, dagens kort, maten, deadlines (interfaces/idag.html)
  /ekonomi   Ekonomisidan (dashboarden)
  /studier   Studiecoach: hur jag ligger i fas (interfaces/studier.html)
  /plan      Veckoplanen: vad jag gör och när (interfaces/plan.html)
  /mat       Matcoach: mina rätter och vad jag äter (interfaces/mat.html)
  /traning   Träning: passen, styrkan (openGym) och sömnen (interfaces/traning.html)
  /kyl       Kylen: det jag köpt, hur mycket som finns kvar och bäst före (interfaces/kyl.html)
  /servern   Serverns hälsa: värme, batteri, disk och historik (interfaces/servern.html)

Säkerhet:
  - Servern lyssnar bara på 127.0.0.1, så andra datorer på samma nätverk
    kommer inte åt något.
  - Bara Host-namnen localhost/127.0.0.1 godtas (skydd mot "DNS rebinding").
  - Förfrågningar från andra webbsidor stoppas: Origin måste vara appen själv,
    och varje /api-anrop måste ha en hemlig nyckel (SESSION_TOKEN) som bara
    finns i sidorna servern själv skickar ut. Nyckeln skapas på nytt varje
    gång servern startar.
  - Ingen CORS-header skickas, så andra sidor kan inte läsa svaren.
  - Mobilen (interfaces/mobil.py): via Tailscale-adressen i MOBIL_ADRESS, bara för parkopplade
    mobiler, och ekonomin är låst med PIN-kod. Servern lyssnar ändå bara på 127.0.0.1.
"""

import base64
import hmac
from http.cookies import SimpleCookie
import gzip
import json
import re
import secrets
import threading
import urllib.parse
from datetime import date, timedelta
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path

from skills.finance.dashboard_generator import build_dashboard_html
from skills.finance import bank
from skills.finance.categorizer import category_choices, is_swish_person, INCOME
from memory.memory_manager import MemoryManager
from core.logger import read_recent, log_event
from skills.study import course_notes
from skills.study.pace import load_overview
from skills.study import planner
from skills.food import meals, foodsearch, training, sleep, gym, weight, progress, inbox, fridge, drinks
from interfaces import mobil
from dotenv import load_dotenv

load_dotenv()   # MOBIL_ADRESS m.m. behövs innan någon har chattat

HOST = "127.0.0.1"
DEFAULT_PORT = 8080
APP_FILE = Path(__file__).parent / "app.html"
STUDY_FILE = Path(__file__).parent / "studier.html"
FOOD_FILE = Path(__file__).parent / "mat.html"
TRAINING_PAGE = Path(__file__).parent / "traning.html"
FRIDGE_PAGE = Path(__file__).parent / "kyl.html"
PLAN_PAGE = Path(__file__).parent / "plan.html"
TODAY_PAGE = Path(__file__).parent / "idag.html"
CALENDAR_PAGE = Path(__file__).parent / "kalender.html"
SELL_PAGE = Path(__file__).parent / "salja.html"
SERVER_PAGE = Path(__file__).parent / "servern.html"
SW_FILE = Path(__file__).parent / "sw.js"
QUEUE_FILE = Path(__file__).parent / "ko.js"
ICON_FILE = Path(__file__).parent / "ikon.png"
MANIFEST = {
    "name": "Bengan", "short_name": "Bengan", "start_url": "/", "scope": "/", "display": "standalone",
    "background_color": "#F3EEE6", "theme_color": "#F3EEE6", "lang": "sv",
    "icons": [{"src": "/ikon.png", "sizes": "512x512", "type": "image/png", "purpose": "any"}],
}

MAX_DISH_TEXT = 20_000
MAX_LABEL_LENGTH = 40
# Rader i kursanteckningen kan vara långa, t.ex. "UPG1 kontrolluppgift på Le 2, bonus (grupp B …)"
MAX_ROW_LENGTH = 200
TOKEN_PLACEHOLDER = "__JARVIS_TOKEN__"
SESSION_TOKEN = secrets.token_urlsafe(32)
MAX_TEXT_LENGTH = 2000
MAX_AUDIO_BYTES = 10 * 1024 * 1024
MAX_MERCHANT_LENGTH = 60
MAX_CONTACT_NAME_LENGTH = 40
MAX_AMOUNT = 10_000_000
MONTH_PATTERN = re.compile(r"20\d\d-(0[1-9]|1[0-2])")


# --- Säkerhetskontroller (rena funktioner, så att de går att testa) ---

def is_allowed_host(host: str, port: int) -> bool:
    return host in (f"127.0.0.1:{port}", f"localhost:{port}")


def is_allowed_origin(origin: str | None, port: int) -> bool:
    """Ingen Origin (vanlig sidladdning) eller appens egen adress."""
    return origin is None or origin in (f"http://127.0.0.1:{port}", f"http://localhost:{port}")


def is_valid_token(given: str | None) -> bool:
    return given is not None and hmac.compare_digest(given, SESSION_TOKEN)


# --- Orkestreraren skapas först när någon chattar ---

_orchestrator = None
_orchestrator_lock = threading.Lock()


def get_orchestrator():
    global _orchestrator
    if _orchestrator is None:
        from core.orchestrator import JarvisOrchestrator
        _orchestrator = JarvisOrchestrator()
    return _orchestrator


def get_dashboard_data() -> dict:
    """Analysen för dashboarden, med AI-förslag, prognos och budget."""
    from skills.finance.dashboard_generator import dashboard_data
    return dashboard_data()


def _valid_trip(payload: dict) -> tuple[str, str, str, float] | None:
    """(namn, start, slut, budget) om resan är rimlig, annars None."""
    name = str(payload.get("name", "")).strip()
    try:
        start = date.fromisoformat(str(payload.get("start", "")))
        end = date.fromisoformat(str(payload.get("end", "")))
    except ValueError:
        return None
    budget = _parse_amount(payload.get("budget") or 0)
    if (not 0 < len(name) <= MAX_CONTACT_NAME_LENGTH or budget is None or budget < 0
            or end < start or (end - start).days > 180):
        return None
    return name, start.isoformat(), end.isoformat(), budget


def _parse_amount(value) -> float | None:
    """Ett belopp i kronor, eller None om det inte är ett rimligt tal."""
    try:
        amount = round(float(value), 2)
    except (TypeError, ValueError):
        return None
    return amount if abs(amount) <= MAX_AMOUNT else None


def _week_offset(value) -> int:
    """Vilken vecka studiesidan visar: 0 = denna, 1 = nästa. Begränsas till ett rimligt intervall."""
    try:
        return max(-8, min(26, int(value)))
    except (TypeError, ValueError):
        return 0


def _valid_rule(merchant: str, category: str) -> bool:
    """Bara rimliga butiksnamn och kategorier som finns får sparas som regler."""
    return (
        0 < len(merchant) <= MAX_MERCHANT_LENGTH
        and category in category_choices()
    )


def _valid_contact(number: str, name: str, category: str) -> bool:
    """Ett Swish-nummer till en privatperson, ett kort namn och en känd kategori (eller tom)."""
    return (
        is_swish_person(number)
        and len(name) <= MAX_CONTACT_NAME_LENGTH
        and (category == "" or category in category_choices() + [INCOME])
    )


def _food_day(value) -> date | None:
    """Ett datum för sidan Mat, högst två månader bakåt eller framåt."""
    try:
        day = date.fromisoformat(str(value))
    except ValueError:
        return None
    return day if abs((day - date.today()).days) <= 62 else None


def food_data(day: date) -> dict:
    """Allt sidan Mat visar: dagen, rätterna och veckan framåt."""
    data = meals.day_overview(day)
    dishes = meals.load_dishes()
    data["dishes"] = [{"id": d.id, "name": d.name, "grams": d.grams, "portions": d.portions,
                       "category": d.category, **{n: getattr(d, n) for n in meals.NUTRIENTS}}
                      for d in dishes]
    data["categories"] = meals.categories(dishes)
    # Fliken Vanliga: det jag lagt in oftast de senaste 30 dagarna
    by_name = {d.name.lower(): d.id for d in dishes}
    data["frequent"] = [by_name[n] for n in meals.frequent(date.today()) if n in by_name]
    for item, d in zip(data["dishes"], dishes):
        item["aliases"] = d.aliases
        item["food"] = meals.is_food_item(d)           # kan räknas om per gram (Justera)
        found = meals.dish_ingredients(d, dishes)
        if found:
            item["ingredients"] = found
    data["upcoming"] = meals.upcoming(date.today())
    data["meal_names"] = meals.MEALS
    return data


def training_data(day: date) -> dict:
    """Allt sidan Träning visar: dagens pass, veckorna, styrkan (openGym), vikten, utvecklingen och sömnen."""
    return {
        "date": day.isoformat(),
        "today": date.today().isoformat(),
        "training": {
            "sessions": training.sessions_on(day),
            "weeks": training.weeks(date.today()),
            "types": {k: v[0] for k, v in training.TYPES.items()},
            "weight": training.weight(),
            "weight_source": training.weight_info()[1],   # "vagen", "sidan" eller "env"
        },
        "strength": gym.page_data(),        # openGym: bara till sidan
        "sleep": sleep.overview(day),       # bara till sidan, aldrig till Gemini
        "scale": weight.overview(day),      # vågen: bara till sidan, aldrig till Gemini
        "progress": progress.overview(),    # kalorier mot vikt, 12 veckor: bara till sidan
    }


class JarvisRequestHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        # Tysta standardloggning så terminalen är ren
        return

    def _send_json(self, payload: dict, status: int = 200):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")   # inget sparas i webbläsaren (viktigt i mobilen)
        self._finish(json.dumps(payload).encode("utf-8"))

    def _finish(self, body: bytes):
        """Avslutar svaret. Text packas med gzip (ca en fjärdedel så stort), så mobilen laddar fortare."""
        if len(body) > 1024 and "gzip" in self.headers.get("Accept-Encoding", ""):
            body = gzip.compress(body, compresslevel=6)
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict:
        content_length = int(self.headers.get("Content-Length", 0))
        if content_length > MAX_AUDIO_BYTES:
            raise ValueError("För stor förfrågan.")
        return json.loads(self.rfile.read(content_length).decode("utf-8"))

    def _check_request(self, path: str) -> bool:
        """Stoppar förfrågningar som inte kommer från appen själv. Svarar 403 och returnerar False."""
        port = self.server.server_address[1]
        host = self.headers.get("Host", "")
        self.device = None   # parkopplad mobil, om förfrågan kommer via Tailscale
        self.inbox = False   # en genväg med inkorgsnyckeln (bara POST /api/inkorg/<typ>)
        self.drinks = False  # dryckeswidgeten (bara POST /api/dryck)
        if mobil.is_remote_host(host):
            return self._check_remote(path, host)
        ok = is_allowed_host(host, port) and is_allowed_origin(self.headers.get("Origin"), port)
        if ok and path.startswith("/api/"):
            ok = is_valid_token(self.headers.get("X-Jarvis-Token"))
        if not ok:
            self.send_error(403, "Ladda om Bengan-appen.")
        return ok

    def _check_remote(self, path: str, host: str) -> bool:
        """Mobilen via Tailscale: bara parkopplade mobiler, och ekonomin bara upplåst (se mobil.py)."""
        origin = self.headers.get("Origin")
        if origin is not None and origin != f"https://{host.split(':')[0]}":
            self.send_error(403)
            return False
        if path in mobil.PUBLIC_PATHS:
            return True
        # Genvägarna: ingen kaka, bara inkorgsnyckeln, och bara för att lämna något i inkorgen
        if path.startswith(mobil.INBOX_PREFIX):
            if self.command != "POST" or not mobil.inbox_key_ok(self.headers.get(mobil.INBOX_HEADER)):
                self.send_error(403, "Fel eller borttagen nyckel för genvägar.")
                return False
            self.inbox = True
            return True
        # Dryckeswidgeten: mitt Tailscale-konto räcker, men bara för att lämna drycker
        if path == mobil.DRINK_PATH:
            if self.command != "POST" or not mobil.account_ok(self.headers.get(mobil.ACCOUNT_HEADER)):
                self.send_error(403)
                return False
            self.drinks = True
            return True
        cookie = SimpleCookie(self.headers.get("Cookie", ""))
        self.device = mobil.device_for(cookie[mobil.COOKIE].value if mobil.COOKIE in cookie else None)
        if self.device is None:
            if self.command == "GET" and not path.startswith("/api/"):
                self._redirect("/koppla")
            else:
                self.send_error(403, "Mobilen är inte kopplad.")
            return False
        if path.startswith("/api/") and not is_valid_token(self.headers.get("X-Jarvis-Token")):
            self.send_error(403, "Ladda om Bengan-appen.")
            return False
        if path in ("/ekonomi", "/dashboard", "/ekonomi/las-upp", "/ekonomi/las"):
            return True   # visar upplåsningen eller ekonomin, se do_GET/do_POST
        if not mobil.remote_allows(path, mobil.is_unlocked(self.device["id"])):
            self.send_error(403, "Låst i mobilen. Lås upp ekonomin först.")
            return False
        return True

    def _redirect(self, location: str, cookie: str | None = None):
        self.send_response(303)
        self.send_header("Location", location)
        self.send_header("Cache-Control", "no-store")
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()

    def _read_form(self) -> dict:
        """Ett vanligt formulär (från sidorna i mobilen), högst 2 kB."""
        length = int(self.headers.get("Content-Length", 0))
        if not 0 < length <= 2048:
            return {}
        query = urllib.parse.parse_qs(self.rfile.read(length).decode("utf-8", "replace"))
        return {k: v[0] for k, v in query.items()}

    def _finance_allowed(self) -> bool:
        """Får Bengan använda ekonomin? Alltid på datorn, i mobilen bara upplåst."""
        return self.device is None or mobil.is_unlocked(self.device["id"])

    def _send_bytes(self, body: bytes, content_type: str, cache: str = "no-cache"):
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", cache)
        if content_type.startswith("image/png"):   # redan packad
            self.end_headers()
            self.wfile.write(body)
        else:
            self._finish(body)

    def _send_page(self, html: str):
        """Skickar en sida med den hemliga nyckeln insatt."""
        body = html.replace(TOKEN_PLACEHOLDER, SESSION_TOKEN).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self._finish(body)

    def _salja_post(self):
        import base64
        import binascii
        from skills.tradera import salja, api as tradera_api
        payload = self._read_json_or_400()
        if payload is None:
            return
        action = payload.get("atgard")
        draft_id = str(payload.get("id", ""))
        result = None
        try:
            if action == "nytt":
                images = [(base64.b64decode(b.get("data", ""), validate=True), str(b.get("typ", "")))
                          for b in (payload.get("bilder") or [])]
                result = salja.new_draft(images)["id"]
            elif action == "andra":
                salja.update_draft(draft_id, payload.get("andringar") or {})
            elif action == "kategori":
                salja.change_category(draft_id, int(payload.get("kategori")))
            elif action == "lagg-upp":
                result = salja.publish(draft_id)
            elif action == "ta-bort":
                salja.delete_draft(draft_id)
            elif action == "kolla":
                found = salja.check(notify=False)
                result = "\n".join(found) if found else "Inget nytt."
            else:
                raise ValueError("Okänd åtgärd.")
        except (ValueError, TypeError, binascii.Error) as e:
            self.send_error(400, str(e) or "Ogiltig förfrågan.")
            return
        except tradera_api.NotConnected as e:
            result = str(e)
        except tradera_api.TraderaError as e:
            result = f"Tradera sa nej: {e}"
        except Exception as e:
            log_event("tradera fel", fel=type(e).__name__)
            result = f"Något gick fel ({type(e).__name__})."
        self._send_json({"resultat": result, **salja.overview()})

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if not self._check_request(parsed.path):
            return

        if parsed.path == "/":
            self._send_page(APP_FILE.read_text(encoding="utf-8"))
            return

        if parsed.path in ("/ekonomi", "/dashboard"):
            if not self._finance_allowed():
                self._send_page(mobil.unlock_page())
                return
            try:
                bank.fetch_if_due()   # nya köp först, om dagens hämtning inte lyckats
            except Exception as e:   # sidan ska visas ändå, med de köp som finns
                log_event("bank", status="fel", orsak=f"ekonomisidan ({type(e).__name__})")
            self._send_page(build_dashboard_html())   # byggs i minnet, sparas aldrig
            return

        # Mobilen: parkoppling, hemskärmsikon och offlineläget
        if parsed.path == "/koppla":
            self._send_page(mobil.pair_page())
            return
        if parsed.path == "/manifest.json":
            self._send_bytes(json.dumps(MANIFEST).encode("utf-8"), "application/manifest+json")
            return
        if parsed.path == "/ikon.png":
            self._send_bytes(ICON_FILE.read_bytes(), "image/png")
            return
        if parsed.path in ("/sw.js", "/ko.js"):
            source = SW_FILE if parsed.path == "/sw.js" else QUEUE_FILE
            self._send_bytes(source.read_bytes(), "text/javascript; charset=utf-8", cache="no-cache")
            return

        # Mobiler: lista och kod (bara på datorn, se mobil.remote_allows)
        if parsed.path == "/api/mobil":
            self._send_json({"adress": mobil.remote_host(), "mobiler": mobil.list_devices(),
                             "kod": mobil.active_code(), "pin": mobil.has_pin(),
                             "inkorg": mobil.inbox_key_info()})
            return

        if parsed.path == "/studier":
            self._send_page(STUDY_FILE.read_text(encoding="utf-8"))
            return

        if parsed.path == "/mat":
            self._send_page(FOOD_FILE.read_text(encoding="utf-8"))
            return

        if parsed.path == "/traning":
            self._send_page(TRAINING_PAGE.read_text(encoding="utf-8"))
            return

        if parsed.path == "/kyl":
            self._send_page(FRIDGE_PAGE.read_text(encoding="utf-8"))
            return

        if parsed.path == "/plan":
            self._send_page(PLAN_PAGE.read_text(encoding="utf-8"))
            return

        if parsed.path == "/kalender":
            self._send_page(CALENDAR_PAGE.read_text(encoding="utf-8"))
            return

        if parsed.path == "/salja":
            self._send_page(SELL_PAGE.read_text(encoding="utf-8"))
            return

        # Sidan Sälja: utkast och annonser på Tradera (skills/tradera/salja.py)
        if parsed.path == "/api/salja":
            from skills.tradera import salja
            self._send_json(salja.overview())
            return

        # En bild i ett utkast (bara bilder som utkastet själv har)
        if parsed.path == "/api/salja/bild":
            from skills.tradera import salja
            q = urllib.parse.parse_qs(parsed.query)
            path = salja.image_path(q.get("id", [""])[0], q.get("n", [""])[0])
            if not path or not path.exists():
                self.send_error(404)
                return
            kind = "image/png" if path.suffix == ".png" else "image/jpeg"
            self._send_bytes(path.read_bytes(), kind, cache="private, max-age=86400")
            return

        # Fraktsätt från Tradera som klarar vikten
        if parsed.path == "/api/salja/frakt":
            from skills.tradera import salja, api as tradera_api
            try:
                vikt = float(urllib.parse.parse_qs(parsed.query).get("vikt", ["0.5"])[0])
                self._send_json({"frakt": salja.shipping_choices(vikt)})
            except ValueError:
                self.send_error(400, "Ogiltig vikt.")
            except (tradera_api.NotConnected, tradera_api.TraderaError) as e:
                self._send_json({"frakt": [], "fel": str(e)})
            return

        # Notiser i mobilen: den publika nyckeln mobilen behöver (interfaces/push.py)
        if parsed.path == "/api/push":
            from interfaces import push
            self._send_json({"nyckel": push.public_key(), "pa": push.has_subscribers()})
            return

        # Sidan Kalender: schemat och Apple Kalender en vecka fram, bara läsning (core/kalender.py)
        if parsed.path == "/api/kalender":
            from core import kalender
            self._send_json(kalender.load())
            return

        if parsed.path == "/idag":
            self._send_page(TODAY_PAGE.read_text(encoding="utf-8"))
            return

        # Sidan Idag: allt viktigt för dagen, bara läsning på datorn (core/idag.py)
        if parsed.path == "/api/idag":
            from core import idag
            self._send_json(idag.load())
            return

        if parsed.path == "/api/mat":
            query = urllib.parse.parse_qs(parsed.query)
            day = _food_day(query.get("dag", [date.today().isoformat()])[0])
            if day is None:
                self.send_error(400, "Ogiltigt datum.")
                return
            self._send_json(food_data(day))
            return

        # Serverns hälsa: mätvärdena läses färska, bara på Linux (skills/server/halsa.py)
        if parsed.path == "/servern":
            self._send_page(SERVER_PAGE.read_text(encoding="utf-8"))
            return
        if parsed.path == "/api/servern":
            from skills.server import halsa
            self._send_json(halsa.page_data())
            return

        if parsed.path == "/api/kyl":
            fridge.tick()                   # dra av det som ätits sedan förra minuten
            self._send_json(fridge.page_data())
            return

        if parsed.path == "/api/traning":
            query = urllib.parse.parse_qs(parsed.query)
            day = _food_day(query.get("dag", [date.today().isoformat()])[0])
            if day is None:
                self.send_error(400, "Ogiltigt datum.")
                return
            self._send_json(training_data(day))
            return

        # Sök livsmedel i Open Food Facts (bara söktexten skickas ut)
        if parsed.path == "/api/mat/sok":
            query = urllib.parse.parse_qs(parsed.query).get("q", [""])[0].strip()
            if not 0 < len(query) <= foodsearch.MAX_QUERY_LENGTH:
                self.send_error(400, "Ogiltig sökning.")
                return
            try:
                self._send_json({"results": foodsearch.search(query)})
            except (OSError, ValueError):
                self._send_json({"error": "Open Food Facts svarar inte just nu."}, status=502)
            return

        if parsed.path == "/api/data":
            self._send_json(get_dashboard_data())
            return

        # Dags-, vecko- eller månadsrapport, t.ex. /api/rapport?typ=vecka&bakat=1
        if parsed.path == "/api/rapport":
            from skills.finance import reports
            query = urllib.parse.parse_qs(parsed.query)
            kind = query.get("typ", ["vecka"])[0]
            try:
                offset = int(query.get("bakat", ["0"])[0])
            except ValueError:
                offset = -1
            if kind not in reports.KINDS or not 0 <= offset <= 400:
                self.send_error(400, "Ogiltiga parametrar.")
                return
            self._send_json(reports.load_report(kind, offset))
            return

        if parsed.path == "/api/studier":
            query = urllib.parse.parse_qs(parsed.query)
            self._send_json(load_overview(offset=_week_offset(query.get("vecka", ["0"])[0])))
            return

        if parsed.path == "/api/plan":
            query = urllib.parse.parse_qs(parsed.query)
            self._send_json(planner.load_week(_week_offset(query.get("vecka", ["0"])[0])))
            return

        if parsed.path == "/api/agenda":
            # Importeras här: modulen läser Apple Kalender direkt när den laddas
            from skills.calendar import apple_cal
            self._send_json({"agenda": apple_cal.get_today_agenda()})
            return

        if parsed.path == "/api/log":
            self._send_json({"entries": read_recent(100)})
            return

        self.send_error(404)

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        if not self._check_request(parsed.path):
            return

        # Genvägarna i iPhonen: mat, vikt och sömn direkt till Bengan (mobil.py, inbox.receive)
        if parsed.path.startswith(mobil.INBOX_PREFIX):
            if not self.inbox:
                self.send_error(404)   # bara via Tailscale-adressen, med inkorgsnyckeln
                return
            kind = parsed.path[len(mobil.INBOX_PREFIX):]
            length = int(self.headers.get("Content-Length", 0))
            if kind not in ("mat", "vikt", "somn") or not 0 < length <= inbox.MAX_IMAGE_BYTES:
                self.send_error(400, "Okänd typ, eller tomt eller för stort (högst 10 MB).")
                return
            try:
                reply = inbox.receive(kind, self.rfile.read(length), self.headers.get("Content-Type", ""))
            except ValueError as e:
                self.send_error(400, str(e))
                return
            self._send_bytes(reply.encode("utf-8"), "text/plain; charset=utf-8", cache="no-store")
            return

        # Dryckeswidgeten i iPhonen: lägger till eller ångrar drycker, utan AI (drinks.receive)
        if parsed.path == mobil.DRINK_PATH:
            if not self.drinks:
                self.send_error(404)   # bara via Tailscale-adressen
                return
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= drinks.MAX_BODY:
                self.send_error(400)
                return
            try:
                result = drinks.receive(self._read_json())
            except ValueError as e:    # även trasig JSON
                self._send_json({"fel": str(e)}, 400)
                return
            # Loggen får bara antalet, aldrig vad eller när
            log_event("dryck mottagen", source="claude-widget", **result)
            self._send_json(result)
            return

        # Mobilen: koppla med koden från datorn
        if parsed.path == "/koppla":
            if self.device is None and not mobil.is_remote_host(self.headers.get("Host", "")):
                self.send_error(404)   # kopplas bara via Tailscale-adressen
                return
            form = self._read_form()
            token = mobil.pair(form.get("kod", ""), form.get("namn", ""))
            if token is None:
                self._send_page(mobil.pair_page("Fel eller för gammal kod. Visa en ny kod på datorn."))
                return
            log_event("mobil kopplad", namn=form.get("namn", "")[:mobil.MAX_NAME_LENGTH])
            self._redirect("/", cookie=mobil.cookie_header(token))
            return

        # Mobilen: lås upp ekonomin i fem minuter, eller lås den direkt
        if parsed.path in ("/ekonomi/las-upp", "/ekonomi/las"):
            if self.device is None:
                self.send_error(404)
                return
            if parsed.path == "/ekonomi/las":
                mobil.lock(self.device["id"])
                self._redirect("/ekonomi")
                return
            result = mobil.unlock(self.device["id"], self._read_form().get("pin", ""))
            log_event("ekonomin i mobilen", resultat=result, mobil=self.device["namn"])
            if result == "ok":
                self._redirect("/ekonomi")
            else:
                self._send_page(mobil.unlock_page({"fel": "Fel PIN-kod.",
                                                   "spärrad": "För många fel. Vänta en kvart."}.get(result, "")))
            return

        # Mobiler: ny kod, ta bort en mobil, PIN-kod (bara på datorn)
        if parsed.path.startswith("/api/mobil/"):
            payload = self._read_json_or_400()
            if payload is None:
                return
            if parsed.path == "/api/mobil/kod":
                mobil.new_code()
                log_event("mobil: ny kod visad")
            elif parsed.path == "/api/mobil/ta_bort":
                if mobil.remove(str(payload.get("id", ""))):
                    log_event("mobil borttagen")
            elif parsed.path == "/api/mobil/inkorg":
                key = mobil.new_inbox_key()
                log_event("mobil: ny nyckel för genvägar")
                # Nyckeln visas bara i det här svaret, aldrig igen
                self._send_json({"adress": mobil.remote_host(), "mobiler": mobil.list_devices(),
                                 "kod": mobil.active_code(), "pin": mobil.has_pin(),
                                 "inkorg": mobil.inbox_key_info(), "ny_nyckel": key})
                return
            elif parsed.path == "/api/mobil/inkorg/ta_bort":
                if mobil.remove_inbox_key():
                    log_event("mobil: nyckeln för genvägar borttagen")
            elif parsed.path == "/api/mobil/pin":
                if not mobil.set_pin(str(payload.get("pin", ""))):
                    self.send_error(400, "PIN-koden ska vara 4–8 siffror.")
                    return
                log_event("mobil: ny PIN-kod för ekonomin")
            else:
                self.send_error(404)
                return
            self._send_json({"adress": mobil.remote_host(), "mobiler": mobil.list_devices(),
                             "kod": mobil.active_code(), "pin": mobil.has_pin(),
                             "inkorg": mobil.inbox_key_info()})
            return

        # Chatt i text
        if parsed.path == "/api/chat":
            payload = self._read_json_or_400()
            if payload is None:
                return
            text = str(payload.get("text", "")).strip()
            if not (0 < len(text) <= MAX_TEXT_LENGTH):
                self.send_error(400, "Ogiltig text.")
                return
            self._stream_chat(text=text)
            return

        # Röst: kroppen är en WAV-fil från appens mikrofonknapp
        if parsed.path == "/api/voice":
            length = int(self.headers.get("Content-Length", 0))
            if not (0 < length <= MAX_AUDIO_BYTES) or self.headers.get("Content-Type") != "audio/wav":
                self.send_error(400, "Ogiltigt ljud.")
                return
            self._stream_chat(audio=self.rfile.read(length))
            return

        # Godkänn eller avbryt en väntande åtgärd
        if parsed.path == "/api/confirm":
            payload = self._read_json_or_400()
            if payload is None:
                return
            action_id = str(payload.get("id", ""))
            approve = payload.get("approve") is True
            with _orchestrator_lock:
                reply = get_orchestrator().resolve(action_id, approve)
            self._send_json({"reply": reply})
            return

        # Tar emot en regel ({merchant, category}) eller flera ({items: [...]})
        if parsed.path in ("/api/categorize", "/api/categorize_many"):
            try:
                payload = self._read_json()
            except Exception:
                self.send_error(400, "Ogiltig JSON.")
                return

            items = payload.get("items", [payload])
            rules = [
                (str(i.get("merchant", "")).strip(), str(i.get("category", "")).strip())
                for i in items
            ]
            if not rules or not all(_valid_rule(m, c) for m, c in rules):
                self.send_error(400, "Ogiltiga parametrar.")
                return

            mem = MemoryManager()
            for merchant, category in rules:
                mem.learn_merchant(merchant, category)
                print(f"✅ [Bengan Minne]: Lärde mig regel: '{merchant}' -> '{category}'")

            # Skicka tillbaka färsk analys
            self._send_json({"status": "success", "data": get_dashboard_data()})
            return

        # Namn och valfri egen kategori för ett Swish-nummer
        if parsed.path == "/api/swish_contact":
            try:
                payload = self._read_json()
            except Exception:
                self.send_error(400, "Ogiltig JSON.")
                return

            number = str(payload.get("number", "")).replace(" ", "")
            name = str(payload.get("name", "")).strip()
            category = str(payload.get("category", "")).strip()
            if not _valid_contact(number, name, category):
                self.send_error(400, "Ogiltiga parametrar.")
                return

            MemoryManager().set_swish_contact(number, name, category)
            print(f"✅ [Bengan Minne]: Swish-kontakt sparad: ...{number[-4:]} -> '{category or 'swish & delat'}'")

            self._send_json({"status": "success", "data": get_dashboard_data()})
            return

        # Saldo för ett konto som inte syns i kontoutdraget (CSN-konto, Avanza)
        if parsed.path == "/api/balance":
            payload = self._read_json_or_400()
            if payload is None:
                return
            account = str(payload.get("account", "")).strip()
            amount = _parse_amount(payload.get("amount"))
            if not (0 < len(account) <= MAX_CONTACT_NAME_LENGTH) or amount is None:
                self.send_error(400, "Ogiltiga parametrar.")
                return
            MemoryManager().set_manual_balance(account, amount, date.today().isoformat())
            self._send_fresh_data()
            return

        # Planerad utgift, t.ex. en resa
        if parsed.path == "/api/planned_expense":
            payload = self._read_json_or_400()
            if payload is None:
                return
            month = str(payload.get("month", "")).strip()
            name = str(payload.get("name", "")).strip()
            amount = _parse_amount(payload.get("amount"))
            if (not MONTH_PATTERN.fullmatch(month) or not (0 < len(name) <= MAX_CONTACT_NAME_LENGTH)
                    or amount is None or amount <= 0):
                self.send_error(400, "Ogiltiga parametrar.")
                return
            MemoryManager().add_planned_expense(month, name, amount)
            self._send_fresh_data()
            return

        if parsed.path == "/api/planned_expense_delete":
            payload = self._read_json_or_400()
            if payload is None:
                return
            index = payload.get("index")
            if not isinstance(index, int):
                self.send_error(400, "Ogiltiga parametrar.")
                return
            MemoryManager().remove_planned_expense(index)
            self._send_fresh_data()
            return

        # Sparplanen: välj ett råd som mål, sluta följa det, dölj eller ta tillbaka
        if parsed.path == "/api/savings_plan":
            payload = self._read_json_or_400()
            if payload is None:
                return
            from skills.finance import savings_plan
            action = payload.get("action")
            advice_id = str(payload.get("id", ""))
            if action not in ("choose", "drop", "hide", "unhide") or not re.fullmatch(r"[a-z_]{1,30}", advice_id):
                self.send_error(400, "Ogiltiga parametrar.")
                return
            mem = MemoryManager()
            if action == "choose":
                advice = savings_plan.find_advice(advice_id)
                if advice is None:
                    self.send_error(400, "Ogiltiga parametrar.")
                    return
                mem.choose_savings_goal(advice, date.today().isoformat(), savings_plan.budget_limit_for(advice))
            elif action == "drop":
                mem.drop_savings_goal(advice_id)
            else:
                mem.hide_savings_advice(advice_id, hidden=(action == "hide"))
            log_event("sparplan", agent="Ekonomi", handling=action, rad=advice_id)
            self._send_fresh_data()
            return

        # Månadsbudgeten: { kategori: gräns }
        if parsed.path == "/api/budget":
            payload = self._read_json_or_400()
            if payload is None:
                return
            from skills.finance.budget import OTHER
            limits = payload.get("limits")
            allowed = set(category_choices()) | {OTHER}
            if (not isinstance(limits, dict) or not 0 < len(limits) <= 30
                    or any(k not in allowed or _parse_amount(v) is None or _parse_amount(v) < 0
                           for k, v in limits.items())):
                self.send_error(400, "Ogiltiga parametrar.")
                return
            MemoryManager().set_budget({k: _parse_amount(v) for k, v in limits.items()})
            log_event("budget ändrad", agent="Ekonomi")
            self._send_fresh_data()
            return

        # Resor: lägg in eller ändra (med id), och ta bort
        if parsed.path == "/api/trip":
            payload = self._read_json_or_400()
            if payload is None:
                return
            trip = _valid_trip(payload)
            if trip is None:
                self.send_error(400, "Ogiltiga parametrar.")
                return
            trip_id = str(payload.get("id") or "")
            if trip_id:
                if trip_id not in {t["id"] for t in MemoryManager().data.get("trips", [])}:
                    self.send_error(400, "Ogiltiga parametrar.")
                    return
                MemoryManager().update_trip(trip_id, *trip)
                log_event("resa ändrad", agent="Ekonomi")
            else:
                MemoryManager().add_trip(*trip)
                log_event("resa inlagd", agent="Ekonomi")
            self._send_fresh_data()
            return

        if parsed.path == "/api/trip_suggestion_dismiss":
            payload = self._read_json_or_400()
            if payload is None:
                return
            key = str(payload.get("key", ""))
            try:
                start, end = key.split("|")
                date.fromisoformat(start), date.fromisoformat(end)
            except ValueError:
                self.send_error(400, "Ogiltiga parametrar.")
                return
            MemoryManager().dismiss_trip_suggestion(key)
            self._send_fresh_data()
            return

        if parsed.path == "/api/trip_delete":
            payload = self._read_json_or_400()
            if payload is None:
                return
            MemoryManager().remove_trip(str(payload.get("id", "")))
            log_event("resa borttagen", agent="Ekonomi")
            self._send_fresh_data()
            return

        # Genomgången av okända köp: dölj en butik utan regel
        if parsed.path == "/api/review_skip":
            payload = self._read_json_or_400()
            if payload is None:
                return
            merchant = str(payload.get("merchant", "")).strip()
            if not (0 < len(merchant) <= MAX_MERCHANT_LENGTH):
                self.send_error(400, "Ogiltiga parametrar.")
                return
            MemoryManager().skip_merchant(merchant)
            self._send_fresh_data()
            return

        # Ändra kategori från rapporten: bara ett köp, eller alla köp i butiken (en regel)
        if parsed.path == "/api/purchase_category":
            payload = self._read_json_or_400()
            if payload is None:
                return
            category = str(payload.get("category", "")).strip()
            scope = payload.get("scope")
            if scope == "butik":
                merchant = str(payload.get("merchant", "")).strip()
                if not _valid_rule(merchant, category):
                    self.send_error(400, "Ogiltiga parametrar.")
                    return
                MemoryManager().learn_merchant(merchant, category)
            elif scope == "resa":
                # Ett köp före resan (t.ex. flyget) flyttas till resan
                purchase_id = str(payload.get("id", ""))
                trip_id = str(payload.get("trip", ""))
                if (not (0 < len(purchase_id) <= 300)
                        or trip_id not in {t["id"] for t in MemoryManager().data.get("trips", [])}):
                    self.send_error(400, "Ogiltiga parametrar.")
                    return
                MemoryManager().set_trip_purchase(purchase_id, trip_id)
            elif scope == "kop":
                purchase_id = str(payload.get("id", ""))
                if not (0 < len(purchase_id) <= 300) or category not in category_choices():
                    self.send_error(400, "Ogiltiga parametrar.")
                    return
                MemoryManager().set_category_override(purchase_id, category)
            else:
                self.send_error(400, "Ogiltiga parametrar.")
                return
            self._send_json({"status": "success"})
            return

        # Stora okända köp: dölj ett enskilt köp för gott
        if parsed.path == "/api/review_skip_purchase":
            payload = self._read_json_or_400()
            if payload is None:
                return
            purchase_id = str(payload.get("id", ""))
            if not 0 < len(purchase_id) <= 300:
                self.send_error(400, "Ogiltiga parametrar.")
                return
            MemoryManager().skip_purchase(purchase_id)
            self._send_fresh_data()
            return

        # Genomgången: "Klar för i dag" – döljer allt som är kvar
        if parsed.path == "/api/review_seen":
            MemoryManager().set_review_seen(date.today().isoformat())
            self._send_fresh_data()
            return

        # Bocka av (eller ångra) en lektion eller labb på sidan Studiecoach.
        # Noel klickar själv, så det här behöver inget godkännande – men det loggas.
        if parsed.path == "/api/studier/klar":
            payload = self._read_json_or_400()
            if payload is None:
                return
            code = str(payload.get("kurs", "")).strip()
            label = str(payload.get("rad", "")).strip()
            done = payload.get("klar")
            if not (0 < len(code) <= MAX_LABEL_LENGTH and 0 < len(label) <= MAX_ROW_LENGTH
                    and isinstance(done, bool)):
                self.send_error(400, "Ogiltiga parametrar.")
                return
            if not course_notes.set_done(course_notes.load_courses(), code, label, done):
                self.send_error(404, "Hittade inte raden i kursanteckningen.")
                return
            log_event("avbockad" if done else "avbockning ångrad", source="studiesidan",
                      kurs=code, rad=label)
            self._send_json(load_overview(offset=_week_offset(payload.get("vecka", 0))))
            return

        # Ny händelse från sidan Kalender. Trycket på Lägg till ÄR godkännandet; den hamnar
        # alltid i kalendern Bengan (apple_cal.create_event), aldrig i mina andra kalendrar.
        if parsed.path == "/api/kalender/ny":
            from core import kalender
            from skills.calendar import apple_cal
            payload = self._read_json_or_400()
            if payload is None:
                return
            try:
                new = kalender.parse_new(payload)
            except ValueError as e:
                self._send_json({"fel": str(e)}, status=400)
                return
            error = apple_cal.create_event(new["titel"], new["start"], new["slut"], new["heldag"], new["plats"],
                                           alarm=None if new["larm"] == "behall" else new["larm"])
            if error:
                self._send_json({"fel": error}, status=500)
                return
            log_event("händelse inlagd", source="kalendersidan", titel=new["titel"],
                      datum=new["start"].date().isoformat())
            apple_cal._fetch_events()          # läs om direkt, så att den syns när sidan laddas om
            self._send_json(kalender.load())
            return

        # Dra en händelse till en annan dag på sidan Kalender. Släppet ÄR godkännandet; bara händelser
        # i kalendern Bengan kan flyttas (kontrolleras i apple_cal.move_event).
        if parsed.path == "/api/kalender/flytta":
            from core import kalender
            from skills.calendar import apple_cal
            payload = self._read_json_or_400()
            if payload is None:
                return
            event_id = str(payload.get("id", ""))
            try:
                day = date.fromisoformat(str(payload.get("datum", "")))
            except ValueError:
                day = None
            if not (0 < len(event_id) <= 200) or day is None:
                self.send_error(400, "Ogiltiga parametrar.")
                return
            error = apple_cal.move_event(event_id, day)
            if error:
                self._send_json({"fel": error}, status=400)
                return
            log_event("händelse flyttad", source="kalendersidan", datum=day.isoformat())
            apple_cal._fetch_events()
            self._send_json(kalender.load())
            return

        # Ändra eller ta bort en händelse (bara kalendern Bengan, se apple_cal). Trycket på Spara eller
        # Ta bort på sidan ÄR godkännandet (borttagning frågar först).
        if parsed.path in ("/api/kalender/andra", "/api/kalender/ta_bort"):
            from core import kalender
            from skills.calendar import apple_cal
            payload = self._read_json_or_400()
            if payload is None:
                return
            item_id = str(payload.get("id", ""))
            if not 0 < len(item_id) <= 200:
                self.send_error(400, "Ogiltiga parametrar.")
                return
            if parsed.path == "/api/kalender/andra":
                try:
                    new = kalender.parse_new(payload)
                except ValueError as e:
                    self._send_json({"fel": str(e)}, status=400)
                    return
                error = apple_cal.update_event(item_id, new["titel"], new["start"], new["slut"], new["heldag"],
                                               new["plats"], alarm=new["larm"])
                what = "händelse ändrad"
            else:
                error, what = apple_cal.delete_event(item_id), "händelse borttagen"
            if error:
                self._send_json({"fel": error}, status=400)
                return
            log_event(what, source="kalendersidan")
            apple_cal._fetch_events()
            self._send_json(kalender.load())
            return

        # Sälja på Tradera. "lagg-upp" anropas bara när Noel tryckt Lägg upp två gånger på
        # just det utkastet – det klicket ÄR godkännandet (se skills/tradera/salja.py).
        if parsed.path == "/api/salja":
            self._salja_post()
            return

        # En mobil slår på notiser (interfaces/push.py)
        if parsed.path == "/api/push":
            from interfaces import push
            payload = self._read_json_or_400()
            if payload is None:
                return
            try:
                push.subscribe(payload)
            except ValueError as e:
                self.send_error(400, str(e))
                return
            log_event("notiser påslagna")
            self._send_json({"pa": True})
            return

        if parsed.path == "/api/plan":
            self._plan_post()
            return

        if parsed.path.startswith("/api/mat/"):
            self._food_post(parsed.path)
            return

        if parsed.path.startswith("/api/traning/"):
            self._training_post(parsed.path)
            return

        if parsed.path.startswith("/api/kyl/"):
            self._fridge_post(parsed.path.removeprefix("/api/kyl/"))
            return

        self.send_error(404)

    def _plan_post(self):
        """
        Ändringar på sidan Plan. Noel gör dem själv, så de behöver inget godkännande.
        {"gor": "flytta" | "klar" | "ny" | "andra" | "ta_bort" | "foresla" | "dalig_dag" | "hoppa_over",
         "vecka": 0, …}
        """
        payload = self._read_json_or_400()
        if payload is None:
            return
        action = payload.get("gor")
        offset = _week_offset(payload.get("vecka", 0))
        card_id = str(payload.get("id", ""))
        title = str(payload.get("titel", "")).strip()
        slot = payload.get("del", "fm")
        minutes = payload.get("minuter", 60)
        try:
            day = date.fromisoformat(str(payload.get("dag", "")))
        except ValueError:
            day = None

        if action in ("flytta", "ny") and (day is None or slot not in planner.SLOTS):
            self.send_error(400, "Ogiltig dag.")
            return
        if action in ("ny", "andra") and not (0 < len(title) <= MAX_ROW_LENGTH
                                               and minutes in planner.MINUTE_CHOICES):
            self.send_error(400, "Ogiltig uppgift.")
            return
        if action == "dalig_dag" and day is None:
            self.send_error(400, "Ogiltig dag.")
            return

        def change(plan, courses, events, today):
            card = planner.find(plan, card_id)
            if action in ("flytta", "klar", "andra", "ta_bort") and card is None:
                raise LookupError
            if action == "flytta":
                planner.move(plan, card, day, slot, payload.get("fore") or None)
            elif action == "klar":
                card["done"] = bool(payload.get("klar"))
                # Hör kortet till en rad i kursanteckningen bockas den av där också
                if card.get("code") and card.get("label"):
                    course_notes.set_done(courses, card["code"], card["label"], card["done"])
            elif action == "ny":
                plan["cards"].append(planner.new_card(title, day, slot, minutes,
                                                      course=str(payload.get("kurs", ""))[:MAX_LABEL_LENGTH]))
            elif action == "andra":
                card.update(title=title, minutes=minutes)
            elif action == "ta_bort":
                planner.remove(plan, card)
            elif action == "foresla":
                monday = today - timedelta(days=today.weekday()) + timedelta(weeks=offset)
                planner.suggest(plan, courses, events, monday, today)
            elif action == "hoppa_over":
                key = str(payload.get("pass", ""))
                if not 0 < len(key) <= MAX_ROW_LENGTH:
                    raise ValueError
                planner.skip_pass(plan, key, bool(payload.get("pa", True)))
            elif action == "dalig_dag":
                planner.set_bad_day(plan, day, bool(payload.get("pa", True)), events)
            else:
                raise ValueError

        try:
            week = planner.load_week(offset, change=change)
        except LookupError:
            self.send_error(404, "Hittade inte uppgiften.")
            return
        except ValueError:
            self.send_error(400, "Okänd ändring.")
            return
        log_event("plan ändrad", source="plansidan", andring=action)
        self._send_json(week)

    def _food_post(self, path: str):
        """
        Ändringar från sidan Mat. Noel klickar själv, så de behöver inget
        godkännande – men allt loggas.
        """
        payload = self._read_json_or_400()
        if payload is None:
            return
        day = _food_day(payload.get("dag", date.today().isoformat()))
        meal = str(payload.get("maltid", "lunch"))
        if day is None or meal not in meals.MEALS:
            self.send_error(400, "Ogiltigt datum eller måltid.")
            return

        if path == "/api/mat/lagg_in":
            dish = meals.find_by_id(str(payload.get("ratt", "")))
            days, portions = payload.get("dagar", 1), payload.get("portioner", 1)
            if (dish is None or not isinstance(days, int) or not 1 <= days <= meals.MAX_DAYS
                    or not isinstance(portions, (int, float)) or not 0 < portions <= 10):
                self.send_error(400, "Ogiltiga parametrar.")
                return
            meals.add_dish(dish, day, meal, days=days, portions=portions, merge=True)
            log_event("måltid inlagd", source="matsidan", ratt=dish.name, maltid=meal,
                      dag=day.isoformat(), dagar=days)

        elif path == "/api/mat/egen":
            name = str(payload.get("namn", "")).strip()
            kcal = _parse_amount(payload.get("kcal"))
            protein = _parse_amount(payload.get("protein") or 0)
            if (not 0 < len(name) <= meals.MAX_NAME_LENGTH or kcal is None
                    or not 0 < kcal <= meals.MAX_KCAL or protein is None or protein < 0):
                self.send_error(400, "Ogiltiga parametrar.")
                return
            meals.add_custom(name, kcal, day, meal, protein=protein)
            log_event("måltid inlagd", source="matsidan", namn=name, kcal=kcal, dag=day.isoformat())

        elif path == "/api/mat/livsmedel":
            # Ett livsmedel från sökningen: värden per 100 g och hur många gram jag åt
            name = " ".join(str(payload.get("namn", "")).split())
            grams, days = payload.get("gram"), payload.get("dagar", 1)
            per_100g = {n: payload.get(n) for n in meals.NUTRIENTS}
            limits = {"kcal": 900, "protein": 100, "kolhydrater": 100, "fett": 100}
            if (not 0 < len(name) <= meals.MAX_NAME_LENGTH
                    or not isinstance(grams, (int, float)) or not 0 < grams <= 2000
                    or not isinstance(days, int) or not 1 <= days <= meals.MAX_DAYS
                    or not all(isinstance(v, (int, float)) and 0 <= v <= limits[n]
                               for n, v in per_100g.items())):
                self.send_error(400, "Ogiltiga parametrar.")
                return
            dish = meals.from_per_100g(name, per_100g, grams)
            if payload.get("spara") is True:
                # Blir en egen knapp bland rätterna. Finns den redan används den som den är.
                try:
                    values = {n: getattr(dish, n) for n in meals.NUTRIENTS}
                    meals.save_dish(meals.dish_block(name, 1, values, grams=grams, category="Livsmedel"))
                    log_event("ny rätt", source="matsidan", ratt=name, kcal=dish.kcal)
                except ValueError:
                    pass
            meals.add_dish(dish, day, meal, days=days, merge=True)
            log_event("måltid inlagd", source="matsidan", namn=name, gram=grams, kcal=dish.kcal,
                      dag=day.isoformat(), dagar=days)

        elif path == "/api/mat/mangd":
            # Ändra hur mycket jag åt av något som redan är inlagt
            portions = payload.get("portioner")
            if not isinstance(portions, (int, float)) or not 0 < portions <= 20:
                self.send_error(400, "Ogiltig mängd.")
                return
            entry = meals.resize_entry(str(payload.get("id", "")), float(portions))
            if entry is None:
                self.send_error(404, "Hittade inte måltiden.")
                return
            log_event("mängd ändrad", source="matsidan", namn=entry["namn"], dag=entry["datum"],
                      portioner=entry["portioner"])

        elif path == "/api/mat/justera":
            # Ändra en del av en inlagd rätt (t.ex. mer kyckling), eller lägga till något extra
            try:
                entry = self._adjust_food(payload)
            except ValueError as e:
                self._send_json({"error": str(e)}, status=400)
                return
            if entry is None:
                self.send_error(404, "Hittade inte måltiden.")
                return
            log_event("måltid justerad", source="matsidan", namn=entry["namn"], dag=entry["datum"],
                      andringar=len(entry.get("justering", [])))

        elif path == "/api/mat/andra_rad":
            # Rätta näringsvärdena på något som redan är inlagt (t.ex. Geminis uppskattning)
            values = {n: payload.get(n) for n in meals.NUTRIENTS}
            try:
                entry = meals.update_entry(str(payload.get("id", "")), values)
            except ValueError as e:
                self._send_json({"error": str(e)}, status=400)
                return
            if entry is None:
                self.send_error(404, "Hittade inte måltiden.")
                return
            log_event("måltid ändrad", source="matsidan", namn=entry["namn"], dag=entry["datum"],
                      **{n: entry[n] for n in meals.NUTRIENTS})

        elif path == "/api/mat/andra_ratt":
            dish = meals.find_by_id(str(payload.get("id", "")))
            values = {n: payload.get(n) for n in meals.NUTRIENTS}
            grams = payload.get("gram")
            if (dish is None
                    or not all(isinstance(v, (int, float)) and 0 <= v <= meals.MAX_KCAL for v in values.values())
                    or not (grams is None or isinstance(grams, (int, float)) and 0 < grams <= 5000)):
                self.send_error(400, "Ogiltiga parametrar.")
                return
            try:
                category = payload.get("kategori")
                new = meals.update_dish(dish, str(payload.get("namn", "")), values, grams,
                                        None if category is None else str(category))
            except ValueError as e:
                self._send_json({"error": str(e)}, status=400)
                return
            log_event("rätt ändrad", source="matsidan", ratt=new.name, kcal=new.kcal, gram=new.grams,
                      kategori=new.category)

        elif path == "/api/mat/ta_bort_ratt":
            dish = meals.find_by_id(str(payload.get("id", "")))
            if dish is None:
                self.send_error(404, "Hittade inte rätten.")
                return
            meals.delete_dish(dish)
            log_event("rätt borttagen", source="matsidan", ratt=dish.name)

        elif path == "/api/mat/ta_bort":
            removed = meals.remove_entry(str(payload.get("id", "")))
            if removed is None:
                self.send_error(404, "Hittade inte måltiden.")
                return
            log_event("måltid borttagen", source="matsidan", namn=removed["namn"], dag=removed["datum"])

        elif path == "/api/mat/flytta":
            # Dra en rad till en annan måltid samma dag (maltid = dit den släpptes)
            moved = meals.move_entry(str(payload.get("id", "")), meal, day)
            if moved is None:
                self.send_error(404, "Hittade inte måltiden.")
                return
            log_event("måltid flyttad", source="matsidan", namn=moved["namn"], dag=moved["datum"], maltid=meal)

        elif path == "/api/mat/ny_ratt":
            text = str(payload.get("text", ""))
            if len(text) > MAX_DISH_TEXT:
                self.send_error(400, "För lång text.")
                return
            try:
                dish = meals.save_dish(text)
            except ValueError as e:
                self._send_json({"error": str(e)}, status=400)
                return
            log_event("ny rätt", source="matsidan", ratt=dish.name, kcal=dish.kcal)

        else:
            self.send_error(404)
            return

        self._send_json(food_data(day))

    def _adjust_food(self, payload: dict) -> dict | None:
        """
        {"id": rad, "ingredienser": [{"nyckel", "gram" (ny mängd per portion), "livsmedel": id}],
         "extra": [{"livsmedel": id, "gram"}]}. Värdena per 100 g tas alltid från de sparade
        livsmedlen, aldrig från sidan. Kastar ValueError om något inte stämmer.
        """
        from skills.food import fridge
        entry_id = str(payload.get("id", ""))
        entry = next((e for e in meals.load_log() if e["id"] == entry_id), None)
        if entry is None:
            return None
        dishes = meals.load_dishes()
        by_id = {d.id: d for d in dishes}
        dish = next((d for d in dishes if d.name.lower() == entry["namn"].lower()), None)
        recipe = {i["nyckel"]: i for i in (meals.dish_ingredients(dish, dishes) if dish else [])}

        def food(food_id) -> "meals.Dish":
            d = by_id.get(str(food_id or ""))
            if d is None or not meals.is_food_item(d):
                raise ValueError("Välj ett sparat livsmedel med vikt att räkna med.")
            return d

        def grams(value, low: float) -> float:
            if not isinstance(value, (int, float)) or isinstance(value, bool) or not low <= value <= 2000:
                raise ValueError("Ange mellan 0 och 2000 g.")
            return float(value)

        changes: dict[str, dict] = {}
        for i in (payload.get("ingredienser") or [])[:20]:
            part = recipe.get(str(i.get("nyckel", "")))
            if part is None:
                raise ValueError("Ingrediensen finns inte i receptet.")
            delta = round(grams(i.get("gram"), 0) - part["gram"], 1)
            if delta:
                d = food(i.get("livsmedel"))
                changes[part["nyckel"]] = {"nyckel": part["nyckel"], "namn": part["namn"], "gram": delta,
                                           "per100": meals.per_100g(d), "livsmedel": d.name}
        for x in (payload.get("extra") or [])[:10]:
            d = food(x.get("livsmedel"))
            key = " ".join(sorted(fridge._words(d.name))) or d.name.lower()
            g = grams(x.get("gram"), 1)
            if key in changes:              # samma sak två gånger: lägg ihop
                changes[key]["gram"] = round(changes[key]["gram"] + g, 1)
            else:
                changes[key] = {"nyckel": key, "namn": d.name, "gram": g,
                                "per100": meals.per_100g(d), "livsmedel": d.name}
        return meals.adjust_entry(entry_id, list(changes.values()))

    def _training_post(self, path: str):
        """
        Ändringar från sidan Träning (pass och vikt). Noel klickar själv, så de
        behöver inget godkännande – men allt loggas.
        """
        payload = self._read_json_or_400()
        if payload is None:
            return
        day = _food_day(payload.get("dag", date.today().isoformat()))
        if day is None:
            self.send_error(400, "Ogiltigt datum.")
            return

        if path in ("/api/traning/pass", "/api/traning/andra"):
            # Lägg in eller ändra ett träningspass. Tom kcal = uppskatta från typ, längd och vikt.
            kind = str(payload.get("typ", ""))
            minutes = payload.get("minuter")
            start = str(payload.get("start") or "").strip() or None
            kcal = payload.get("kcal")
            try:
                if path == "/api/traning/pass":
                    s = training.add_session(day, kind, minutes, start, kcal)
                else:
                    s = training.update_session(str(payload.get("id", "")), kind, minutes, start, kcal)
            except ValueError as e:
                self._send_json({"error": str(e)}, status=400)
                return
            if s is None:
                self.send_error(404, "Hittade inte passet.")
                return
            log_event("träningspass " + ("inlagt" if path == "/api/traning/pass" else "ändrat"),
                      source="träningssidan", typ=s["typ"], minuter=s["minuter"], dag=s["datum"], kcal=s["kcal"])

        elif path == "/api/traning/ta_bort":
            s = training.remove_session(str(payload.get("id", "")))
            if s is None:
                self.send_error(404, "Hittade inte passet.")
                return
            log_event("träningspass borttaget", source="träningssidan", typ=s["typ"], dag=s["datum"])

        elif path == "/api/traning/vikt":
            kg = payload.get("kg")
            try:
                if not isinstance(kg, (int, float)) or isinstance(kg, bool):
                    raise ValueError("Ange vikten i kg.")
                training.set_weight(float(kg))
            except ValueError as e:
                self._send_json({"error": str(e)}, status=400)
                return
            log_event("vikt ändrad", source="träningssidan")      # själva vikten loggas inte

        else:
            self.send_error(404)
            return

        self._send_json(training_data(day))

    def _fridge_post(self, action: str):
        """Ändringar på sidan Kyl. Noel gör dem själv, så de behöver inget godkännande."""
        payload = self._read_json_or_400()
        if payload is None:
            return
        try:
            item = fridge.api(action, payload)
        except ValueError as e:
            self._send_json({"error": str(e)}, status=400)
            return
        except LookupError:
            self.send_error(404, "Hittade inte varan.")
            return
        log_event("kylen ändrad", source="kylsidan", gor=action, vara=item["namn"])
        self._send_json(fridge.page_data())

    def _read_json_or_400(self) -> dict | None:
        """Läser JSON-kroppen, eller svarar 400 och returnerar None."""
        try:
            return self._read_json()
        except Exception:
            self.send_error(400, "Ogiltig JSON.")
            return None

    def _send_fresh_data(self):
        """Skickar tillbaka färsk analys."""
        self._send_json({"status": "success", "data": get_dashboard_data()})

    def _chat(self, text: str | None = None, audio: bytes | None = None, on_step=None) -> dict:
        """En fråga i taget, så att samtalshistoriken håller ihop."""
        try:
            with _orchestrator_lock:
                return get_orchestrator().chat(text=text, audio=audio, on_step=on_step,
                                               allow_finance=self._finance_allowed())
        except ValueError as e:
            # T.ex. att GEMINI_API_KEY saknas
            return {"reply": str(e), "agents": ["Bengan"], "pending": [], "open_view": None, "steps": []}

    def _stream_chat(self, text: str | None = None, audio: bytes | None = None):
        """
        Svarar rad för rad (en JSON per rad), så att appen kan visa hur Bengan tänker
        medan det händer: först {"step": ...} för varje steg, sist {"result": ...}.
        Efter röst läses svaret upp, så då skickas ljudet med i resultatet.
        """
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

        def send(obj: dict):
            try:
                self.wfile.write((json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8"))
                self.wfile.flush()
            except OSError:
                pass  # appen stängdes medan Bengan tänkte

        result = self._chat(text=text, audio=audio, on_step=lambda s: send({"step": s}))
        if audio is not None:
            from interfaces.speaker import synthesize
            sound = synthesize(result["reply"])
            result["audio"] = base64.b64encode(sound).decode("ascii") if sound else None
        send({"result": result})


def start_server(port: int = DEFAULT_PORT, open_browser: bool = True):
    """Startar Jarvis-servern. open_browser=False när den startas automatiskt i bakgrunden."""
    import subprocess
    httpd = ThreadingHTTPServer((HOST, port), JarvisRequestHandler)

    # Inkorgsslingan: mat som inte hann läggas in, openGym, Hemköp, kylen m.m., varje minut
    from skills.food import inbox
    threading.Thread(target=inbox.watch, daemon=True, name="matinkorg").start()

    # Serverns hälsa: mäter var 5:e minut, bara på servern (Linux har /sys, Macen inte)
    from skills.server import halsa
    if halsa.on_server():
        threading.Thread(target=halsa.watch, daemon=True, name="serverhalsa").start()
    url = f"http://localhost:{port}"

    print("=" * 65)
    print("  Bengan")
    print(f"  🌐 {url}")
    print("  • Chatta, prata och se ekonomin i samma fönster.")
    print("  • Tryck Ctrl + C för att stoppa servern.")
    print("=" * 65)

    if open_browser:
        subprocess.run(["open", url], check=False)

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStänger Bengan.")


if __name__ == "__main__":
    start_server()
