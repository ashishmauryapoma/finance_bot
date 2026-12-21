# Quick Start Guide - Dual Balance Finance Bot

**Get your bot running in 10 minutes!**

---

## ⚠️ Before You Start

You need:
- [ ] Python 3.11+ installed
- [ ] Telegram bot token (from [@BotFather](https://t.me/BotFather))
- [ ] Google Gemini API key (from [AI Studio](https://aistudio.google.com/app/apikey))
- [ ] Google service account JSON (`credentials.json`)
- [ ] Google Spreadsheet ID

---

## Step 1: Install Dependencies (2 minutes)

```bash
cd finance_bot-main
pip install -r requirements.txt
```

---

## Step 2: Configure Environment (3 minutes)

### Create .env file

```bash
cp .env.example .env
```

### Edit .env

```env
TELEGRAM_BOT_TOKEN=your_telegram_bot_token_here
BOT_PASSWORD=your_chosen_password
GEMINI_API_KEY=your_gemini_api_key_here
SPREADSHEET_ID=your_google_sheets_id_here
GEMINI_MODEL=gemini-4-hydrogen
SHEET_NAME=Transactions
GOOGLE_CREDENTIALS_PATH=credentials.json
```

**Get Spreadsheet ID from URL:**
```
https://docs.google.com/spreadsheets/d/1AbC123xYz456...789/edit
                                       ^^^^^^^^^^^^^^^^
                                       This is your ID
```

---

## Step 3: Set Opening Balances (2 minutes)

### Edit config/balance_config.json

```json
{
    "cash": {
        "opening_balance": 1000,
        "currency": "INR"
    },
    "online": {
        "opening_balance": 5000,
        "currency": "INR",
        "bank_name": "Union Bank of India",
        "account_number": "XXXX3291"
    }
}
```

**Set to your actual current balances!**

---

## Step 4: Set PDF Password (1 minute)

### Edit config/pdf_config.json

```json
{
    "password_protection": true,
    "password": "my_secure_password_123",
    "encryption_level": "AES-256"
}
```

**Replace `CHANGE_THIS_PASSWORD` with a real password!**

---

## Step 5: Share Google Sheet (1 minute)

1. Open `credentials.json`
2. Find the `client_email` field:
   ```json
   "client_email": "finance-bot@your-project.iam.gserviceaccount.com"
   ```
3. Open your Google Spreadsheet
4. Click **Share**
5. Paste the email
6. Grant **Editor** permission
7. Uncheck "Notify people"
8. Click **Share**

---

## Step 6: Run the Bot! (1 minute)

```bash
python bot.py
```

**Expected Output:**
```
INFO - PTB app initialised.
INFO - Bot command menu registered.
INFO - Polling mode enabled
```

---

## Step 7: Test It! (2 minutes)

### Open Telegram

1. Find your bot
2. Send `/start`
3. Enter your password
4. Send: `Spent 100 on groceries`

**Expected Response:**
```
✅ Transaction Saved!
────────────────────────────
📅 Date:      15-01-2025
💱 Type:      💸 Expense
📂 Category: Groceries
💵 Amount:   ₹100.00
💳 Paid via: 💵 Cash
📝 Note:      groceries
────────────────────────────
```

### Test Online Transaction

Send: `Spent 200 through UPI`

**Expected Response:**
```
✅ Transaction Saved!
────────────────────────────
📅 Date:      15-01-2025
💱 Type:      💸 Expense
📂 Category: Groceries
💵 Amount:   ₹200.00
💳 Paid via: 📱 Online
📝 Note:      through UPI
────────────────────────────
```

### Check Balance

Send: `/balance`

**Expected Response:**
```
💵 CASH BALANCE
₹ 900.00

🏦 ONLINE BALANCE
Union Bank of India
Account: XXXX3291

₹ 4,800.00

━━━━━━━━━━━━━━━━━━━━

💎 TOTAL AVAILABLE BALANCE
₹ 5,700.00

━━━━━━━━━━━━━━
```

### Test PDF Export

Send: `/summary pdf`

**Expected:**
- PDF file sent to Telegram
- Password-protected
- Contains dual-balance breakdown

---

## ✅ Success!

Your dual-balance finance bot is now running!

---

## Common Commands

```
/start       - Log in
/balance     - View Cash/Online/Total balances
/recent      - Last 10 transactions
/summary     - Monthly summary
/summary pdf - Full PDF report (dual balance)
/help        - All commands
```

---

## Example Transactions

### Cash Transactions (Default)
```
Spent 50 on vegetables
Bought milk for 40
Received 500 from friend
Paid 300 for lunch
```

### Online Transactions (Auto-detected)
```
Spent 100 via UPI
Paid 200 through GPay
Received 1000 through PhonePe
Transferred 500 via NEFT
Paid 150 using Paytm
```

---

## Troubleshooting

### Bot not responding?
- Check `.env` has correct `TELEGRAM_BOT_TOKEN`
- Verify bot is running: `python bot.py`
- Check terminal for error messages

### Google Sheets not updating?
- Verify sheet is shared with service account email
- Check `SPREADSHEET_ID` in `.env`
- Ensure `credentials.json` is in project root

### PDF not encrypted?
- Change password in `config/pdf_config.json`
- Must NOT be "CHANGE_THIS_PASSWORD"
- Restart bot after changing

### Wrong balance displayed?
- Check opening balances in `config/balance_config.json`
- Verify Google Sheets has correct data
- Balance = Opening + Income - Expenses

---

## Next Steps

### For Local Development
✅ You're done! Start tracking transactions.

### For Production (Render)
Follow `DEPLOYMENT_GUIDE.md` to deploy:

1. Push to GitHub
2. Create Render Web Service
3. Set environment variables
4. Upload `credentials.json`
5. Deploy!

---

## Documentation

- **This Guide:** Quick start (you are here)
- **README.md:** Project overview
- **DUAL_BALANCE_IMPLEMENTATION.md:** Complete feature details
- **DEPLOYMENT_GUIDE.md:** Production deployment
- **TESTING_SCENARIOS.md:** Test procedures

---

## Support

### Check These First
1. Terminal logs (error messages)
2. `.env` configuration
3. Google Sheet permissions
4. `credentials.json` valid

### Common Fixes
- **"Module not found"** → `pip install -r requirements.txt`
- **"Permission denied"** → Share sheet with service account
- **"Bot not found"** → Check `TELEGRAM_BOT_TOKEN`
- **"API error"** → Verify `GEMINI_API_KEY`

---

## Test Checklist

Before production:

- [ ] Bot responds to `/start`
- [ ] Password authentication works
- [ ] Transactions save to Google Sheets
- [ ] Google Sheets has 8 columns
- [ ] "Payment Method" column shows Cash/Online
- [ ] `/balance` shows dual balances
- [ ] Cash transactions update Cash balance
- [ ] Online transactions update Online balance
- [ ] `/summary pdf` generates encrypted PDF
- [ ] PDF requires password to open

---

## Status Check

Run offline tests:

```bash
python test_balance_offline.py
```

**Expected:**
```
✅ 33 passed, 0 failed out of 33 tests
✅ All 10 transaction examples passed
TEST COMPLETE - Core logic is working correctly!
```

---

**You're all set! Happy tracking! 🎉**

---

**Last Updated:** January 2025  
**Version:** 2.0 - Dual Balance System
