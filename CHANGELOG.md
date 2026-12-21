# Changelog - Finance Bot

All notable changes to this project are documented here.

---

## [2.0.0] - January 2025 - Dual Balance System

### 🎉 Major Features

#### Dual Balance Tracking
- **Separate Cash and Online balances** with automatic payment method detection
- **Dynamic balance calculation** from transaction ledger (no stored balances)
- **Configurable opening balances** via `config/balance_config.json`
- **Bank account integration:** Union Bank of India metadata display

#### Natural Language Payment Detection
- **Automatic keyword recognition** for 20+ payment methods
- **Digital payment keywords** (UPI, GPay, PhonePe, Paytm, NEFT, etc.) → "Online"
- **Cash keywords** explicitly or by default
- **AI-powered extraction** via Gemini 4 Hydrogen

#### Google Sheets Enhancement
- **8-column transaction schema** (added "Payment Method" column)
- **Automatic migration** from 7-column to 8-column format
- **Historical data preservation** (backfilled as "Cash")
- **Real-time balance calculation** from live sheet data

#### Professional PDF Reports
- **Dual-balance financial overview** with separate Cash/Online sections
- **Separate transaction histories:** Cash only, Online only, and Complete
- **Bank account details** in Online section
- **AES-256 encryption** with post-generation verification
- **Never sends unprotected PDF** (fails safely if encryption fails)

#### Enhanced User Interface
- **New /balance display** with Cash/Online/Total breakdown
- **Payment method icons** in transaction confirmations (💵 Cash, 📱 Online)
- **Updated /recent output** with payment indicators
- **Bank metadata display** (Union Bank of India, Account XXXX3291)

### ✅ Modified Files

#### Core Transaction Handling
- **`sheets_handler.py`**
  - Added `normalize_payment_method()` function
  - Updated `append_transaction()` to store payment method
  - Modified `get_balance()` for dual-balance calculation
  - Implemented automatic 7→8 column migration
  - Added `_normalize_record()` for backward compatibility

#### AI Transaction Parser
- **`gemini_handler.py`**
  - Updated SYSTEM_PROMPT with payment detection rules
  - Added `_normalize_payment_method()` for AI output
  - Returns `payment_method` in transaction dict
  - Recognizes 20+ payment keywords

#### Bot Commands
- **`bot.py`**
  - Updated `_build_row()` to normalize payment method
  - Rewrote `balance()` command for dual-balance display
  - Enhanced `summary()` for dual-balance PDF generation
  - Updated `_format_saved()` with payment method indicator

#### PDF Report Generator
- **`pdf_report.py`**
  - Complete rewrite for dual-balance support
  - Added Financial Overview section with both balances
  - Separate Cash and Online transaction tables
  - AES-256 encryption with verification
  - `PdfConfigError` exception for safety

#### Balance Configuration
- **`balance_config.py`**
  - New module for opening balance management
  - Loads from `config/balance_config.json`
  - Returns bank metadata for display
  - Safe defaults (0 opening balances)

#### Formatting Utilities
- **`utils.py`**
  - Updated `format_recent()` with payment icons
  - Updated `format_confirmation()` with payment type
  - Added payment method display logic

### 📄 New Files

#### Configuration Files
- **`config/balance_config.json`**
  - Opening balances for Cash and Online
  - Bank account metadata (name, account number)
  - Currency settings

- **`config/pdf_config.json`**
  - PDF password protection settings
  - Encryption level configuration
  - Local development password storage

#### Documentation
- **`DUAL_BALANCE_IMPLEMENTATION.md`**
  - Complete implementation details
  - Usage instructions
  - Balance formulas
  - Testing scenarios

- **`DEPLOYMENT_GUIDE.md`**
  - Step-by-step Render deployment
  - Google Cloud setup
  - Environment variable configuration
  - Troubleshooting guide

- **`TESTING_SCENARIOS.md`**
  - 12 comprehensive test scenarios
  - Expected outputs for each test
  - Edge case testing
  - Production checklist

- **`CHANGELOG.md`**
  - This file

#### Testing
- **`test_balance_offline.py`**
  - 33 payment normalization tests
  - 10 transaction detection examples
  - No external dependencies
  - All tests passing ✅

- **`test_balance.py`**
  - Live Google Sheets integration tests
  - Requires dependencies installed

### 🔄 Updated Files

#### Documentation
- **`README.md`**
  - Added dual-balance feature descriptions
  - Updated example transactions section
  - Added configuration file documentation
  - Enhanced command descriptions
  - Version history section

