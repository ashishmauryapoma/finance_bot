"""
Google Sheets handler — all reads and writes for the Transactions and Goals sheets.

Transactions sheet: styled table with deep-blue header, alternating row colors,
green/red Amount text for income/expense.

Goals sheet: separate "Goals" tab with purple header, tracks multiple named savings
goals with status (active / completed / deleted).
"""

import os
import logging
from datetime import datetime, timezone, timedelta
from collections import defaultdict

_IST = timezone(timedelta(hours=5, minutes=30))

import gspread
from google.oauth2.service_account import Credentials
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]

HEADERS = ["Date", "Timestamp", "Type", "Category", "Amount", "Note", "User"]

HEADER_BG     = {"red": 0.157, "green": 0.306, "blue": 0.612}  # deep blue
HEADER_FG     = {"red": 1.0,   "green": 1.0,   "blue": 1.0}
ROW_ALT_BG    = {"red": 0.906, "green": 0.925, "blue": 0.969}  # light blue-gray
ROW_NORMAL_BG = {"red": 1.0,   "green": 1.0,   "blue": 1.0}
INCOME_FG     = {"red": 0.106, "green": 0.533, "blue": 0.196}  # green
EXPENSE_FG    = {"red": 0.741, "green": 0.149, "blue": 0.133}  # red

_client      = None
_spreadsheet = None
# Worksheet objects are intentionally not cached. A fresh reference is fetched on
# every operation via ss.worksheet(), guaranteeing we always see the current sheet
# state including edits made directly in the Sheets UI between bot calls.


def _connect():
    global _client, _spreadsheet
    if _spreadsheet:
        return _spreadsheet

    creds_path     = os.getenv("GOOGLE_CREDENTIALS_PATH", "credentials.json")
    spreadsheet_id = os.getenv("SPREADSHEET_ID")
    if not spreadsheet_id:
        raise ValueError("SPREADSHEET_ID not set.")

    # GOOGLE_CREDENTIALS_PATH accepts either a file path or inline JSON content.
    if creds_path.strip().startswith("{"):
        import json
        creds = Credentials.from_service_account_info(
            json.loads(creds_path), scopes=SCOPES
        )
    else:
        creds = Credentials.from_service_account_file(creds_path, scopes=SCOPES)

    _client      = gspread.authorize(creds)
    _spreadsheet = _client.open_by_key(spreadsheet_id)
    return _spreadsheet


def _get_or_create(name: str, rows: int = 1000, cols: int = 20):
    ss = _connect()
    try:
        return ss.worksheet(name)
    except gspread.WorksheetNotFound:
        return ss.add_worksheet(title=name, rows=rows, cols=cols)


def _border_side(style="SOLID", width=1, color=None):
    color = color or {"red": 0.7, "green": 0.7, "blue": 0.7}
    return {"style": style, "width": width, "color": color}


def _full_border(style="SOLID", width=1, color=None):
    side = _border_side(style, width, color)
    return {"top": side, "bottom": side, "left": side, "right": side}


def _cell_fmt(bg=None, fg=None, bold=False, h_align="LEFT", font_size=10):
    fmt = {
        "textFormat": {"bold": bold, "fontSize": font_size},
        "horizontalAlignment": h_align,
    }
    if bg:
        fmt["backgroundColor"] = bg
    if fg:
        fmt["textFormat"]["foregroundColor"] = fg
    return fmt


def _col_width_request(sheet_id: int, col_index: int, px: int):
    return {
        "updateDimensionProperties": {
            "range": {
                "sheetId": sheet_id,
                "dimension": "COLUMNS",
                "startIndex": col_index,
                "endIndex": col_index + 1,
            },
            "properties": {"pixelSize": px},
            "fields": "pixelSize",
        }
    }


def _row_height_request(sheet_id: int, start: int, end: int, px: int):
    return {
        "updateDimensionProperties": {
            "range": {
                "sheetId": sheet_id,
                "dimension": "ROWS",
                "startIndex": start,
                "endIndex": end,
            },
            "properties": {"pixelSize": px},
            "fields": "pixelSize",
        }
    }


