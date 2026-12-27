# Finance Bot — Agent Context Document

---

## 1. What This Project Is

A **personal Telegram finance tracking bot** for a single authenticated user. The user sends natural-language messages in English or Hindi (or a mix) describing money they spent or earned. The bot uses **Google Gemini AI** to parse those messages into structured data, then writes the records to a **Google Spreadsheet** with styled formatting.

**Core capabilities:**
- Parse free-text transactions ("spent 350 on petrol", "received 50k salary") into structured records via Gemini AI.
- Store income and expense rows in a Google Sheets "Transactions" tab.
- Track multiple named savings goals with progress bars, deadlines, and deposit validation.
- Provide monthly summary, all-time balance, and recent transaction views via Telegram commands.
- Password-protect the bot with in-memory per-session authentication.
- Deploy as a Flask + Gunicorn webhook server on Render, or run locally in polling mode.

---

## 2. File Tree

```
finance_bot-main/
├── bot.py                # Orchestrator — Telegram handlers, Flask server, all app logic
├── gemini_handler.py     # AI layer — NLP parsing via Google Gemini
├── sheets_handler.py     # Persistence layer — all Google Sheets reads/writes + styling
├── auth.py               # Authentication — password check, in-memory session store
├── goal_handler.py       # Formatting — Markdown cards for goal display
├── utils.py              # Formatting — Markdown for transactions, summary, recent list
├── requirements.txt      # Python dependencies
├── Procfile              # Gunicorn startup command for Heroku-compatible hosts
├── render.yaml           # Render.com deployment configuration
└── .env.example          # Template for required environment variables
```

---

## 3. File-by-File Reference

### `bot.py` — Orchestrator

**Entry point and central controller.** Imports from all other modules and wires them together.

**On module load it:**
1. Builds the `python-telegram-bot` `Application` instance (`ptb_app`).
2. Registers all Telegram handlers (see below).
3. Creates a shared `asyncio` event loop and calls `ptb_app.initialize()`.
4. Registers the bot command menu with Telegram via `register_commands()`.
5. Creates a `Flask` application (`flask_app`) with four HTTP routes.

**Flask routes:**
| Route | Method | Purpose |
|---|---|---|
| `/` | GET | Health check — returns `{"status": "ok"}` |
| `/webhook` | POST | Receives Telegram updates, feeds to `ptb_app.process_update()` |
| `/set_webhook` | GET | Registers `WEBHOOK_URL/webhook` with Telegram |
| `/delete_webhook` | GET | Deregisters the webhook from Telegram |

**Telegram handlers registered:**
| Handler | Trigger | Function |
|---|---|---|
| `ConversationHandler` | `/start` command | `start()` → prompts password → `handle_password()` |
| `CallbackQueryHandler` | Inline button press (pattern `^goal_`) | `_goal_button_callback()` |
| `CommandHandler` | `/logout` | `logout()` |
| `CommandHandler` | `/recent` | `recent()` |
| `CommandHandler` | `/summary` | `summary()` |
| `CommandHandler` | `/balance` | `balance()` |
| `CommandHandler` | `/help` | `help_command()` |
| `CommandHandler` | `/goal` | `goal_router()` |
| `MessageHandler` | All plain text | `handle_message()` |
| `MessageHandler` | Unknown commands | `unknown()` |

**`handle_message()` logic (the main flow):**
```
1. Auth check via is_authenticated() [auth.py]
2. get_active_goals() [sheets_handler.py]
3. detect_goal_deposit(text) [gemini_handler.py]  ← Gemini API call
4a. If goal deposit + multiple goals + no hint → show inline keyboard to pick goal
4b. If goal deposit + single/matched goal:
      add_to_goal() [sheets_handler.py]  → format_goal_card/complete() [goal_handler.py]
5.  Else (regular transaction):
      extract_transaction(text) [gemini_handler.py]  ← Gemini API call
      append_transaction(_build_row(...)) [sheets_handler.py]
      _format_saved(row) → reply
```

