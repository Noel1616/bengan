"""
skills/finance/dashboard_generator.py - Genererar ett snyggt och interaktivt Bengan-dashboard.
Inkluderar snabbkategorisering direkt i webbläsaren, Chart.js och realtidsdiagram.

Sidan byggs i minnet varje gång den öppnas och sparas aldrig som fil, eftersom
den innehåller köpen okrypterat (avsnittet Bankkoppling i CLAUDE.md).
"""

import json
from skills.finance.savings_optimizer import analyze_finances
from skills.finance.suggester import add_suggestions
from skills.finance.forecast import build_forecast
from skills.finance.categorizer import category_choices, SWISH_SHARED, OWN_TRANSFER, INCOME

ECONOMY_URL = "http://localhost:8080/ekonomi"

def dashboard_data() -> dict:
    """Allt ekonomisidan visar: analysen, AI-förslag på okända butiker, prognos och budget."""
    from skills.finance import budget
    data = analyze_finances(recent_window_days=90)
    if data:
        add_suggestions(data["unknown_merchants"])
        data["forecast"] = build_forecast()
        data["budget"] = budget.load_status()
        from skills.finance import savings_plan
        data["savings_plan"] = savings_plan.load_plan()
        from skills.finance import review
        from skills.finance.categorizer import categorize_all
        from skills.finance.transactions import load_transactions
        data["large_unknowns"] = review.large_unknowns(categorize_all(load_transactions()),
                                                       review.load_skipped_purchases())
    return data


