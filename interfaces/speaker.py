"""
interfaces/speaker.py - Röstsyntes (Text-to-Speech) för Bengan
"""

import asyncio
import os
import subprocess
import edge_tts
import pygame

# Svensk neural röst (lugn manlig butler-ton)
VOICE = "sv-SE-MattiasNeural"
TEMP_AUDIO = "jarvis_reply.mp3"

RATE = "+0%"    # Lugnt och behärskat tempo
PITCH = "-3Hz"  # Något djupare och mer belevad ton

_mixer_ready = False


def _ensure_mixer():
    """Startar pygame-ljudet först när något ska spelas upp (servern behöver det aldrig)."""
    global _mixer_ready
    if not _mixer_ready:
        pygame.mixer.init()
        _mixer_ready = True

async def _generate_audio(text: str):
    communicate = edge_tts.Communicate(
        text=text,
        voice=VOICE,
        rate=RATE,
        pitch=PITCH
    )
    await communicate.save(TEMP_AUDIO)

def synthesize(text: str) -> bytes | None:
    """
    Gör om text till MP3-ljud med samma röst, för uppspelning i appen.
    Returnerar None om edge-tts inte går att nå – då läser appen upp med datorns egen röst.
    """
    async def _collect() -> bytes:
        audio = bytearray()
        communicate = edge_tts.Communicate(text=text, voice=VOICE, rate=RATE, pitch=PITCH)
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                audio.extend(chunk["data"])
        return bytes(audio)

    try:
        return asyncio.run(_collect()) or None
    except Exception:
        return None


def _speak_macos_fallback(text: str):
    """Lokal macOS say-fallback (100% offline)."""
    try:
        # Alva är datorns svenska röst; utan -v används systemets röst (ofta engelska)
        subprocess.run(["say", "-v", "Alva", "-r", "175", text], check=True)
    except Exception as e:
        print(f"Fallback say fel: {e}")

def speak(text: str):
    """Genererar tal och spelar upp i högtalarna."""
    if not text:
        return

    print(f"\n🗣️  Bengan: {text}")

    try:
        asyncio.run(_generate_audio(text))

        _ensure_mixer()
        pygame.mixer.music.load(TEMP_AUDIO)
        pygame.mixer.music.play()

        while pygame.mixer.music.get_busy():
            pygame.time.Clock().tick(10)

        pygame.mixer.music.unload()
    except Exception:
        _speak_macos_fallback(text)
    finally:
        if os.path.exists(TEMP_AUDIO):
            try:
                os.remove(TEMP_AUDIO)
            except PermissionError:
                pass

if __name__ == "__main__":
    speak("Bengan online. Alltid till er tjänst, sir.")
