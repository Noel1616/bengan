"""
icloud.py – Filer i iCloud Drive som inte laddats ner till datorn än.

Med "Optimera Mac-lagring" kan en ny fil från mobilen ligga kvar i molnet och bara
synas som en tom platshållare på datorn. Att läsa en sådan fil från servern ger
felet "Resource deadlock avoided". Därför kollar inkorgarna först om filen finns
på riktigt, och ber annars iCloud ladda ner den – den läses nästa minut.

Två sorters platshållare:
  - nyare macOS: filen har flaggan "dataless" (syns med  ls -lO)
  - äldre macOS: en dold fil, t.ex. ".mat 2026-11-15 19.30.00.jpg.icloud"
"""

import subprocess
from pathlib import Path

SF_DATALESS = 0x40000000     # macOS-flagga: innehållet finns bara i molnet


def is_placeholder(p: Path) -> bool:
    """True om filen bara finns i molnet (oavsett sort)."""
    if p.name.startswith(".") and p.name.endswith(".icloud"):
        return True
    try:
        return bool(getattr(p.stat(), "st_flags", 0) & SF_DATALESS)
    except OSError:
        return False


def request_download(p: Path) -> None:
    """Ber iCloud ladda ner filen. Väntar inte – det tar oftast ett par sekunder."""
    if p.name.startswith(".") and p.name.endswith(".icloud"):
        p = p.with_name(p.name[1:-len(".icloud")])
    try:
        subprocess.Popen(["brctl", "download", str(p)],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass    # brctl saknas (t.ex. i tester på annan dator)


def not_ready(p: Path) -> bool:
    """True om filen inte går att läsa än. Ber i så fall iCloud hämta den."""
    if is_placeholder(p):
        request_download(p)
        return True
    return False
