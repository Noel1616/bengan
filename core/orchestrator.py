"""
core/orchestrator.py - Hjärnan och dirigenten i Bengan

Flöde för varje fråga (text eller röst):
  1. Frågan skickas till Gemini tillsammans med de senaste replikerna
     (så att följdfrågor fungerar) och listan med verktyg.
  2. Verktyg som bara läser körs direkt.
  3. Verktyg som ändrar något (kalendern, minnet, maten) körs INTE –
     de blir en väntande åtgärd som Noel godkänner eller avbryter.
  4. Allt loggas i data/jarvis_log.jsonl.

Gemini-biblioteket kör annars verktygen automatiskt, så det stängs av
uttryckligen i _config().
"""

import os
import uuid
import warnings
warnings.filterwarnings("ignore")

from dotenv import load_dotenv
from google import genai
from google.genai import types

from core.logger import log_event
from core.persona import JARVIS_SYSTEM_INSTRUCTION
from memory.memory_manager import MemoryManager
from skills.finance import advisor
from skills.finance import savings_optimizer
from skills.finance import forecast
from skills.calendar import apple_cal
from skills.study import course_notes, timeedit
from skills.food import meals

load_dotenv()

# --- Verktyg som Jarvis kan anropa ---

def kolla_okanda_utgifter() -> str:
    """Används när användaren frågar om okända transaktioner, oidentifierade köp eller kvällsavstämning."""
    # Bara antalet går till Gemini – själva köpen visas på ekonomisidan (avsnittet Bankkoppling)
    count = advisor.count_unknown_transactions()
    if not count:
        return "Alla köp har en kategori, sir."
    return f"{count} köp saknar kategori. Ekonomisidan öppnas, där kan du gå igenom dem."

def ekonomirapport(period: str = "vecka") -> str:
    """Används när användaren frågar hur dagen, veckan eller månaden gick ekonomiskt, t.ex. "Hur gick veckan?", "Vad gjorde jag av med igår?" eller "Hur gick förra månaden?". period är "dag", "vecka" eller "manad"."""
    from skills.finance import reports
    period = {"månad": "manad", "manad": "manad", "dag": "dag", "igår": "dag"}.get(period.strip().lower(), "vecka")
    # Bara totaler per kategori går till Gemini – inga butiker, datum eller enskilda köp
    return reports.summary_text(reports.load_report(period))

def budget() -> str:
    """Används när användaren frågar hur det går med budgeten eller hur mycket som är kvar att spendera i en kategori, t.ex. "Hur går det med budgeten?" eller "Hur mycket har jag kvar på uteliv?"."""
    from skills.finance import budget as budget_module
    # Bara budgetrader och totaler går till Gemini – inga butiker eller enskilda köp
    return budget_module.summary_text(budget_module.load_status())

def sparplan() -> str:
    """Används när användaren frågar hur sparplanen eller sparmålen går, eller vad hen konkret kan göra för att spara pengar, t.ex. "Hur går sparplanen?" eller "Hur kan jag spara pengar?"."""
    from skills.finance import savings_plan
    # Bara mål, utfall och totaler går till Gemini – inga butiker eller köp
    return savings_plan.summary_text(savings_plan.load_plan())

def resor() -> str:
    """Används när användaren frågar om sina resor, t.ex. "Hur mycket kostade resan?", "Har jag råd med resorna?" eller "Hur mycket ska jag spara till resan?"."""
    from skills.finance import trips
    # Bara namn, datum och totaler går till Gemini – inga butiker eller enskilda köp
    return trips.summary_text(trips.load_overview())

def hamta_ekonomioversikt() -> str:
    """Används när användaren ber om en ekonomisk översikt, snittkostnader eller månadssparande."""
    return advisor.get_quick_financial_overview()

def lar_kategori_for_handlare(butiksnamn: str, kategori: str) -> str:
    """Sparar en ny regel när användaren förklarar vad en okänd utgift var för något."""
    mem = MemoryManager()
    mem.learn_merchant(butiksnamn, kategori)
    return f"Regel sparad: framtida köp hos '{butiksnamn}' kategoriseras som '{kategori}', sir."

def hamta_dagens_agenda() -> str:
    """Används när användaren frågar om dagens schema, kalender, möten eller hur dagen ser ut."""
    return apple_cal.get_today_agenda()