def _freeze_request(sheet_id: int, rows: int = 1, cols: int = 0):
    return {
        "updateSheetProperties": {
            "properties": {
                "sheetId": sheet_id,
                "gridProperties": {"frozenRowCount": rows, "frozenColumnCount": cols},
            },
            "fields": "gridProperties.frozenRowCount,gridProperties.frozenColumnCount",
        }
    }


def _get_txn_sheet():
    """
    Returns a fresh worksheet reference on every call so reads always reflect
    the current sheet state, including edits made directly in the Sheets UI.
    Initialises headers and styling on first use.
    """
    sheet_name = os.getenv("SHEET_NAME", "Transactions")
    ws = _get_or_create(sheet_name)

    existing = ws.row_values(1)
    if existing != HEADERS:
        if not existing:
            ws.insert_row(HEADERS, 1)
        else:
            ws.update("A1", [HEADERS], value_input_option="RAW")
        _apply_txn_header_style(ws)

    return ws


def _apply_txn_header_style(ws):
    """Apply deep-blue header styling, freeze row 1, set column widths, force text
    format on Date and Timestamp columns so dd-mm-yyyy strings are never parsed as dates."""
    ss      = _connect()
    sid     = ws.id
    col_pxs = [110, 130, 90, 140, 100, 220, 110]  # Date Timestamp Type Category Amount Note User

    requests = [_freeze_request(sid, rows=1)]
    requests += [_col_width_request(sid, i, px) for i, px in enumerate(col_pxs)]
    requests.append(_row_height_request(sid, 0, 1, 32))
    requests.append({
        "repeatCell": {
            "range": {"sheetId": sid, "startRowIndex": 0, "endRowIndex": 1,
                      "startColumnIndex": 0, "endColumnIndex": len(HEADERS)},
            "cell": {
                "userEnteredFormat": {
                    **_cell_fmt(bg=HEADER_BG, fg=HEADER_FG, bold=True,
                                h_align="CENTER", font_size=11),
                    "borders": _full_border("SOLID", 2,
                                            {"red": 0.1, "green": 0.2, "blue": 0.5}),
                }
            },
            "fields": "userEnteredFormat",
        }
    })
    # Force plain-text format on Date (col A) and Timestamp (col B)
    for col in (0, 1):
        requests.append({
            "repeatCell": {
                "range": {"sheetId": sid, "startRowIndex": 1, "endRowIndex": 1000,
                          "startColumnIndex": col, "endColumnIndex": col + 1},
                "cell": {"userEnteredFormat": {"numberFormat": {"type": "TEXT"}}},
                "fields": "userEnteredFormat.numberFormat",
            }
        })

    ss.batch_update({"requests": requests})
    logger.info("Transaction sheet header styled")


def _style_new_row(ws, row_index: int, row_type: str):
    """Apply alternating background + income/expense color to a newly added data row.
    row_index is 1-based (same as gspread row numbers)."""
    ss     = _connect()
    sid    = ws.id
    ri     = row_index - 1  # 0-based for the API
    bg     = ROW_ALT_BG if row_index % 2 == 0 else ROW_NORMAL_BG
    amt_fg = INCOME_FG if row_type == "income" else EXPENSE_FG

    requests = [
        {
            "repeatCell": {
                "range": {"sheetId": sid, "startRowIndex": ri, "endRowIndex": ri + 1,
                          "startColumnIndex": 0, "endColumnIndex": len(HEADERS)},
                "cell": {
                    "userEnteredFormat": {
                        **_cell_fmt(bg=bg, font_size=10),
                        "borders": _full_border(),
                    }
                },
                "fields": "userEnteredFormat",
            }
        },
        {
            "repeatCell": {
                "range": {"sheetId": sid, "startRowIndex": ri, "endRowIndex": ri + 1,
                          "startColumnIndex": 4, "endColumnIndex": 5},
                "cell": {
                    "userEnteredFormat": {
                        **_cell_fmt(bg=bg, fg=amt_fg, bold=True, h_align="RIGHT", font_size=10),
                        "borders": _full_border(),
                    }
                },
                "fields": "userEnteredFormat",
            }
        },
    ]
    ss.batch_update({"requests": requests})


