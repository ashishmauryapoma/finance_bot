# Telegram Finance Bot

A personal finance tracking bot powered by **Google Gemini 4 Hydrogen** and Google Sheets.

Send any natural-language transaction message and it gets parsed and stored automatically.

---

## Features

- Natural-language transaction parsing (English + Hindi)
- Expense & income tracking with automatic categorisation
- Google Sheets storage with styled formatting
- Monthly summaries, balance overview
- Savings goal tracker (create, deposit, complete, break)
- Password-protected access
- Webhook and polling modes (deploy on Render or run locally)

---

## Quick Start

### 1. Prerequisites

- Python 3.11+
- A Telegram bot token ([BotFather](https://t.me/BotFather))
- A Google Gemini API key ([Google AI Studio](https://aistudio.google.com/app/apikey))
- A Google Cloud service account with Sheets + Drive access (`credentials.json`)
- A Google Spreadsheet (share it with the service account email)

### 2. Install dependencies

```bash
pip install -r requirements.txt
```

### 3. Configure environment

Copy `.env.example` to `.env` and fill in your values:

```bash
cp .env.example .env
```

| Variable | Description |
|---|---|
| `TELEGRAM_BOT_TOKEN` | Your bot token from BotFather |
| `BOT_PASSWORD` | Password to protect the bot |
| `GEMINI_API_KEY` | Gemini API key from Google AI Studio |
| `GEMINI_MODEL` | Model identifier (default: `gemini-4-hydrogen`) |
| `GOOGLE_CREDENTIALS_PATH` | Path to `credentials.json` (default: `credentials.json`) |
| `SPREADSHEET_ID` | ID from the Google Sheets URL |
| `SHEET_NAME` | Worksheet name (default: `Transactions`) |
| `WEBHOOK_URL` | Public HTTPS URL for webhook mode (leave blank for polling) |

### 4. Run locally (polling mode)

```bash
python bot.py
```

### 5. Deploy to Render

Push the repo to GitHub, create a new **Web Service** on Render, connect the repo, and set all environment variables in the Render dashboard. The `render.yaml` pre-fills the non-secret defaults.

---

## Example transactions

```
Spent 250 on petrol today
Bought groceries for 850 using UPI
Received 15000 salary
Paid 1200 electricity bill yesterday
Got 2000 from Rahul for borrowed money
Paid 300 for lunch and 100 for coffee
```

---

## Commands

| Command | Description |
|---|---|
| `/start` | Log in |
| `/recent` | Last 10 transactions |
| `/summary` | Monthly income/expense summary |
| `/balance` | Net balance + goals breakdown |
| `/goal` | List all goals |
| `/goal set <name> \| <amount> \| <deadline>` | Create a goal |
| `/goal add <name> <amount>` | Deposit toward a goal |
| `/goal view <name>` | View goal details |
| `/goal break <name>` | Delete goal and refund balance |
| `/logout` | Log out |
| `/help` | Help |

---

## Migration from Groq

This project was migrated from Groq (llama-3.3-70b-versatile) to Google Gemini 4 Hydrogen in November 2026.

Changes:
- `groq_handler.py` replaced by `gemini_handler.py`
- `groq==0.13.1` replaced by `google-genai>=1.0.0` in `requirements.txt`
- `GROQ_API_KEY` / `GROQ_MODEL` replaced by `GEMINI_API_KEY` / `GEMINI_MODEL`
- All other files and the Google Sheets schema are unchanged

---

OK Tested ✅