def skapa_kalenderhandelse(titel: str, timme: int = 12, minut: int = 0, imorgon: bool = False) -> str:
    """Används när användaren ber om att boka, schemalägga eller lägga till ett möte eller händelse i kalendern."""
    return apple_cal.add_calendar_event(titel, hour=timme, minute=minut, is_tomorrow=imorgon)

def analysera_sparmojligheter() -> str:
    """Används när användaren frågar om var man kan spara pengar, sparmöjligheter, utgiftsläckor, mikrovanor eller framtidsprognos."""
    return savings_optimizer.get_savings_advice_summary()

def hur_mycket_kvar_denna_manad() -> str:
    """Används när användaren frågar hur mycket pengar som finns kvar denna månad, vad hen har råd med eller sin dagsbudget."""
    return forecast.left_this_month_summary()

def klarar_jag_sommaren() -> str:
    """Används när användaren frågar om sommaren, sommarbuffert, prognos framåt eller om pengarna räcker utan CSN."""
    return forecast.summer_summary()

def oppna_dashboard() -> str:
    """Används när användaren ber om att visa, öppna eller ta upp sitt ekonomiska dashboard, ekonomisida eller kontrollpanel."""
    # Själva öppnandet sköts av gränssnittet (se "open_view" i chat())
    return "Ekonomisidan öppnas, sir."

def vad_har_jag_denna_vecka() -> str:
    """Används när användaren frågar vad hen har att göra i skolan denna vecka, vilka lektionsuppgifter, labbar eller deadlines som väntar, eller vad hen borde plugga."""
    from datetime import date, timedelta
    today = date.today()
    courses = course_notes.load_courses()
    events, skipped = timeedit.relevant_events(
        today, today + timedelta(days=course_notes.DAYS_AHEAD),
        extra_types=course_notes.extra_types(courses))
    return course_notes.week_overview(courses, today, events, skipped)

def morgonplan() -> str:
    """Används när användaren frågar vad hen har imorgon, om morgonplanen, kvällssammanfattningen eller när hen måste gå hemifrån. Före klockan 12 gäller planen idag, annars imorgon."""
    from datetime import date, datetime, timedelta
    from core import morgonplan as mp
    day = date.today() if datetime.now().hour < 12 else date.today() + timedelta(days=1)
    return mp.plan_for(day)

def hur_ligger_jag_till() -> str:
    """Används när användaren frågar hur hen ligger till i skolan, om hen ligger i fas eller efter, eller vill se studiesidan. Studiesidan öppnas i appen."""
    from skills.study import pace
    data = pace.load_overview()
    lines = [pace.spoken_summary(data)]
    for c in data["courses"]:
        line = f"{c['short']}: {c['status']}"
        if c["lessons"]:
            line += f", {c['lessons_done']} av {len(c['lessons'])} lektioner"
        if c["labs"] and c["labs"]["left"]:
            line += f", {c['labs']['left']} labbar kvar ({c['labs']['pace']})"
        lines.append(line)
    return "\n".join(lines)

def markera_klar(kurs: str, uppgift: str) -> str:
    """Används när användaren säger att hen är klar med en lektion, labb eller inlämning. kurs är kurskod, namn eller smeknamn (t.ex. 'matte'), uppgift är t.ex. 'Le 12' eller 'Labb 3'. Anropa en gång per uppgift."""
    return course_notes.mark_done(course_notes.load_courses(), kurs, uppgift)

def _food_day(imorgon: bool = False, igar: bool = False):
    from datetime import date, timedelta
    return date.today() + timedelta(days=1 if imorgon else -1 if igar else 0)

def vad_har_jag_atit(imorgon: bool = False, igar: bool = False) -> str:
    """Används när användaren frågar vad hen har ätit, hur många kalorier eller hur mycket protein hen fått i sig, hur mycket som är kvar av dagsmålet, eller vill se matsidan. Matsidan öppnas i appen."""
    return meals.spoken_summary(_food_day(imorgon, igar))

