# Setup Guide

This guide walks you through setting up the Finance Assistant bot from scratch on a new machine.

---

## 1. Prerequisites

Before you start, make sure you have:

- **Python 3.11 or later** — check with `python --version`
- **Git**
- A **Telegram account** and access to [@BotFather](https://t.me/BotFather)
- A **Google account** with access to Google Cloud Console
- A **Groq API key** — free tier available at [console.groq.com](https://console.groq.com)

---

## 2. Clone the Repository

```bash
git clone https://github.com/your-username/finance-bot.git
cd finance-bot
```

---

## 3. Create a Virtual Environment

**Windows (PowerShell)**
```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
```

**Linux / macOS**
```bash
python3 -m venv .venv
source .venv/bin/activate
```

---

## 4. Install Dependencies

```bash
pip install -r requirements.txt
```

If the Poppins fonts are not already in the `fonts/` directory, download them once:

```bash
python download_fonts.py
```

The fonts are committed to the repository, so this step is usually not needed.

---

## 5. Telegram Bot Configuration

1. Open Telegram and start a chat with [@BotFather](https://t.me/BotFather).
2. Send `/newbot` and follow the prompts to choose a name and username.
3. Copy the **bot token** that BotFather gives you (format: `123456789:ABCdef...`).
4. Set it as `TELEGRAM_BOT_TOKEN` in your `.env` file (see section 8).

To find your own Telegram user ID (for `AUTHORIZED_USER_IDS`), message [@userinfobot](https://t.me/userinfobot).

---

## 6. Google Sheets Configuration

### Create a Google Cloud project

1. Go to [console.cloud.google.com](https://console.cloud.google.com).
2. Create a new project (or use an existing one).
3. In **APIs & Services → Library**, enable:
   - **Google Sheets API**
   - **Google Drive API**

### Create a service account

1. Go to **APIs & Services → Credentials → Create Credentials → Service Account**.
2. Give it any name and click **Create and Continue**.
3. No special roles are needed — click **Done**.
4. Click the service account you just created, go to the **Keys** tab, and click **Add Key → Create new key → JSON**.
5. Download the JSON file and save it as `credentials.json` in the project directory.

### Share the spreadsheet

1. Create a new Google Spreadsheet (or use an existing one).
2. Copy the spreadsheet ID from the URL — it is the long string between `/d/` and `/edit`.
3. Click **Share** and add the service account email address (found in `credentials.json` under `"client_email"`) with **Editor** access.

### Configure the spreadsheet ID

Set `SPREADSHEET_ID` in your `.env` file to the ID you copied above.

The bot automatically creates the "Transactions" and "Goals" worksheets with styled headers on first run. You do not need to create them manually.

---

## 7. AI Provider Configuration

This project uses the **Groq API** for natural-language transaction parsing.

1. Sign up for a free account at [console.groq.com](https://console.groq.com).
2. Generate an API key from the dashboard.
3. Set it as `GROQ_API_KEY` in your `.env` file.

The default model is `openai/gpt-oss-120b` (set via `GROQ_MODEL`). The bot automatically falls back through a chain of models if the primary is unavailable. You can override the entire chain by setting `GROQ_FALLBACK_MODEL` to a comma-separated list.

---

## 8. Environment Variables

Copy the template to create your local configuration:

```bash
cp .env.example .env
```

Then fill in the values:

| Variable | Required | Description |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | ✅ | Bot token from BotFather |
| `BOT_PASSWORD` | ✅ | Password to protect the bot (plaintext or SHA-256 hex digest) |
| `GROQ_API_KEY` | ✅ | Groq API key |
| `SPREADSHEET_ID` | ✅ | Google Sheets ID from the spreadsheet URL |
| `GOOGLE_CREDENTIALS_PATH` | — | Path to `credentials.json` (default: `credentials.json`) |
| `SHEET_NAME` | — | Transactions worksheet name (default: `Transactions`) |
| `GROQ_MODEL` | — | Primary AI model (default: `openai/gpt-oss-120b`) |
| `GROQ_FALLBACK_MODEL` | — | Fallback model(s), comma-separated |
| `AUTHORIZED_USER_IDS` | — | Telegram user IDs that skip the password prompt, comma-separated |
| `EXPORT_PASSWORD_HASH` | — | bcrypt hash of the PDF export password (falls back to `BOT_PASSWORD`) |
| `REPORT_ACCOUNT_NAME` | — | Name shown on the PDF cover page |
| `WEBHOOK_URL` | — | Public HTTPS URL for webhook mode; leave blank for polling |

**Example `.env`:**

```env
TELEGRAM_BOT_TOKEN=123456789:ABCdefGHIjklMNOpqrSTUvwxYZ
BOT_PASSWORD=mysecretpassword
GROQ_API_KEY=gsk_xxxxxxxxxxxxxxxxxxxx
SPREADSHEET_ID=1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgVE2upms
GOOGLE_CREDENTIALS_PATH=credentials.json
SHEET_NAME=Transactions
AUTHORIZED_USER_IDS=123456789
REPORT_ACCOUNT_NAME=Your Name
```

To generate a bcrypt hash for `EXPORT_PASSWORD_HASH`:

```bash
python -c "import bcrypt; print(bcrypt.hashpw(b'yourpassword', bcrypt.gensalt()).decode())"
```

---

## 9. Run the Project Locally

```bash
python bot.py
```

The bot starts in polling mode. You should see `Starting bot in polling mode...` in the console. Open Telegram, find your bot, and send `/start`.

---

## 10. Available Bot Commands

| Command | Description |
|---|---|
| `/start` | Log in (triggers password prompt for new sessions) |
| `/balance` | Show all-time net balance |
| `/recent` | Show the last 10 transactions |
| `/goal` | List all savings goals |
| `/goal set <name> \| <amount> \| <deadline>` | Create a new goal (deadline optional, format `YYYY-MM-DD`) |
| `/goal add <name> <amount>` | Deposit toward a goal |
| `/goal view <name>` | View details for a specific goal |
| `/goal break <name>` | Delete a goal and refund its saved amount |
| `/export` | Generate and download a PDF financial report |
| `/logout` | End the current session |
| `/help` | Show all commands |

---

## 11. Using the Bot

### Record a transaction

Just type a message — no command needed:

```
spent 450 on dinner
bought groceries for 1200
petrol bhara 500
salary mili 45000
got cashback 150
```

The bot parses the amount, classifies it as income or expense, assigns a category, and saves it to Google Sheets. It replies with a confirmation showing the parsed details.

### Record a goal deposit

```
saving 2000 for Goa trip
goal mein 500 daala
```

If you have multiple active goals, the bot shows a selection keyboard. Otherwise it deposits to your single active goal.

### Check your balance

```
/balance
```

Returns the all-time net balance (total income minus total expenses).

### View recent transactions

```
/recent
```

Shows the last 10 transactions with date, amount, category, and note.

### Generate a PDF report

```
/export
```

Walks you through selecting transaction type (all / income / expenses) and date range (preset or custom), then asks for your export password. The PDF is generated and sent directly to the chat.

---

## 12. Deployment

### Deploy to Render

1. Push the repository to GitHub.
2. Go to [render.com](https://render.com) and create a new **Web Service**.
3. Connect your GitHub repository. Render detects `render.yaml` and pre-fills the build and start commands.
4. Set the following environment variables in the Render dashboard:
   - `TELEGRAM_BOT_TOKEN`
   - `BOT_PASSWORD`
   - `GROQ_API_KEY`
   - `SPREADSHEET_ID`
   - `GOOGLE_CREDENTIALS_PATH` — paste the full contents of `credentials.json` as a JSON string, or use Render's **Secret Files** feature to mount the file and set the path
   - `WEBHOOK_URL` — set this to your Render service URL (e.g. `https://your-service.onrender.com`) only if you want webhook mode; leave blank to keep polling
   - Any other optional variables from section 8

5. Deploy. The service starts with `python bot.py`.

**Note on `GOOGLE_CREDENTIALS_PATH`:** Render does not persist files between deploys. The recommended approach is to paste the entire contents of `credentials.json` as the value of `GOOGLE_CREDENTIALS_PATH`. The bot detects that the value starts with `{` and parses it as inline JSON automatically.

**Note on single worker:** The Procfile uses `python bot.py` (not gunicorn with multiple workers) because the in-memory session store in `auth.py` is process-local. Multiple workers would cause session inconsistency.

---

## 13. Troubleshooting

**Bot does not respond after `/start`**
- Verify `TELEGRAM_BOT_TOKEN` is set correctly and the token has not been revoked.
- Check the application logs for `TELEGRAM_BOT_TOKEN not set`.

**`SPREADSHEET_ID not set` error**
- Make sure `SPREADSHEET_ID` is in your `.env` file and the value does not contain extra spaces.

**`403 Forbidden` from Google Sheets**
- The service account does not have access to the spreadsheet.
- Open the spreadsheet, click **Share**, and add the service account email (from `credentials.json` under `client_email`) with **Editor** access.

**`GROQ_API_KEY is not set` error**
- Set `GROQ_API_KEY` in your `.env` file and restart the bot.

**AI returns `None` / "Couldn't understand that as a transaction"**
- The Groq API may be temporarily unavailable or rate-limited. The bot retries across a chain of models automatically. If the problem persists, check your API key and account limits at [console.groq.com](https://console.groq.com).

**PDF export fails with `No valid transactions found`**
- The selected date range contains no transactions, or all transactions in that range have invalid data (bad date format, missing amount). Check the Transactions sheet for formatting issues.

**`Font not found` warnings in PDF generation**
- Run `python download_fonts.py` to download the Poppins fonts into the `fonts/` directory.

**Render deployment starts but bot is unresponsive**
- Check the service logs in the Render dashboard.
- Ensure all required environment variables are set.
- Confirm the service is running (not sleeping — the free tier spins down after inactivity).

**`ModuleNotFoundError` after cloning**
- Run `pip install -r requirements.txt` inside your activated virtual environment.

---

## 14. Security Recommendations

**Never commit secrets to Git:**
- `.env` is listed in `.gitignore`. Never remove it from that list.
- `credentials.json` is listed in `.gitignore`. Never commit it.
- If you accidentally commit either file, rotating the exposed credentials is not optional — treat them as compromised immediately.

**Check git history before making a repository public:**
```bash
git log --all --full-history -- .env
git log --all --full-history -- credentials.json
```
If either file appears in history, remove it with `git filter-repo` or BFG Repo Cleaner before publishing.

**Use a strong, unique password** for `BOT_PASSWORD`. Store it as a SHA-256 hash or bcrypt hash rather than plaintext.

**Use `AUTHORIZED_USER_IDS`** to whitelist your own Telegram user ID so you are never locked out if you forget the password.

**Restrict Google service account permissions** to the specific spreadsheet only — do not grant project-level editor access.

**Rotate credentials** if you suspect they have been exposed: revoke the Google service account key and generate a new one, regenerate the Telegram bot token via BotFather, and generate a new Groq API key.