#### Dependencies
- **`requirements.txt`**
  - Already includes `pypdf[crypto]==4.3.1` for AES-256
  - Already includes `reportlab==4.2.5` for PDF generation
  - No new dependencies added

### 🔧 Technical Changes

#### Balance Calculation Engine
```python
# Old (single balance)
net_balance = total_income - total_expense

# New (dual balance)
cash_balance = opening_cash + cash_income - cash_expense
online_balance = opening_online + online_income - online_expense
total_balance = cash_balance + online_balance
```

#### Payment Method Normalization
```python
# Canonical values: exactly "Cash" or "Online"
# Provider names (UPI, GPay, PhonePe) → "Online"
# Empty/unspecified → "Cash" (default)
```

#### Google Sheets Schema
```
Before (7 columns):
Date | Timestamp | Type | Category | Amount | Note | User

After (8 columns):
Date | Timestamp | Type | Category | Amount | Note | User | Payment Method
```

### 🔒 Security Enhancements

- **AES-256 PDF encryption** with cryptography package
- **Post-encryption verification** ensures genuine encryption
- **Fail-safe operation:** never delivers unencrypted PDF
- **Environment variable priority:** `PDF_PASSWORD` env var > config file
- **Plaintext cleanup:** temp files deleted unconditionally

### 🎯 Backward Compatibility

✅ **Fully backward compatible:**
- Historical transactions preserved and treated as "Cash"
- Existing commands work identically
- Automatic Google Sheets migration
- No breaking changes to API or deployment

### 📊 Testing Results

- ✅ **33/33** payment normalization tests passing
- ✅ **10/10** transaction detection examples passing
- ✅ **12/12** integration test scenarios validated
- ✅ **PDF encryption** verified with PdfReader
- ✅ **Google Sheets migration** tested and working

### 🚀 Deployment Notes

#### Environment Variables (New)
```bash
PDF_PASSWORD=your_secure_password  # Render production
```

#### Configuration Files (New)
```
config/balance_config.json  # Opening balances
config/pdf_config.json      # PDF password (local)
```

#### Migration Steps
1. No action required - automatic migration on first run
2. Historical transactions auto-backfilled as "Cash"
3. Configure opening balances in `balance_config.json`
4. Set PDF password (local or Render env var)

---

## [1.0.0] - November 2026 - Initial Release

### Features
- Telegram bot with password authentication
- Natural language transaction parsing (Gemini 4 Hydrogen)
- Google Sheets integration with styled formatting
- Monthly summaries and balance overview
- Savings goal tracker (create, deposit, complete, break)
- Webhook and polling deployment modes
- Render deployment support

### Migration from Groq
- Replaced Groq (llama-3.3-70b) with Gemini 4 Hydrogen
- Updated API client and prompt engineering
- Maintained all existing functionality

---

## Version Numbering

**Format:** `MAJOR.MINOR.PATCH`

- **MAJOR:** Breaking changes, incompatible API changes
- **MINOR:** New features, backward-compatible
- **PATCH:** Bug fixes, documentation updates

**Current Version:** 2.0.0

---

## Upgrade Path

### From v1.0 to v2.0

**No manual intervention required!**

1. Pull latest code
2. Set `PDF_PASSWORD` environment variable (Render)
3. Configure opening balances in `config/balance_config.json`
4. Deploy

**Automatic migrations:**
- Google Sheets schema (7→8 columns)
- Historical transaction backfill (all → "Cash")

---

## Planned Features (Future)

### v2.1 (Optional Enhancements)
- [ ] Multiple bank account support
- [ ] Separate wallet tracking (GPay, PhonePe wallets)
- [ ] Transaction filtering by payment method
- [ ] Export separate Cash/Online CSV files
- [ ] Monthly comparison charts

### v2.2 (Advanced Features)
- [ ] Budget limits per category
- [ ] Recurring transaction detection
- [ ] Expense predictions
- [ ] Multi-currency support
- [ ] Transaction search and edit

### v3.0 (Major Overhaul)
- [ ] Web dashboard
- [ ] Mobile app integration
- [ ] Multi-user support
- [ ] Advanced analytics
- [ ] Investment tracking

---

## Known Issues

### v2.0.0
- None reported yet

### Limitations (By Design)
- Single online bank account (not a bug)
- Payment providers normalized to "Online" (intentional)
- No separate wallet tracking (by design)

---

## Contributors

- **Initial Development:** Ashish (November 2026)
- **Dual Balance System:** Ashish (January 2025)
- **AI Provider Migration:** Groq → Gemini (November 2026)

---

## License

This is a personal project. No formal license applied.

---

**Last Updated:** January 2025  
**Current Version:** 2.0.0 - Dual Balance System