def lagg_in_maltid(ratt: str, maltid: str = "lunch", dagar: int = 1, imorgon: bool = False,
                   igar: bool = False, portioner: float = 1, gram: float = 0) -> str:
    """Används när användaren säger att hen ätit en av sina sparade rätter, eller vill lägga in matlådor. ratt är rättens namn eller smeknamn. maltid är frukost, lunch, middag eller mellanmål. dagar är hur många dagar i rad från och med dagen (t.ex. 3 för matlådor tre dagar framåt). gram anges om användaren säger en vikt, t.ex. '200 g kvarg'."""
    dishes = meals.load_dishes()
    dish = meals.find_dish(dishes, ratt)
    if dish is None:
        names = ", ".join(d.name for d in dishes) or "inga än"
        return f"Hittade ingen rätt som heter '{ratt}'. Sparade rätter: {names}."
    if maltid not in meals.MEALS:
        return f"Okänd måltid '{maltid}'. Välj frukost, lunch, middag eller mellanmål."
    if gram:
        if not dish.grams:
            return f"{dish.name} har ingen vikt sparad, så säg hellre antal portioner."
        portioner = gram / dish.grams
    new = meals.add_dish(dish, _food_day(imorgon, igar), maltid, days=int(dagar), portions=float(portioner))
    n = len(new)
    return (f"Inlagt: {dish.name} som {maltid} {'i ' + str(n) + ' dagar' if n > 1 else ''}"
            f" ({dish.kcal * float(portioner):.0f} kcal per gång).")

def at_nagot_annat(namn: str, kcal: float, maltid: str = "lunch", protein: float = 0) -> str:
    """Används när användaren säger att hen ätit något som inte är en sparad rätt och anger ungefär hur många kalorier, t.ex. 'jag åt en kebab på ungefär 900 kalorier'. Gissa aldrig kalorierna själv – fråga om de saknas."""
    if maltid not in meals.MEALS:
        return f"Okänd måltid '{maltid}'."
    meals.add_custom(namn, float(kcal), _food_day(), maltid, protein=float(protein))
    return f"Inlagt: {namn}, {float(kcal):.0f} kcal som {maltid} idag."

def nar_tranade_jag() -> str:
    """Används när användaren frågar när hen tränade senast, hur mycket hen tränat den här veckan, om sina gympass eller hur styrkan utvecklas (t.ex. "Hur går bänkpressen?")."""
    from skills.food import training, gym
    strength = gym.chat_summary()      # bara övningar och toppset, aldrig hela historiken
    return training.last_session_summary() + (" " + strength if strength else "")

def hur_mar_servern() -> str:
    """Används när användaren frågar hur servern mår, om den är varm, hur batteriet eller disken mår, t.ex. "Hur mår servern?"."""
    from skills.server import halsa
    return halsa.chat_summary()   # bara en kort mening med siffror, räknad utan AI

JARVIS_TOOLS = [
    kolla_okanda_utgifter,
    ekonomirapport,
    budget,
    sparplan,
    resor,
    hamta_ekonomioversikt,
    lar_kategori_for_handlare,
    hamta_dagens_agenda,
    skapa_kalenderhandelse,
    analysera_sparmojligheter,
    hur_mycket_kvar_denna_manad,
    klarar_jag_sommaren,
    oppna_dashboard,
    vad_har_jag_denna_vecka,
    hur_ligger_jag_till,
    morgonplan,
    markera_klar,
    vad_har_jag_atit,
    lagg_in_maltid,
    at_nagot_annat,
    nar_tranade_jag,
    hur_mar_servern,
]

# Verktyg som ändrar något och därför kräver Noels godkännande
WRITE_TOOLS = {"skapa_kalenderhandelse", "lar_kategori_for_handlare", "markera_klar",
               "lagg_in_maltid", "at_nagot_annat"}

# Vilken agent varje verktyg hör till – visas i appen
TOOL_AGENTS = {
    "kolla_okanda_utgifter": "Ekonomi",
    "ekonomirapport": "Ekonomi",
    "resor": "Ekonomi",
    "budget": "Ekonomi",
    "sparplan": "Ekonomi",
    "hamta_ekonomioversikt": "Ekonomi",
    "lar_kategori_for_handlare": "Ekonomi",
    "analysera_sparmojligheter": "Ekonomi",
    "hur_mycket_kvar_denna_manad": "Ekonomi",
    "klarar_jag_sommaren": "Ekonomi",
    "oppna_dashboard": "Ekonomi",
    "hamta_dagens_agenda": "Kalender",
    "skapa_kalenderhandelse": "Kalender",
    "vad_har_jag_denna_vecka": "Studiecoach",
    "hur_ligger_jag_till": "Studiecoach",
    "markera_klar": "Studiecoach",
    "morgonplan": "Kvällssammanfattning",
    "vad_har_jag_atit": "Matcoach",
    "lagg_in_maltid": "Matcoach",
    "at_nagot_annat": "Matcoach",
    "nar_tranade_jag": "Matcoach",
    "hur_mar_servern": "Servern",
}

