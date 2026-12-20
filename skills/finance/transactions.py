"""
skills/finance/transactions.py – Alla köp som analysen räknar på, från ett ställe.

Två källor:
  1. Hämtade köp från banken (data/bank/transaktioner.enc, se bank_store.py).
     SEB lämnade ut två år bakåt vid första kopplingen.
  2. Det senaste kontoutdraget (CSV) i data/bank/, som reserv för äldre köp.

Bara kontona i BANK_ANALYSKONTON (i .env, standard "Konto 1") räknas. Konto 1
är kortkontot och samma konto som kontoutdraget. Med alla konton räknas
överföringar mellan dem dubbelt. CSN, som kommer till ett annat konto, läggs
ändå till som planerad inkomst (se income.py).

De slås ihop så här: de hämtade köpen, plus de köp i kontoutdraget som är
äldre än det äldsta hämtade. Då blir inget köp räknat två gånger, och snitt
och prognos får ändå hela historiken. Finns inga hämtade köp används bara
kontoutdraget, precis som förut.

Analyserna börjar ANALYS_FRAN (i .env, standard 2025-08-01, då pluggandet
började). Äldre köp ligger kvar i filen men räknas inte i något: rapporter,
budget, prognos, resor, genomgång och snitt. Ändra datumet för att ta med dem.

Om den krypterade filen inte går att låsa upp (t.ex. för att nyckeln saknas
i Nyckelringen) används kontoutdraget, så att ekonomisidan ändå fungerar.
"""

import os
from datetime import date, datetime
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

from skills.finance import bank_store

load_dotenv()
from skills.finance.csv_reader import read_csv

DATA_DIR = Path(__file__).parent.parent.parent / "data" / "bank"


def get_latest_csv_path() -> Optional[Path]:
    """Hittar den senaste CSV-filen i data/bank/."""
    if not DATA_DIR.exists():
        return None
    csvs = list(DATA_DIR.glob("*.csv"))
    if not csvs:
        return None
    # Sortera på senast ändrad
    return max(csvs, key=lambda p: p.stat().st_mtime)


def combine(fetched: list[dict], from_csv: list[dict]) -> list[dict]:
    """Hämtade köp plus de köp i kontoutdraget som är äldre än det äldsta hämtade. Nyaste först."""
    if not fetched:
        return from_csv
    oldest = min(t["date"] for t in fetched)
    older = [t for t in from_csv if t["date"] < oldest]
    return sorted(fetched + older, key=lambda t: t["date"], reverse=True)


def analysis_accounts() -> set[str]:
    """Kontona som analysen räknar på, t.ex. BANK_ANALYSKONTON="Konto 1, Konto 3"."""
    raw = os.environ.get("BANK_ANALYSKONTON", "Konto 1")
    return {name.strip() for name in raw.split(",") if name.strip()}


def analysis_start() -> date:
    """Första dagen som analyserna räknar med (ANALYS_FRAN, standard 1 augusti 2025)."""
    try:
        return date.fromisoformat(os.environ.get("ANALYS_FRAN", "2025-08-01").strip())
    except ValueError:
        return date(2025, 8, 1)


def load_transactions() -> list[dict]:
    """Alla köp från analysis_start(), i samma format som csv_reader.read_csv(). Tom lista om inget finns."""
    start = datetime.combine(analysis_start(), datetime.min.time())
    return [t for t in _load_all() if t["date"] >= start]


def _load_all() -> list[dict]:
    """Alla köp, även de före analysis_start()."""
    try:
        accounts = analysis_accounts()
        records = [r for r in bank_store.load() if r["konto"] in accounts]
        fetched = bank_store.as_transactions(records)
    except bank_store.StoreError:
        fetched = []
    path = get_latest_csv_path()
    from_csv = read_csv(path) if path else []
    return combine(fetched, from_csv)
