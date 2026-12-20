"""
interfaces/voice_mac.py - Push-to-Talk röstgränssnitt för macOS med felsökning och VU-meter.
"""

import math
import sys
import threading
import time
import numpy as np
import scipy.io.wavfile as wav
import sounddevice as sd
from pynput import keyboard

from core.orchestrator import JarvisOrchestrator
from interfaces.speaker import speak

# MacBook Pro kör hårdvarumässigt på 48000 Hz
SAMPLE_RATE = 48000
AUDIO_FILE = "input.wav"

class MacVoiceInterface:
    def __init__(self, orchestrator: JarvisOrchestrator):
        self.orchestrator = orchestrator
        self.is_recording = False
        self.is_processing = False
        self.audio_buffer = []
        self.last_volume = 0.0
        self.pending = []   # åtgärder som väntar på godkännande

    def _audio_callback(self, indata, frames, time_info, status):
        if status:
            print(f"\n[Ljudstatus]: {status}", file=sys.stderr)

        # Beräkna volym (RMS)
        rms = np.sqrt(np.mean(indata**2))
        self.last_volume = rms

        if self.is_recording:
            self.audio_buffer.append(indata.copy())
            # Rita live volymmätare
            bars = int(min(rms * 150, 25))
            meter = "█" * bars + "░" * (25 - bars)
            sys.stdout.write(f"\r🎙️  [SPELAR IN] Volym: |{meter}| ")
            sys.stdout.flush()

    def start_listening(self):
        if self.is_processing:
            print("\n⏳ [Bengan tänker fortfarande, vänligen vänta...]")
            return
        self.audio_buffer = []
        self.is_recording = True
        print("\n\n🟢 [Startade inspelning - Tala i mikrofonen!]")

    def stop_listening(self):
        if not self.is_recording:
            return
        self.is_recording = False
        print("\n🔴 [Stoppade inspelning - Analyserar ljud...]")
        threading.Thread(target=self._process_audio, daemon=True).start()

    def _process_audio(self):
        self.is_processing = True

        if not self.audio_buffer:
            print("\n⚠️ Inget ljud fångades i bufferten.")
            self.is_processing = False
            return

        recorded_data = np.concatenate(self.audio_buffer, axis=0)
        max_amplitude = np.max(np.abs(recorded_data))
        duration = len(recorded_data) / SAMPLE_RATE

        print(f"📊 [Felsökning]: Längd = {duration:.1f} sekunder | Max volymtopp = {max_amplitude:.4f}")

        if max_amplitude < 0.01:
            print("⚠️ [Varning]: Ljudnivån var extremt låg eller helt tyst.")
            print("   Kontrollera att mikrofonen inte är mutad eller att rätt mikrofon är vald i macOS.")

        # Konvertera float32 till 16-bit PCM WAV för perfekt ljud
        int16_data = np.clip(recorded_data, -1.0, 1.0)
        int16_data = (int16_data * 32767).astype(np.int16)
        wav.write(AUDIO_FILE, SAMPLE_RATE, int16_data)
        print("🚀 [Skickar till Bengans hjärna...]")

        try:
            with open(AUDIO_FILE, "rb") as f:
                audio_bytes = f.read()

            result = self.orchestrator.chat(audio=audio_bytes)
            speak(result["reply"])
            self.pending = result["pending"]
            for action in self.pending:
                print(f"\n⚠️  Godkänn: {action['description']}? Skriv j eller n och tryck [ENTER].")

        except Exception as e:
            print(f"\n❌ Fel vid bearbetning: {e}")
        finally:
            self.is_processing = False
            print("\nReady. Tryck [ENTER] eller [MELLANSLAG] för att prata igen.")

    def on_press(self, key):
        # Felsökningsutskrift för att se om pynput tar emot tangenttryckningar
        key_name = getattr(key, 'name', str(key))
        # Avkommentera nedan om du vill se varje tangent:
        # print(f"\n[Debug pynput]: Tangent nedtryckt: {key_name}")

        # Walkie-Talkie (Höger Alt eller Shift)
        if key in [keyboard.Key.alt_r, keyboard.Key.shift_r]:
            if not self.is_recording and not self.is_processing:
                self.start_listening()
            return

        # Toggle med Mellanslag
        if key == keyboard.Key.space:
            if not self.is_recording and not self.is_processing:
                self.start_listening()
            elif self.is_recording:
                self.stop_listening()

    def on_release(self, key):
        if key in [keyboard.Key.alt_r, keyboard.Key.shift_r]:
            if self.is_recording:
                self.stop_listening()

    def _terminal_enter_listener(self):
        """
        Körs i en bakgrundstråd och lyssnar på vanliga [ENTER]-tryckningar i terminalen.
        Detta fungerar 100% säkert oavsett macOS Accessibility-behörigheter!
        """
        while True:
            try:
                line = sys.stdin.readline()
                # Väntar en åtgärd på godkännande gäller Enter som svar, inte som inspelning
                if self.pending and not self.is_recording:
                    approve = line.strip().lower() in ("j", "ja")
                    for action in self.pending:
                        speak(self.orchestrator.resolve(action["id"], approve))
                    self.pending = []
                    continue
                if not self.is_recording and not self.is_processing:
                    self.start_listening()
                elif self.is_recording:
                    self.stop_listening()
            except Exception:
                break

    def run(self):
        print("=" * 65)
        print("  Bengan Audio Interface & Felsökare")
        print("=" * 65)
        print("  🎙️ TESTA MIKROFONEN: När du pratar ska du se en volymmätare.")
        print()
        print("  SÅ HÄR STARTAR DU INSPELNING:")
        print("  1. 👉 [TRYCK ENTER I TERMINALEN] (Fungerar ALLTID, 0 behörigheter krävs)")
        print("  2. 👉 [TRYCK MELLANSLAG] (Kräver macOS Hjälpmedels-behörighet)")
        print("  3. 👉 [HÅLL IN HÖGER OPTION] (Walkie-talkie)")
        print()
        print("  Avsluta med Ctrl + C i terminalen.")
        print("=" * 65)

        speak("Bengan online. Alltid till er tjänst, sir.")

        # Starta terminalens Enter-lyssnare i bakgrunden
        enter_thread = threading.Thread(target=self._terminal_enter_listener, daemon=True)
        enter_thread.start()

        # Starta ljudström och pynput
        try:
            with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype='float32', callback=self._audio_callback):
                with keyboard.Listener(on_press=self.on_press, on_release=self.on_release) as listener:
                    listener.join()
        except Exception as e:
            print(f"\nObs: Global tangentbordslyssnare stötte på: {e}")
            print("Men [ENTER] i terminalen fungerar fortfarande!")
            while True:
                time.sleep(1)
