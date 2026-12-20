"""
skills/server/matning.py – Läser serverns mätvärden, utan nya paket och utan root.

Linux visar hårdvaran som vanliga textfiler, så det räcker att läsa filer:
  - /sys/class/hwmon/hwmon*/       temperaturer och fläktar. Varje mapp är en "givare" med
                                    en fil name: coretemp (processorn) och applesmc (Macens
                                    fläktar). Temperaturer står i tusendels grader (51000 = 51 °C).
  - /sys/class/power_supply/*/     batteriet (type = Battery) och laddaren (type = Mains)
  - /proc/meminfo, /proc/uptime    minnet och hur länge servern varit igång
  - diskutrymmet                   shutil.disk_usage, som df
  - SMART                          kräver root, så Bengan kör aldrig smartctl själv. Ett litet
                                    root-jobb (rollen smart i homelab) skriver `smartctl -j`
                                    till SMART_FILE varje timme, och här läses bara filen.

Varje funktion tar mappen som argument (sys_root, proc_root), så att testerna kan peka på
påhittade kopior i tests/server_data/ i stället för på riktiga /sys.
"""

import json
import os
import shutil
from datetime import datetime
from pathlib import Path

SYS = Path("/sys")
PROC = Path("/proc")
SMART_FILE = Path(os.environ.get("BENGAN_SMART_FIL", "/var/lib/bengan-smart/smart.json"))

# SMART-attribut (ATA) som räknar fel på disken. Det är ökningen som är intressant.
SMART_ERROR_IDS = {5: "omallokerade sektorer", 187: "okorrigerbara fel",
                   197: "väntande sektorer", 198: "oläsbara sektorer"}
# Attribut som säger hur sliten en SSD är; normaliserat värde = procent kvar av livslängden
SMART_WEAR_NAMES = ("Wear_Leveling", "SSD_Life_Left", "Percent_Lifetime_Remain", "Media_Wearout")


def _read(path: Path) -> str | None:
    """Innehållet i en fil i /sys, eller None om den saknas eller inte går att läsa."""
    try:
        return path.read_text().strip()
    except OSError:
        return None


def _number(path: Path) -> int | None:
    text = _read(path)
    try:
        return int(text) if text is not None else None
    except ValueError:
        return None


def _hwmon(sys_root: Path, name: str) -> list[Path]:
    """Givarmapparna med ett visst namn, t.ex. coretemp."""
    base = sys_root / "class" / "hwmon"
    if not base.is_dir():
        return []
    return [d for d in sorted(base.iterdir()) if _read(d / "name") == name]


def temperatures(sys_root: Path = SYS) -> dict | None:
    """Processorns temperatur: hela chipet ("Package id 0") och varje kärna, i °C."""
    sensors = {}
    for d in _hwmon(sys_root, "coretemp"):
        for f in sorted(d.glob("temp*_input")):
            value = _number(f)
            if value is None:
                continue
            label = _read(f.with_name(f.name.replace("_input", "_label"))) or f.name
            sensors[label] = round(value / 1000, 1)
    if not sensors:
        return None
    package = next((v for k, v in sensors.items() if k.startswith("Package")), None)
    return {"cpu": package if package is not None else max(sensors.values()), "givare": sensors}


def fans(sys_root: Path = SYS) -> list[dict]:
    """Macens fläktar (applesmc): varvtal nu och högsta varvtal."""
    out = []
    for d in _hwmon(sys_root, "applesmc"):
        for f in sorted(d.glob("fan*_input")):
            n = f.name.removesuffix("_input")
            out.append({"namn": (_read(d / f"{n}_label") or n).strip(),
                        "rpm": _number(f), "max": _number(d / f"{n}_max")})
    return out