def build_dashboard_html() -> str:
    """Sammanställer analysdata och bygger ekonomisidan som text (sparas aldrig)."""
    data = dashboard_data()
    # "</" escapas så att en butikstext från banken aldrig kan avsluta <script>-taggen
    json_data = json.dumps(data).replace("</", "<\\/")

    def options(ids: list[str]) -> str:
        return json.dumps([{"id": c, "label": c[:1].upper() + c[1:]} for c in ids], ensure_ascii=False)

    choices = category_choices()
    category_options = options(choices)
    # Swish-kontakter: standard först, sedan utgiftskategorierna och inkomst (t.ex. familj)
    swish_options = options([SWISH_SHARED] + [c for c in choices if c not in (SWISH_SHARED, OWN_TRANSFER)] + [INCOME])

    html_content = f"""<!DOCTYPE html>
<html lang="sv" class="dark">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no, viewport-fit=cover">
    <style>html {{ touch-action: manipulation; }}</style><script>document.addEventListener('gesturestart', e => e.preventDefault());</script>   <!-- ingen zoom i mobilappen (nyp eller dubbeltryck) -->
    <title>Bengan Financial Intelligence</title>
    <!-- Tailwind CSS CDN -->
    <script src="https://cdn.tailwindcss.com"></script>
    <!-- Chart.js CDN -->
    <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
    <script>
        // Ljus design: färgnamnen i sidan (gray, cyan, ...) pekar på Bengans beige och tegelröda färger.
        // Gray är vänd: låga nummer är mörk text, höga nummer är ljusa bakgrunder.
        tailwind.config = {{
            theme: {{
                extend: {{
                    colors: {{
                        white: '#2A2420',
                        gray: {{
                            100: '#2A2420', 200: '#3A322C', 300: '#5A4F45', 400: '#786C60', 500: '#8C8073',
                            600: '#A89C8E', 700: '#D3C7B6', 800: '#E4DCCF', 900: '#F3EEE6', 950: '#FFFFFF',
                        }},
                        cyan: {{
                            200: '#9E4527', 300: '#9E4527', 400: '#B5532F', 500: '#C96442',
                            800: '#E8C3B2', 950: '#FBEDE6',
                        }},
                        emerald: {{ 300: '#4F7255', 400: '#4F7255', 500: '#5E7D63', 700: '#A9C0A4', 800: '#C9D8C5', 950: '#EEF3EB' }},
                        amber: {{ 300: '#9A6B1F', 400: '#9A6B1F', 500: '#B7832F', 600: '#C99A4A', 950: '#FBF3E2' }},
                        rose: {{ 300: '#A33A3A', 400: '#A33A3A', 500: '#C04848', 950: '#FBEAEA' }},
                        purple: {{ 300: '#6A4C85', 400: '#6F4F8C', 500: '#7E5E9A', 950: '#F1ECF5' }},
                    }}
                }}
            }}
        }}
    </script>
    <style>
        /* Apple-stil (reglerna i .claude/skills/apple-design), samma som resten av appen.
           Inga typsnitt hämtas utifrån: Apples egna (SF och New York) finns redan i datorn och mobilen. */
        :root {{
            --spring: linear(0, 0.057, 0.174, 0.312, 0.444, 0.559, 0.658, 0.738, 0.800, 0.850, 0.888, 0.916, 0.938,
                             0.954, 0.966, 0.975, 0.982, 0.987, 0.991, 0.993, 0.995, 0.996, 0.997, 0.998, 1);
            --depth: inset 0 1px 0 rgba(255,255,255,.95), 0 1px 2px rgba(60,40,20,.05), 0 12px 28px -14px rgba(60,40,20,.22);
        }}
        body {{
            font-family: -apple-system, BlinkMacSystemFont, system-ui, sans-serif;
            background-color: #FBF8F2;
            color: #2A2420;
            line-height: 1.45;
            font-variant-numeric: tabular-nums;   /* siffror som står still i kolumnerna */
            -webkit-font-smoothing: antialiased;
            padding-left: max(1rem, env(safe-area-inset-left));
            padding-right: max(1rem, env(safe-area-inset-right));
        }}
        /* Siffror i SF med jämn bredd i stället för ett monotypsnitt */
        .font-mono {{ font-family: -apple-system, BlinkMacSystemFont, system-ui, sans-serif !important; font-variant-numeric: tabular-nums; }}
        h1 {{ font-family: ui-serif, "New York", "Iowan Old Style", Georgia, serif; font-weight: 600 !important; letter-spacing: -0.022em; }}
        h2, h3 {{ letter-spacing: -0.012em; }}
        .text-2xl {{ letter-spacing: -0.02em; }}
        .uppercase {{ letter-spacing: .05em; }}

        /* Kort: mjuka hörn, ljus överkant och djup; större kort har djupare skugga */
        .glass-card {{
            background: linear-gradient(180deg, rgba(255,255,255,.98), rgba(252,249,244,.96));
            border: 1px solid #E4DCCF;
            border-radius: 18px !important;
            box-shadow: var(--depth);
        }}
        main > .glass-card {{ box-shadow: var(--depth), 0 24px 40px -28px rgba(60,40,20,.28); }}
        .glow {{ box-shadow: var(--depth), 0 0 0 3px #F4E1D7; }}

        /* Knappar svarar när de trycks ner och fjädrar tillbaka */
        button, select, input {{ -webkit-tap-highlight-color: transparent; }}
        button {{ transition: transform .5s var(--spring), background-color .15s, color .15s, border-color .15s, opacity .15s !important; }}
        button:active:not(:disabled) {{ transform: scale(.96); transition-duration: 80ms !important; }}
        button.rounded, select, input {{ border-radius: 9px !important; }}
        select, input[type=text], input[type=number], input[type=date] {{ font-size: max(16px, 1em); }}   /* annars zoomar Safari */

        /* Dag/Vecka/Månad som Apples segmentkontroll: den valda är vit med skugga */
        .report-tab.bg-cyan-500 {{ background: #FFFFFF !important; color: #2A2420 !important;
                                  box-shadow: 0 1px 3px rgba(60,40,20,.2), 0 0 0 .5px rgba(60,40,20,.1); }}

        /* Klistrade tabellrubriker: glas med mjuk övergång i stället för en hård linje */
        thead.sticky {{ background: rgba(255,253,249,.78) !important;
                        -webkit-backdrop-filter: blur(20px) saturate(170%); backdrop-filter: blur(20px) saturate(170%); }}

        /* Mobilen: breda tabeller rullar i sidled inne i kortet, inte hela sidan */
        @media (max-width: 640px) {{
            body {{ padding-top: max(1rem, env(safe-area-inset-top)); }}
            .glass-card {{ overflow-x: auto; -webkit-overflow-scrolling: touch; }}
            .glass-card table {{ min-width: 30rem; }}
            .glass-card div.flex {{ flex-wrap: wrap; }}   /* knappar och val radbryts i stället för att hamna utanför */
            h1 {{ font-size: 1.6rem !important; }}
        }}
        @media (prefers-reduced-motion: reduce) {{
            button:active:not(:disabled) {{ transform: none; opacity: .7; }}
            *, *::before, *::after {{ transition-duration: 0s !important; scroll-behavior: auto !important; }}
        }}
        @media (prefers-reduced-transparency: reduce) {{
            thead.sticky {{ background: #FFFDF9 !important; -webkit-backdrop-filter: none; backdrop-filter: none; }}
        }}
        @media (prefers-contrast: more) {{
            .glass-card {{ border-color: #6E6358; }}
            .text-gray-400, .text-gray-500 {{ color: #4F453C !important; }}
        }}
    </style>
</head>
<body class="min-h-screen p-4 md:p-8">

    <!-- Header -->
    <header class="max-w-7xl mx-auto mb-8 flex flex-col md:flex-row md:items-center justify-between gap-4 border-b border-gray-800 pb-6">
        <div>
            <div class="flex items-center gap-3">
                <span class="inline-block w-3 h-3 rounded-full bg-cyan-400 shadow-[0_0_0_4px_#F4E1D7]"></span>
                <h1 class="text-2xl md:text-3xl font-bold tracking-tight text-white flex items-center gap-2">
                    Bengan <span class="text-xs uppercase px-2.5 py-0.5 rounded-full bg-cyan-950 text-cyan-400 border border-cyan-800 font-mono">Ekonomisk Intelligens</span>
                </h1>
            </div>
            <p class="text-gray-400 text-sm mt-1">
                Fokuserad på <span class="text-cyan-300 font-semibold">senaste 3 månadernas</span> rullande snitt • Jämfört med 15 månaders historik
            </p>
        </div>
        <div class="flex items-center gap-4 text-xs font-mono text-gray-400">
            <div class="bg-gray-900 border border-gray-800 px-3 py-1.5 rounded-lg">
                Transaktioner: <span class="text-white font-bold" id="tx-count">-</span>
            </div>
            <div class="bg-gray-900 border border-gray-800 px-3 py-1.5 rounded-lg">
                Status: <span class="text-emerald-400 font-bold">100% Privat (Lokal)</span>
            </div>
        </div>
    </header>

    <main class="max-w-7xl mx-auto space-y-8">

        <!-- Rapporter: dag, vecka, månad (skills/finance/reports.py) -->
        <div class="glass-card rounded-2xl p-6">
            <div class="flex flex-col md:flex-row md:items-center justify-between gap-4 mb-4 border-b border-gray-800 pb-3">
                <div>
                    <h2 class="text-lg font-semibold text-white flex items-center gap-2"><span>🗓️</span> Rapport</h2>
                    <p class="text-xs text-gray-400 mt-1" id="report-note">Utgifter per kategori jämfört med ditt vanliga (snittet de 90 dagarna före).</p>
                </div>
                <div class="flex items-center gap-2 text-xs">
                    <button data-kind="dag" onclick="loadReport('dag', 0)" class="report-tab px-3 py-1.5 rounded bg-gray-800 text-gray-200 font-bold">Dag</button>
                    <button data-kind="vecka" onclick="loadReport('vecka', 0)" class="report-tab px-3 py-1.5 rounded bg-gray-800 text-gray-200 font-bold">Vecka</button>
                    <button data-kind="manad" onclick="loadReport('manad', 0)" class="report-tab px-3 py-1.5 rounded bg-gray-800 text-gray-200 font-bold">Månad</button>
                    <span class="w-3"></span>
                    <button onclick="stepReport(1)" class="px-2 py-1.5 rounded bg-gray-800 text-gray-200" title="Tidigare">←</button>
                    <span id="report-label" class="text-gray-200 font-mono min-w-[11rem] text-center"></span>
                    <button onclick="stepReport(-1)" class="px-2 py-1.5 rounded bg-gray-800 text-gray-200" title="Senare">→</button>
                </div>
            </div>
            <div class="grid grid-cols-1 sm:grid-cols-3 gap-4 mb-4 text-sm font-mono">
                <div>Ut <div id="report-out" class="text-2xl font-bold text-amber-400"></div><div id="report-usual" class="text-xs text-gray-400"></div></div>
                <div>In <div id="report-in" class="text-2xl font-bold text-emerald-400"></div><div id="report-in-note" class="text-xs text-gray-400"></div></div>
                <div>Köp <div id="report-count" class="text-2xl font-bold text-gray-200"></div></div>
            </div>
            <table class="w-full text-left text-sm font-mono">
                <thead>
                    <tr class="text-xs uppercase text-gray-400 border-b border-gray-800">
                        <th class="pb-2">Kategori</th>
                        <th class="pb-2 text-right">Belopp</th>
                        <th class="pb-2 text-right">Vanligt</th>
                        <th class="pb-2 text-right">Skillnad</th>
                    </tr>
                </thead>
                <tbody id="report-body" class="divide-y divide-gray-800/40"></tbody>
            </table>
        </div>

        <!-- Sparplan (skills/finance/savings_plan.py) -->
        <div class="glass-card rounded-2xl p-6 border-emerald-500/30">
            <div class="flex flex-col md:flex-row md:items-start justify-between gap-2 mb-4 border-b border-gray-800 pb-3">
                <div>
                    <h2 class="text-lg font-semibold text-white">Sparplan</h2>
                    <p class="text-xs text-gray-400 mt-1" id="sp-intro"></p>
                </div>
                <div class="text-right font-mono shrink-0">
                    <div id="sp-total" class="text-2xl font-bold text-emerald-400"></div>
                    <div id="sp-total-note" class="text-xs text-gray-400"></div>
                </div>
            </div>
            <div id="sp-goals" class="space-y-3"></div>
            <div id="sp-suggestions" class="space-y-3"></div>
            <div id="sp-hidden" class="mt-3 text-xs"></div>
        </div>

        <!-- Månadsbudget (skills/finance/budget.py) -->
        <div class="glass-card rounded-2xl p-6">
            <div class="flex flex-col md:flex-row md:items-start justify-between gap-2 mb-4 border-b border-gray-800 pb-3">
                <div>
                    <h2 class="text-lg font-semibold text-white" id="budget-title">Budget</h2>
                    <p class="text-xs text-gray-400 mt-1">Strecket visar var du borde vara så här långt in i månaden. Resor räknas inte här, de har egen budget under Resor. Köp syns först när de bokförts (1–3 dagar).</p>
                </div>
                <button id="budget-edit-btn" onclick="toggleBudgetEdit()" class="text-xs bg-gray-800 hover:bg-gray-700 text-gray-200 px-3 py-1.5 rounded shrink-0">Ändra budget</button>
            </div>
            <div class="grid grid-cols-1 sm:grid-cols-3 gap-4 mb-4 font-mono">
                <div>Lagt <div id="budget-spent" class="text-2xl font-bold text-amber-400"></div><div id="budget-pace" class="text-xs text-gray-400"></div></div>
                <div>Kvar <div id="budget-left" class="text-2xl font-bold text-white"></div><div id="budget-days" class="text-xs text-gray-400"></div></div>
                <div>Om du håller budgeten <div id="budget-surplus" class="text-2xl font-bold"></div><div id="budget-income" class="text-xs text-gray-400"></div></div>
            </div>
            <div id="budget-lines" class="space-y-3"></div>
            <div id="budget-edit" class="hidden mt-4 pt-3 border-t border-gray-800"></div>
        </div>

        <!-- Top KPI Grid -->
        <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            <!-- Inkomst -->
            <div class="glass-card rounded-2xl p-5 hover:border-cyan-500/30 transition duration-300">
                <div class="text-xs uppercase tracking-wider font-mono text-gray-400 mb-1">Inkomst (Senaste 3 mån)</div>
                <div class="text-2xl font-bold text-white font-mono" id="kpi-income">-</div>
                <div class="text-xs text-gray-500 mt-2" id="kpi-income-hist">Helårssnitt: -</div>
            </div>

            <!-- Utgifter -->
            <div class="glass-card rounded-2xl p-5 hover:border-cyan-500/30 transition duration-300">
                <div class="text-xs uppercase tracking-wider font-mono text-gray-400 mb-1">Utgifter (Senaste 3 mån)</div>
                <div class="text-2xl font-bold text-white font-mono" id="kpi-expense">-</div>
                <div class="text-xs text-gray-500 mt-2" id="kpi-expense-hist">Helårssnitt: -</div>
            </div>

            <!-- Kassaflöde Netto -->
            <div class="glass-card rounded-2xl p-5 hover:border-cyan-500/30 transition duration-300">
                <div class="text-xs uppercase tracking-wider font-mono text-gray-400 mb-1">Netto Kassaflöde</div>
                <div class="text-2xl font-bold font-mono" id="kpi-net">-</div>
                <div class="text-xs text-gray-400 mt-2 flex items-center gap-1" id="kpi-net-status">
                    <span>Månadssaldo</span>
                </div>
            </div>

            <!-- Budgeten denna månad -->
            <div class="glass-card rounded-2xl p-5 border-cyan-500/40 glow transition duration-300 relative overflow-hidden">
                <div class="absolute -right-4 -bottom-4 w-20 h-20 bg-cyan-500/10 rounded-full blur-xl"></div>
                <div class="text-xs uppercase tracking-wider font-mono text-cyan-400 mb-1 font-semibold">Kvar av budgeten</div>
                <div class="text-2xl font-bold text-cyan-300 font-mono" id="kpi-budget-left">-</div>
                <div class="text-xs text-cyan-400/80 mt-2" id="kpi-budget-note">-</div>
            </div>
        </div>

        <!-- Nu och framåt -->
        <div class="glass-card rounded-2xl p-6">
            <div class="flex flex-col md:flex-row md:items-end justify-between gap-2 mb-4 border-b border-gray-800 pb-3">
                <h2 class="text-lg font-semibold text-white flex items-center gap-2"><span>🔮</span> Nu och framåt</h2>
                <p id="fc-asof" class="text-xs text-gray-400"></p>
            </div>

            <div class="grid grid-cols-2 lg:grid-cols-4 gap-4 mb-6">
                <div class="bg-gray-900/80 border border-gray-800 p-4 rounded-xl">
                    <div class="text-xs uppercase text-gray-400 font-mono">Kvar denna månad</div>
                    <div id="fc-left" class="text-2xl font-bold font-mono mt-1"></div>
                    <div id="fc-perday" class="text-xs text-gray-500 mt-1"></div>
                </div>
                <div class="bg-gray-900/80 border border-gray-800 p-4 rounded-xl">
                    <div class="text-xs uppercase text-gray-400 font-mono">Känt saldo</div>
                    <div id="fc-balance" class="text-2xl font-bold font-mono mt-1 text-white"></div>
                    <div id="fc-balance-note" class="text-xs text-gray-500 mt-1"></div>
                </div>
                <div class="bg-gray-900/80 border border-gray-800 p-4 rounded-xl">
                    <div class="text-xs uppercase text-gray-400 font-mono">Vanlig månad</div>
                    <div id="fc-typical" class="text-2xl font-bold font-mono mt-1 text-white"></div>
                    <div id="fc-typical-note" class="text-xs text-gray-500 mt-1"></div>
                </div>
                <div id="fc-summer-card" class="bg-gray-900/80 border p-4 rounded-xl">
                    <div id="fc-summer-title" class="text-xs uppercase text-gray-400 font-mono"></div>
                    <div id="fc-summer" class="text-2xl font-bold font-mono mt-1"></div>
                    <div id="fc-summer-note" class="text-xs text-gray-500 mt-1"></div>
                </div>
            </div>

            <div class="grid grid-cols-1 lg:grid-cols-2 gap-6">
                <div>
                    <h3 class="text-sm font-semibold text-gray-200 mb-2">Månaden hittills</h3>
                    <table class="w-full text-left text-sm font-mono">
                        <thead><tr class="text-xs uppercase text-gray-400 border-b border-gray-800">
                            <th class="pb-2">Kategori</th><th class="pb-2 text-right">Hittills</th><th class="pb-2 text-right">Vanlig månad</th>
                        </tr></thead>
                        <tbody id="fc-month-body" class="divide-y divide-gray-800/40"></tbody>
                    </table>
                </div>
                <div>
                    <h3 class="text-sm font-semibold text-gray-200 mb-2">Prognos per månad</h3>
                    <div class="overflow-x-auto">
                        <table class="w-full text-left text-sm font-mono">
                            <thead><tr class="text-xs uppercase text-gray-400 border-b border-gray-800">
                                <th class="pb-2">Månad</th><th class="pb-2 text-right">In</th><th class="pb-2 text-right">Ut</th>
                                <th class="pb-2 text-right">Netto</th><th class="pb-2 text-right">Saldo</th>
                            </tr></thead>
                            <tbody id="fc-forecast-body" class="divide-y divide-gray-800/40"></tbody>
                        </table>
                    </div>
                    <p class="text-xs text-gray-500 mt-2">Ut = fasta + rörliga (vanlig månad) + planerade utgifter. Saldo räknas från känt saldo idag.</p>
                </div>
            </div>

            <div class="grid grid-cols-1 lg:grid-cols-2 gap-6 mt-6 pt-4 border-t border-gray-800">
                <div>
                    <h3 class="text-sm font-semibold text-gray-200 mb-1">Saldon på andra konton</h3>
                    <p class="text-xs text-gray-500 mb-2">Uppdatera ungefär en gång i månaden. Sparas bara på din dator.</p>
                    <div id="fc-balances" class="space-y-2"></div>
                    <div class="flex gap-2 mt-2">
                        <input id="fc-new-account" maxlength="40" placeholder="Nytt konto" class="bg-gray-900 text-xs text-gray-200 border border-gray-700 rounded px-2 py-1 w-36 font-sans">
                        <input id="fc-new-account-amount" type="number" placeholder="kr" class="bg-gray-900 text-xs text-gray-200 border border-gray-700 rounded px-2 py-1 w-28 font-mono">
                        <button onclick="saveBalance(document.getElementById('fc-new-account').value, 'fc-new-account-amount')" class="bg-cyan-500 hover:bg-cyan-400 text-gray-950 font-bold px-3 py-1 rounded text-xs">Lägg till</button>
                    </div>
                </div>
                <div>
                    <h3 class="text-sm font-semibold text-gray-200 mb-1">Planerade utgifter</h3>
                    <p class="text-xs text-gray-500 mb-2">T.ex. resor – de räknas inte in i "vanlig månad" eftersom de svänger för mycket.</p>
                    <div id="fc-planned" class="space-y-1"></div>
                    <div class="flex flex-wrap gap-2 mt-2">
                        <input id="fc-plan-month" type="month" class="bg-gray-900 text-xs text-gray-200 border border-gray-700 rounded px-2 py-1 font-mono">
                        <input id="fc-plan-name" maxlength="40" placeholder="Vad" class="bg-gray-900 text-xs text-gray-200 border border-gray-700 rounded px-2 py-1 w-32 font-sans">
                        <input id="fc-plan-amount" type="number" placeholder="kr" class="bg-gray-900 text-xs text-gray-200 border border-gray-700 rounded px-2 py-1 w-24 font-mono">
                        <button onclick="addPlanned()" class="bg-cyan-500 hover:bg-cyan-400 text-gray-950 font-bold px-3 py-1 rounded text-xs">Lägg till</button>
                    </div>
                </div>
            </div>
        </div>

        <!-- Resor: budget, sparbehov och vad de kostade -->
        <div class="glass-card rounded-2xl p-6">
            <div class="flex flex-col md:flex-row md:items-center justify-between gap-2 mb-4 border-b border-gray-800 pb-3">
                <div>
                    <h2 class="text-lg font-semibold text-white">Resor</h2>
                    <p class="text-xs text-gray-400">Köpen mellan datumen räknas som resan (utom hyra och prenumerationer). Det som är kvar av budgeten ligger i prognosen.</p>
                </div>
            </div>
            <div id="trip-list" class="space-y-3"></div>
            <div id="trip-suggestions" class="mt-4"></div>
            <div class="flex flex-wrap items-center gap-2 mt-4 pt-3 border-t border-gray-800">
                <input id="trip-name" maxlength="40" placeholder="Vart" class="bg-gray-900 text-xs text-gray-200 border border-gray-700 rounded px-2 py-1 w-36 font-sans">
                <input id="trip-start" type="date" class="bg-gray-900 text-xs text-gray-200 border border-gray-700 rounded px-2 py-1 font-mono">
                <span class="text-xs text-gray-500">till</span>
                <input id="trip-end" type="date" class="bg-gray-900 text-xs text-gray-200 border border-gray-700 rounded px-2 py-1 font-mono">
                <input id="trip-budget" type="number" placeholder="Budget (valfri)" class="bg-gray-900 text-xs text-gray-200 border border-gray-700 rounded px-2 py-1 w-28 font-mono">
                <button id="trip-save" onclick="saveTrip()" class="bg-cyan-500 hover:bg-cyan-400 text-gray-950 font-bold px-3 py-1 rounded text-xs">Lägg till resa</button>
                <button id="trip-cancel" onclick="resetTripForm()" class="hidden text-xs text-gray-400 hover:text-gray-200">Avbryt</button>
            </div>
        </div>

        <!-- Interactive Categorization Card (DIRECT FROM UI!) -->
        <div class="glass-card rounded-2xl p-6 border-amber-500/30">
            <div class="flex flex-col md:flex-row md:items-center justify-between gap-4 mb-4 border-b border-gray-800 pb-3">
                <div>
                    <h2 class="text-lg font-semibold text-white flex items-center gap-2">
                        <span>⚡</span> Genomgång av okända köp
                    </h2>
                    <p class="text-xs text-gray-400 mt-1">
                        <span id="review-summary"></span>
                        Välj kategori en gång per butik – det blir en regel för alla köp där, även framtida.
                        <span class="text-purple-300">AI-förslag</span> (bara butiksnamnet skickas) är förvalda men sparas inte förrän du klickar.
                        <strong>Hoppa över</strong> döljer butiken för gott utan regel. <strong>Klar för i dag</strong> döljer allt som är kvar – sedan visas bara köp från dagarna efter.
                    </p>
                </div>
                <div class="flex gap-2 shrink-0">
                    <button id="approve-all" onclick="approveAllSuggestions()" class="bg-purple-500 hover:bg-purple-400 text-gray-950 font-bold px-3 py-1.5 rounded text-xs transition duration-200 hidden">
                        Godkänn alla AI-förslag
                    </button>
                    <button onclick="reviewSeen()" class="bg-gray-800 hover:bg-gray-700 text-gray-200 font-bold px-3 py-1.5 rounded text-xs transition duration-200">
                        Klar för i dag
                    </button>
                </div>
                <div id="save-status" class="text-xs font-mono px-3 py-1.5 rounded-lg bg-emerald-950 text-emerald-400 border border-emerald-800 hidden animate-fade">
                    ✓ Sparat och omräknat!
                </div>
            </div>

            <div class="overflow-x-auto max-h-[32rem] overflow-y-auto">
                <table class="w-full text-left text-sm font-mono">
                    <thead class="sticky top-0 bg-gray-900/90 backdrop-blur z-10">
                        <tr class="text-xs uppercase text-gray-400 border-b border-gray-800">
                            <th class="pb-2">Okänd Handlare / Text</th>
                            <th class="pb-2 text-right">Totalt</th>
                            <th class="pb-2 text-right">Antal</th>
                            <th class="pb-2 text-right">Senast</th>
                            <th class="pb-2 pl-6">Välj Kategori</th>
                            <th class="pb-2 text-right">Åtgärd</th>
                        </tr>
                    </thead>
                    <tbody id="unknown-table-body" class="divide-y divide-gray-800/40">
                        <!-- Populated via JS -->
                    </tbody>
                </table>
            </div>
            <div class="mt-6 pt-4 border-t border-gray-800">
                <h3 class="text-sm font-semibold text-gray-200">Stora okända köp</h3>
                <p class="text-xs text-gray-500 mb-2">Enskilda köp över 500 kr sedan augusti 2025 som inte har någon kategori. Välj kategori eller en resa – det gäller bara det köpet.</p>
                <div id="large-unknowns" class="text-xs"></div>
            </div>
        </div>

        <!-- Swish-kontakter -->
        <div class="glass-card rounded-2xl p-6">
            <div class="flex flex-col md:flex-row md:items-center justify-between gap-4 mb-4 border-b border-gray-800 pb-3">
                <div>
                    <h2 class="text-lg font-semibold text-white flex items-center gap-2">
                        <span>💸</span> Swish-kontakter
                    </h2>
                    <p class="text-xs text-gray-400 mt-1">
                        Swish med privatpersoner hamnar i <strong>Swish & delat</strong>. Pengar du får tillbaka minskar utgifterna i stället för att räknas som inkomst.
                        Ge numren ett namn och, om du vill, en egen kategori. Sparas bara på din dator.
                    </p>
                </div>
            </div>
            <div class="overflow-x-auto max-h-72 overflow-y-auto">
                <table class="w-full text-left text-sm font-mono">
                    <thead class="sticky top-0 bg-gray-900/90 backdrop-blur z-10">
                        <tr class="text-xs uppercase text-gray-400 border-b border-gray-800">
                            <th class="pb-2">Nummer</th>
                            <th class="pb-2 pl-4">Namn</th>
                            <th class="pb-2 text-right">Antal</th>
                            <th class="pb-2 text-right">Fått</th>
                            <th class="pb-2 text-right">Skickat</th>
                            <th class="pb-2 pl-6">Kategori</th>
                            <th class="pb-2 text-right">Åtgärd</th>
                        </tr>
                    </thead>
                    <tbody id="swish-table-body" class="divide-y divide-gray-800/40">
                        <!-- Populated via JS -->
                    </tbody>
                </table>
            </div>
        </div>

        <!-- Charts Row -->
        <div class="grid grid-cols-1 lg:grid-cols-3 gap-6">
            <!-- Timeline Chart (2 cols) -->
            <div class="glass-card rounded-2xl p-6 lg:col-span-2">
                <div class="flex items-center justify-between mb-4">
                    <h2 class="text-lg font-semibold text-white flex items-center gap-2">
                        <span>📈</span> Kassaflöde över tid (15 månader)
                    </h2>
                    <span class="text-xs text-gray-400 font-mono">Inkomst vs Utgifter</span>
                </div>
                <div class="h-72">
                    <canvas id="timelineChart"></canvas>
                </div>
            </div>

            <!-- Category Donut Chart (1 col) -->
            <div class="glass-card rounded-2xl p-6">
                <div class="flex items-center justify-between mb-4">
                    <h2 class="text-lg font-semibold text-white flex items-center gap-2">
                        <span>🍩</span> Utgiftsfördelning (Senaste 3 mån)
                    </h2>
                </div>
                <div class="h-72 flex items-center justify-center">
                    <canvas id="categoryDonutChart"></canvas>
                </div>
            </div>
        </div>

        <!-- Categories Table & Micro-leaks Row -->
        <div class="grid grid-cols-1 lg:grid-cols-3 gap-6">

            <!-- Category Table (2 cols) -->
            <div class="glass-card rounded-2xl p-6 lg:col-span-2">
                <div class="flex items-center justify-between mb-4 border-b border-gray-800 pb-3">
                    <h2 class="text-lg font-semibold text-white flex items-center gap-2">
                        <span>📂</span> Alla Utgiftskategorier
                    </h2>
                    <span class="text-xs text-gray-400 font-mono">Senaste 3 mån vs Helår</span>
                </div>
                <div class="overflow-x-auto">
                    <table class="w-full text-left text-sm">
                        <thead>
                            <tr class="text-xs font-mono uppercase text-gray-400 border-b border-gray-800">
                                <th class="pb-3">Kategori</th>
                                <th class="pb-3 text-right">Senaste 3 mån</th>
                                <th class="pb-3 text-right">Helårssnitt</th>
                                <th class="pb-3 text-right">Andel</th>
                                <th class="pb-3 text-right">Trend vs Helår</th>
                            </tr>
                        </thead>
                        <tbody id="category-table-body" class="divide-y divide-gray-800/60 font-mono">
                            <!-- Populated via JS -->
                        </tbody>
                    </table>
                </div>
            </div>

            <!-- Identified Micro-leaks Card (1 col) -->
            <div class="glass-card rounded-2xl p-6 space-y-4">
                <div class="border-b border-gray-800 pb-3">
                    <h2 class="text-lg font-semibold text-white flex items-center gap-2">
                        <span>🔍</span> Identifierade Mikroläckor
                    </h2>
                    <p class="text-xs text-gray-400 mt-1">Återkommande småköp och vanor i närtid</p>
                </div>

                <div class="space-y-3 text-sm" id="leaks-container">
                    <!-- Populated via JS -->
                </div>
            </div>
        </div>

    </main>

    <!-- Footer -->
    <footer class="max-w-7xl mx-auto mt-12 text-center text-xs font-mono text-gray-600 border-t border-gray-900 pt-6">
        Bengan Core • All data lagrad lokalt i ~/jarvis/data/bank/ • Ingen molndelning
    </footer>

    <!-- Script för att mata in datan och rita diagram -->
    <script>
        let DATA = {json_data};
        // Byts ut mot serverns hemliga nyckel när sidan skickas ut (se interfaces/server.py)
        const JARVIS_TOKEN = '__JARVIS_TOKEN__';
        let timelineChart = null;
        let donutChart = null;

        // Kategorierna kommer från categories.json, så listan alltid stämmer med koden
        const CATEGORIES_OPTIONS = {category_options};
        const SWISH_OPTIONS = {swish_options};

        // Text från banken visas alltid som text, aldrig som HTML
        function escapeHtml(text) {{
            const div = document.createElement('div');
            div.innerText = text;
            return div.innerHTML;
        }}

        function updateFullUI(newData) {{
            DATA = newData;
            renderKPI();
            renderCategoryTable();
            renderLeaks();
            renderForecast();
            renderSavingsPlan();
            renderBudget();
            renderTrips();
            renderTripSuggestions();
            renderUnknowns();
            renderLargeUnknowns();
            renderSwish();
            renderCharts();
        }}

        function renderKPI() {{
            document.getElementById('tx-count').innerText = DATA.total_tx_count.toLocaleString() + ' st';
            document.getElementById('kpi-income').innerText = DATA.recent_kpi.income.toLocaleString() + ' kr';
            document.getElementById('kpi-income-hist').innerText = 'Helårssnitt: ' + DATA.hist_kpi.income.toLocaleString() + ' kr';

            document.getElementById('kpi-expense').innerText = DATA.recent_kpi.expense.toLocaleString() + ' kr';
            document.getElementById('kpi-expense-hist').innerText = 'Helårssnitt: ' + DATA.hist_kpi.expense.toLocaleString() + ' kr';

            const netEl = document.getElementById('kpi-net');
            const netVal = DATA.recent_kpi.net;
            netEl.innerText = (netVal >= 0 ? '+' : '') + netVal.toLocaleString() + ' kr';
            netEl.className = 'text-2xl font-bold font-mono ' + (netVal >= 0 ? 'text-emerald-400' : 'text-rose-400');

            if (DATA.budget) {{
                document.getElementById('kpi-budget-left').innerText = DATA.budget.left.toLocaleString('sv-SE') + ' kr';
                document.getElementById('kpi-budget-note').innerText = DATA.budget.days_left + ' dagar kvar av månaden';
            }}
        }}

        function renderCategoryTable() {{
            const tbody = document.getElementById('category-table-body');
            tbody.innerHTML = '';
            DATA.categories.forEach(c => {{
                const tr = document.createElement('tr');
                tr.className = 'hover:bg-gray-800/40 transition';
                const trendClass = c.trend_monthly_diff > 0 ? 'text-amber-400' : 'text-emerald-400';
                const trendPrefix = c.trend_monthly_diff > 0 ? '+' : '';

                tr.innerHTML = `
                    <td class="py-3 font-sans font-medium text-white flex items-center gap-2">
                        <span class="w-2 h-2 rounded-full ${{c.share_pct > 10 ? 'bg-cyan-400' : 'bg-gray-600'}}"></span>
                        ${{c.category}}
                    </td>
                    <td class="py-3 text-right text-gray-200">${{c.recent_monthly.toLocaleString()}} kr</td>
                    <td class="py-3 text-right text-gray-400">${{c.hist_monthly.toLocaleString()}} kr</td>
                    <td class="py-3 text-right text-cyan-300 font-semibold">${{c.share_pct.toFixed(1)}}%</td>
                    <td class="py-3 text-right ${{trendClass}} font-medium">${{trendPrefix}}${{c.trend_monthly_diff.toLocaleString()}} kr</td>
                `;
                tbody.appendChild(tr);
            }});
        }}

        function renderLeaks() {{
            const leaksContainer = document.getElementById('leaks-container');
            leaksContainer.innerHTML = '';
            for (const [key, leak] of Object.entries(DATA.leaks)) {{
                const div = document.createElement('div');
                div.className = 'bg-gray-900/80 border border-gray-800/80 p-3 rounded-xl flex items-center justify-between';
                const countInfo = leak.recent_monthly_count > 0 ? `<div class="text-xs text-gray-500 font-mono">${{leak.recent_monthly_count}} köp/mån</div>` : '';
                div.innerHTML = `
                    <div>
                        <div class="text-white font-medium text-xs">${{leak.name}}</div>
                        ${{countInfo}}
                    </div>
                    <div class="text-right font-mono">
                        <div class="text-amber-400 font-bold text-sm">${{leak.recent_monthly_cost.toLocaleString()}} kr</div>
                        <div class="text-xs text-gray-500">Helår: ${{leak.hist_monthly_cost.toLocaleString()}} kr</div>
                    </div>
                `;
                leaksContainer.appendChild(div);
            }}
        }}

        function renderUnknowns() {{
            const tbody = document.getElementById('unknown-table-body');
            tbody.innerHTML = '';
            const unknowns = DATA.unknown_merchants || [];
            const hasSuggestions = unknowns.some(m => m.suggestion);
            document.getElementById('approve-all').classList.toggle('hidden', !hasSuggestions);

            const purchases = unknowns.reduce((sum, m) => sum + m.count, 0);
            const since = DATA.review_seen ? `Okända köp efter ${{DATA.review_seen}}: ` : '';
            document.getElementById('review-summary').innerText = unknowns.length
                ? `${{since}}${{unknowns.length}} butiker (${{purchases}} köp).`
                : '';

            if (unknowns.length === 0) {{
                const empty = DATA.review_seen
                    ? `Inga nya okända köp efter ${{DATA.review_seen}}. 🎉`
                    : 'Inga okända köp kvar! 🎉';
                tbody.innerHTML = `<tr><td colspan="6" class="py-4 text-center text-gray-500">${{empty}}</td></tr>`;
                return;
            }}

            unknowns.forEach((m, idx) => {{
                const tr = document.createElement('tr');
                tr.className = 'hover:bg-gray-800/30 transition';

                // Utan förslag är inget förvalt, så att ett snabbt klick inte sparar fel kategori
                let optionsHtml = '<option value="">– Välj kategori –</option>';
                CATEGORIES_OPTIONS.forEach(opt => {{
                    const selected = opt.id === m.suggestion ? ' selected' : '';
                    optionsHtml += `<option value="${{opt.id}}"${{selected}}>${{opt.label}}</option>`;
                }});
                const badge = m.suggestion
                    ? '<span class="ml-2 text-[10px] uppercase text-purple-300 border border-purple-500/40 rounded px-1">AI-förslag</span>'
                    : '';

                tr.innerHTML = `
                    <td class="py-2.5 text-white font-medium">${{escapeHtml(m.merchant)}}${{badge}}</td>
                    <td class="py-2.5 text-right text-amber-400 font-bold">${{m.total_amt.toLocaleString()}} kr</td>
                    <td class="py-2.5 text-right text-gray-400">${{m.count}} st</td>
                    <td class="py-2.5 text-right text-gray-400">${{m.latest}}</td>
                    <td class="py-2.5 pl-6">
                        <select id="sel-${{idx}}" class="bg-gray-900 text-xs text-gray-200 border border-gray-700 rounded px-2.5 py-1 focus:border-cyan-500 outline-none w-full max-w-xs font-sans">
                            ${{optionsHtml}}
                        </select>
                    </td>
                    <td class="py-2.5 text-right whitespace-nowrap">
                        <button onclick="saveMerchant(${{idx}})" class="bg-cyan-500 hover:bg-cyan-400 text-gray-950 font-bold px-3 py-1 rounded text-xs transition duration-200">
                            Spara
                        </button>
                        <button onclick="skipMerchant(${{idx}})" class="ml-1 bg-gray-800 hover:bg-gray-700 text-gray-300 px-2 py-1 rounded text-xs transition duration-200">
                            Hoppa över
                        </button>
                    </td>
                `;
                tbody.appendChild(tr);
            }});
        }}

        function saveMerchant(idx) {{
            const merchantName = DATA.unknown_merchants[idx].merchant;
            const chosenCategory = document.getElementById(`sel-${{idx}}`).value;
            if (!chosenCategory) {{
                alert('Välj en kategori först.');
                return;
            }}
            postRules([{{ merchant: merchantName, category: chosenCategory }}],
                      `✓ Sparat '${{merchantName}}' som '${{chosenCategory}}'!`);
        }}

        function skipMerchant(idx) {{
            const merchantName = DATA.unknown_merchants[idx].merchant;
            postReview('/api/review_skip', {{ merchant: merchantName }}, `Hoppade över '${{merchantName}}'.`);
        }}

        function reviewSeen() {{
            const left = (DATA.unknown_merchants || []).length;
            if (left && !confirm(`Dölja de ${{left}} butiker som är kvar? Köpen räknas fortfarande som okända i analysen, men listan visar bara köp från i morgon och framåt.`)) return;
            postReview('/api/review_seen', {{}}, '✓ Klar för i dag. Listan visar nu bara köp från i morgon och framåt.');
        }}

        function postReview(url, body, message) {{
            fetch(url, {{
                method: 'POST',
                headers: {{ 'Content-Type': 'application/json', 'X-Jarvis-Token': JARVIS_TOKEN }},
                body: JSON.stringify(body)
            }})
            .then(res => {{
                if (!res.ok) throw new Error("HTTP error " + res.status);
                return res.json();
            }})
            .then(res => {{
                const statusEl = document.getElementById('save-status');
                statusEl.innerText = message;
                statusEl.classList.remove('hidden');
                setTimeout(() => statusEl.classList.add('hidden'), 3500);
                if (res.data) updateFullUI(res.data);
            }})
            .catch(err => alert('Det gick inte att spara: ' + err.message));
        }}

        function approveAllSuggestions() {{
            // Tar det som står i varje rad med förslag, så att dina ändringar följer med
            const items = [];
            DATA.unknown_merchants.forEach((m, idx) => {{
                const category = document.getElementById(`sel-${{idx}}`).value;
                if (m.suggestion && category) {{
                    items.push({{ merchant: m.merchant, category: category }});
                }}
            }});
            if (items.length === 0) return;
            if (!confirm(`Spara ${{items.length}} regler?`)) return;
            postRules(items, `✓ Sparade ${{items.length}} regler!`);
        }}

        function postRules(items, message) {{
            fetch('/api/categorize_many', {{
                method: 'POST',
                headers: {{ 'Content-Type': 'application/json', 'X-Jarvis-Token': JARVIS_TOKEN }},
                body: JSON.stringify({{ items: items }})
            }})
            .then(res => {{
                if (!res.ok) throw new Error("HTTP error " + res.status);
                return res.json();
            }})
            .then(res => {{
                const statusEl = document.getElementById('save-status');
                statusEl.innerText = message;
                statusEl.classList.remove('hidden');
                setTimeout(() => statusEl.classList.add('hidden'), 3500);

                if (res.data) {{
                    updateFullUI(res.data);
                }}
            }})
            .catch(err => {{
                alert(`Tips: För att spara med 1 klick direkt i webbläsaren behöver du starta servern i terminalen:\n\n./venv/bin/python main.py --dashboard\n\n(Då körs servern på http://localhost:8080)`);
            }});
        }}

        const kr = x => Math.round(x).toLocaleString('sv-SE') + ' kr';
        const MONTH_NAMES = ['jan', 'feb', 'mar', 'apr', 'maj', 'jun', 'jul', 'aug', 'sep', 'okt', 'nov', 'dec'];
        const monthLabel = m => MONTH_NAMES[parseInt(m.slice(5)) - 1] + ' ' + m.slice(0, 4);

        function renderForecast() {{
            const f = DATA.forecast;
            if (!f || !f.this_month) return;
            const t = f.this_month;

            document.getElementById('fc-asof').innerText = `Enligt kontoutdraget till ${{f.as_of}} – ladda ner ett nytt för färskare siffror.`;

            const leftEl = document.getElementById('fc-left');
            leftEl.innerText = kr(t.left);
            leftEl.className = 'text-2xl font-bold font-mono mt-1 ' + (t.left >= 0 ? 'text-emerald-400' : 'text-rose-400');
            document.getElementById('fc-perday').innerText = t.left >= 0
                ? `≈ ${{kr(t.per_day)}} per dag i ${{t.days_left}} dagar`
                : `över utrymmet, ${{t.days_left}} dagar kvar`;

            document.getElementById('fc-balance').innerText = kr(f.balances.known_total);
            const manualCount = Object.keys(f.balances.manual).length;
            document.getElementById('fc-balance-note').innerText = manualCount
                ? `Lönekontot + ${{manualCount}} konto(n) du lagt in`
                : 'Bara lönekontot – lägg in CSN-konto och Avanza nedan';

            document.getElementById('fc-typical').innerText = kr(f.typical.fixed + f.typical.variable);
            document.getElementById('fc-typical-note').innerText = `Fast ${{kr(f.typical.fixed)}} + rörligt ${{kr(f.typical.variable)}}, utan resor`;

            const s = f.summer;
            const ok = s.shortfall <= 0;
            document.getElementById('fc-summer-card').className = 'bg-gray-900/80 border p-4 rounded-xl ' + (ok ? 'border-emerald-700' : 'border-amber-600');
            document.getElementById('fc-summer-title').innerText = `Sommaren ${{s.year}} (utan CSN)`;
            const sEl = document.getElementById('fc-summer');
            sEl.innerText = ok ? 'Klarar sig' : `Saknas ${{kr(s.shortfall)}}`;
            sEl.className = 'text-2xl font-bold font-mono mt-1 ' + (ok ? 'text-emerald-400' : 'text-amber-400');
            document.getElementById('fc-summer-note').innerText = ok
                ? `Behov ${{kr(s.need)}}, väntat saldo 1 juni ${{kr(s.at_june)}}`
                : `Behov ${{kr(s.need)}} – lägg undan ≈ ${{kr(s.per_month)}}/mån i ${{s.months_to_save}} mån`;

            const monthBody = document.getElementById('fc-month-body');
            monthBody.innerHTML = '';
            t.by_category.forEach(c => {{
                if (c.spent === 0 && c.typical === 0) return;
                const over = c.typical > 0 && c.spent > c.typical;
                const tr = document.createElement('tr');
                tr.innerHTML = `
                    <td class="py-1.5 text-gray-200 font-sans">${{escapeHtml(c.category)}}</td>
                    <td class="py-1.5 text-right ${{over ? 'text-amber-400' : 'text-gray-200'}}">${{kr(c.spent)}}</td>
                    <td class="py-1.5 text-right text-gray-500">${{kr(c.typical)}}</td>`;
                monthBody.appendChild(tr);
            }});

            const fcBody = document.getElementById('fc-forecast-body');
            fcBody.innerHTML = '';
            f.months.forEach(r => {{
                const out = r.fixed + r.variable + r.planned;
                const summer = ['06', '07', '08'].includes(r.month.slice(5));
                const tr = document.createElement('tr');
                tr.className = summer ? 'bg-amber-950/20' : '';
                tr.innerHTML = `
                    <td class="py-1.5 text-gray-200">${{monthLabel(r.month)}}</td>
                    <td class="py-1.5 text-right text-emerald-400">${{kr(r.income)}}</td>
                    <td class="py-1.5 text-right text-gray-300">${{kr(out)}}</td>
                    <td class="py-1.5 text-right ${{r.net >= 0 ? 'text-emerald-400' : 'text-rose-400'}}">${{kr(r.net)}}</td>
                    <td class="py-1.5 text-right ${{r.cumulative >= 0 ? 'text-gray-200' : 'text-rose-400'}}">${{kr(r.cumulative)}}</td>`;
                fcBody.appendChild(tr);
            }});

            // Saldon: lönekontot från kontoutdraget + de du lagt in själv
            const balEl = document.getElementById('fc-balances');
            balEl.innerHTML = '';
            if (f.balances.account !== null) {{
                const row = document.createElement('div');
                row.className = 'flex items-center gap-2 text-xs';
                row.innerHTML = `<span class="w-36 text-gray-300 font-sans">Lönekontot</span>
                    <span class="font-mono text-gray-200">${{kr(f.balances.account)}}</span>
                    <span class="text-gray-500">från kontoutdraget ${{f.balances.account_date}}</span>`;
                balEl.appendChild(row);
            }}
            Object.entries(f.balances.manual).forEach(([name, b], i) => {{
                const row = document.createElement('div');
                row.className = 'flex items-center gap-2 text-xs';
                row.innerHTML = `<span class="w-36 text-gray-300 font-sans">${{escapeHtml(name)}}</span>
                    <input id="fc-bal-${{i}}" type="number" class="bg-gray-900 text-gray-200 border border-gray-700 rounded px-2 py-1 w-28 font-mono">
                    <button class="bg-gray-700 hover:bg-gray-600 text-gray-950 px-2 py-1 rounded">Uppdatera</button>
                    <span class="text-gray-500">${{escapeHtml(b.date)}}</span>`;
                row.querySelector('button').onclick = () => saveBalance(name, `fc-bal-${{i}}`);
                balEl.appendChild(row);
                document.getElementById(`fc-bal-${{i}}`).value = b.amount;
            }});

            const planEl = document.getElementById('fc-planned');
            planEl.innerHTML = '';
            if (f.planned_expenses.length === 0) {{
                planEl.innerHTML = '<div class="text-xs text-gray-500">Inga planerade utgifter.</div>';
            }}
            f.planned_expenses.forEach((e, i) => {{
                const row = document.createElement('div');
                row.className = 'flex items-center gap-2 text-xs';
                row.innerHTML = `<span class="w-20 font-mono text-gray-400">${{monthLabel(e.month)}}</span>
                    <span class="w-32 text-gray-200 font-sans">${{escapeHtml(e.name)}}</span>
                    <span class="font-mono text-amber-400">${{kr(e.amount)}}</span>
                    <button class="text-rose-400 hover:text-rose-300 ml-2">Ta bort</button>`;
                row.querySelector('button').onclick = () => postJson('/api/planned_expense_delete', {{ index: i }});
                planEl.appendChild(row);
            }});
        }}

        function saveBalance(account, inputId) {{
            const amount = document.getElementById(inputId).value;
            if (!account.trim() || amount === '') {{
                alert('Fyll i både konto och belopp.');
                return;
            }}
            postJson('/api/balance', {{ account: account.trim(), amount: Number(amount) }});
        }}

        function addPlanned() {{
            const month = document.getElementById('fc-plan-month').value;
            const name = document.getElementById('fc-plan-name').value.trim();
            const amount = Number(document.getElementById('fc-plan-amount').value);
            if (!month || !name || !(amount > 0)) {{
                alert('Fyll i månad, vad och belopp.');
                return;
            }}
            postJson('/api/planned_expense', {{ month: month, name: name, amount: amount }});
        }}

        function postJson(url, body) {{
            fetch(url, {{
                method: 'POST',
                headers: {{ 'Content-Type': 'application/json', 'X-Jarvis-Token': JARVIS_TOKEN }},
                body: JSON.stringify(body)
            }})
            .then(res => {{
                if (!res.ok) throw new Error("HTTP error " + res.status);
                return res.json();
            }})
            .then(res => {{
                if (res.data) updateFullUI(res.data);
            }})
            .catch(err => {{
                alert(`Kunde inte spara. Starta servern med:\n\n./venv/bin/python main.py --dashboard`);
            }});
        }}

        let SHOW_SAVED_SWISH = false;

        function toggleSavedSwish() {{
            SHOW_SAVED_SWISH = !SHOW_SAVED_SWISH;
            renderSwish();
        }}

        function renderSwish() {{
            const tbody = document.getElementById('swish-table-body');
            tbody.innerHTML = '';
            const contacts = DATA.swish_contacts || [];
            const savedCount = contacts.filter(c => c.saved).length;

            if (contacts.length === 0) {{
                tbody.innerHTML = '<tr><td colspan="7" class="py-4 text-center text-gray-500">Inga Swish-betalningar med privatpersoner.</td></tr>';
                return;
            }}
            if (contacts.every(c => c.saved) && !SHOW_SAVED_SWISH) {{
                tbody.innerHTML = '<tr><td colspan="7" class="py-4 text-center text-gray-500">Alla nummer har ett namn. 🎉</td></tr>';
            }}

            contacts.forEach((c, idx) => {{
                // Sparade kontakter visas bara när man vill ändra dem
                if (c.saved && !SHOW_SAVED_SWISH) return;
                let optionsHtml = '';
                SWISH_OPTIONS.forEach(opt => {{
                    const selected = opt.id === c.category ? ' selected' : '';
                    optionsHtml += `<option value="${{opt.id}}"${{selected}}>${{opt.label}}</option>`;
                }});

                const tr = document.createElement('tr');
                tr.className = 'hover:bg-gray-800/30 transition';
                tr.innerHTML = `
                    <td class="py-2.5 text-gray-300">${{escapeHtml(c.number)}}</td>
                    <td class="py-2.5 pl-4">
                        <input id="swish-name-${{idx}}" maxlength="40" placeholder="Namn"
                               class="bg-gray-900 text-xs text-gray-200 border border-gray-700 rounded px-2 py-1 w-32 font-sans">
                    </td>
                    <td class="py-2.5 text-right text-gray-400">${{c.count}} st</td>
                    <td class="py-2.5 text-right text-emerald-400">${{Math.round(c.total_in).toLocaleString()}} kr</td>
                    <td class="py-2.5 text-right text-amber-400">${{Math.round(c.total_out).toLocaleString()}} kr</td>
                    <td class="py-2.5 pl-6">
                        <select id="swish-cat-${{idx}}" class="bg-gray-900 text-xs text-gray-200 border border-gray-700 rounded px-2.5 py-1 w-full max-w-xs font-sans">
                            ${{optionsHtml}}
                        </select>
                    </td>
                    <td class="py-2.5 text-right">
                        <button onclick="saveContact(${{idx}})" class="bg-cyan-500 hover:bg-cyan-400 text-gray-950 font-bold px-3 py-1 rounded text-xs transition duration-200">
                            Spara
                        </button>
                    </td>
                `;
                tbody.appendChild(tr);
                // Namnet sätts som värde, inte som HTML
                document.getElementById(`swish-name-${{idx}}`).value = c.name || '';
            }});

            if (savedCount) {{
                const tr = document.createElement('tr');
                tr.innerHTML = `<td colspan="7" class="py-2.5 text-center">
                    <button onclick="toggleSavedSwish()" class="text-xs text-cyan-400 hover:text-cyan-300">
                        ${{SHOW_SAVED_SWISH ? 'Dölj sparade kontakter' : `Visa sparade kontakter (${{savedCount}})`}}
                    </button></td>`;
                tbody.appendChild(tr);
            }}
        }}

        function saveContact(idx) {{
            const c = DATA.swish_contacts[idx];
            const name = document.getElementById(`swish-name-${{idx}}`).value.trim();
            let category = document.getElementById(`swish-cat-${{idx}}`).value;
            if (category === SWISH_OPTIONS[0].id) category = '';  // standard

            fetch('/api/swish_contact', {{
                method: 'POST',
                headers: {{ 'Content-Type': 'application/json', 'X-Jarvis-Token': JARVIS_TOKEN }},
                body: JSON.stringify({{ number: c.number, name: name, category: category }})
            }})
            .then(res => {{
                if (!res.ok) throw new Error("HTTP error " + res.status);
                return res.json();
            }})
            .then(res => {{
                if (res.data) updateFullUI(res.data);
            }})
            .catch(err => {{
                alert(`Kunde inte spara. Starta servern med:\n\n./venv/bin/python main.py --dashboard`);
            }});
        }}

        function renderCharts() {{
            // Timeline
            const ctxTimeline = document.getElementById('timelineChart').getContext('2d');
            const months = DATA.timeline.map(t => t.month);
            const incomes = DATA.timeline.map(t => t.income);
            const expenses = DATA.timeline.map(t => t.expense);

            if (timelineChart) timelineChart.destroy();
            timelineChart = new Chart(ctxTimeline, {{
                type: 'bar',
                data: {{
                    labels: months,
                    datasets: [
                        {{ label: 'Inkomst', data: incomes, backgroundColor: '#5E7D63', borderRadius: 4 }},
                        {{ label: 'Utgifter', data: expenses, backgroundColor: '#C96442', borderRadius: 4 }}
                    ]
                }},
                options: {{
                    responsive: true,
                    maintainAspectRatio: false,
                    scales: {{
                        x: {{ grid: {{ display: false }}, ticks: {{ color: '#786C60', font: {{ family: '-apple-system, BlinkMacSystemFont, system-ui, sans-serif' }} }} }},
                        y: {{ grid: {{ color: 'rgba(42,36,32,0.07)' }}, ticks: {{ color: '#786C60', font: {{ family: '-apple-system, BlinkMacSystemFont, system-ui, sans-serif' }} }} }}
                    }},
                    plugins: {{
                        legend: {{ labels: {{ color: '#2A2420', font: {{ family: '-apple-system, BlinkMacSystemFont, system-ui, sans-serif' }} }} }}
                    }}
                }}
            }});

            // Donut
            const ctxDonut = document.getElementById('categoryDonutChart').getContext('2d');
            const topCategories = DATA.categories.filter(c => c.recent_monthly > 300);
            if (donutChart) donutChart.destroy();
            donutChart = new Chart(ctxDonut, {{
                type: 'doughnut',
                data: {{
                    labels: topCategories.map(c => c.category),
                    datasets: [{{
                        data: topCategories.map(c => c.recent_monthly),
                        backgroundColor: [
                            '#C96442', '#5E7D63', '#B7832F', '#6F4F8C', '#3F6E8C', '#9E4527', '#A89C8E', '#D9A066'
                        ],
                        borderWidth: 0
                    }}]
                }},
                options: {{
                    responsive: true,
                    maintainAspectRatio: false,
                    plugins: {{
                        legend: {{ position: 'bottom', labels: {{ color: '#786C60', boxWidth: 12, usePointStyle: true, font: {{ size: 11, family: '-apple-system, BlinkMacSystemFont, system-ui, sans-serif' }} }} }}
                    }}
                }}
            }});
        }}

        // --- Rapport: dag, vecka, månad ---
        let REPORT_KIND = 'vecka';
        let REPORT_OFFSET = 0;

        function reportKr(value) {{
            return Math.round(value).toLocaleString('sv-SE') + ' kr';
        }}

        function loadReport(kind, offset) {{
            REPORT_KIND = kind;
            REPORT_OFFSET = Math.max(0, offset);
            document.querySelectorAll('.report-tab').forEach(b => {{
                b.classList.toggle('bg-cyan-500', b.dataset.kind === kind);
                b.classList.toggle('text-gray-950', b.dataset.kind === kind);
            }});
            fetch(`/api/rapport?typ=${{kind}}&bakat=${{REPORT_OFFSET}}`, {{ headers: {{ 'X-Jarvis-Token': JARVIS_TOKEN }} }})
                .then(res => {{ if (!res.ok) throw new Error('HTTP ' + res.status); return res.json(); }})
                .then(renderReport)
                .catch(err => {{ document.getElementById('report-label').innerText = 'Gick inte att läsa'; }});
        }}

        function stepReport(step) {{
            loadReport(REPORT_KIND, REPORT_OFFSET + step);
        }}

        function renderReport(r) {{
            document.getElementById('report-label').innerText = r.label;
            document.getElementById('report-out').innerText = reportKr(r.out);
            document.getElementById('report-usual').innerText = r.usual_out === null ? '' : `vanligt ${{reportKr(r.usual_out)}}`;
            document.getElementById('report-in').innerText = reportKr(r.in);
            document.getElementById('report-in-note').innerText = r.kind === 'manad' ? 'inkl. CSN' : 'på kortkontot (CSN syns i månaden)';
            document.getElementById('report-count').innerText = r.count;
            const note = r.kind === 'dag'
                ? 'Datum är köpdagen. Ett köp syns först när det bokförts, ofta 1–3 dagar senare.'
                : 'Utgifter per kategori jämfört med ditt vanliga (snittet de 90 dagarna före).';
            document.getElementById('report-note').innerText = note;

            const tbody = document.getElementById('report-body');
            tbody.innerHTML = '';
            if (r.categories.length === 0) {{
                tbody.innerHTML = '<tr><td colspan="4" class="py-4 text-center text-gray-500">Inga köp under perioden.</td></tr>';
                return;
            }}
            REPORT_DATA = r;
            r.categories.forEach((c, ci) => {{
                const tr = document.createElement('tr');
                const count = (c.purchases || []).length;
                if (count) {{
                    tr.className = 'cursor-pointer hover:bg-gray-800/30';
                    tr.onclick = () => {{
                        OPEN_CATEGORIES.has(c.category) ? OPEN_CATEGORIES.delete(c.category) : OPEN_CATEGORIES.add(c.category);
                        renderReport(REPORT_DATA);
                    }};
                }}
                let diff = '';
                if (c.diff !== null && Math.abs(c.diff) >= 1) {{
                    const color = c.diff > 0 ? 'text-rose-400' : 'text-emerald-400';
                    diff = `<span class="${{color}}">${{c.diff > 0 ? '+' : '−'}}${{reportKr(Math.abs(c.diff))}}</span>`;
                }}
                const arrow = count ? (OPEN_CATEGORIES.has(c.category) ? '▾ ' : '▸ ') : '';
                tr.innerHTML = `
                    <td class="py-2 text-white">${{arrow}}${{escapeHtml(c.category)}}<span class="text-gray-500 text-xs"> ${{count ? count + ' köp' : ''}}</span></td>
                    <td class="py-2 text-right text-amber-400 font-bold">${{reportKr(c.amount)}}${{c.budget !== null && c.budget !== undefined ? `<div class="text-xs font-normal ${{c.amount > c.budget ? 'text-rose-400' : 'text-gray-500'}}">budget ${{reportKr(c.budget)}}</div>` : ''}}</td>
                    <td class="py-2 text-right text-gray-400">${{c.usual === null ? '–' : reportKr(c.usual)}}</td>
                    <td class="py-2 text-right">${{diff}}</td>`;
                tbody.appendChild(tr);

                if (!OPEN_CATEGORIES.has(c.category)) return;
                c.purchases.forEach((p, pi) => {{
                    let options = '';
                    CATEGORIES_OPTIONS.forEach(opt => {{
                        options += `<option value="${{opt.id}}"${{opt.id === c.category ? ' selected' : ''}}>${{opt.label}}</option>`;
                    }});
                    ((DATA.forecast && DATA.forecast.trips) || []).forEach(t => {{
                        options += `<option value="trip:${{t.id}}">Resa: ${{escapeHtml(t.name)}}</option>`;
                    }});
                    const row = document.createElement('tr');
                    row.className = 'bg-gray-900/40 text-xs';
                    row.innerHTML = `
                        <td class="py-1.5 pl-6 text-gray-300">${{p.date.slice(5)}} · ${{escapeHtml(p.text)}}</td>
                        <td class="py-1.5 text-right text-gray-200">${{reportKr(-p.amount)}}</td>
                        <td class="py-1.5 pl-4" colspan="2">
                            <select id="pc-${{ci}}-${{pi}}" class="bg-gray-900 text-xs text-gray-200 border border-gray-700 rounded px-2 py-0.5 font-sans">${{options}}</select>
                            <button onclick="changePurchase(${{ci}}, ${{pi}}, 'kop')" class="ml-1 bg-cyan-500 hover:bg-cyan-400 text-gray-950 font-bold px-2 py-0.5 rounded">Bara detta köp</button>
                            <button onclick="changePurchase(${{ci}}, ${{pi}}, 'butik')" class="ml-1 bg-gray-800 hover:bg-gray-700 text-gray-200 px-2 py-0.5 rounded" title="Sparar en regel för alla köp i butiken, även framtida">Hela butiken</button>
                        </td>`;
                    tbody.appendChild(row);
                }});
            }});
        }}

        let REPORT_DATA = null;
        const OPEN_CATEGORIES = new Set();

        function changePurchase(ci, pi, scope) {{
            const p = REPORT_DATA.categories[ci].purchases[pi];
            const category = document.getElementById(`pc-${{ci}}-${{pi}}`).value;
            if (category === REPORT_DATA.categories[ci].category) return;
            if (category.startsWith('trip:')) {{
                if (scope === 'butik') {{ alert('En resa gäller bara enskilda köp. Välj "Bara detta köp".'); return; }}
                sendPurchaseCategory({{ scope: 'resa', id: p.id, trip: category.slice(5) }}, 'resor');
                return;
            }}
            if (scope === 'butik' && !confirm(`Alla köp från '${{p.merchant}}' blir '${{category}}', även framtida. Fortsätta?`)) return;
            sendPurchaseCategory({{ scope: scope, id: p.id, merchant: p.merchant, category: category }}, category);
        }}

        // --- Resor ---
        const OPEN_TRIPS = new Set();
        let EDIT_TRIP = null;

        function renderTrips() {{
            const el = document.getElementById('trip-list');
            const trips = (DATA.forecast && DATA.forecast.trips) || [];
            el.innerHTML = '';
            if (trips.length === 0) {{
                el.innerHTML = '<div class="text-xs text-gray-500">Inga resor inlagda.</div>';
                return;
            }}
            const statusColor = {{ 'kommande': 'text-cyan-400', 'pågår': 'text-amber-400', 'klar': 'text-gray-400' }};
            trips.forEach(t => {{
                let plan = '';
                if (t.status === 'kommande' && t.left > 0) {{
                    plan = t.months_to_save
                        ? `Lägg undan <b class="text-white">${{kr(t.per_month)}}/mån</b> i ${{t.months_to_save}} mån (${{kr(t.left)}} kvar av budgeten)`
                        : `${{kr(t.left)}} kvar av budgeten denna månad`;
                }} else if (t.over > 0) {{
                    plan = `<span class="text-rose-400">${{kr(t.over)}} över budget</span>`;
                }} else if (t.budget) {{
                    plan = `${{kr(t.left)}} under budget`;
                }}
                const pct = t.budget ? Math.min(100, Math.round(t.spent / t.budget * 100)) : 0;
                const box = document.createElement('div');
                box.className = 'bg-gray-900/60 border border-gray-800 rounded-xl p-3';
                box.innerHTML = `
                    <div class="flex flex-wrap items-baseline justify-between gap-2">
                        <div>
                            <span class="text-white font-semibold">${{escapeHtml(t.name)}}</span>
                            <span class="text-xs text-gray-400 ml-2">${{escapeHtml(t.label)}} · ${{t.days}} dagar</span>
                            <span class="text-xs ml-2 ${{statusColor[t.status]}}">${{t.status}}</span>
                        </div>
                        <div class="text-sm font-mono"><span class="text-amber-400">${{kr(t.spent)}}</span><span class="text-gray-500">${{t.budget ? ' av ' + kr(t.budget) : ' (ingen budget)'}}</span></div>
                    </div>
                    ${{t.budget ? `<div class="h-1.5 bg-gray-800 rounded mt-2"><div class="h-1.5 rounded ${{t.over > 0 ? 'bg-rose-500' : 'bg-cyan-500'}}" style="width:${{pct}}%"></div></div>` : ''}}
                    <div class="flex flex-wrap items-center justify-between gap-2 mt-2 text-xs">
                        <div class="text-gray-300">${{plan}}</div>
                        <div class="flex gap-3">
                            <button data-act="open" class="text-cyan-400 hover:text-cyan-300">${{OPEN_TRIPS.has(t.id) ? 'Dölj köp' : 'Visa köp (' + t.purchases.length + ')'}}</button>
                            <button data-act="edit" class="text-gray-300 hover:text-white">Ändra</button>
                            <button data-act="delete" class="text-rose-400 hover:text-rose-300">Ta bort</button>
                        </div>
                    </div>`;
                box.querySelector('[data-act=open]').onclick = () => {{
                    OPEN_TRIPS.has(t.id) ? OPEN_TRIPS.delete(t.id) : OPEN_TRIPS.add(t.id);
                    renderTrips();
                }};
                box.querySelector('[data-act=edit]').onclick = () => editTrip(t);
                box.querySelector('[data-act=delete]').onclick = () => {{
                    if (confirm(`Ta bort resan '${{t.name}}'? Köpen får sin vanliga kategori igen.`)) postJson('/api/trip_delete', {{ id: t.id }});
                }};
                if (OPEN_TRIPS.has(t.id)) {{
                    const detail = document.createElement('div');
                    detail.className = 'mt-3 text-xs';
                    const parts = t.by_category.map(([c, v]) => `${{escapeHtml(c)}} ${{kr(v)}}`).join(' · ');
                    let rows = '';
                    t.purchases.forEach((p, i) => {{
                        rows += `<tr class="border-t border-gray-800/60">
                            <td class="py-1 text-gray-400 font-mono">${{p.date.slice(5)}}</td>
                            <td class="py-1 text-gray-300">${{escapeHtml(p.text)}} <span class="text-gray-500">(${{escapeHtml(p.category)}})</span></td>
                            <td class="py-1 text-right font-mono text-gray-200">${{kr(-p.amount)}}</td>
                            <td class="py-1 pl-3 text-right"><button data-i="${{i}}" class="text-gray-400 hover:text-rose-300" title="Köpet får sin vanliga kategori">Inte resan</button></td></tr>`;
                    }});
                    let near = '';
                    (t.nearby || []).forEach((p, i) => {{
                        near += `<tr class="border-t border-gray-800/60">
                            <td class="py-1 text-gray-400 font-mono">${{p.date}}</td>
                            <td class="py-1 text-gray-300">${{escapeHtml(p.text)}} <span class="text-gray-500">(${{escapeHtml(p.category)}})</span></td>
                            <td class="py-1 text-right font-mono text-gray-200">${{kr(-p.amount)}}</td>
                            <td class="py-1 pl-3 text-right"><button data-near="${{i}}" class="text-cyan-400 hover:text-cyan-300">Lägg till i resan</button></td></tr>`;
                    }});
                    detail.innerHTML = `<div class="text-gray-400 mb-2">${{parts || 'Inga köp än.'}}</div>
                        <table class="w-full">${{rows}}</table>
                        ${{near ? `<div class="text-gray-200 font-semibold mt-4 mb-1">Köp nära resan</div>
                        <div class="text-gray-500 mb-1">Köp över 200 kr från 60 dagar före till 7 dagar efter, t.ex. flyg och hotell. Störst först.</div>
                        <table class="w-full">${{near}}</table>` : ''}}`;
                    detail.querySelectorAll('button[data-near]').forEach(b => {{
                        const p = t.nearby[Number(b.dataset.near)];
                        b.onclick = () => sendPurchaseCategory({{ scope: 'resa', id: p.id, trip: t.id }});
                    }});
                    detail.querySelectorAll('button[data-i]').forEach(b => {{
                        const p = t.purchases[Number(b.dataset.i)];
                        b.onclick = () => sendPurchaseCategory({{ scope: 'kop', id: p.id, category: p.category }});
                    }});
                    box.appendChild(detail);
                }}
                el.appendChild(box);
            }});
        }}

        function renderTripSuggestions() {{
            const el = document.getElementById('trip-suggestions');
            const list = (DATA.forecast && DATA.forecast.trip_suggestions) || [];
            el.innerHTML = '';
            if (list.length === 0) return;
            el.innerHTML = `<h3 class="text-sm font-semibold text-gray-200 mb-1">Kan det här ha varit resor?</h3>
                <p class="text-xs text-gray-500 mb-2">Dagar då du mest handlade i butiker du annars aldrig handlar i. Ändra datumen om de inte stämmer – allt mellan dem blir resan. Köp äldre än ca 90 dagar har bokföringsdagen, och resdagarna har ofta få köp.</p>`;
            const field = 'bg-gray-900 text-xs text-gray-200 border border-gray-700 rounded px-2 py-1';
            list.forEach(s => {{
                const row = document.createElement('div');
                row.className = 'flex flex-wrap items-center gap-2 text-xs py-2 border-t border-gray-800/60';
                row.innerHTML = `<span class="w-full text-gray-400">${{escapeHtml(s.label)}} ${{s.start.slice(0, 4)}} · ${{s.days}} dagar · ${{s.odd}} av ${{s.total}} köp i sådana butiker</span>
                    <input data-f="name" maxlength="40" placeholder="Vart" class="${{field}} w-36 font-sans">
                    <input data-f="start" type="date" value="${{s.start}}" class="${{field}} font-mono">
                    <span class="text-gray-500">till</span>
                    <input data-f="end" type="date" value="${{s.end}}" class="${{field}} font-mono">
                    <button data-act="add" class="bg-cyan-500 hover:bg-cyan-400 text-gray-950 font-bold px-3 py-1 rounded">Spara som resa</button>
                    <button data-act="no" class="text-gray-400 hover:text-rose-300 ml-2">Inte en resa</button>`;
                row.querySelector('[data-act=add]').onclick = () => {{
                    const get = f => row.querySelector(`[data-f=${{f}}]`).value;
                    const body = {{ name: get('name').trim(), start: get('start'), end: get('end'), budget: 0 }};
                    if (!body.name) {{ alert('Skriv vart du åkte.'); return; }}
                    if (!body.start || !body.end || body.end < body.start) {{ alert('Kolla datumen.'); return; }}
                    postJson('/api/trip', body);
                }};
                row.querySelector('[data-act=no]').onclick = () => postJson('/api/trip_suggestion_dismiss', {{ key: s.start + '|' + s.end }});
                el.appendChild(row);
            }});
        }}

        function editTrip(t) {{
            EDIT_TRIP = t.id;
            document.getElementById('trip-name').value = t.name;
            document.getElementById('trip-start').value = t.start;
            document.getElementById('trip-end').value = t.end;
            document.getElementById('trip-budget').value = t.budget;
            document.getElementById('trip-save').innerText = 'Spara ändring';
            document.getElementById('trip-cancel').classList.remove('hidden');
            document.getElementById('trip-name').focus();
        }}

        function resetTripForm() {{
            EDIT_TRIP = null;
            ['trip-name', 'trip-start', 'trip-end', 'trip-budget'].forEach(id => document.getElementById(id).value = '');
            document.getElementById('trip-save').innerText = 'Lägg till resa';
            document.getElementById('trip-cancel').classList.add('hidden');
        }}

        function saveTrip() {{
            const body = {{
                id: EDIT_TRIP,
                name: document.getElementById('trip-name').value.trim(),
                start: document.getElementById('trip-start').value,
                end: document.getElementById('trip-end').value,
                budget: Number(document.getElementById('trip-budget').value || 0),
            }};
            if (!body.name || !body.start || !body.end) {{
                alert('Fyll i vart, första och sista dagen.');
                return;
            }}
            if (body.end < body.start) {{
                alert('Sista dagen kan inte vara före den första.');
                return;
            }}
            postJson('/api/trip', body);
            resetTripForm();
        }}

        function sendPurchaseCategory(body, openCategory) {{
            return fetch('/api/purchase_category', {{
                method: 'POST',
                headers: {{ 'Content-Type': 'application/json', 'X-Jarvis-Token': JARVIS_TOKEN }},
                body: JSON.stringify(body)
            }})
            .then(res => {{ if (!res.ok) throw new Error('HTTP ' + res.status); return res.json(); }})
            .then(() => {{
                if (openCategory) OPEN_CATEGORIES.add(openCategory);
                loadReport(REPORT_KIND, REPORT_OFFSET);
                fetch('/api/data', {{ headers: {{ 'X-Jarvis-Token': JARVIS_TOKEN }} }})
                    .then(res => res.json()).then(updateFullUI).catch(() => {{}});
            }})
            .catch(err => alert('Det gick inte att spara: ' + err.message));
        }}

        // --- Månadsbudget ---
        const MONTHS_SV = ['januari', 'februari', 'mars', 'april', 'maj', 'juni', 'juli', 'augusti', 'september', 'oktober', 'november', 'december'];
        let BUDGET_EDIT = false;

        function renderBudget() {{
            const b = DATA.budget;
            if (!b) return;
            document.getElementById('budget-title').innerText = 'Budget för ' + MONTHS_SV[Number(b.month.slice(5)) - 1];
            document.getElementById('budget-spent').innerText = kr(b.spent);
            const ahead = b.spent - b.expected;
            document.getElementById('budget-pace').innerText = `av ${{kr(b.limit)}} · i fas vore ${{kr(b.expected)}}` +
                (Math.abs(ahead) >= 50 ? (ahead > 0 ? ` (${{kr(ahead)}} före)` : ` (${{kr(-ahead)}} under)`) : '');
            const left = document.getElementById('budget-left');
            left.innerText = kr(b.left);
            left.className = 'text-2xl font-bold ' + (b.left < 0 ? 'text-rose-400' : 'text-white');
            document.getElementById('budget-days').innerText = `${{b.days_left}} dagar kvar · ${{kr(b.flexible_left)}} att handla för utom hyra` +
                (b.days_left > 0 && b.flexible_left > 0 ? ` (ca ${{kr(b.flexible_left / b.days_left)}} per dag)` : '');
            const surplus = document.getElementById('budget-surplus');
            if (b.surplus_if_kept !== undefined) {{
                surplus.innerText = (b.surplus_if_kept >= 0 ? '+' : '') + kr(b.surplus_if_kept);
                surplus.className = 'text-2xl font-bold ' + (b.surplus_if_kept >= 0 ? 'text-emerald-400' : 'text-rose-400');
                document.getElementById('budget-income').innerText = `inkomst denna månad ${{kr(b.income)}} (CSN)`;
            }}

            const el = document.getElementById('budget-lines');
            el.innerHTML = '';
            const dayPct = Math.round(b.day / b.days * 100);
            const color = {{ 'i fas': 'bg-cyan-500', 'före': 'bg-amber-500', 'över': 'bg-rose-500' }};
            const text = {{ 'i fas': 'text-gray-400', 'före': 'text-amber-400', 'över': 'text-rose-400' }};
            b.lines.forEach(l => {{
                const row = document.createElement('div');
                row.className = 'text-xs';
                row.innerHTML = `
                    <div class="flex items-baseline justify-between gap-2">
                        <span class="text-gray-200 text-sm">${{escapeHtml(l.category[0].toUpperCase() + l.category.slice(1))}}</span>
                        <span class="font-mono"><span class="text-white">${{kr(l.spent)}}</span><span class="text-gray-500"> av ${{kr(l.limit)}}</span>
                            <span class="${{text[l.status]}} ml-2">${{l.status === 'över' ? kr(-l.left) + ' över' : l.status === 'före' ? 'före' : kr(l.left) + ' kvar'}}</span></span>
                    </div>
                    <div class="relative h-2 bg-gray-800 rounded mt-1">
                        <div class="h-2 rounded ${{color[l.status]}}" style="width:${{Math.min(100, l.pct)}}%"></div>
                        <div class="absolute top-[-3px] h-[14px] w-[2px] bg-gray-400" style="left:${{dayPct}}%" title="Här borde du vara i dag"></div>
                    </div>
                    ${{l.why ? `<div class="text-gray-400 mt-1">${{escapeHtml(l.why[0].toUpperCase() + l.why.slice(1))}}.</div>` : ''}}`;
                el.appendChild(row);
            }});
            if (BUDGET_EDIT) renderBudgetEdit();
        }}

        function toggleBudgetEdit() {{
            BUDGET_EDIT = !BUDGET_EDIT;
            document.getElementById('budget-edit').classList.toggle('hidden', !BUDGET_EDIT);
            document.getElementById('budget-edit-btn').innerText = BUDGET_EDIT ? 'Stäng' : 'Ändra budget';
            if (BUDGET_EDIT) renderBudgetEdit();
        }}

        function renderBudgetEdit() {{
            const el = document.getElementById('budget-edit');
            const field = 'bg-gray-900 text-xs text-gray-200 border border-gray-700 rounded px-2 py-1 font-mono w-28';
            let rows = '';
            DATA.budget.lines.forEach(l => {{
                rows += `<div class="flex items-center gap-2 text-xs"><span class="w-40 text-gray-300">${{escapeHtml(l.category)}}</span>
                    <input data-cat="${{escapeHtml(l.category)}}" type="number" min="0" value="${{l.limit}}" class="${{field}}"> kr
                    ${{l.category === 'övrigt' ? '' : '<button data-del class="text-gray-500 hover:text-rose-300 ml-1">Ta bort</button>'}}</div>`;
            }});
            const used = new Set(DATA.budget.lines.map(l => l.category));
            let opts = '';
            CATEGORIES_OPTIONS.forEach(o => {{
                if (!used.has(o.id) && !['resor', 'egen överföring'].includes(o.id)) opts += `<option value="${{o.id}}">${{o.label}}</option>`;
            }});
            el.innerHTML = `<div class="space-y-2" id="budget-rows">${{rows}}</div>
                <p class="text-xs text-gray-500 mt-2">Övrigt är alla kategorier som inte har en egen rad.</p>
                <div class="flex flex-wrap items-center gap-2 mt-3">
                    ${{opts ? `<select id="budget-new" class="bg-gray-900 text-xs text-gray-200 border border-gray-700 rounded px-2 py-1">${{opts}}</select>
                    <button onclick="addBudgetLine()" class="text-xs bg-gray-800 hover:bg-gray-700 text-gray-200 px-3 py-1 rounded">Egen rad</button>` : ''}}
                    <button onclick="saveBudget()" class="bg-cyan-500 hover:bg-cyan-400 text-gray-950 font-bold px-3 py-1 rounded text-xs ml-auto">Spara budget</button>
                </div>`;
            el.querySelectorAll('[data-del]').forEach(btn => btn.onclick = () => btn.parentElement.remove());
        }}

        function addBudgetLine() {{
            const cat = document.getElementById('budget-new').value;
            const row = document.createElement('div');
            row.className = 'flex items-center gap-2 text-xs';
            row.innerHTML = `<span class="w-40 text-gray-300">${{escapeHtml(cat)}}</span>
                <input data-cat="${{escapeHtml(cat)}}" type="number" min="0" value="0" class="bg-gray-900 text-xs text-gray-200 border border-gray-700 rounded px-2 py-1 font-mono w-28"> kr`;
            document.getElementById('budget-rows').appendChild(row);
            document.querySelector(`#budget-new option[value="${{cat}}"]`).remove();
        }}

        function saveBudget() {{
            const limits = {{}};
            document.querySelectorAll('#budget-rows input[data-cat]').forEach(i => {{
                limits[i.dataset.cat] = Number(i.value || 0);
            }});
            if (!('övrigt' in limits)) limits['övrigt'] = 0;
            BUDGET_EDIT = false;
            document.getElementById('budget-edit').classList.add('hidden');
            document.getElementById('budget-edit-btn').innerText = 'Ändra budget';
            postJson('/api/budget', {{ limits: limits }});
        }}

        // --- Stora okända köp ---
        function renderLargeUnknowns() {{
            const el = document.getElementById('large-unknowns');
            const list = DATA.large_unknowns || [];
            if (list.length === 0) {{
                el.innerHTML = '<div class="text-gray-500">Inga stora okända köp kvar.</div>';
                return;
            }}
            let opts = '<option value="">Välj…</option>';
            ((DATA.forecast && DATA.forecast.trips) || []).forEach(t => {{
                opts += `<option value="trip:${{t.id}}">Resa: ${{escapeHtml(t.name)}} (${{escapeHtml(t.label)}} ${{t.start.slice(0, 4)}})</option>`;
            }});
            CATEGORIES_OPTIONS.forEach(o => {{ opts += `<option value="${{o.id}}">${{o.label}}</option>`; }});
            let rows = '';
            list.forEach((p, i) => {{
                rows += `<tr class="border-t border-gray-800/60">
                    <td class="py-1.5 text-gray-400 font-mono whitespace-nowrap">${{p.date}}</td>
                    <td class="py-1.5 text-gray-200 px-2">${{escapeHtml(p.text)}}</td>
                    <td class="py-1.5 text-right font-mono text-amber-400 whitespace-nowrap">${{kr(-p.amount)}}</td>
                    <td class="py-1.5 pl-3 whitespace-nowrap">
                        <select id="lu-${{i}}" class="bg-gray-900 text-xs text-gray-200 border border-gray-700 rounded px-2 py-0.5 max-w-[14rem]">${{opts}}</select>
                        <button data-save="${{i}}" class="ml-1 bg-cyan-500 hover:bg-cyan-400 text-gray-950 font-bold px-2 py-0.5 rounded">Spara</button>
                        <button data-skip="${{i}}" class="ml-1 text-gray-400 hover:text-rose-300">Hoppa över</button></td></tr>`;
            }});
            el.innerHTML = `<table class="w-full">${{rows}}</table>`;
            el.querySelectorAll('[data-save]').forEach(b => b.onclick = () => {{
                const p = list[Number(b.dataset.save)];
                const v = document.getElementById('lu-' + b.dataset.save).value;
                if (!v) {{ alert('Välj en kategori eller resa.'); return; }}
                sendPurchaseCategory(v.startsWith('trip:') ? {{ scope: 'resa', id: p.id, trip: v.slice(5) }}
                                                           : {{ scope: 'kop', id: p.id, category: v }});
            }});
            el.querySelectorAll('[data-skip]').forEach(b => b.onclick = () =>
                postJson('/api/review_skip_purchase', {{ id: list[Number(b.dataset.skip)].id }}));
        }}

        // --- Sparplan ---
        function renderSavingsPlan() {{
            const p = DATA.savings_plan;
            if (!p) return;
            const monthName = m => MONTHS_SV[Number(m.slice(5)) - 1];
            document.getElementById('sp-intro').innerText =
                `Konkreta råd ur dina köp ${{monthName(p.base_months[0])}}–${{monthName(p.base_months[p.base_months.length - 1])}} (resor räknas inte). ` +
                `Välj de råd du vill prova – då följs de upp under månaden.`;
            const total = document.getElementById('sp-total');
            const note = document.getElementById('sp-total-note');
            if (p.goals.length) {{
                total.innerText = '+' + kr(p.saving) + '/mån';
                note.innerText = `med ${{p.goals.length}} valda mål · ca ${{kr(p.saving * p.months_to_summer)}} till juni`;
            }} else {{
                total.innerText = 'upp till ' + kr(p.possible) + '/mån';
                note.innerText = `om du följer alla råd · ca ${{kr(p.possible * p.months_to_summer)}} till juni`;
            }}

            const goalsEl = document.getElementById('sp-goals');
            goalsEl.innerHTML = p.goals.length ? '<h3 class="text-sm font-semibold text-gray-200">Dina mål denna månad</h3>' : '';
            const color = {{ 'i fas': 'bg-emerald-500', 'före': 'bg-amber-500', 'över': 'bg-rose-500' }};
            const textColor = {{ 'i fas': 'text-emerald-400', 'före': 'text-amber-400', 'över': 'text-rose-400' }};
            p.goals.forEach(g => {{
                const box = document.createElement('div');
                box.className = 'bg-gray-900/60 border border-gray-800 rounded-xl p-3 text-xs';
                let progress = '';
                if (g.limit !== null && g.value !== null) {{
                    const pct = g.limit ? Math.min(100, Math.round(g.value / g.limit * 100)) : (g.value ? 100 : 0);
                    const shown = g.unit === 'kr' ? `${{kr(g.value)}} av högst ${{kr(g.limit)}}` : `${{g.value}} av högst ${{g.limit}} ${{g.unit}}`;
                    progress = `<div class="flex justify-between mt-2"><span class="text-gray-300">${{shown}}</span>
                            <span class="${{textColor[g.status]}}">${{g.status}}</span></div>
                        <div class="h-2 bg-gray-800 rounded mt-1"><div class="h-2 rounded ${{color[g.status]}}" style="width:${{pct}}%"></div></div>`;
                }}
                box.innerHTML = `<div class="flex justify-between gap-2">
                        <span class="text-white text-sm font-semibold">${{escapeHtml(g.title)}}</span>
                        <span class="font-mono text-emerald-400">ca ${{kr(g.saving)}}/mån</span></div>
                    <div class="text-gray-400 mt-1">${{escapeHtml(g.action)}}</div>
                    ${{progress}}
                    <div class="flex justify-between mt-2 text-gray-500"><span>Valt ${{escapeHtml(g.since || '')}}</span>
                        <button class="hover:text-rose-300">Sluta följa</button></div>`;
                box.querySelector('button').onclick = () => postJson('/api/savings_plan', {{ action: 'drop', id: g.id }});
                goalsEl.appendChild(box);
            }});

            const sugEl = document.getElementById('sp-suggestions');
            sugEl.innerHTML = p.suggestions.length ? `<h3 class="text-sm font-semibold text-gray-200 ${{p.goals.length ? 'mt-5' : ''}}">Förslag</h3>` : '';
            p.suggestions.forEach(a => {{
                const box = document.createElement('div');
                box.className = 'border border-gray-800 rounded-xl p-3 text-xs';
                let goal = '';
                if (a.goal) {{
                    const unit = {{ kvallar: 'dagar', vandor: 'vändor', fika: 'köp', turer: 'turer', shopping_kr: 'kr' }}[a.goal.measure];
                    goal = unit === 'kr' ? `Mål: högst ${{kr(a.goal.limit)}} i månaden.` : `Mål: högst ${{a.goal.limit}} ${{unit}} i månaden.`;
                }}
                box.innerHTML = `<div class="flex justify-between gap-2">
                        <span class="text-white text-sm font-semibold">${{escapeHtml(a.title)}}</span>
                        <span class="font-mono text-emerald-400">${{a.saving ? 'ca ' + kr(a.saving) + '/mån' : ''}}</span></div>
                    <div class="text-gray-300 mt-1">${{escapeHtml(a.facts)}}</div>
                    <div class="text-gray-400 mt-1">${{escapeHtml(a.action)}} ${{goal}}</div>
                    <div class="flex gap-3 mt-2">
                        <button data-act="choose" class="bg-emerald-600 hover:bg-emerald-500 text-white font-bold px-3 py-1 rounded">Gör det här</button>
                        <button data-act="hide" class="text-gray-400 hover:text-rose-300">Inte för mig</button></div>`;
                box.querySelector('[data-act=choose]').onclick = () => postJson('/api/savings_plan', {{ action: 'choose', id: a.id }});
                box.querySelector('[data-act=hide]').onclick = () => postJson('/api/savings_plan', {{ action: 'hide', id: a.id }});
                sugEl.appendChild(box);
            }});

            const hidEl = document.getElementById('sp-hidden');
            hidEl.innerHTML = '';
            if (p.hidden.length) {{
                hidEl.innerHTML = '<span class="text-gray-500">Dolda råd: </span>';
                p.hidden.forEach(a => {{
                    const b = document.createElement('button');
                    b.className = 'text-gray-400 hover:text-gray-200 underline mr-3';
                    b.innerText = a.title;
                    b.title = 'Visa rådet igen';
                    b.onclick = () => postJson('/api/savings_plan', {{ action: 'unhide', id: a.id }});
                    hidEl.appendChild(b);
                }});
            }}
        }}

        // Start initial rendering
        updateFullUI(DATA);
        loadReport('vecka', 0);
    </script>
</body>
</html>
"""
    return html_content

def open_dashboard():
    """Öppnar ekonomisidan i webbläsaren. Bengan-servern måste vara igång (./jarvis)."""
    try:
        import subprocess
        subprocess.run(["open", ECONOMY_URL], check=True)
        print(f"🚀 Öppnade {ECONOMY_URL}")
    except Exception:
        print(f"Starta Bengan med ./jarvis och öppna {ECONOMY_URL}")

if __name__ == "__main__":
    open_dashboard()