# ── Transactions public API ───────────────────────────────────────────────────

def append_transaction(row: dict):
    """Append a transaction row to the Transactions sheet and apply row styling."""
    ws      = _get_txn_sheet()
    now_ist = datetime.now(_IST)

    try:
        amount = float(str(row.get("amount", 0)).replace(",", "").strip())
    except (ValueError, TypeError):
        amount = 0.0

    values = [
        row.get("date",      now_ist.strftime("%d-%m-%Y")),
        row.get("timestamp", now_ist.strftime("%I:%M:%S %p")),
        row.get("type",      "expense").strip().lower(),
        row.get("category",  "Other").strip(),
        round(amount, 2),
        row.get("note",  ""),
        row.get("user",  ""),
    ]

    ws.append_row(values, value_input_option="RAW")

    # Re-fetch row count after the append so the index is accurate.
    all_values  = ws.get_all_values()
    new_row_idx = len(all_values)
    _style_new_row(ws, new_row_idx, row.get("type", "expense"))
    logger.info(f"Transaction appended: {values}")


def get_recent_transactions(user_id: str = None, limit: int = 10) -> list[dict]:
    ws         = _get_txn_sheet()
    all_values = ws.get_all_values()
    if len(all_values) < 2:
        return []
    header  = all_values[0]
    records = [dict(zip(header, row)) for row in all_values[1:]]
    return list(reversed(records))[:limit]


def get_all_transactions() -> list[dict]:
    """Return every transaction row as a list of dicts, oldest first."""
    ws         = _get_txn_sheet()
    all_values = ws.get_all_values()
    if len(all_values) < 2:
        return []
    header = all_values[0]
    return [dict(zip(header, row)) for row in all_values[1:] if any(row)]


def get_summary(user_id: str = None) -> dict:
    """Return income/expense/category totals for the current calendar month."""
    ws         = _get_txn_sheet()
    all_values = ws.get_all_values()
    cur_month  = datetime.now(_IST).strftime("%m-%Y")

    total_income = total_expense = 0.0
    by_category: dict = defaultdict(float)

    if len(all_values) >= 2:
        header = [h.strip().lower() for h in all_values[0]]
        try:
            i_date = header.index("date")
            i_type = header.index("type")
            i_cat  = header.index("category")
            i_amt  = header.index("amount")
        except ValueError:
            i_date, i_type, i_cat, i_amt = 0, 2, 3, 4

        for row in all_values[1:]:
            if len(row) <= i_amt:
                continue
            date_str = row[i_date].strip()
            if len(date_str) < 7 or date_str[3:] != cur_month:
                continue
            try:
                amt = float(row[i_amt])
            except (ValueError, TypeError):
                continue
            t   = row[i_type].strip().lower()
            cat = row[i_cat].strip() or "Other"
            if t == "income":
                total_income += amt
            else:
                total_expense += amt
                by_category[cat] += amt

    return {
        "month":         datetime.now(_IST).strftime("%B %Y"),
        "total_income":  total_income,
        "total_expense": total_expense,
        "net":           total_income - total_expense,
        "by_category":   dict(sorted(by_category.items(), key=lambda x: x[1], reverse=True)),
    }


def get_balance(user_id: str = None) -> dict:
    """Return all-time and current-month income/expense/net figures, plus top expense category."""
    ws         = _get_txn_sheet()
    all_values = ws.get_all_values()
    cur_month  = datetime.now(_IST).strftime("%m-%Y")

    all_income = all_expense = 0.0
    month_income = month_expense = 0.0
    month_cats: dict = defaultdict(float)

    if len(all_values) >= 2:
        header = [h.strip().lower() for h in all_values[0]]
        try:
            i_date = header.index("date")
            i_type = header.index("type")
            i_cat  = header.index("category")
            i_amt  = header.index("amount")
        except ValueError:
            i_date, i_type, i_cat, i_amt = 0, 2, 3, 4

        for row in all_values[1:]:
            if len(row) <= i_amt:
                continue
            try:
                amt = float(row[i_amt])
            except (ValueError, TypeError):
                continue
            t        = row[i_type].strip().lower()
            date_str = row[i_date].strip()
            cat      = row[i_cat].strip() or "Other"
            is_month = len(date_str) >= 7 and date_str[3:] == cur_month

            if t == "income":
                all_income += amt
                if is_month:
                    month_income += amt
            else:
                all_expense += amt
                if is_month:
                    month_expense += amt
                    month_cats[cat] += amt

    top_cat     = max(month_cats, key=month_cats.get) if month_cats else "—"
    top_cat_amt = month_cats.get(top_cat, 0)

    return {
        "month":          datetime.now(_IST).strftime("%B %Y"),
        "all_income":     all_income,
        "all_expense":    all_expense,
        "net_balance":    all_income - all_expense,
        "month_income":   month_income,
        "month_expense":  month_expense,
        "month_net":      month_income - month_expense,
        "top_category":   top_cat,
        "top_cat_amount": top_cat_amt,
    }


