"""
core/logger.py - Loggar vad Jarvis gör och varför.

Varje händelse blir en rad JSON i data/jarvis_log.jsonl (ignoreras av git):
vilken fråga som kom in, vilka verktyg som kördes, vad som väntar på
godkännande och vad Noel godkände eller avbröt.
"""

import json
from datetime import datetime
from pathlib import Path

LOG_FILE = Path(__file__).parent.parent / "data" / "jarvis_log.jsonl"


def log_event(kind: str, **fields) -> None:
    """Skriver en händelse till loggen. Fel i loggningen får aldrig stoppa Jarvis."""
    entry = {"time": datetime.now().isoformat(timespec="seconds"), "kind": kind, **fields}
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")
    except OSError:
        pass


def read_recent(limit: int = 50) -> list[dict]:
    """De senaste händelserna, nyaste först."""
    try:
        lines = LOG_FILE.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []
    entries = []
    for line in reversed(lines[-limit:]):
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return entries