def battery(sys_root: Path = SYS) -> dict | None:
    """Batteriet och laddaren. halsa = hur mycket batteriet rymmer nu jämfört med som nytt (%)."""
    base = sys_root / "class" / "power_supply"
    if not base.is_dir():
        return None
    bat, charger = None, None
    for d in sorted(base.iterdir()):
        kind = _read(d / "type")
        if kind == "Battery" and bat is None:
            bat = d
        elif kind == "Mains":
            charger = _number(d / "online") == 1
    if bat is None:
        return None
    # Batteriet anger antingen laddning (µAh, charge_*) eller energi (µWh, energy_*)
    full = _number(bat / "charge_full") or _number(bat / "energy_full")
    design = _number(bat / "charge_full_design") or _number(bat / "energy_full_design")
    status = _read(bat / "status")
    if charger is None and status:   # ingen laddare i /sys: gissa från batteriets status
        charger = status != "Discharging"
    return {"laddning": _number(bat / "capacity"), "status": status, "laddare": charger,
            "cykler": _number(bat / "cycle_count"),
            "halsa": round(100 * full / design) if full and design else None}


def disk(path: str = "/") -> dict:
    """Hur full disken är (som df)."""
    u = shutil.disk_usage(path)
    return {"procent": round(100 * u.used / u.total), "ledigt_gb": round(u.free / 1e9), "total_gb": round(u.total / 1e9)}


def memory(proc_root: Path = PROC) -> dict | None:
    """Minnet. MemAvailable är det program kan få, inklusive cache som kan släppas."""
    values = {}
    for line in (_read(proc_root / "meminfo") or "").splitlines():
        key, _, rest = line.partition(":")
        if rest.strip():
            values[key] = int(rest.split()[0])   # kB
    if "MemTotal" not in values or "MemAvailable" not in values:
        return None
    return {"total_gb": round(values["MemTotal"] / 1024 ** 2, 1),
            "ledigt_procent": round(100 * values["MemAvailable"] / values["MemTotal"])}


def uptime(proc_root: Path = PROC) -> int | None:
    """Sekunder sedan servern startade."""
    text = _read(proc_root / "uptime")
    try:
        return int(float(text.split()[0])) if text else None
    except ValueError:
        return None


def smart(path: Path = SMART_FILE, now: datetime | None = None) -> dict | None:
    """Root-jobbets SMART-fil. None om filen saknas (jobbet inte installerat än)."""
    try:
        data = json.loads(path.read_text())
        age = ((now or datetime.now()).timestamp() - path.stat().st_mtime) / 3600
    except (OSError, ValueError):
        return None
    errors, wear = 0, None
    for a in data.get("ata_smart_attributes", {}).get("table", []):
        if a.get("id") in SMART_ERROR_IDS:
            errors += int(a.get("raw", {}).get("value", 0))
        if wear is None and any(n in a.get("name", "") for n in SMART_WEAR_NAMES):
            wear = 100 - int(a.get("value", 100))
    nvme = data.get("nvme_smart_health_information_log")
    if nvme:
        errors += int(nvme.get("media_errors", 0))
        wear = nvme.get("percentage_used", wear)
    return {"ok": data.get("smart_status", {}).get("passed"),
            "fel": errors, "slitage": wear,
            "timmar": data.get("power_on_time", {}).get("hours"),
            "temp": data.get("temperature", {}).get("current"),
            "modell": data.get("model_name", ""),
            "alder_h": round(age, 1)}


def read_all(sys_root: Path = SYS, proc_root: Path = PROC, smart_file: Path = SMART_FILE,
             disk_path: str = "/", now: datetime | None = None) -> dict:
    """Alla mätvärden. Går en del inte att läsa blir den None och står i fel, resten läses ändå."""
    errors: list[str] = []

    def part(name, read):
        try:
            return read()
        except Exception:
            errors.append(name)
            return None

    return {
        "temp": part("temperaturen", lambda: temperatures(sys_root)),
        "flaktar": part("fläktarna", lambda: fans(sys_root)) or [],
        "batteri": part("batteriet", lambda: battery(sys_root)),
        "disk": part("disken", lambda: disk(disk_path)),
        "minne": part("minnet", lambda: memory(proc_root)),
        "upptid": part("upptiden", lambda: uptime(proc_root)),
        "smart": part("SMART", lambda: smart(smart_file, now)),
        "fel": errors,
    }