# ── Goals sheet ───────────────────────────────────────────────────────────────

GOAL_HEADERS = ["Name", "Target", "Saved", "Deadline", "Created", "Status", "LastModified"]

_GOAL_HDR_BG = {"red": 0.494, "green": 0.239, "blue": 0.659}  # purple
_GOAL_HDR_FG = {"red": 1.0,   "green": 1.0,   "blue": 1.0}
_GOAL_ROW_BG = {"red": 0.965, "green": 0.941, "blue": 0.984}  # light lavender


def clear_goal_cache():
    """No-op — kept for backward compatibility. Caching is no longer used."""
    pass


def _get_goal_sheet():
    """Returns a fresh Goals worksheet reference, initialising headers and migrating
    any rows missing the LastModified column added in a later schema version."""
    ws = _get_or_create("Goals", rows=1000, cols=10)

    existing = ws.row_values(1)
    if not existing or existing != GOAL_HEADERS:
        ws.clear()
        ws.update("A1", [GOAL_HEADERS], value_input_option="RAW")
        _style_goal_header(ws)
    else:
        # Back-fill missing LastModified column for rows written by an older version
        all_rows     = ws.get_all_values()
        needs_update = False
        for i, row in enumerate(all_rows[1:], start=2):
            if len(row) < len(GOAL_HEADERS):
                created_ts = row[4] if len(row) > 4 else ""
                while len(row) < len(GOAL_HEADERS):
                    row.append(created_ts if len(row) == 6 else "")
                ws.update(f"A{i}:G{i}", [row], value_input_option="RAW")
                needs_update = True
        if needs_update:
            _style_goal_header(ws)

    return ws


def _style_goal_header(ws):
    """Apply purple header styling to the Goals sheet."""
    ss      = _connect()
    sid     = ws.id
    col_pxs = [180, 110, 110, 120, 120, 100, 120]

    requests = [_freeze_request(sid, rows=1)]
    requests += [_col_width_request(sid, i, px) for i, px in enumerate(col_pxs)]
    requests.append(_row_height_request(sid, 0, 1, 32))
    requests.append({
        "repeatCell": {
            "range": {
                "sheetId": sid,
                "startRowIndex": 0, "endRowIndex": 1,
                "startColumnIndex": 0, "endColumnIndex": len(GOAL_HEADERS),
            },
            "cell": {
                "userEnteredFormat": {
                    **_cell_fmt(bg=_GOAL_HDR_BG, fg=_GOAL_HDR_FG,
                                bold=True, h_align="CENTER", font_size=11),
                    "borders": _full_border("SOLID", 2,
                                            {"red": 0.3, "green": 0.1, "blue": 0.5}),
                }
            },
            "fields": "userEnteredFormat",
        }
    })
    ss.batch_update({"requests": requests})
    logger.info("Goal sheet header styled")


