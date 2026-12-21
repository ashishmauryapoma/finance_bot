# Telegram Finance Bot - Dual Balance System

A personal finance tracking bot powered by **Google Gemini 4 Hydrogen** and Google Sheets with **separate Cash and Online balance tracking**.

Send any natural-language transaction message and it gets parsed, categorized by payment method, and stored automatically.

---

## Features

- **Dual Balance Tracking:** Separate Cash and Online balances with automatic payment method detection
- **Natural-language transaction parsing:** English + Hindi support with payment method recognition (UPI, GPay, Paytm, cash, etc.)
- **Smart categorization:** Automatic expense/income categorization across 100+ categories
- **Google Sheets integration:** Styled 8-column transaction ledger with automatic migration
- **Professional PDF reports:** Dual-balance breakdown with separate Cash/Online statements (AES-256 encrypted)
- **Savings goal tracker:** Multiple goals with deposits, completion tracking, and refunds
- **Password-protected access:** Bot-level authentication for security
- **Flexible deployment:** Webhook (Render) or polling (local) modes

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
| `PDF_PASSWORD` | Password for PDF encryption (production env var - **set this on Render**) |

**Additional Configuration Files:**

| File | Purpose |
|---|---|
| `config/balance_config.json` | Opening balances for Cash and Online accounts |
| `config/pdf_config.json` | PDF password settings (local development) |

### 4. Run locally (polling mode)

```bash
python bot.py
```

### 5. Deploy to Render

Push the repo to GitHub, create a new **Web Service** on Render, connect the repo, and set all environment variables in the Render dashboard. The `render.yaml` pre-fills the non-secret defaults.

**Important:** Set the `PDF_PASSWORD` environment variable on Render for production PDF encryption.

**See:** `DEPLOYMENT_GUIDE.md` for complete deployment instructions.

---

## Dual Balance System

### Balance Categories

The bot tracks **two independent balance categories**:

1. **Cash Balance:** Physical cash transactions (default for unspecified payment methods)
2. **Online Balance:** Digital payments (UPI, GPay, PhonePe, Paytm, bank transfers, cards, etc.)

**Bank Account:** Union Bank of India, Account XXXX3291 (configurable in `config/balance_config.json`)

### Automatic Payment Detection

The AI automatically detects payment methods from your messages:

- **"Spent 100 on groceries"** → Cash (no payment method specified)
- **"Spent 100 on groceries via UPI"** → Online (UPI keyword detected)
- **"Paid 500 through GPay"** → Online (GPay keyword detected)
- **"Received 1000 in cash"** → Cash (explicitly mentioned)

### Sample /balance Output

```
💵 CASH BALANCE
₹ 1,400.00

🏦 ONLINE BALANCE
Union Bank of India
Account: XXXX3291

₹ 5,800.00

━━━━━━━━━━━━━━━━━━━━

💎 TOTAL AVAILABLE BALANCE
₹ 7,200.00

━━━━━━━━━━━━━━
```

### PDF Reports

Generate comprehensive dual-balance reports with `/summary pdf`:

- **Financial Overview:** Opening/closing balances for both Cash and Online
- **Cash Transaction History:** All cash transactions with running balance
- **Online Transaction History:** All online transactions with running balance
- **Complete Transaction History:** Combined view with payment method classification
- **AES-256 Encryption:** Password-protected for security

**See:** `DUAL_BALANCE_IMPLEMENTATION.md` for complete details.

---

## Example Transactions

### Cash Transactions (Default)
```
Spent 250 on petrol today
Received 15000 salary
Paid 300 for lunch in cash
Got 2000 from Rahul for borrowed money
```

### Online Transactions (Auto-detected)
```
Bought groceries for 850 using UPI
Paid 1200 electricity bill via GPay
Received 5000 through PhonePe
Paid 300 rent via NEFT
Spent 150 on coffee via Paytm
```

**Payment Keywords:** UPI, GPay, Google Pay, PhonePe, Paytm, BHIM, card payment, net banking, NEFT, IMPS, RTGS, online transfer

**Default Behavior:** Transactions without payment keywords are classified as **Cash**

---

## Commands

| Command | Description |
|---|---|
| `/start` | Log in with password |
| `/recent` | Last 10 transactions with payment method indicators |
| `/summary` | Monthly income/expense summary |
| `/summary pdf` | **Full dual-balance PDF report** (Cash & Online breakdown, password-protected) |
| `/balance` | **Cash / Online / Total available balance** |
| `/goal` | List all savings goals |
| `/goal set <name> \| <amount> \| <deadline>` | Create a savings goal |
| `/goal add <name> <amount>` | Deposit toward a goal |
| `/goal view <name>` | View goal details |
| `/goal break <name>` | Delete goal and refund balance |
| `/logout` | Log out from bot |
| `/help` | Show all commands |

---

## Migration from Groq

This project was migrated from Groq (llama-3.3-70b-versatile) to Google Gemini 4 Hydrogen in November 2026.

Changes:
- `groq_handler.py` replaced by `gemini_handler.py`
- `groq==0.13.1` replaced by `google-genai>=1.0.0` in `requirements.txt`
- `GROQ_API_KEY` / `GROQ_MODEL` replaced by `GEMINI_API_KEY` / `GEMINI_MODEL`
- All other files and the Google Sheets schema are unchanged

---

## Version History

### v2.0 - Dual Balance System (January 2025)

✅ **Major Features:**
- Separate Cash and Online balance tracking
- Automatic payment method detection from natural language
- 8-column Google Sheets schema with automatic migration
- Dual-balance PDF reports with separate Cash/Online statements
- AES-256 PDF encryption with verification
- Union Bank of India account integration
- Configurable opening balances

✅ **Backward Compatible:**
- Historical transactions preserved
- Existing commands unchanged
- Automatic schema migration
- All transactions default to "Cash" for compatibility

### v1.0 - Initial Release

- Gemini-powered transaction parsing
- Google Sheets integration
- Goal tracking system
- Password protection
- Webhook/polling deployment

---

## Documentation

- **Quick Start:** This README
- **Dual Balance Details:** `DUAL_BALANCE_IMPLEMENTATION.md`
- **Deployment Instructions:** `DEPLOYMENT_GUIDE.md`
- **Testing:** `test_balance_offline.py`

---

OK Tested ✅

**Status:** Production Ready - Dual Balance System v2.0

**Last Updated:** January 2025
