"""
skills/finance/ai_client.py – Enda stället där ekonomidelen anropar en AI direkt.

Vad den gör:
  Tillhandahåller EN funktion, ask_ai(), tänkt för t.ex.:
    (a) Föreslå kategori för okända köpmän
    (b) Förklara färdiga budgetsiffror på svenska

  Allt annat (beräkningar, läsning) sker i ren Python – AI rörs aldrig.

Byta provider:
  Sätt miljövariabeln AI_PROVIDER till "gemini" eller "claude".
  Standardvärde är "gemini".

API-nycklar:
  Gemini-nyckeln läses från macOS Nyckelringen (core/nycklar.py),
  med miljövariabeln GEMINI_API_KEY som reserv.
  ANTHROPIC_API_KEY läses från miljövariabler (eller .env i projektroten).
  Nycklarna får ALDRIG finnas i koden.

Sifferrensning (sekretess):
  Innan text skickas till API:et rensas alla siffersträngar som
  liknar konto-, person- eller telefonnummer bort.
  Se _scrub_numbers() för detaljer.
"""

import json
import os
import re
import ssl
import urllib.request

from dotenv import load_dotenv

load_dotenv()


# ---------------------------------------------------------------------------
# Sifferrensning – körs alltid innan text når API:et
# ---------------------------------------------------------------------------

# Mönster för siffror som kan vara känsliga:
#   - 10+ siffror i följd (kontonummer, personnummer, telefon)
#   - 6 siffror + bindestreck + 4 siffror (personnummer ÅÅMMDD-XXXX)
_SENSITIVE_PATTERNS = [
    re.compile(r"\b\d{6,8}-\d{4}\b"),        # personnummer: 850312-1234 eller 19850312-1234
    re.compile(r"\b\d{10,}\b"),               # långa siffersträngar
]


def _scrub_numbers(text: str) -> str:
    """
    Tar bort siffersträngar som liknar konto-, person- eller telefonnummer.

    Ersätter dem med platshållaren [REDACTED].
    Körs automatiskt av ask_ai() – du behöver inte anropa den direkt.
    """
    for pattern in _SENSITIVE_PATTERNS:
        text = pattern.sub("[REDACTED]", text)
    return text


# ---------------------------------------------------------------------------
# Gemensam hjälp för HTTP-anrop (urllib – inget extra paket behövs)
# ---------------------------------------------------------------------------

def _get_ssl_context() -> ssl.SSLContext:
    """Skapar en säker SSL-kontext som fungerar på macOS."""
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def _require_key(name: str) -> str:
    """Hämtar en API-nyckel från miljön eller kastar ett tydligt fel."""
    api_key = os.environ.get(name)
    if not api_key:
        raise EnvironmentError(
            f"Miljövariabeln {name} är inte satt. "
            "Lägg till den i din .env-fil (aldrig i koden!)."
        )
    return api_key


def _post_json(url: str, body: dict, headers: dict) -> dict:
    """Skickar ett JSON-POST-anrop och returnerar svaret som dict."""
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    with urllib.request.urlopen(req, context=_get_ssl_context()) as resp:
        return json.loads(resp.read())


# ---------------------------------------------------------------------------
# Provider-anrop
# ---------------------------------------------------------------------------

def _call_gemini(prompt: str) -> str:
    """Skickar prompt till Google Gemini och returnerar svaret som sträng."""
    from core.nycklar import gemini_key
    api_key = gemini_key()                   # Nyckelringen (core/nycklar.py)
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        "gemini-3.8-flash:generateContent"
    )
    data = _post_json(
        url,
        {"contents": [{"parts": [{"text": prompt}]}]},
        # Nyckeln i en header i stället för i URL:en, så att den inte hamnar i loggar
        {"x-goog-api-key": api_key},
    )
    return data["candidates"][0]["content"]["parts"][0]["text"].strip()


def _call_claude(prompt: str) -> str:
    """Skickar prompt till Anthropic Claude Haiku och returnerar svaret som sträng."""
    api_key = _require_key("ANTHROPIC_API_KEY")
    data = _post_json(
        "https://api.anthropic.com/v1/messages",
        {
            "model": "claude-haiku-5-5",
            "max_tokens": 256,
            "messages": [{"role": "user", "content": prompt}],
        },
        {"x-api-key": api_key, "anthropic-version": "2023-06-01"},
    )
    return data["content"][0]["text"].strip()


# ---------------------------------------------------------------------------
# Publik funktion – den ENDA ingångspunkten
# ---------------------------------------------------------------------------

def ask_ai(prompt: str, provider: str | None = None) -> str:
    """
    Skickar en prompt till valt AI-API och returnerar svaret.

    Siffror som liknar konto-, person- eller telefonnummer rensas bort
    automatiskt INNAN texten lämnar programmet.

    Parametrar:
      prompt    Den text du vill skicka till AI:t
      provider  "gemini" eller "claude". Om None används miljövariabeln
                AI_PROVIDER, annars faller det tillbaka på "gemini".

    Kastar:
      EnvironmentError       om rätt API-nyckel saknas
      urllib.error.URLError  om nätverksanropet misslyckas
    """
    if provider is None:
        provider = os.environ.get("AI_PROVIDER", "gemini").lower()

    safe_prompt = _scrub_numbers(prompt)

    if provider == "gemini":
        return _call_gemini(safe_prompt)
    if provider == "claude":
        return _call_claude(safe_prompt)
    raise ValueError(f"Okänd AI-provider: '{provider}'. Välj 'gemini' eller 'claude'.")