def _style_goal_data_rows(ws, start_row: int = 2, end_row: int = 3):
    """Apply lavender background and bold right-aligned Saved column to data rows."""
    ss  = _connect()
    sid = ws.id

    requests = [
        {
            "repeatCell": {
                "range": {
                    "sheetId": sid,
                    "startRowIndex": start_row - 1, "endRowIndex": end_row,
                    "startColumnIndex": 0, "endColumnIndex": len(GOAL_HEADERS),
                },
                "cell": {
                    "userEnteredFormat": {
                        **_cell_fmt(bg=_GOAL_ROW_BG, font_size=10),
                        "borders": _full_border(),
                    }
                },
                "fields": "userEnteredFormat",
            }
        },
        {
            "repeatCell": {
                "range": {
                    "sheetId": sid,
                    "startRowIndex": start_row - 1, "endRowIndex": end_row,
                    "startColumnIndex": 2, "endColumnIndex": 3,  # Saved column
                },
                "cell": {
                    "userEnteredFormat": {
                        **_cell_fmt(bg=_GOAL_ROW_BG, bold=True, h_align="RIGHT", font_size=10),
                        "borders": _full_border(),
                    }
                },
                "fields": "userEnteredFormat",
            }
        },
    ]
    ss.batch_update({"requests": requests})


# ── Goals public API ──────────────────────────────────────────────────────────

def get_all_goals_multi(status_filter: str = None) -> list[dict]:
    """Return all goals sorted by Created date (newest first).
    status_filter: None (all), 'active', 'completed', or 'deleted'."""
    ws   = _get_goal_sheet()
    rows = ws.get_all_values()

    if len(rows) < 2:
        return []

    goals = []
    for row in rows[1:]:
        if not any(row):
            continue
        if len(row) < len(GOAL_HEADERS):
            row = row + [""] * (len(GOAL_HEADERS) - len(row))
        goal = dict(zip(GOAL_HEADERS, row))
        if status_filter and goal.get("Status", "").strip().lower() != status_filter.lower():
            continue
        goals.append(goal)

    goals.sort(key=lambda g: g.get("Created", ""), reverse=True)
    return goals


def get_all_goals(status_filter: str = None) -> list[dict]:
    """Backward-compatibility wrapper for get_all_goals_multi."""
    return get_all_goals_multi(status_filter)


def get_goal_by_name_multi(name: str) -> dict | None:
    """Case-insensitive exact name lookup; excludes deleted goals."""
    name_lower = name.strip().lower()
    for goal in get_all_goals_multi():
        if goal.get("Status", "").strip().lower() == "deleted":
            continue
        if goal.get("Name", "").strip().lower() == name_lower:
            return goal
    return None


def get_goal_by_name(name: str) -> dict | None:
    return get_goal_by_name_multi(name)


def validate_goal_uniqueness(name: str) -> bool:
    """Return True if no non-deleted goal exists with this name."""
    return get_goal_by_name_multi(name) is None


def find_similar_goals(goal_name: str, max_suggestions: int = 3) -> list[dict]:
    """Fuzzy substring + SequenceMatcher search, used to suggest goal names on typos."""
    from difflib import SequenceMatcher

    goal_name_lower = goal_name.strip().lower()
    matching = []
    for goal in get_all_goals():
        name_lower = goal.get("Name", "").strip().lower()
        if goal.get("Status", "").strip().lower() == "deleted":
            continue
        if goal_name_lower in name_lower or name_lower in goal_name_lower:
            score = SequenceMatcher(None, goal_name_lower, name_lower).ratio()
            matching.append((goal, score))

    matching.sort(key=lambda x: x[1], reverse=True)
    return [g for g, _ in matching[:max_suggestions]]


def get_active_goals() -> list[dict]:
    return get_all_goals(status_filter="active")


def get_completed_goals() -> list[dict]:
    return get_all_goals(status_filter="completed")


def create_goal(name: str, target: float, deadline: str = "") -> dict:
    """Append a new goal row to the Goals sheet and return the created goal dict."""
    ws      = _get_goal_sheet()
    now_ist = datetime.now(_IST).strftime("%d-%m-%Y")

    row = [
        name.strip(),
        round(target, 2),
        0.0,
        deadline.strip(),
        now_ist,
        "active",
        now_ist,
    ]

    ws.append_row(row, value_input_option="RAW")

    # Re-fetch count after append so the row index is accurate.
    all_rows    = ws.get_all_values()
    new_row_idx = len(all_rows)
    _style_goal_data_rows(ws, start_row=new_row_idx, end_row=new_row_idx + 1)

    return get_goal_by_name(name) or dict(zip(GOAL_HEADERS, row))


