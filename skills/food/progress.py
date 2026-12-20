"""
skills/food/progress.py - Utvecklingen: vad jag ätit mot hur vikten ändras.

Sidan Träning visar det i avsnittet Utveckling:
  - dag för dag: kalorier (mot dagsmålet) och vikt, för grafen
  - min verkliga förbrukning, räknad ur det jag ätit och hur vikten ändrats
  - en rad per vecka: snitt kcal och protein, pass och viktändring

Allt räknas lokalt, utan AI, och går bara till sidan (se CLAUDE.md).

Förbrukningen (TDEE): om jag ätit i snitt 2 600 kcal om dagen och vikten gått ner
0,25 kg i veckan har kroppen gjort av med 2 600 + 0,25 × 7 700 / 7 ≈ 2 875 kcal om
dagen. 7 700 kcal ≈ 1 kg kroppsvikt. Viktens lutning räknas med en rät linje genom
alla vägningar (minsta kvadrat), så att enstaka dagar med mycket vatten inte styr.

Ofullständiga dagar (jag har loggat under hälften av målet, t.ex. bara frukosten)
och dagens datum (dagen är inte slut) räknas inte i snitten.
"""

from datetime import date, timedelta

from skills.food import meals, training, weight

KCAL_PER_KG = 7700
INCOMPLETE_SHARE = 0.5      # under halva grundmålet = dagen är inte färdigloggad
TDEE_DAYS = 28              # förbrukningen räknas på de senaste fyra veckorna …
TDEE_MIN_FOOD_DAYS = 14     # … men kräver minst två veckor med färdigloggad mat …
TDEE_MIN_WEIGHINGS = 6      # … och minst sex vägningar …
TDEE_MIN_SPAN = 14          # … som sträcker sig över minst två veckor


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def daily(today: date, days: int = 84, food_path=meals.LOG_FILE, training_path=training.LOG_FILE,
          weight_path=weight.LOG_FILE) -> list[dict]:
    """
    En rad per dag, äldst först, fram till idag: ätit (kcal, protein), dagsmålet
    (grundmål + träning), träningen och dagens vikt. "komplett" säger om dagen räknas i snitten.
    """
    first = today - timedelta(days=days - 1)
    base = meals.kcal_goal()
    food: dict[str, dict] = {}
    for e in meals.load_log(food_path):
        if first.isoformat() <= e["datum"] <= today.isoformat():
            d = food.setdefault(e["datum"], {"kcal": 0.0, "protein": 0.0})
            d["kcal"] += e.get("kcal") or 0
            d["protein"] += e.get("protein") or 0
    sessions: dict[str, list] = {}
    for s in training.load(training_path)["pass"]:
        if not s.get("pagar"):
            sessions.setdefault(s["datum"], []).append(s)
    weights = {r["datum"]: r["kg"] for r in weight.days(weight_path) if r["kg"] is not None}

    out = []
    for i in range(days):
        day = (first + timedelta(days=i)).isoformat()
        f = food.get(day, {"kcal": 0.0, "protein": 0.0})
        trained = round(sum(s.get("kcal") or 0 for s in sessions.get(day, [])))
        out.append({
            "datum": day,
            "kcal": round(f["kcal"]),
            "protein": round(f["protein"]),
            "mal": base + trained,
            "traning_kcal": trained,
            "pass": len(sessions.get(day, [])),
            "kg": weights.get(day),
            "komplett": day < today.isoformat() and f["kcal"] >= base * INCOMPLETE_SHARE,
        })
    # Viktens 7-dagarssnitt (linjen i grafen): snittet av vägningarna veckan fram till dagen
    for i, row in enumerate(out):
        week = [r["kg"] for r in out[max(0, i - 6):i + 1] if r["kg"] is not None]
        row["kg_snitt"] = round(_mean(week), 2) if week else None
    return out