**`goal_router()` subcommands:**
| Arg | Function called |
|---|---|
| `set` | `_goal_set()` — create a new goal |
| `add` | `_goal_add()` — add savings to a goal |
| `view` | `_goal_view()` — view one goal by name |
| `break` | `_goal_break()` — delete a goal and refund its savings |
| `list` / _(none)_ | `_goal_list()` / `_goal_status()` — list all goals |

**Run modes:**
- If `WEBHOOK_URL` is set when run directly: starts Flask on `$PORT` (default 8080).
- If not set: runs in polling mode via `ptb_app.run_polling()`.

---

### `gemini_handler.py` — AI Layer

Communicates with **Google Gemini** via the `google-genai` SDK. The sync `generate_content` call is offloaded to a thread with `asyncio.to_thread()` to avoid blocking the async bot.

**Public functions:**

**`extract_transaction(text: str) -> dict | None`**
- Sends the user message to Gemini with `SYSTEM_PROMPT`, which includes exhaustive category lists (50 expense categories, 48 income categories).
- Returns `{"type": "expense"|"income", "category": str, "amount": float, "note": str}` or `None` if not a transaction.
- After receiving the JSON, calls `_validate_category()` to ensure the returned category exactly matches the predefined list (falls back to "Other" / "Business Income" on mismatch).

**`detect_goal_deposit(text: str) -> dict | None`**
- Uses `GOAL_DETECT_PROMPT` to detect if the message is about saving toward a goal.
- Returns `{"is_goal_deposit": bool, "amount": float|None, "goal_hint": str|None}` or `None` on error.

**Internal helpers:**
- `_call_with_retry(fn, ...)` — exponential backoff retry (start 2 s, cap 30 s, up to 3 retries) on HTTP 429/5xx errors.
- `_parse_json_response(raw)` — strips accidental ` ```json ``` ` markdown fences from the response before parsing.
- `_validate_category(txn_type, category)` — exact then partial string match against category lists.
- `_get_client()` — lazy singleton `genai.Client` initialized from `GEMINI_API_KEY`.
- `_get_model()` — reads `GEMINI_MODEL` env var (default: `"gemini-4-hydrogen"`).

---

### `sheets_handler.py` — Persistence Layer

All Google Sheets I/O via `gspread` with a service account. Uses the Sheets API v4 `batchUpdate` format directly for styling. Maintains three module-level cached objects: `_client`, `_spreadsheet`, `_txn_sheet`, `_goal_sheet`.

**Connection:**
- `_connect()` — reads `GOOGLE_CREDENTIALS_PATH` and `SPREADSHEET_ID` from env, returns a cached `gspread.Spreadsheet`.
- `_get_or_create(name)` — returns an existing worksheet or creates it if absent.

#### Transactions Sheet

Sheet name from `SHEET_NAME` env var (default: `"Transactions"`).  
Headers: `["Date", "Timestamp", "Type", "Category", "Amount", "Note", "User"]`

| Function | Description |
|---|---|
| `append_transaction(row: dict)` | Appends a row, then calls `_style_new_row()` to apply alternating bg colors and green/red text on the Amount column |
| `get_recent_transactions(user_id, limit)` | Returns last N rows reversed (newest first), default limit 10 |
| `get_summary(user_id)` | Filters current month rows, aggregates income/expense/per-category totals |
| `get_balance(user_id)` | All-time and current-month income/expense aggregation, identifies top expense category |

#### Goals Sheet

Always named `"Goals"`.  
Headers: `["Name", "Target", "Saved", "Deadline", "Created", "Status", "LastModified"]`  
Status values: `"active"`, `"completed"`, `"deleted"`

| Function | Description |
|---|---|
| `create_goal(name, target, deadline)` | Appends a new row with Saved=0, Status="active" |
| `add_to_goal(goal_name, amount, username)` | Updates Saved cell; sets Status="completed" if target reached; always calls `append_transaction()` to log a "Goal Saving" expense |
| `break_goal(goal_name, username)` | Marks row Status="deleted"; if any amount saved, calls `append_transaction()` to log a "Goal Refund" income |
| `get_all_goals(status_filter)` | Returns all goals, optionally filtered by status, sorted by Created descending |
| `get_active_goals()` | Shortcut for status_filter="active" |
| `get_completed_goals()` | Shortcut for status_filter="completed" |
| `get_goal_by_name(name)` | Case-insensitive exact name lookup, excludes deleted |
| `find_similar_goals(goal_name)` | Substring + `SequenceMatcher` fuzzy search, used for typo suggestions |
| `clear_goal_cache()` | Resets `_goal_sheet` to `None` to force a reload from Sheets |

