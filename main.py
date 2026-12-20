"""
main.py - Huvudingångspunkt för Bengan
"""

import argparse
import sys
from core.orchestrator import JarvisOrchestrator

def main():
    parser = argparse.ArgumentParser(description="Bengan Personlig AI-assistent")
    parser.add_argument("--text", action="store_true", help="Kör i textläge i terminalen")
    parser.add_argument("--summary", action="store_true", help="Visa snabb ekonomisk översikt direkt")
    parser.add_argument("--savings", action="store_true", help="Visa djup analys av sparmöjligheter och vanor")
    parser.add_argument("--app", "--dashboard", dest="app", action="store_true", help="Starta Bengan-appen (chatt, röst och ekonomi) och öppna den")
    parser.add_argument("--server", action="store_true", help="Starta bara servern i bakgrunden, utan att öppna något fönster")
    args = parser.parse_args()

    if args.app or args.server:
        from interfaces.server import start_server
        start_server(open_browser=not args.server)
        return

    orchestrator = JarvisOrchestrator()

    if args.savings:
        from skills.finance.savings_optimizer import get_detailed_savings_report
        print("\n" + get_detailed_savings_report() + "\n")
        return

    if args.summary:
        from skills.finance.advisor import get_quick_financial_overview
        print("\n" + "=" * 50)
        print("  Bengan Ekonomisk Rapport")
        print("=" * 50)
        print(get_quick_financial_overview())
        print("=" * 50 + "\n")
        return

    # Rösten (speaker, voice_mac) laddas först när den behövs, eftersom den
    # behöver paket som bara finns på Macen (requirements-mac.txt). Servern
    # (--server ovan) ska gå att starta utan dem.
    from interfaces.speaker import speak

    if args.text:
        print("=" * 60)
        print("  Bengan Textläge (Skriv 'exit' eller 'avsluta' för att sluta)")
        print("=" * 60)
        speak("Bengan textgränssnitt aktiverat, sir.")
        while True:
            try:
                user_input = input("\nSir: ").strip()
                if not user_input:
                    continue
                if user_input.lower() in ["exit", "quit", "avsluta"]:
                    print("Bengan: På återseende, sir.")
                    break
                result = orchestrator.chat(text=user_input)
                speak(result["reply"])
                # Åtgärder som ändrar något kräver godkännande
                for action in result["pending"]:
                    answer = input(f"Godkänn: {action['description']}? (j/n) ").strip().lower()
                    speak(orchestrator.resolve(action["id"], answer in ("j", "ja")))
            except (KeyboardInterrupt, EOFError):
                print("\nAvslutar.")
                break
        return

    # Standardläge: Röst på Mac
    from interfaces.voice_mac import MacVoiceInterface
    voice_app = MacVoiceInterface(orchestrator)
    try:
        voice_app.run()
    except KeyboardInterrupt:
        print("\nBengan försatt i viloläge, sir.")

if __name__ == "__main__":
    main()