# Vad ett läsverktyg gör, i klartext – visas som ett steg i appen ("så tänker Bengan")
TOOL_STEPS = {
    "kolla_okanda_utgifter": "Letar efter okända köp",
    "ekonomirapport": "Räknar ihop rapporten för perioden",
    "resor": "Räknar på resorna",
    "budget": "Jämför månaden med budgeten",
    "sparplan": "Följer upp sparplanen",
    "hamta_ekonomioversikt": "Läser ekonomiöversikten",
    "analysera_sparmojligheter": "Letar efter sparmöjligheter",
    "hur_mycket_kvar_denna_manad": "Räknar vad som är kvar av månaden",
    "klarar_jag_sommaren": "Räknar på sommaren",
    "oppna_dashboard": "Öppnar sidan Ekonomi",
    "hamta_dagens_agenda": "Läser dagens kalender",
    "vad_har_jag_denna_vecka": "Läser schemat och kursanteckningarna",
    "hur_ligger_jag_till": "Räknar hur du ligger i fas",
    "morgonplan": "Bygger planen för imorgon",
    "vad_har_jag_atit": "Läser matdagboken",
    "nar_tranade_jag": "Läser träningspassen",
    "hur_mar_servern": "Läser serverns mätvärden",
}

# Hur många repliker bakåt Jarvis minns i ett samtal
HISTORY_TURNS = 6


def describe_action(name: str, args: dict) -> str:
    """En kort mening som beskriver en väntande åtgärd för Noel."""
    if name == "skapa_kalenderhandelse":
        dag = "imorgon" if args.get("imorgon") else "idag"
        return (f"Boka '{args.get('titel', 'Möte')}' {dag} kl "
                f"{int(args.get('timme', 12)):02d}:{int(args.get('minut', 0)):02d} i kalendern Bengan")
    if name == "lar_kategori_for_handlare":
        return f"Spara regeln: köp hos '{args.get('butiksnamn', '')}' räknas som '{args.get('kategori', '')}'"
    if name == "markera_klar":
        return f"Bocka av '{args.get('uppgift', '')}' i {args.get('kurs', '')}"
    if name == "lagg_in_maltid":
        dagar = int(args.get("dagar", 1) or 1)
        dag = "imorgon" if args.get("imorgon") else "igår" if args.get("igar") else "idag"
        nar = f"{dagar} dagar från {dag}" if dagar > 1 else dag
        mangd = f"{float(args['gram']):g} g " if args.get("gram") else ""
        return f"Lägg in {mangd}'{args.get('ratt', '')}' som {args.get('maltid', 'lunch')} {nar}"
    if name == "at_nagot_annat":
        return (f"Lägg in '{args.get('namn', '')}' ({float(args.get('kcal', 0)):.0f} kcal) "
                f"som {args.get('maltid', 'lunch')} idag")
    return f"Kör {name}"