**Important behavior:** `add_to_goal()` and `break_goal()` both write to the Transactions sheet. This keeps the net balance calculation accurate since balance is computed purely from transaction rows, not goal rows.

---

### `auth.py` — Authentication

Simple module-level in-memory dict: `_sessions: dict[str, bool]` keyed by Telegram user ID string.

| Function | Description |
|---|---|
| `verify_password(entered)` | Reads `BOT_PASSWORD` env var; compares as plaintext first, then as SHA-256 hash |
| `is_authenticated(user_id)` | Dict `.get()` defaulting to `False` |
| `set_authenticated(user_id, status)` | Sets the dict entry |
| `get_all_sessions()` | Returns copy of session dict (debug utility) |

**Note:** Sessions are intentionally not persisted. Users must re-authenticate after a process restart. The `BOT_PASSWORD` env var can hold either a plaintext password or its SHA-256 hex digest.

---

### `goal_handler.py` — Goal Display Formatting

Pure formatting logic, no I/O. All functions accept a goal dict (the same shape returned by `sheets_handler`) and return Telegram Markdown strings.

| Function | Returns |
|---|---|
| `make_progress_bar(saved, target, length=10)` | `[████░░░░░░] 42.0%` using █ and ░ |
| `format_goal_card(goal)` | Progress card with bar, deadline, days remaining, and ₹/day needed |
| `format_goal_complete(goal)` | Celebration card for a just-completed goal |
| `format_goals_list(active_goals, completed_goals)` | Multi-goal overview with totals |
| `format_goal_details(goal)` | Detailed single-goal view including Created date and status badge |

Internal helpers: `_days_left(deadline_str)` parses `YYYY-MM-DD` deadline; `_daily_needed(saved, target, deadline)` returns `"₹X/day"` hint.

---

### `utils.py` — Transaction Display Formatting

Pure formatting logic, no I/O. Provides Telegram Markdown strings for the common command responses.

| Function | Returns |
|---|---|
| `format_confirmation(row)` | Single transaction confirmation (older style; `bot.py` uses its own `_format_saved` inline) |
| `format_recent(rows)` | Numbered list of last N transactions with emoji, sign, truncated notes |
| `format_summary(data)` | Monthly summary with category bar chart using █/░ blocks |

Contains `CATEGORY_EMOJI` and `TYPE_EMOJI` dicts for icon decoration.

---

### `requirements.txt`

| Package | Purpose |
|---|---|
| `python-telegram-bot==21.6` | Async Telegram bot framework |
| `google-genai>=1.0.0` | Google Gemini AI SDK |
| `gspread==6.1.2` | Google Sheets client |
| `google-auth==2.35.0` | OAuth2 credential handling |
| `google-auth-oauthlib==1.2.1` | OAuth2 flow helpers |
| `flask==3.0.3` | HTTP server for webhook mode |
| `httpx==0.27.2` | HTTP client (PTB dependency) |
| `gunicorn==22.0.0` | WSGI production server |
| `python-dotenv==1.0.1` | `.env` file loading |

---

### `Procfile`

```
web: gunicorn bot:flask_app --bind 0.0.0.0:$PORT --workers 1 --timeout 120
```

Single worker is **required** because `auth.py`'s session store and the shared asyncio event loop in `bot.py` are both process-local. Multiple workers would cause session inconsistency.

---

### `render.yaml`

Declares a Render web service. Pre-fills non-secret defaults (`GEMINI_MODEL`, `SHEET_NAME`, `GOOGLE_CREDENTIALS_PATH`). Secret vars (`TELEGRAM_BOT_TOKEN`, `BOT_PASSWORD`, `GEMINI_API_KEY`, `SPREADSHEET_ID`, `WEBHOOK_URL`) are marked `sync: false` — they must be set manually in the Render dashboard.

