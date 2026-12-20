"""
interfaces/mcp_mat.py - Låter Claude-appen spara rätter direkt i Bengans Mat-mapp.

Körs av Claude-appen på Macen som en lokal MCP-server (se CLAUDE.md, avsnittet Matcoach).
Då kan receptprojektet i Claude spara ett recept med verktyget spara_ratt, i stället
för att jag kopierar blocket till sidan Mat.

Minsta behörighet – servern kan BARA:
  - spara en ny rätt i Obsidian/Jarvis/Mat/ (samma kontroller som "Ny rätt" på sidan Mat)
  - lista namnen på rätterna som redan finns, så att Claude inte sparar dubbletter
  - lista vad som finns i kylen (namn, mängd och dagar till bäst före), för "vad kan jag laga?"
Den kan inte ändra eller ta bort rätter eller varor, och når inte matdagboken, priser
eller resten av Bengan.

Provkör (startar och väntar på Claude-appen, stoppa med Ctrl + C):
  ./venv/bin/python -m interfaces.mcp_mat
"""

import sys
from pathlib import Path

# Claude-appen startar filen direkt, inte från projektmappen – så den läggs till här
PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT))

from dotenv import load_dotenv
from mcp.server import MCPServer

from core.logger import log_event
from skills.food import fridge, meals

load_dotenv(PROJECT / ".env")

server = MCPServer(
    name="Bengan Mat",
    instructions=(
        "Sparar rätter i Bengans matcoach. Siffrorna gäller EN portion. "
        "Kolla lista_ratter först så att samma rätt inte sparas två gånger. "
        "När Noel undrar vad han kan laga: läs lista_kylen och använd helst det som går ut först."
    ),
)

MAX_RECIPE = 15_000


@server.tool()
def spara_ratt(namn: str, portioner: int, kcal: float, protein: float,
               kolhydrater: float, fett: float, recept: str = "", alias: str = "",
               gram: float = 0) -> str:
    """
    Sparar en ny rätt i Bengans matcoach så att den går att klicka in på sidan Mat.
    Alla siffror gäller EN portion och avrundas till heltal.
    recept är själva receptet (ingredienser och steg) i Markdown, valfritt.
    alias är andra namn på rätten, kommaseparerade, t.ex. "curry, kycklingcurry".
    gram är hur mycket en portion väger, t.ex. 300 för en kvarg (valfritt, 0 = okänt).
    """
    values = {"kcal": kcal, "protein": protein, "kolhydrater": kolhydrater, "fett": fett}
    block = meals.dish_block(namn, portioner, values, recept[:MAX_RECIPE], alias,
                             grams=gram if 0 < gram <= 5000 else None)
    try:
        dish = meals.save_dish(block)
    except ValueError as e:
        return f"Sparades inte: {e}"
    log_event("ny rätt", source="claude-appen", ratt=dish.name, kcal=dish.kcal)
    return f"Sparad i Bengan: {dish.name}, {dish.kcal:.0f} kcal och {dish.protein:.0f} g protein per portion."


@server.tool()
def lista_ratter() -> str:
    """Namnen på rätterna som redan är sparade i Bengan, med kcal per portion."""
    dishes = meals.load_dishes()
    if not dishes:
        return "Inga rätter sparade än."
    return "\n".join(f"- {d.name} ({d.kcal:.0f} kcal)" for d in dishes)


@server.tool()
def lista_kylen() -> str:
    """
    Det som finns i Noels kyl, frys och torrvaror just nu (från kvittona från Hemköp och det
    han lagt in själv), med plats inom parentes,
    det som går ut först överst. Använd det när han frågar vad han kan laga, och föreslå
    helst rätter som använder det som går ut snart. Bäst före är ofta uppskattat.
    """
    items = fridge.for_recipes()
    if not items:
        return "Kylen är tom (eller inget är inlagt än)."
    def when(d: int) -> str:
        return "har gått ut" if d < 0 else "går ut idag" if d == 0 else "går ut imorgon" if d == 1 else f"{d} dagar kvar"
    return "\n".join(f"- {i['vara']} ({i['plats'].lower()}): {i['mangd']}, {when(i['dagar_kvar'])}" for i in items)


if __name__ == "__main__":
    server.run()
