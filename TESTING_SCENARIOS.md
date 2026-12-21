# Testing Scenarios - Dual Balance System

Quick reference for testing the complete dual-balance functionality.

---

## Pre-Testing Setup

### 1. Configure Opening Balances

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

### 2. Set PDF Password

Edit `config/pdf_config.json`:

```json
{
    "password_protection": true,
    "password": "test123",
    "encryption_level": "AES-256"
}
```

---

## Test Scenario 1: Basic Cash Transaction

### Input
```
Send message: "Spent 100 on groceries"
```

### Expected Behavior
1. ✅ Transaction saved to Google Sheets
2. ✅ Column H (Payment Method) = "Cash"
3. ✅ Confirmation message shows "💵 Cash"
4. ✅ `/balance` shows Cash: ₹900 (1000 - 100)
5. ✅ `/balance` shows Online: ₹5,000 (unchanged)
6. ✅ `/balance` shows Total: ₹5,900

### Verification
```
/balance

Expected Output:
💵 CASH BALANCE
₹ 900.00

🏦 ONLINE BALANCE
Union Bank of India
Account: XXXX3291

₹ 5,000.00

━━━━━━━━━━━━━━━━━━━━

💎 TOTAL AVAILABLE BALANCE
₹ 5,900.00
```

---

## Test Scenario 2: Online Transaction (UPI)

### Input
```
Send message: "Spent 200 through UPI"
```

### Expected Behavior
1. ✅ Transaction saved to Google Sheets
2. ✅ Column H (Payment Method) = "Online"
3. ✅ Confirmation message shows "📱 Online"
4. ✅ `/balance` shows Cash: ₹900 (unchanged)
5. ✅ `/balance` shows Online: ₹4,800 (5000 - 200)
6. ✅ `/balance` shows Total: ₹5,700

### Verification
```
/balance

Expected Output:
💵 CASH BALANCE
₹ 900.00

🏦 ONLINE BALANCE
Union Bank of India
Account: XXXX3291

₹ 4,800.00

━━━━━━━━━━━━━━━━━━━━

💎 TOTAL AVAILABLE BALANCE
₹ 5,700.00
```

---

## Test Scenario 3: Online Income (GPay)

### Input
```
Send message: "Received 1000 through GPay"
```

### Expected Behavior
1. ✅ Transaction saved to Google Sheets
2. ✅ Column H (Payment Method) = "Online"
3. ✅ Type = "income"
4. ✅ Confirmation message shows "📱 Online"
5. ✅ `/balance` shows Cash: ₹900 (unchanged)
6. ✅ `/balance` shows Online: ₹5,800 (4800 + 1000)
7. ✅ `/balance` shows Total: ₹6,700

### Verification
```
/balance

Expected Output:
💵 CASH BALANCE
₹ 900.00

🏦 ONLINE BALANCE
Union Bank of India
Account: XXXX3291

₹ 5,800.00

━━━━━━━━━━━━━━━━━━━━

💎 TOTAL AVAILABLE BALANCE
₹ 6,700.00
```

---

## Test Scenario 4: Cash Income

### Input
```
Send message: "Received 500 in cash"
```

### Expected Behavior
1. ✅ Transaction saved to Google Sheets
2. ✅ Column H (Payment Method) = "Cash"
3. ✅ Type = "income"
4. ✅ Confirmation message shows "💵 Cash"
5. ✅ `/balance` shows Cash: ₹1,400 (900 + 500)
6. ✅ `/balance` shows Online: ₹5,800 (unchanged)
7. ✅ `/balance` shows Total: ₹7,200

### Verification
```
/balance

Expected Output:
💵 CASH BALANCE
₹ 1,400.00

🏦 ONLINE BALANCE
Union Bank of India
Account: XXXX3291

₹ 5,800.00

━━━━━━━━━━━━━━━━━━━━

💎 TOTAL AVAILABLE BALANCE
₹ 7,200.00
```

---

## Test Scenario 5: Multiple Payment Keywords

Test that various payment keywords are correctly detected:

### Test Cases

| Message | Expected Payment Method |
|---|---|
| "Paid 100 via PhonePe" | Online |
| "Spent 50 using Paytm" | Online |
| "Transferred 200 via NEFT" | Online |
| "Paid 300 by credit card" | Online |
| "Spent 150 through net banking" | Online |
| "Paid 75 via IMPS" | Online |
| "Spent 500 using debit card" | Online |
| "Paid 100 online" | Online |
| "Spent 200 by cash" | Cash |
| "Paid 300 in cash" | Cash |
| "Spent 50" | Cash (default) |

### Verification
Check Google Sheets Column H after each transaction.

---

## Test Scenario 6: Recent Transactions

### Input
```
/recent
```