---

### `.env.example`

Template for all 8 environment variables. Copy to `.env` for local development.

---

## 4. Environment Variables

| Variable | Required | Default | Description |
|---|---|---|---|
| `TELEGRAM_BOT_TOKEN` | ✅ | — | Bot token from @BotFather |
| `BOT_PASSWORD` | ✅ | — | Plaintext or SHA-256 hash of the access password |
| `GEMINI_API_KEY` | ✅ | — | Google AI Studio API key |
| `GEMINI_MODEL` | ✗ | `gemini-4-hydrogen` | Gemini model name |
| `SPREADSHEET_ID` | ✅ | — | Google Spreadsheet ID (from its URL) |
| `SHEET_NAME` | ✗ | `Transactions` | Name of the transactions worksheet |
| `GOOGLE_CREDENTIALS_PATH` | ✗ | `credentials.json` | Path to service account JSON file |
| `WEBHOOK_URL` | ✗ | — | Public base URL for webhook mode (omit to use polling) |

---

## 5. Data Flow Diagrams

### Free-text transaction message

```
User types: "spent 450 on dinner"
  ↓
bot.py: handle_message()
  ↓ is_authenticated() [auth.py]
  ↓ get_active_goals() [sheets_handler.py] ← reads Goals sheet
  ↓ detect_goal_deposit(text) [gemini_handler.py] ← Gemini API
      → {"is_goal_deposit": false, ...}
  ↓ extract_transaction(text) [gemini_handler.py] ← Gemini API
      → {"type": "expense", "category": "Eating Out / Restaurants", "amount": 450, "note": "dinner"}
  ↓ _build_row(transaction, username)
  ↓ append_transaction(row) [sheets_handler.py] ← writes Transactions sheet row + styles it
  ↓ _format_saved(row) → reply to user
```

### Goal deposit message

```
User types: "saving 2000 for Goa trip"
  ↓
bot.py: handle_message()
  ↓ detect_goal_deposit(text) [gemini_handler.py]
      → {"is_goal_deposit": true, "amount": 2000, "goal_hint": "goa"}
  ↓ match goal by hint from active_goals
  ↓ add_to_goal("Goa Trip", 2000, username) [sheets_handler.py]
      → updates Saved cell in Goals sheet
      → append_transaction(goal_saving_row) ← logs as "Goal Saving" expense
      → returns (goal_dict, just_completed: bool)
  ↓ format_goal_card(goal) or format_goal_complete(goal) [goal_handler.py]
  ↓ reply to user
```

### `/summary` command

```
User sends /summary
  ↓
bot.py: summary()
  ↓ is_authenticated() [auth.py]
  ↓ get_summary() [sheets_handler.py] ← reads all Transactions rows, filters current month
  ↓ format_summary(data) [utils.py]
  ↓ reply to user
```

### Webhook request (production)

```
Telegram → POST /webhook (Flask in bot.py)
  ↓ Update.de_json(payload, ptb_app.bot)
  ↓ ptb_app.process_update(update)
  ↓ dispatches to matching handler
```

---

## 6. Google Sheets Structure

### Transactions sheet

| Date | Timestamp | Type | Category | Amount | Note | User |
|---|---|---|---|---|---|---|
| 28-11-2026 | 09:15:30 AM | expense | Eating Out / Restaurants | 450.0 | dinner | ashish |

- Date format: `DD-MM-YYYY`
- Timestamp format: `HH:MM:SS AM/PM` (12-hour IST)
- Type: `"expense"` or `"income"` (lowercase)
- Amount: plain float
- Styling: deep blue header, alternating white/light-blue rows, green Amount text for income, red for expense

### Goals sheet

| Name | Target | Saved | Deadline | Created | Status | LastModified |
|---|---|---|---|---|---|---|
| Goa Trip | 50000.0 | 12000.0 | 2026-12-01 | 28-11-2026 | active | 28-11-2026 |