def add_to_goal(goal_name: str, amount: float, username: str = "goal") -> tuple[dict | None, bool]:
    """
    Deposit amount toward goal_name's Saved total.

    - Caps the deposit at the remaining amount needed (target − saved).
    - Logs every deposit as a 'Goal Saving' expense transaction so the net
      balance calculation stays correct (balance is computed from transaction rows).
    - Marks the goal as 'completed' when target is reached.

    Returns (updated_goal_dict, just_completed).
    Returns (None, False) if the goal is not found or is not active.
    """
    ws = _get_goal_sheet()

    goal = get_goal_by_name(goal_name)
    if not goal or goal.get("Status", "").strip().lower() != "active":
        return None, False

    prev_saved = float(goal.get("Saved", 0))
    target     = float(goal.get("Target", 0))
    remaining  = round(target - prev_saved, 2)
    deposit    = round(min(amount, remaining), 2)
    new_saved  = round(prev_saved + deposit, 2)

    # Locate the goal row (skip deleted rows to avoid matching a stale entry)
    all_rows     = ws.get_all_values()
    goal_row_idx = None
    for i, row in enumerate(all_rows[1:], start=2):
        if not row or not row[0]:
            continue
        if len(row) > 5 and row[5].strip().lower() == "deleted":
            continue
        if row[0].strip().lower() == goal_name.strip().lower():
            goal_row_idx = i
            break

    if goal_row_idx is None:
        return None, False

    now_ist = datetime.now(_IST).strftime("%d-%m-%Y")
    ws.update(f"C{goal_row_idx}", [[new_saved]], value_input_option="RAW")
    ws.update(f"G{goal_row_idx}", [[now_ist]],   value_input_option="RAW")

    just_completed = new_saved >= target
    if just_completed:
        ws.update(f"F{goal_row_idx}", [["completed"]], value_input_option="RAW")

    # Log the deposit as an expense so the net balance reflects it.
    now_ist_dt = datetime.now(_IST)
    append_transaction({
        "date":      now_ist_dt.strftime("%d-%m-%Y"),
        "timestamp": now_ist_dt.strftime("%I:%M:%S %p"),
        "type":      "expense",
        "category":  "Goal Saving",
        "amount":    deposit,
        "note":      f"Saved toward: {goal_name}",
        "user":      username,
    })

    goal["Saved"]        = str(new_saved)
    goal["LastModified"] = now_ist
    if just_completed:
        goal["Status"] = "completed"

    return goal, just_completed


def break_goal(goal_name: str, username: str = "goal") -> bool:
    """
    Mark goal_name as 'deleted' and refund any saved amount back to the
    net balance as a 'Goal Refund' income transaction.
    """
    ws   = _get_goal_sheet()
    goal = get_goal_by_name(goal_name)
    if not goal:
        return False

    saved = float(goal.get("Saved", 0))

    all_rows     = ws.get_all_values()
    goal_row_idx = None
    for i, row in enumerate(all_rows[1:], start=2):
        if not row or not row[0]:
            continue
        if len(row) > 5 and row[5].strip().lower() == "deleted":
            continue
        if row[0].strip().lower() == goal_name.strip().lower():
            goal_row_idx = i
            break

    if goal_row_idx is None:
        return False

    now_ist = datetime.now(_IST).strftime("%d-%m-%Y")
    ws.update(f"F{goal_row_idx}", [["deleted"]], value_input_option="RAW")
    ws.update(f"G{goal_row_idx}", [[now_ist]],   value_input_option="RAW")

    if saved > 0:
        now_ist_dt = datetime.now(_IST)
        append_transaction({
            "date":      now_ist_dt.strftime("%d-%m-%Y"),
            "timestamp": now_ist_dt.strftime("%I:%M:%S %p"),
            "type":      "income",
            "category":  "Goal Refund",
            "amount":    round(saved, 2),
            "note":      f"Broken goal: {goal_name} (amount returned to balance)",
            "user":      username,
        })

    return True
