# Finance Assistant

A personal finance tracker built as a Telegram bot. Send a message describing what you spent or earned and the bot parses it, categorises it, and stores it in a Google Sheet — no forms, no manual data entry.

---

## Features

- **Natural-language transaction entry** — type "spent 350 on petrol" or "salary 45k mili" in English, Hindi, or Hinglish and the bot understands it
- **AI-powered parsing** — uses the Groq API to extract amount, type (income/expense), and category from free-form text
- **13 categories** — 7 expense (Food & Drinks, Transport, Housing & Utilities, Health, Shopping, Entertainment, Other) and 6 income (Salary, Business, Investment Returns, Pocket Money, Refunds & Cashback, Other Income)
- **Google Sheets storage** — every transaction is written to a styled, auto-formatted spreadsheet; no separate database required
- **All-time net balance** — instant `/balance` command showing total income minus total expenses
- **Transaction history** — `/recent` shows the last 10 transactions
- **Savings goals** — create named goals with targets and optional deadlines, deposit toward them, track progress with a visual bar; completed goals lock funds, broken goals refund them
- **PDF export** — `/export` generates a multi-page PDF report with cover page, executive summary, income analysis, expense analysis, category breakdown, and full transaction history; password-protected with rate limiting
- **Password-protected access** — the bot requires a password on first use; specific Telegram user IDs can be whitelisted to skip the prompt
- **Webhook + polling** — runs in polling mode locally; serves a Flask health endpoint so Render keeps the service alive in production

---

## How It Works

```
User message (Telegram)
        │
        ▼
  bot.py — authenticates user, routes message
        │
        ├─► If goal-related → detect_goal_deposit() [Groq API]
        │         └─► add_to_goal() → logs "Goal Saving" expense
        │
        └─► Regular transaction → extract_transaction() [Groq API]
                  └─► append_transaction() → Google Sheets row + styling
```

For `/export`:
```
/export → type selection → date range → password verification
        → generate_pdf() [ReportLab + matplotlib] → PDF sent as document
```

Goal deposits and refunds are logged as ordinary transactions (category "Goal Saving" / "Goal Refund") so the net balance calculation always stays correct — it is computed purely from the Transactions sheet.

---

## Technology Stack

| Component | Library / Service |
|---|---|
| Telegram bot framework | python-telegram-bot 21.6 |
| AI parsing | Groq API (configurable model chain) |
| Data storage | Google Sheets via gspread 6.1.2 |
| Google authentication | google-auth 2.35.0 |
| PDF generation | ReportLab + matplotlib |
| Web server (health check) | Flask + Gunicorn |
| Environment config | python-dotenv |
| Export password hashing | bcrypt |

---

## Project Structure

```
finance_bot/
├── bot.py                 # Entry point — Telegram handlers and Flask health server
├── gemini_handler.py      # Groq AI integration — transaction and goal-deposit parsing
├── sheets_handler.py      # Google Sheets reads/writes for Transactions and Goals sheets
├── export_handler.py      # /export conversation handler and PDF builder
├── analytics_handler.py   # Report aggregation and PNG chart generation (via subprocess)
├── dashboard_worker.py    # Isolated matplotlib renderer invoked by analytics_handler
├── goal_handler.py        # Pure formatting helpers for goal display messages
├── auth.py                # Password verification and in-memory session management
├── utils.py               # Formatting helpers for Telegram message replies
├── download_fonts.py      # One-time utility to download Poppins fonts
├── test_pdf_report.py     # Acceptance tests for the PDF export engine
├── fonts/                 # Poppins TTF fonts for PDF generation
│   ├── Poppins-Regular.ttf
│   ├── Poppins-Medium.ttf
│   └── Poppins-Bold.ttf
├── requirements.txt
├── Procfile               # Render/Heroku startup command
├── render.yaml            # Render deployment configuration
├── .env.example           # Environment variable template
├── README.md
└── SETUP.md
```

---

## Project Overview

**Finance Assistant**
![](assets/screenshots/finance-assistant-bot.png)
---

## Deployment

The project is configured for [Render](https://render.com) as a free-tier web service.

The `Procfile` starts the bot with `python bot.py`. A lightweight Flask server runs in a background thread on `$PORT` so Render's health checks pass. The bot itself runs in long-polling mode.

See [SETUP.md](SETUP.md) for full deployment instructions.

---

## Security

- All secrets (`TELEGRAM_BOT_TOKEN`, `GROQ_API_KEY`, `BOT_PASSWORD`, Google credentials) are read from environment variables and never hardcoded.
- Google service account credentials are stored outside the repository and provided at runtime via `GOOGLE_CREDENTIALS_PATH` (file path or inline JSON).
- The export PDF requires a separate password, stored as a bcrypt hash in `EXPORT_PASSWORD_HASH`. It falls back to `BOT_PASSWORD` if not set.
- Password messages are deleted from the chat immediately after reading.
- The bot enforces a 5-attempt / 10-minute lockout on failed export password attempts.
- `.env` and `credentials.json` are listed in `.gitignore` and must never be committed.

---

## Author

Built by Ashish Maurya.