### Expected Behavior
1. ✅ Shows last 10 transactions
2. ✅ Each transaction shows payment method icon:
   - 💵 for Cash
   - 📱 for Online
3. ✅ Sorted newest first

### Sample Output
```
📋 Recent Transactions
────────────────────────────

📤 -₹100  🛒 Groceries · 💵 Cash
   📅 15-01-2025  |  📝 groceries

📤 -₹200  💡 Utilities · 📱 Online
   📅 15-01-2025  |  📝 through UPI

📥 +₹1,000  💼 Salary · 📱 Online
   📅 15-01-2025  |  📝 through GPay

📥 +₹500  💰 Other · 💵 Cash
   📅 15-01-2025  |  📝 in cash
```

---

## Test Scenario 7: PDF Export

### Input
```
/summary pdf
```

### Expected Behavior
1. ✅ Bot shows "⏳ Generating PDF report..."
2. ✅ PDF file sent to Telegram
3. ✅ Filename format: `finance_report_DDMMYYYY_HHMM.pdf`
4. ✅ Caption: "📊 Full finance report — Cash & Online breakdown\n🔒 Password protected"
5. ✅ PDF requires password to open
6. ✅ Password = value from `config/pdf_config.json` or `PDF_PASSWORD` env var

### PDF Contents Verification

Download and open the PDF (password: `test123`)

**Section 1: Financial Overview**
| Item | Expected Value |
|---|---|
| Opening Cash Balance | ₹1,000.00 |
| Cash Total Income | ₹500.00 |
| Cash Total Expenses | ₹100.00 |
| Closing Cash Balance | ₹1,400.00 |
| Opening Online Balance | ₹5,000.00 |
| Online Total Income | ₹1,000.00 |
| Online Total Expenses | ₹200.00 |
| Closing Online Balance | ₹5,800.00 |
| Total Available Balance | ₹7,200.00 |

**Section 2: Cash Transaction History**
- ✅ Shows only transactions with Payment Method = "Cash"
- ✅ Table columns: Date, Type, Category, Payment Method, Amount
- ✅ Amounts shown with ₹ symbol
- ✅ Expenses prefixed with "-"
- ✅ Income prefixed with "+"

**Section 3: Online Transaction History**
- ✅ Shows only transactions with Payment Method = "Online"
- ✅ Same table structure as Cash
- ✅ Header includes bank details:
  - Union Bank of India
  - Account: XXXX3291

**Section 4: Complete Transaction History**
- ✅ Shows all transactions
- ✅ Each row clearly marked with Cash or Online
- ✅ Sorted chronologically

### PDF Security Verification

Try opening without password:
- ❌ Should fail with "This document is password protected"

Try opening with wrong password:
- ❌ Should fail with "Incorrect password"

Try opening with correct password:
- ✅ Should open successfully

---

## Test Scenario 8: Google Sheets Migration

### Test Auto-Migration from 7 to 8 Columns

**Setup:**
1. Manually remove column H from your Google Sheet
2. Keep only columns A-G (Date to User)
3. Save

**Test:**
```
Send message: "Spent 100 on milk"
```

**Expected Behavior:**
1. ✅ Bot detects missing column
2. ✅ Adds "Payment Method" header to column H
3. ✅ Backfills all existing rows with "Cash"
4. ✅ New transaction gets proper payment method
5. ✅ No data loss in existing transactions

**Verification:**
- Check Google Sheets has 8 columns
- All historical rows show "Cash" in column H
- New transaction shows correct payment method

---

## Test Scenario 9: Edge Cases

### Test 9.1: Empty Payment Method
```
Message: "Spent 200"
Expected: Payment Method = "Cash" (default)
```

### Test 9.2: Mixed Keywords
```
Message: "Spent 100 on groceries and paid 50 in cash"
Expected: Payment Method = "Cash" (cash keyword present)
```

### Test 9.3: Case Insensitivity
```
Message: "Spent 100 via UPI"
Message: "Spent 100 via upi"
Message: "Spent 100 via Upi"
Expected: All → Payment Method = "Online"
```

### Test 9.4: Partial Keywords
```
Message: "Spent 100 for phone payment"
Expected: Payment Method = "Online" (phonepe partial match)
```

### Test 9.5: Zero Amount
```
Message: "Spent 0 on something"
Expected: Transaction rejected (amount must be > 0)
```

---

## Test Scenario 10: Goal Tracking Integration

### Test that goals work with dual balance system

**Setup:**
```
/goal set Emergency Fund | 10000 | 2025-12-31
```

**Test Goal Deposit:**
```
Message: "Saved 1000 for Emergency Fund"
```

