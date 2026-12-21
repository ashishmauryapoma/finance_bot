# Deployment Guide - Dual Balance Finance Bot

## Quick Start Checklist

Before deploying to Render, complete these steps:

- [ ] Set PDF password in `config/pdf_config.json`
- [ ] Configure opening balances in `config/balance_config.json`
- [ ] Verify Google Sheets is shared with service account
- [ ] Run local tests to verify functionality
- [ ] Push code to GitHub
- [ ] Deploy to Render with environment variables

---

## 1. Local Development Setup

### Prerequisites

- Python 3.11+
- Telegram Bot Token (from [@BotFather](https://t.me/BotFather))
- Google Gemini API Key (from [AI Studio](https://aistudio.google.com/app/apikey))
- Google Cloud Service Account (`credentials.json`)
- Google Spreadsheet (shared with service account)

### Installation

```bash
# Clone or download the repository
cd finance_bot-main

# Install dependencies
pip install -r requirements.txt

# Copy environment template
cp .env.example .env
```

### Configure Environment Variables

Edit `.env`:

```bash
# Required
TELEGRAM_BOT_TOKEN=your_telegram_bot_token
BOT_PASSWORD=your_chosen_password
GEMINI_API_KEY=your_gemini_api_key
SPREADSHEET_ID=your_google_sheets_id

# Optional (defaults work)
GEMINI_MODEL=gemini-4-hydrogen
SHEET_NAME=Transactions
GOOGLE_CREDENTIALS_PATH=credentials.json
```

### Configure Opening Balances

Edit `config/balance_config.json`:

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

**Important:** Set your actual cash and bank balances here.

### Set PDF Password

Edit `config/pdf_config.json`:

```json
{
    "password_protection": true,
    "password": "your_secure_password_here",
    "encryption_level": "AES-256"
}
```

**Important:** Replace `CHANGE_THIS_PASSWORD` with a real password.

### Run Tests

```bash
# Test payment method detection
python test_balance_offline.py

# Should show:
# ✅ 33 passed, 0 failed
```

### Run Bot Locally

```bash
# Polling mode (for local testing)
python bot.py

# Bot should start and display:
# INFO - PTB app initialised.
# INFO - Bot command menu registered.
# INFO - Polling mode enabled
```

### Test Locally

1. Open Telegram and find your bot
2. Send `/start` and enter your password
3. Send a test transaction: "Spent 100 on groceries"
4. Check `/balance` - should show Cash balance updated
5. Send: "Spent 200 via UPI"
6. Check `/balance` - should show Online balance updated
7. Test PDF: `/summary pdf`
8. Verify PDF is password-protected

---

## 2. Google Cloud Setup

### Create Service Account

1. Go to [Google Cloud Console](https://console.cloud.google.com/)
2. Create new project or select existing
3. Enable **Google Sheets API** and **Google Drive API**
4. Go to **IAM & Admin → Service Accounts**
5. Click **Create Service Account**
6. Name it: `finance-bot-sheets`
7. Grant role: **Editor**
8. Click **Done**

### Generate Credentials

1. Click on your service account
2. Go to **Keys** tab
3. Click **Add Key → Create new key**
4. Choose **JSON** format
5. Download the file
6. Rename it to `credentials.json`
7. Place it in your project root

### Share Google Sheet

1. Open your Google Spreadsheet
2. Click **Share** button
3. Find the service account email in `credentials.json`:
   ```json
   "client_email": "finance-bot-sheets@your-project.iam.gserviceaccount.com"
   ```
4. Paste this email in Share dialog
5. Grant **Editor** permission
6. Uncheck "Notify people"
7. Click **Share**

### Get Spreadsheet ID

From your sheet URL:
```
https://docs.google.com/spreadsheets/d/1AbC123xYz456...789/edit
                                       ^^^^^^^^^^^^^^^^
                                       This is your SPREADSHEET_ID
```

---

## 3. Render Deployment

### Prerequisites

- GitHub account
- Render account ([render.com](https://render.com))
- Code pushed to GitHub repository

### Push to GitHub

```bash
# Initialize git (if not already)
git init
git add .
git commit -m "Dual balance system implementation"

# Add your GitHub repository
git remote add origin https://github.com/YOUR_USERNAME/finance_bot.git
git branch -M main
git push -u origin main
```

### Create Render Service

1. Go to [Render Dashboard](https://dashboard.render.com/)
2. Click **New +** → **Web Service**
3. Connect your GitHub repository
4. Configure:

**Basic Settings:**
```
Name: finance-bot
Region: Choose closest to you
Branch: main
Runtime: Python 3
Build Command: pip install -r requirements.txt
Start Command: gunicorn bot:flask_app
```

**Advanced Settings:**
```
Instance Type: Free (or Starter for 24/7 uptime)
Health Check Path: /
Auto-Deploy: Yes
```

### Set Environment Variables

In Render dashboard, go to **Environment** tab and add:

```bash
# Required
TELEGRAM_BOT_TOKEN=your_telegram_bot_token_here
BOT_PASSWORD=your_bot_password_here
GEMINI_API_KEY=your_gemini_api_key_here
SPREADSHEET_ID=your_google_sheets_id_here

# PDF Password (Production - highest priority)
PDF_PASSWORD=your_secure_pdf_password_here

# Optional (defaults work, but set for clarity)
GEMINI_MODEL=gemini-4-hydrogen
SHEET_NAME=Transactions
GOOGLE_CREDENTIALS_PATH=credentials.json
```

**Important:** Use the **Add Secret File** feature for `credentials.json`:

1. Click **Add Secret File**
2. Filename: `credentials.json`
3. Paste your entire JSON content
4. Click **Save**

### Set Webhook URL

After deployment, Render provides a URL like:
```
https://finance-bot-xyz123.onrender.com
```

Add this environment variable:
```bash
WEBHOOK_URL=https://finance-bot-xyz123.onrender.com/webhook
```

**Important:** Must be HTTPS.

### Deploy

1. Click **Create Web Service**
2. Wait for build to complete (2-3 minutes)
3. Check logs for errors
4. Look for: `INFO - Webhook set successfully`

### Verify Deployment

```bash
# Health check
curl https://finance-bot-xyz123.onrender.com/

# Should return:
# {"status":"ok","service":"telegram-finance-bot"}
```

### Test Production Bot

1. Open Telegram
2. Find your bot
3. Send `/start`
4. Test transactions
5. Test `/balance`
6. Test `/summary pdf`

---

## 4. Configuration Files Summary

### Required Files

| File | Purpose | Location |
|---|---|---|
| `.env` | Local development secrets | Root (not committed) |
| `credentials.json` | Google service account | Root (not committed) |
| `config/balance_config.json` | Opening balances | Committed to repo |
| `config/pdf_config.json` | PDF password | Committed to repo |

### Environment Variables Priority

**PDF Password:**
1. `PDF_PASSWORD` env var (Render) ← **Highest**
2. `config/pdf_config.json` (local)

**All Other Config:**
1. Environment variables (Render/local)
2. `.env` file (local only)
3. Hardcoded defaults (fallback)

---

## 5. Troubleshooting

### Bot Not Responding

**Check webhook status:**
```bash
curl https://api.telegram.org/bot<YOUR_BOT_TOKEN>/getWebhookInfo
```

**Reset webhook:**
```bash
curl https://finance-bot-xyz123.onrender.com/set_webhook
```

### "Module not found" Error

**On Render:**
- Check `requirements.txt` has all dependencies
- Verify build command: `pip install -r requirements.txt`
- Check build logs for errors

### Google Sheets Permission Denied

**Solution:**
1. Verify service account email in `credentials.json`
2. Re-share spreadsheet with this exact email
3. Grant "Editor" permission
4. Restart Render service

### PDF Not Encrypted

**Check:**
1. Render env var `PDF_PASSWORD` is set
2. Password is NOT "CHANGE_THIS_PASSWORD"
3. `pypdf[crypto]` is installed (check requirements.txt)

**Verify:**
```bash
pip list | grep pypdf
# Should show: pypdf[crypto]==4.3.1
```

### Wrong Balance Displayed

**Solution:**
1. Check `config/balance_config.json` opening balances
2. Verify Google Sheets data is accurate
3. Test locally first with known transactions
4. Remember: Balance = Opening + Income - Expenses

### Render Free Tier Sleep

**Issue:** Render Free tier spins down after 15 minutes of inactivity

**Solutions:**
1. Upgrade to Starter plan ($7/month) for 24/7 uptime
2. Use external monitoring service (UptimeRobot) to ping health endpoint
3. Webhook mode still receives Telegram updates when sleeping

---

## 6. Monitoring & Maintenance

### Health Check

Add to your monitoring service:
```
URL: https://finance-bot-xyz123.onrender.com/
Expected Response: 200 OK
Check Interval: 5 minutes
```

### Log Monitoring

**Render Dashboard:**
1. Go to your service
2. Click **Logs** tab
3. Watch for errors in real-time

**Key log messages to monitor:**
```
✅ INFO - PTB app initialised
✅ INFO - Webhook set successfully
✅ INFO - Registered 7 bot commands
❌ ERROR - Webhook error: ...
❌ ERROR - Google Sheets permission denied
```

### Backup Strategy

**Google Sheets:**
- Already auto-backed up by Google
- Download manual backup: File → Download → CSV

**Configuration:**
- Commit `config/` folder to private GitHub repo
- Keep `.env` and `credentials.json` secure locally

### Updates

```bash
# Pull latest code
git pull origin main

# Install new dependencies (if any)
pip install -r requirements.txt

# Test locally
python test_balance_offline.py
python bot.py

# Push to GitHub (triggers Render auto-deploy)
git add .
git commit -m "Update with new features"
git push origin main
```

---

## 7. Security Best Practices

### Secrets Management

✅ **DO:**
- Use environment variables for all secrets
- Keep `credentials.json` out of git (`.gitignore`)
- Use Render's secret file feature for production
- Rotate API keys periodically

❌ **DON'T:**
- Commit `.env` or `credentials.json` to GitHub
- Share bot token publicly
- Use default passwords ("CHANGE_THIS_PASSWORD")
- Expose Render service URL publicly

### Bot Access Control

✅ **Password Protection:** Enabled by default  
✅ **User Authentication:** Required for all commands  
✅ **PDF Encryption:** AES-256 with password  

### Google Sheets Security

✅ Share only with service account email  
✅ Grant minimum required permission (Editor)  
✅ Don't share publicly or with unauthorized users  

---

## 8. Cost Breakdown

### Free Tier (Render)

```
✅ 750 hours/month free compute
✅ Automatic SSL certificates
✅ GitHub auto-deploy
✅ Environment variables
✅ Secret file storage
❌ Spins down after 15min inactivity
❌ Limited to 512MB RAM
```

**Good for:** Personal use, testing, low-volume bots

### Starter Tier ($7/month)

```
✅ All Free tier features
✅ 24/7 uptime (no sleep)
✅ Faster instances
✅ More memory (2GB RAM)
✅ Priority support
```

**Good for:** Daily active use, production bots

### External Services

```
✅ Telegram Bot API: FREE
✅ Google Sheets API: FREE (up to quota)
✅ Google Gemini API: FREE tier available
✅ GitHub: FREE for public repos
```

**Total Cost:** $0 - $7/month depending on uptime needs

---

## 9. Performance Optimization

### Render Instance

**Free Tier:**
- Optimize for cold starts
- Keep dependencies minimal
- Use webhook mode (more efficient than polling)

**Starter Tier:**
- No optimization needed
- Always warm and ready

### Google Sheets

**Optimization:**
- Batch updates when possible
- Don't cache worksheet objects (causes stale data)
- Use `value_input_option="RAW"` for speed
- Limit sheet size (archive old data periodically)

### Gemini API

**Optimization:**
- Use `gemini-4-hydrogen` (fastest, cheapest)
- Keep prompts concise
- Use retry logic for transient errors
- Monitor quota usage

---

## 10. Migration from Existing Setup

### If you already have transactions in Google Sheets:

**Scenario 1: Old 7-column format**

✅ **Automatic Migration:**
- Bot detects missing "Payment Method" column
- Adds column H automatically
- Backfills all existing transactions as "Cash"
- No data loss, fully automatic

**Scenario 2: Need to reclassify historical transactions**

Manual approach:
1. Open Google Sheets
2. For each online transaction, change column H from "Cash" to "Online"
3. Save
4. Balance recalculates automatically on next `/balance` command

**Scenario 3: Fresh start with current balances**

1. Set opening balances in `config/balance_config.json` to your current actual balances
2. Keep existing transaction history (or archive it)
3. All future transactions tracked from this point

---

## 11. Post-Deployment Checklist

After deploying to Render:

- [ ] Health check endpoint returns 200 OK
- [ ] Telegram bot responds to `/start`
- [ ] Password authentication works
- [ ] Test transaction: "Spent 100 on groceries"
- [ ] Verify Google Sheets updates correctly
- [ ] Check "Payment Method" column shows "Cash"
- [ ] Test online transaction: "Spent 200 via UPI"
- [ ] Verify "Payment Method" column shows "Online"
- [ ] Test `/balance` command shows dual balances
- [ ] Test `/summary pdf` generates encrypted PDF
- [ ] Verify PDF password protection works
- [ ] Test goal tracking features
- [ ] Monitor Render logs for errors
- [ ] Set up health check monitoring (optional)

---

## 12. Getting Help

### Documentation

- **Main Documentation:** `README.md`
- **Implementation Details:** `DUAL_BALANCE_IMPLEMENTATION.md`
- **This Guide:** `DEPLOYMENT_GUIDE.md`

### Common Issues

Check `DUAL_BALANCE_IMPLEMENTATION.md` Section 18: Support & Troubleshooting

### Render Support

- Dashboard: [render.com/dashboard](https://dashboard.render.com/)
- Docs: [render.com/docs](https://render.com/docs)
- Status: [status.render.com](https://status.render.com/)

### API Documentation

- Telegram Bot API: [core.telegram.org/bots/api](https://core.telegram.org/bots/api)
- Google Sheets API: [developers.google.com/sheets/api](https://developers.google.com/sheets/api)
- Google Gemini: [ai.google.dev/gemini-api/docs](https://ai.google.dev/gemini-api/docs)

---

## Success Criteria

Your deployment is successful when:

✅ Bot responds to messages on Telegram  
✅ Transactions are saved to Google Sheets  
✅ Cash and Online balances are tracked separately  
✅ `/balance` shows dual balances correctly  
✅ `/summary pdf` generates password-protected report  
✅ Payment methods are auto-detected from messages  
✅ No errors in Render logs  
✅ Health check endpoint returns 200 OK  

---

**Deployment Complete!** 🚀

Your Telegram Finance Bot is now live with full dual-balance tracking, automatic payment detection, and professional PDF reports.

**Next:** Test thoroughly, then start tracking your finances!

---

**Last Updated:** January 2025  
**Version:** 2.0 - Dual Balance System