def slope_per_day(points: list[tuple[float, float]]) -> float | None:
    """Lutningen (kg per dag) på en rät linje genom punkterna (dag, kg)."""
    if len(points) < 2:
        return None
    mx = _mean([x for x, _ in points])
    my = _mean([y for _, y in points])
    var = sum((x - mx) ** 2 for x, _ in points)
    if var == 0:
        return None
    return sum((x - mx) * (y - my) for x, y in points) / var


def expenditure(rows: list[dict], today: date) -> dict:
    """
    Min verkliga förbrukning de senaste fyra veckorna. Saknas det data säger
    "saknas" vad som fattas, så att sidan kan visa hur långt det är kvar.
    """
    first = (today - timedelta(days=TDEE_DAYS)).isoformat()
    window = [r for r in rows if first <= r["datum"] < today.isoformat()]
    food = [r for r in window if r["komplett"]]
    weighed = [r for r in window if r["kg"] is not None]
    span = 0
    if weighed:
        span = (date.fromisoformat(weighed[-1]["datum"]) - date.fromisoformat(weighed[0]["datum"])).days
    status = {"matdagar": len(food), "vagningar": len(weighed), "dagar_vagt": span,
              "kravs": {"matdagar": TDEE_MIN_FOOD_DAYS, "vagningar": TDEE_MIN_WEIGHINGS,
                        "dagar_vagt": TDEE_MIN_SPAN}}
    if len(food) < TDEE_MIN_FOOD_DAYS or len(weighed) < TDEE_MIN_WEIGHINGS or span < TDEE_MIN_SPAN:
        return {"klar": False, **status}

    start = date.fromisoformat(weighed[0]["datum"])
    slope = slope_per_day([((date.fromisoformat(r["datum"]) - start).days, r["kg"]) for r in weighed])
    intake = _mean([r["kcal"] for r in food])
    tdee = intake - slope * KCAL_PER_KG
    goal = _mean([r["mal"] for r in window])      # grundmålet plus snittet av träningen
    return {
        "klar": True, **status,
        "forbrukning": int(round(tdee, -1)),
        "intag": round(intake),
        "kg_per_vecka": round(slope * 7, 2),
        "mal": round(goal),
        # Om jag äter precis enligt målet: så här mycket ändras vikten per vecka
        "mal_kg_per_vecka": round((goal - tdee) * 7 / KCAL_PER_KG, 2),
    }


def weeks(rows: list[dict], today: date, count: int = 8) -> list[dict]:
    """En rad per vecka, nyast först: snitt kcal och protein (färdigloggade dagar), pass och vikt."""
    monday = today - timedelta(days=today.weekday())
    out = []
    for i in range(count):
        start = monday - timedelta(weeks=i)
        end = start + timedelta(days=7)
        days = [r for r in rows if start.isoformat() <= r["datum"] < end.isoformat()]
        food = [r for r in days if r["komplett"]]
        kg = _mean([r["kg"] for r in days if r["kg"] is not None])
        if not food and kg is None and not any(r["pass"] for r in days):
            continue
        out.append({
            "vecka": start.isocalendar()[1],
            "monday": start.isoformat(),
            "matdagar": len(food),
            "kcal": round(_mean([r["kcal"] for r in food])) if food else None,
            "mal": round(_mean([r["mal"] for r in food])) if food else None,
            "protein": round(_mean([r["protein"] for r in food])) if food else None,
            "pass": sum(r["pass"] for r in days),
            "kg": round(kg, 1) if kg is not None else None,
        })
    # Viktändringen mot veckan innan (bara om båda veckorna har vägningar)
    for this, before in zip(out, out[1:]):
        if this["kg"] is not None and before["kg"] is not None:
            this["andring"] = round(this["kg"] - before["kg"], 1)
    return out


def overview(today: date | None = None) -> dict:
    """Det sidan visar: 12 veckor dag för dag, förbrukningen och veckorna."""
    today = today or date.today()
    rows = daily(today)
    return {
        "dagar": rows,
        "forbrukning": expenditure(rows, today),
        "veckor": weeks(rows, today),
        "protein_mal": meals.protein_goal(),
        "grundmal": meals.kcal_goal(),
    }