**Expected:**
1. ✅ Goal balance increases by ₹1,000
2. ✅ Transaction logged as "Goal Saving" expense
3. ✅ Payment method defaults to "Cash"
4. ✅ Net balance decreases by ₹1,000 (goal savings reduce available balance)

**Test Goal Break:**
```
/goal break Emergency Fund
(Confirm: Yes)
```

**Expected:**
1. ✅ Goal marked as "deleted"
2. ✅ Refund transaction logged as "Goal Refund" income
3. ✅ Net balance increases by ₹1,000 (refund restores available balance)
4. ✅ Payment method of refund = "Cash"

---

## Test Scenario 11: Balance Consistency

### Verify Balance Formula

**Formula:**
- Cash Balance = Opening Cash + Cash Income - Cash Expenses
- Online Balance = Opening Online + Online Income - Online Expenses
- Total Balance = Cash Balance + Online Balance

**Test:**
1. Note current balances from `/balance`
2. Send 5 random transactions (mix of cash/online, income/expense)
3. Run `/balance` again
4. Manually calculate expected balances
5. ✅ Verify they match

**Example Calculation:**

Starting State:
- Cash: ₹1,000
- Online: ₹5,000

Transactions:
1. Spent ₹100 on groceries (Cash expense)
2. Received ₹500 through UPI (Online income)
3. Spent ₹200 via GPay (Online expense)
4. Received ₹300 in cash (Cash income)
5. Spent ₹50 on tea (Cash expense)

Expected Final State:
- Cash: 1000 - 100 + 300 - 50 = ₹1,150
- Online: 5000 + 500 - 200 = ₹5,300
- Total: 1150 + 5300 = ₹6,450

---

## Test Scenario 12: Historical Data Compatibility

### Test Backward Compatibility

**Setup:**
1. Ensure you have some historical transactions (before dual-balance)
2. These should be in 7-column format

**Test:**
```
/balance
```

**Expected:**
1. ✅ All historical transactions treated as "Cash"
2. ✅ Cash balance includes all historical transactions
3. ✅ Online balance = opening balance + new online transactions only
4. ✅ No errors, no data loss

---

## Offline Testing (No Dependencies)

### Run Core Logic Tests

```bash
python test_balance_offline.py
```

**Expected Output:**
```
======================================================================
DUAL-BALANCE SYSTEM - OFFLINE TEST
======================================================================

1. Payment Method Normalization Tests:
----------------------------------------------------------------------
✅ 33 passed, 0 failed out of 33 tests

2. Transaction Examples:
----------------------------------------------------------------------
✅ All 10 examples passed

======================================================================
TEST COMPLETE - Core logic is working correctly!
======================================================================
```

---

## Production Testing Checklist

Before going live on Render:

- [ ] All 12 test scenarios pass locally
- [ ] Offline tests pass (33/33)
- [ ] Google Sheets has 8 columns
- [ ] PDF password is NOT "CHANGE_THIS_PASSWORD"
- [ ] Opening balances configured correctly
- [ ] Bank name and account number correct
- [ ] `/balance` shows dual balances
- [ ] `/summary pdf` generates encrypted PDF
- [ ] Recent transactions show payment method icons
- [ ] Goal tracking works (deposit/break)
- [ ] Historical transactions preserved

---

## Troubleshooting Failed Tests

### Issue: Payment Method Always "Cash"

**Cause:** AI not detecting keywords  
**Fix:** Check `gemini_handler.py` SYSTEM_PROMPT includes payment rules  
**Verify:** Send "spent 100 via UPI" explicitly

### Issue: PDF Not Encrypted

**Cause:** Password still "CHANGE_THIS_PASSWORD"  
**Fix:** Set real password in `config/pdf_config.json`  
**Verify:** Try opening PDF without password (should fail)

### Issue: Wrong Balance Calculation

**Cause:** Opening balances incorrect  
**Fix:** Verify `config/balance_config.json` values  
**Verify:** Manually calculate: opening + income - expenses

### Issue: Google Sheets Not Updating

**Cause:** Permission denied  
**Fix:** Share sheet with service account email  
**Verify:** Check error logs in bot console

---

## Success Criteria

All tests pass when:

✅ Payment methods auto-detected correctly  
✅ Balances calculate accurately (Cash + Online = Total)  
✅ PDF export generates with encryption  
✅ Google Sheets has 8 columns with correct data  
✅ Recent transactions show payment icons  
✅ Goal tracking integrates seamlessly  
✅ Historical data preserved and compatible  
✅ All 33 offline tests pass  

---

**Testing Complete!** 🎉

Your dual-balance system is working correctly. Ready for deployment.

**Next Step:** Follow `DEPLOYMENT_GUIDE.md` to deploy to Render.

---

**Last Updated:** January 2025  
**Version:** 2.0 - Dual Balance System
