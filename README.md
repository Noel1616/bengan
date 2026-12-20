# Bengan – a personal AI assistant

Bengan is a voice-first personal assistant I built for my own everyday life as a student. It started as one chat window and grew into a small system. One AI model routes each question to the right tool: my calendar, my finances, my studies, my food and training, my fridge, selling things on Tradera, and the health of the home server it runs on.

The code, comments and UI are in Swedish, because it is built for me. This README explains it in English.

> Built with AI assistance: much of the code was written together with Claude Code. My part has been the idea, what each feature should do, and the decisions on design, privacy and security, such as what may be sent to the AI and what needs my approval. I understand how the system and its main parts work, and I keep learning the code in more depth as it grows.

## What it does

| Area | What Bengan does | Folder |
|---|---|---|
| **Orchestrator** | Sends each question (text or voice) to Gemini together with a list of tools, runs the tools that only read, and holds back anything that changes data until I approve it. | `core/orchestrator.py` |
| **Calorie counter** | My usual dishes as Markdown files in Obsidian, a daily food journal, meal prep for several days, and daily targets for calories and protein. Product lookup through Open Food Facts. | `skills/food/meals.py`, `journal.py`, `foodsearch.py` |
| **Fridge** | Reads my digital grocery receipts (Hemköp), keeps track of what is left, estimates best-before dates with fixed rules (no AI), and sends a notification the day before something expires. | `skills/food/fridge.py`, `hemkop.py` |
| **Training and health** | Strength sessions from a self-hosted gym log (openGym), weight, sleep and drinks from an iPhone widget. All of it is computed locally. | `skills/food/` |
| **Study coach** | Reads my course schedule from TimeEdit and my course notes in Obsidian, shows whether I am on pace, plans the next day, and generates new exam-style exercises. | `skills/study/`, `core/morgonplan.py` |
| **Finance** | Read-only bank connection through Enable Banking (open banking, AIS only, never payments). Encrypted transaction storage, rule-based categories, budgets, reports and savings suggestions. | `skills/finance/` |
| **Selling on Tradera** | Takes photos of an item. Gemini writes a draft listing, the category and price come from Tradera's own data, and nothing is posted until I press "publish" twice. | `skills/tradera/` |
| **Calendar** | Reads Apple Calendar (EventKit on macOS, CalDAV on Linux) and writes only to its own calendar. | `skills/calendar/`, `core/kalender.py` |
| **Server health** | Temperature, battery, disk (SMART) and memory on the Linux server, with notifications when a limit is crossed. | `skills/server/` |
| **App** | A single web app (desktop and phone as a PWA) with pages for Today, Plan, Studies, Food, Training, Fridge, Sell, Calendar, Server and the log. It keeps working offline: changes are queued in the phone and sent when the server is reachable again. | `interfaces/` |

## Architecture

```mermaid
flowchart LR
    U[Me: voice or text<br/>desktop or phone] --> S[Local web server<br/>127.0.0.1 only]
    S --> O[Orchestrator<br/>Gemini with tool calling]
    O -->|read tools run directly| T[Tools]
    O -->|write tools| A{My approval<br/>Approve / Cancel}
    A --> T
    T --> F[Finance]
    T --> M[Food, fridge, training]
    T --> ST[Study coach]
    T --> C[Calendar]
    T --> TR[Tradera]
    T --> H[Server health]
    O --> L[(Log of every action)]
```

- **One agent with tools, not many agents.** I start with a single agent and only split out a sub-agent once an area has grown enough to need it.
- **Plain code where AI is not needed.** Budgets, daily targets, best-before dates, pace and the morning plan are computed by ordinary Python, so they are predictable and testable. AI is used for language: understanding the question, writing a listing, and suggesting a category for an unknown shop.
- **Voice in, voice out.** Recorded audio goes straight to Gemini as WAV. Replies are spoken with a Swedish voice.
- **Runs on an old MacBook Pro with Debian** at home, which is always on and reached from my phone over Tailscale.

## Security and privacy

The assistant has access to my bank, calendar and health data, so security was a design goal from the start:

- **Anything that changes data needs my approval.** Calendar events, learned rules, food entries and Tradera listings become a pending action in the app. The model can propose actions, but it cannot carry them out by itself. Gemini's automatic tool execution is explicitly turned off.
- **External content is data, never instructions.** Text from receipts, web pages or listings is never treated as a command, and it is never saved into the assistant's memory.
- **Minimal data to the AI.** Individual transactions, amounts and account numbers never leave the machine. Only shop names (for category suggestions) and short totals go to the model. Long numbers such as personal ID and account numbers are filtered out (`skills/finance/ai_client.py`). Sleep and health details are never sent to the model at all.
- **Secrets in the OS keychain.** API keys and sessions live in the macOS Keychain, or on Linux in a file that only the service user can read (`core/nycklar.py`). Never in `.env` or git. For services that need a login (Hemköp, Tradera) I log in myself, and only the session cookies are stored, never passwords.
- **Bank access is read-only by construction.** Only the account-information API is used. Stored transactions are encrypted with a key from the keychain (`skills/finance/bank_store.py`).
- **A locked-down local server.** It listens on 127.0.0.1 only, checks the Host and Origin headers, and requires a secret per-start token for every API call, so other websites cannot read or change anything. From the phone it is reachable only from my own devices on Tailscale, and only on an allow-list of pages.
- **Everything is logged,** so I can see what each part did and why.

## Tests

About 490 unit tests cover the logic: finance, food, fridge, receipts, study pace, the calendar, server health, the mobile access rules and more.

```bash
python -m venv venv
./venv/bin/pip install -r requirements.txt
./venv/bin/python -m unittest discover tests -v
```

## Running it

Bengan is built around my own accounts (bank, TimeEdit, Obsidian vault, Tradera), so it is meant as a portfolio project to read rather than a turnkey app. With a Gemini API key stored via `./venv/bin/python -m core.nycklar gemini`, `./jarvis` starts the server and opens the app on `http://localhost:8080`.

## Tech

Python 3.13 · Google Gemini (`google-genai`, tool calling, audio input) · plain HTML/CSS/JS with a service worker and IndexedDB · EventKit / CalDAV · Enable Banking (PSD2 open banking, JWT) · Tradera API · Web Push · Tailscale · Debian with systemd
