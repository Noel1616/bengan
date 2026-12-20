"""
journal.py – Mat och träning som anteckningar i Obsidian, en per månad.

Skriver Jarvis/Mat och träning/2026-11.md: en tabell med en rad per dag (kalorier mot
målet, näring och träning) och under den vad jag åt varje dag. Byggs av vanlig kod
utan AI, från data/mat.json och data/traning.json.

Det går bara åt ett håll: appen är stället där jag ändrar. Servern skriver om
anteckningarna varje minut, men bara om något har ändrats.

Kör för hand:  python -m skills.food.journal
"""

from collections import defaultdict
from datetime import date
from pathlib import Path

from skills.food import meals, training
from skills.study.course_notes import vault_dir

FOLDER = "Mat och träning"
DAYS = ["mån", "tis", "ons", "tor", "fre", "lör", "sön"]
MONTHS = ["januari", "februari", "mars", "april", "maj", "juni", "juli",
          "augusti", "september", "oktober", "november", "december"]
SHORT_MONTHS = [m[:3] for m in MONTHS]


def journal_dir(vault: Path | None = None) -> Path:
    return (vault or vault_dir()) / FOLDER


def _num(n: float) -> str:
    """2140 → "2 140" """
    return f"{round(n):,}".replace(",", " ")


def _day(d: date) -> str:
    return f"{DAYS[d.weekday()]} {d.day} {SHORT_MONTHS[d.month - 1]}"


def _cell(text: str) -> str:
    """Text i en tabellruta får inte innehålla |."""
    return text.replace("|", "/").replace("\n", " ")


def _amount(e: dict) -> str:
    if e.get("gram"):
        return f"{_num(e['gram'])} g"
    p = e.get("portioner", 1)
    return "" if p == 1 else f"{p:g} port."


def _session_text(s: dict) -> str:
    text = f"{training.TYPES.get(s['typ'], (s['typ'],))[0]} {s['minuter']} min"
    if s.get("kcal") is not None:
        text += f" ({_num(s['kcal'])} kcal)"
    return text


def build_month(month: str, food: list[dict], sessions: list[dict], today: date) -> str:
    """Anteckningen för en månad ("2026-11") som text."""
    food_by_day, sessions_by_day = defaultdict(list), defaultdict(list)
    for e in food:
        if e["datum"].startswith(month):
            food_by_day[e["datum"]].append(e)
    for s in sessions:
        if s["datum"].startswith(month) and not s.get("pagar"):
            sessions_by_day[s["datum"]].append(s)
    # Bara dagar som varit – matlådor framåt hör inte hemma i dagboken än
    days = sorted(d for d in set(food_by_day) | set(sessions_by_day) if d <= today.isoformat())

    year, mon = month.split("-")
    lines = [
        "---", f"manad: {month}", "---",
        f"# Mat och träning – {MONTHS[int(mon) - 1]} {year}", "",
        "*Skrivs av Bengan från appen. Ändra i appen – ändringar här skrivs över.*", "",
        "| Dag | kcal | Mål | Protein | Kolh. | Fett | Träning |",
        "|---|---:|---:|---:|---:|---:|---|",
    ]
    food_days, kcal_sum, protein_sum = 0, 0, 0
    for d in days:
        sums = meals.totals(food_by_day[d])
        trained = sum(s.get("kcal") or 0 for s in sessions_by_day[d])
        goal = meals.kcal_goal() + round(trained)
        train_text = ", ".join(_session_text(s) for s in sessions_by_day[d]) or "–"
        if food_by_day[d]:
            food_days += 1
            kcal_sum += sums["kcal"]
            protein_sum += sums["protein"]
            lines.append(f"| {_day(date.fromisoformat(d))} | {_num(sums['kcal'])} | {_num(goal)} "
                         f"| {sums['protein']} g | {sums['kolhydrater']} g | {sums['fett']} g | {_cell(train_text)} |")
        else:
            lines.append(f"| {_day(date.fromisoformat(d))} | – | {_num(goal)} | – | – | – | {_cell(train_text)} |")

    all_sessions = [s for d in days for s in sessions_by_day[d]]
    lines.append("")
    if food_days:
        lines.append(f"**Snitt:** {_num(kcal_sum / food_days)} kcal och {round(protein_sum / food_days)} g protein "
                     f"per dag ({food_days} {'dag' if food_days == 1 else 'dagar'} med mat).")
    if all_sessions:
        lines.append(f"**Träning:** {len(all_sessions)} pass, {sum(s['minuter'] for s in all_sessions)} min.")

    for d in days:
        lines += ["", f"## {_day(date.fromisoformat(d))}"]
        for m in meals.MEALS:
            for e in food_by_day[d]:
                if e["maltid"] != m:
                    continue
                amount = _amount(e)
                marks = [w for w, key in (("uppskattad", "uppskattad"), ("ändrad", "andrad")) if e.get(key)]
                text = f"- **{m.capitalize()}:** {e['namn']}" + (f", {amount}" if amount else "")
                text += f" – {_num(e['kcal'])} kcal, {round(e.get('protein', 0))} g protein"
                if marks:
                    text += f" *({', '.join(marks)})*"
                lines.append(text)
        for s in sessions_by_day[d]:
            lines.append(f"- **Träning:** {_session_text(s)}" + (f", kl. {s['start']}" if s.get("start") else ""))
    return "\n".join(lines) + "\n"


def write_all(vault: Path | None = None, food_path: Path = meals.LOG_FILE,
              training_path: Path = training.LOG_FILE, today: date | None = None) -> list[Path]:
    """Skriver om månadsanteckningarna som har ändrats. Returnerar de filer som skrevs."""
    today = today or date.today()
    food = meals.load_log(food_path)
    sessions = training.load(training_path)["pass"]
    months = {x["datum"][:7] for x in food + sessions if x["datum"] <= today.isoformat()}
    folder = journal_dir(vault)
    written = []
    for month in sorted(months):
        text = build_month(month, food, sessions, today)
        path = folder / f"{month}.md"
        try:
            if path.read_text(encoding="utf-8") == text:
                continue
        except FileNotFoundError:
            pass
        folder.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        written.append(path)
    return written


if __name__ == "__main__":
    for p in write_all():
        print("Skrev", p)