- Deadline format: `YYYY-MM-DD` (or empty)
- Status: `"active"` / `"completed"` / `"deleted"`
- Styling: purple header, light lavender rows, right-aligned bold Saved column

---

## 7. Setup Guide

### Prerequisites
- Python 3.11+
- Telegram bot token from [@BotFather](https://t.me/BotFather)
- Google Gemini API key from [Google AI Studio](https://aistudio.google.com)
- Google Cloud service account with **Google Sheets API** and **Google Drive API** enabled
- `credentials.json` downloaded from the service account
- A Google Spreadsheet shared with the service account email (Editor access)

### Local (polling mode)

```bash
# Install dependencies
pip install -r requirements.txt

# Configure environment
cp .env.example .env
# Fill in TELEGRAM_BOT_TOKEN, BOT_PASSWORD, GEMINI_API_KEY, SPREADSHEET_ID
# Leave WEBHOOK_URL empty to use polling mode

# Place credentials.json in the project root

# Run
python bot.py
```

On first run, `sheets_handler.py` auto-creates and styles the "Transactions" and "Goals" worksheets if they don't already exist.

### Production (Render + webhook)

1. Push the repo to GitHub.
2. Create a **Web Service** on Render, connect the repo. `render.yaml` auto-configures build/start commands.
3. Set secret env vars in the Render dashboard: `TELEGRAM_BOT_TOKEN`, `BOT_PASSWORD`, `GEMINI_API_KEY`, `SPREADSHEET_ID`, `WEBHOOK_URL` (your Render URL, e.g. `https://telegram-finance-bot.onrender.com`).
4. Add `credentials.json` via Render's secret files feature or set `GOOGLE_CREDENTIALS_PATH` to its absolute path.
5. After deploy, visit `https://your-service.onrender.com/set_webhook` once to register the Telegram webhook.

---

## 8. Key Design Decisions

| Decision | Reason |
|---|---|
| Single Gunicorn worker | In-memory session store (`auth.py`) and the shared `asyncio` event loop in `bot.py` are process-local. Multiple workers would break both. |
| `asyncio.to_thread()` for Gemini | The `google-genai` SDK is synchronous. Offloading to a thread prevents it from blocking the PTB async event loop. |
| Goal deposits also written to Transactions sheet | Net balance is computed entirely from transaction rows. Logging goal deposits as "Goal Saving" expenses and refunds as "Goal Refund" income keeps the balance math correct without a separate calculation. |
| Gemini retry with exponential backoff | Gemini's free-tier API returns HTTP 429 under load. Retrying with backoff avoids surfacing transient quota errors to the user. |
| `BOT_PASSWORD` supports both plaintext and SHA-256 | Allows storing the password in a more secure hashed form without changing the auth code. |
| Lazy singleton caches for Sheets clients | Avoids re-authenticating on every message. `clear_goal_cache()` exists for cases where the Goals sheet must be force-reloaded after structural changes. |

---

## 9. Extension Points

**Adding a new Telegram command:**
1. Write an `async def my_command(update, context)` function in `bot.py`.
2. Register it: `ptb_app.add_handler(CommandHandler("cmdname", my_command))`.
3. Add it to the `commands` list in `register_commands()`.

**Adding a new expense/income category:**
- Append to `EXPENSE_CATEGORIES` or `INCOME_CATEGORIES` in `gemini_handler.py`. The system prompt is built dynamically from those lists, so Gemini will immediately learn the new category.

**Adding a new Sheets column:**
- Update the relevant `HEADERS` or `GOAL_HEADERS` list in `sheets_handler.py`.
- Update `_style_*` functions if column widths or styling need to change.
- Update the `values` list in `append_transaction()` or `create_goal()` to include the new column.
- Handle backward compatibility for existing rows that lack the new column (see the existing pattern in `_get_goal_sheet()` for the `LastModified` column migration).

**Making sessions persistent:**
- Replace the `_sessions` dict in `auth.py` with a file-backed or Redis-backed store. The interface (`is_authenticated`, `set_authenticated`) is unchanged, so no other file needs to change.
