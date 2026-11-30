# BolKar — Voice-First AI Khata & Billing Assistant

**BolKar** ("Speak & Do") is a voice-first AI Khata (credit ledger) and daily cash/UPI billing assistant built for India's 13M+ neighborhood kirana stores. Designed around **Wispr Flow** system-wide voice dictation (with a built-in Browser Web Speech API microphone fallback), shopkeepers simply speak naturally in **Hinglish**, **Telugu-English**, or **Indian English**—no manual typing, complex menus, or POS friction.

---

## Key Features

- **Wispr Flow-First Dictation Studio (`index.html`)**: Auto-focused voice/text box ready for Wispr Flow (`Fn` / `Ctrl+Win`) plus a browser Web Speech API (`en-IN`) mic button fallback and Hinglish TTS confirmation.
- **1-Click Demo Voice Command Pills**: Instant Hinglish & Telugu-English test commands (`ADD_CREDIT`, `SETTLE_PAYMENT`, `CHECK_BALANCE`).
- **Gemini Structured JSON Parsing + Bulletproof Fallback (`main.py`)**:
  - Uses `google-genai` (`gemini-4-hydrogen` via `GEMINI_API_KEY`) with strict JSON Schema output to extract `customer_name`, `action`, `items`, `amount`, `payment_mode`, and a natural Hinglish `reply`.
  - Automatically falls back to a deterministic regex/rule-based Hinglish & Telugu-English parser whenever `GEMINI_API_KEY` is missing, empty, or unreachable—guaranteeing zero crashes during evaluation.
- **Persistent SQLite Ledger (`khata.db`)**: Pre-seeded with 4 realistic Indian kirana customers (`Ramesh Sharma`, `Suresh Patel`, `Lakshmi Devi`, `Venkatesh Rao`) and live Daily Cash / UPI Summary metrics that persist across refreshes.

---

## Project Structure

```text
.
├── main.py            # FastAPI backend, Gemini + fallback parser, SQLite persistence
├── index.html         # Single-screen Tailwind CSS + Vanilla JS dashboard
├── requirements.txt   # Python dependencies
├── Dockerfile         # Python 3.11-slim production container (port 8000)
├── .dockerignore      # Excludes local venv, db, and scratch files
├── .env.example       # Sample environment variables
├── submission.html    # 2-page hackathon pitch document
├── submission.pdf     # Rendered PDF of the pitch document
└── README.md          # Setup and usage guide
```

---

## Quick Start (Docker)

1. **Build the Docker image:**
   ```bash
   docker build -t bolkar-voice .
   ```

2. **Run with fallback parser (no API key required):**
   ```bash
   docker run --rm -p 8000:8000 bolkar-voice
   ```

3. **Run with Gemini API enabled (optional):**
   ```bash
   docker run --rm -p 8000:8000 -e GEMINI_API_KEY="your-api-key" bolkar-voice
   ```

4. Open **http://localhost:8000** in your browser.

---

## Quick Start (Local Python)

```bash
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -r requirements.txt
cp .env.example .env   # Optional: add GEMINI_API_KEY
uvicorn main:app --host 0.0.0.0 --port 8000
```

---

## API Endpoints

| Method | Endpoint | Description |
| --- | --- | --- |
| `GET` | `/` | Serves the single-screen BolKar dashboard (`index.html`) |
| `GET` | `/api/health` | Service status, active Gemini model, and key configuration state |
| `GET` | `/api/ledger` | Returns all customers, recent transactions, and Daily Cash/UPI summary |
| `POST` | `/api/parse-voice` | Parses `{"text": "..."}` via Gemini or fallback, updates `khata.db`, returns confirmation & updated ledger |
| `POST` | `/api/reset-demo` | Resets `khata.db` back to the 4 pre-populated demo customers |

---

## Example Voice Commands

- `"Ramesh bhai ke khate mein 2 kilo chini aur 1 litre tel likh do, 240 rupaye"` &rarr; `ADD_CREDIT`
- `"Received 500 cash from Suresh, clear his balance"` &rarr; `SETTLE_PAYMENT` (`CASH`)
- `"Venkatesh garu 300 PhonePe UPI chesaru, account lo update cheyi"` &rarr; `SETTLE_PAYMENT` (`UPI`)
- `"Lakshmi Devi ka balance kitna baki hai batao"` &rarr; `CHECK_BALANCE`