class JarvisOrchestrator:
    def __init__(self, model_name: str = "gemini-3.8-flash"):
        from core.nycklar import gemini_key
        self.api_key = gemini_key()          # Nyckelringen (core/nycklar.py)

        self.client = genai.Client(api_key=self.api_key)
        self.model_name = model_name
        self.memory = MemoryManager()
        self.history: list[types.Content] = []
        self.pending: dict[str, dict] = {}

    def _execute_tool(self, name: str, args: dict) -> str:
        if name == "kolla_okanda_utgifter":
            return kolla_okanda_utgifter()
        elif name == "ekonomirapport":
            return ekonomirapport(str(args.get("period", "vecka")))
        elif name == "sparplan":
            return sparplan()
        elif name == "budget":
            return budget()
        elif name == "resor":
            return resor()
        elif name == "hamta_ekonomioversikt":
            return hamta_ekonomioversikt()
        elif name == "lar_kategori_for_handlare":
            return lar_kategori_for_handlare(args.get("butiksnamn", ""), args.get("kategori", ""))
        elif name == "hamta_dagens_agenda":
            return hamta_dagens_agenda()
        elif name == "skapa_kalenderhandelse":
            return skapa_kalenderhandelse(
                titel=args.get("titel", "Möte"),
                timme=int(args.get("timme", 12)),
                minut=int(args.get("minut", 0)),
                imorgon=bool(args.get("imorgon", False))
            )
        elif name == "analysera_sparmojligheter":
            return analysera_sparmojligheter()
        elif name == "hur_mycket_kvar_denna_manad":
            return hur_mycket_kvar_denna_manad()
        elif name == "klarar_jag_sommaren":
            return klarar_jag_sommaren()
        elif name == "oppna_dashboard":
            return oppna_dashboard()
        elif name == "vad_har_jag_denna_vecka":
            return vad_har_jag_denna_vecka()
        elif name == "hur_ligger_jag_till":
            return hur_ligger_jag_till()
        elif name == "morgonplan":
            return morgonplan()
        elif name == "markera_klar":
            return markera_klar(args.get("kurs", ""), args.get("uppgift", ""))
        elif name == "nar_tranade_jag":
            return nar_tranade_jag()
        elif name == "hur_mar_servern":
            return hur_mar_servern()
        elif name == "vad_har_jag_atit":
            return vad_har_jag_atit(bool(args.get("imorgon")), bool(args.get("igar")))
        elif name == "lagg_in_maltid":
            return lagg_in_maltid(
                ratt=args.get("ratt", ""), maltid=args.get("maltid", "lunch"),
                dagar=max(1, min(meals.MAX_DAYS, int(args.get("dagar", 1) or 1))),
                imorgon=bool(args.get("imorgon")), igar=bool(args.get("igar")),
                portioner=max(0.1, min(10, float(args.get("portioner", 1) or 1))),
                gram=max(0, min(5000, float(args.get("gram", 0) or 0))))
        elif name == "at_nagot_annat":
            kcal = float(args.get("kcal", 0) or 0)
            if not 0 < kcal <= meals.MAX_KCAL:
                return "Kalorierna verkar fel, sir – säg ungefär hur många det var."
            return at_nagot_annat(str(args.get("namn", ""))[:meals.MAX_NAME_LENGTH], kcal,
                                  args.get("maltid", "lunch"), float(args.get("protein", 0) or 0))
        return "Funktionen kunde inte utföras."

    def _config(self, with_tools: bool, allow_finance: bool = True) -> types.GenerateContentConfig:
        context = self.memory.get_context_prompt()
        instruction = f"{JARVIS_SYSTEM_INSTRUCTION}\n\nKontext: {context}"
        tools = JARVIS_TOOLS
        if not allow_finance:
            # I mobilen med låst ekonomi: inga ekonomiverktyg alls (se interfaces/mobil.py)
            tools = [t for t in JARVIS_TOOLS if TOOL_AGENTS.get(t.__name__) != "Ekonomi"]
            instruction += ("\n\nEkonomin är låst i mobilen just nu. Svara inte på frågor om pengar, köp eller "
                            "budget, inte heller utifrån tidigare i samtalet; säg att ekonomin låses upp med "
                            "PIN-koden under Ekonomi.")
        return types.GenerateContentConfig(
            system_instruction=instruction,
            tools=tools if with_tools else None,
            # Viktigt: annars kör biblioteket verktygen själv, utan godkännande
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )

    def _remember(self, user_text: str, reply: str) -> None:
        """Sparar repliken i samtalshistoriken (bara text, inte ljud)."""
        self.history += [
            types.Content(role="user", parts=[types.Part.from_text(text=user_text)]),
            types.Content(role="model", parts=[types.Part.from_text(text=reply)]),
        ]
        self.history = self.history[-HISTORY_TURNS * 2:]

    def chat(self, text: str | None = None, audio: bytes | None = None, on_step=None,
             allow_finance: bool = True) -> dict:
        """
        Svarar på en fråga i text eller som WAV-ljud.

        Returnerar:
          reply      Jarvis svar
          agents     vilka agenter som användes, t.ex. ["Ekonomi"]
          pending    åtgärder som väntar på godkännande: [{id, description}]
          open_view  "ekonomi", "studiecoach" eller "mat" om en sida ska visas, annars None
          steps      vad Bengan gjorde, i ordning: [{agent, kind, text}]
                     kind är "cloud" (skickas till Gemini), "read" (läser på datorn)
                     eller "change" (ändrar något, väntar på godkännande)

        on_step anropas med varje steg när det händer, så att appen kan visa det direkt.
        allow_finance=False (mobilen med låst ekonomi) tar bort ekonomiverktygen.
        """
        steps: list[dict] = []

        def step(agent: str, kind: str, step_text: str) -> None:
            s = {"agent": agent, "kind": kind, "text": step_text}
            steps.append(s)
            if on_step:
                on_step(s)

        if audio is not None:
            user_parts = [
                types.Part.from_text(text="Lyssna på användarens röst och svara som Bengan på oklanderlig svenska (max 1–2 meningar):"),
                types.Part.from_bytes(data=audio, mime_type="audio/wav"),
            ]
        else:
            user_parts = [types.Part.from_text(text=text or "")]
        log_event("fråga", source="röst" if audio is not None else "text", text=text)

        agents: list[str] = []
        pending: list[dict] = []
        open_view = None
        try:
            contents = self.history + [types.Content(role="user", parts=user_parts)]
            step("Bengan", "cloud", "Skickar frågan till Gemini, som väljer vad som behövs")
            response = self.client.models.generate_content(
                model=self.model_name, contents=contents, config=self._config(with_tools=True, allow_finance=allow_finance)
            )

            if response.function_calls:
                results = []
                for fc in response.function_calls:
                    args = dict(fc.args or {})
                    agent = TOOL_AGENTS.get(fc.name, "Bengan")
                    if agent == "Ekonomi" and not allow_finance:
                        results.append(types.Part.from_function_response(
                            name=fc.name, response={"result": "Ekonomin är låst i mobilen."}))
                        continue
                    if agent not in agents:
                        agents.append(agent)

                    if fc.name in WRITE_TOOLS:
                        action = {"id": uuid.uuid4().hex[:8], "tool": fc.name, "args": args,
                                  "description": describe_action(fc.name, args)}
                        self.pending[action["id"]] = action
                        pending.append({"id": action["id"], "description": action["description"]})
                        result = (f"Inte gjort än – väntar på godkännande: {action['description']}. "
                                  "Säg att det väntar på godkännande, inte att det är gjort.")
                        log_event("väntar på godkännande", tool=fc.name, args=args)
                        step(agent, "change", action["description"])
                    else:
                        step(agent, "read", TOOL_STEPS.get(fc.name, f"Kör {fc.name}"))
                        result = self._execute_tool(fc.name, args)
                        log_event("verktyg", tool=fc.name, args=args, agent=agent)
                        if fc.name in ("oppna_dashboard", "kolla_okanda_utgifter"):
                            open_view = "ekonomi"
                        elif fc.name == "hur_ligger_jag_till":
                            open_view = "studiecoach"
                        elif fc.name == "vad_har_jag_atit":
                            open_view = "mat"
                    results.append(types.Part.from_function_response(name=fc.name, response={"result": result}))

                contents += [response.candidates[0].content, types.Content(role="user", parts=results)]
                step("Bengan", "cloud", "Skickar resultatet till Gemini, som skriver svaret")
                response = self.client.models.generate_content(
                    model=self.model_name, contents=contents, config=self._config(with_tools=False, allow_finance=allow_finance)
                )

            reply = (response.text or "Till er tjänst, sir.").strip()
        except Exception as e:
            reply = f"Jag ber om ursäkt sir, ett tekniskt hinder uppstod: {e}"
            log_event("fel", error=str(e))

        self._remember(text if text is not None else "[röstmeddelande]", reply)
        log_event("svar", agents=agents or ["Bengan"], pending=[p["description"] for p in pending])
        return {"reply": reply, "agents": agents or ["Bengan"], "pending": pending, "open_view": open_view,
                "steps": steps}

    def resolve(self, action_id: str, approve: bool) -> str:
        """Godkänner eller avbryter en väntande åtgärd och returnerar resultatet."""
        action = self.pending.pop(action_id, None)
        if action is None:
            return "Den åtgärden finns inte längre, sir."
        if not approve:
            log_event("avbruten", tool=action["tool"], args=action["args"])
            result = f"Avbrutet: {action['description']}."
        else:
            result = self._execute_tool(action["tool"], action["args"])
            log_event("godkänd", tool=action["tool"], args=action["args"], result=result)
        self._remember(f"[{'Godkände' if approve else 'Avbröt'}: {action['description']}]", result)
        return result

    def handle_text(self, text: str) -> str:
        """Bara svaret, för enkla anrop."""
        return self.chat(text=text)["reply"]

    def handle_audio(self, audio_bytes: bytes) -> str:
        """Bara svaret, för enkla anrop."""
        return self.chat(audio=audio_bytes)["reply"]
