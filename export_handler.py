"""
Export handler — /export command
Generates a premium PDF financial report from Google Sheets data.

Conversation flow:
  /export
    → SELECT_TYPE       (inline keyboard: All / Income / Expenses / Cancel)
    → SELECT_RANGE      (inline keyboard: All Time / This Month / Last Month /
                         This Year / Last Year / Custom / Back / Cancel)
    → ENTER_START_DATE  (text input, only for Custom)
    → ENTER_END_DATE    (text input, only for Custom)
    → ENTER_PASSWORD    (text input — secure verification)
    → generates PDF → sends document → cleans up

Security:
  - Export password stored as bcrypt hash in EXPORT_PASSWORD_HASH env var.
  - Falls back to BOT_PASSWORD (plaintext or SHA-256) if not set.
  - Password messages deleted immediately after reading.
  - Max 5 wrong attempts, then 10-minute cooldown.
  - Only authenticated users can start an export.
"""

import io
import os
import hashlib
import logging
import asyncio
from collections import defaultdict, Counter
from datetime import datetime, timedelta, timezone, date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Optional
from xml.sax.saxutils import escape

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter

from reportlab.lib.pagesizes import A4
from reportlab.lib.colors import HexColor, white
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    BaseDocTemplate, PageTemplate, Frame, Paragraph, Spacer,
    Table, Image, PageBreak, NextPageTemplate, CondPageBreak, KeepTogether,
    HRFlowable,
)

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    ContextTypes, ConversationHandler, CommandHandler,
    CallbackQueryHandler, MessageHandler, filters,
)

from sheets_handler import get_all_transactions
from auth import is_authenticated

logger = logging.getLogger(__name__)

_IST  = timezone(timedelta(hours=5, minutes=30))
ZERO  = Decimal(0)

# Display name on the cover page — change via env var REPORT_ACCOUNT_NAME
ACCOUNT_NAME = os.getenv("REPORT_ACCOUNT_NAME", "Ashish Maurya")

# ─────────────────────────────────────────────────────────────────────────────
# Conversation states  (10–14, avoid colliding with WAITING_PASSWORD = 1)
# ─────────────────────────────────────────────────────────────────────────────
(SELECT_TYPE, SELECT_RANGE, ENTER_START_DATE, ENTER_END_DATE, ENTER_PASSWORD) = range(10, 15)

# ─────────────────────────────────────────────────────────────────────────────
# Rate limiting
# ─────────────────────────────────────────────────────────────────────────────
_rate: dict[str, tuple[int, Optional[datetime]]] = {}
MAX_ATTEMPTS = 5
LOCKOUT_MINS = 10


def _verify_export_password(entered: str) -> bool:
    stored_hash = os.getenv("EXPORT_PASSWORD_HASH", "").strip()
    if stored_hash:
        try:
            import bcrypt
            return bcrypt.checkpw(entered.encode(), stored_hash.encode())
        except Exception as exc:
            logger.error(f"bcrypt error: {exc}")
            return False
    stored = os.getenv("BOT_PASSWORD", "")
    if not stored:
        logger.warning("No export password configured.")
        return False
    return entered == stored or hashlib.sha256(entered.encode()).hexdigest() == stored


def _check_rate_limit(user_id: str) -> tuple[bool, str]:
    now = datetime.now(_IST)
    fails, lockout_until = _rate.get(user_id, (0, None))
    if lockout_until and now < lockout_until:
        remaining = int((lockout_until - now).total_seconds() / 60) + 1
        return False, f"Too many failed attempts. Try again in {remaining} minute(s)."
    return True, ""


def _record_failure(user_id: str):
    now = datetime.now(_IST)
    fails, _ = _rate.get(user_id, (0, None))
    fails += 1
    lockout = (now + timedelta(minutes=LOCKOUT_MINS)) if fails >= MAX_ATTEMPTS else None
    _rate[user_id] = (fails, lockout)


def _clear_rate(user_id: str):
    _rate.pop(user_id, None)

# ─────────────────────────────────────────────────────────────────────────────
# Keyboard helpers
# ─────────────────────────────────────────────────────────────────────────────

def _type_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📊 All Transactions", callback_data="exp_type:all")],
        [InlineKeyboardButton("💰 Income Only",      callback_data="exp_type:income")],
        [InlineKeyboardButton("💸 Expenses Only",    callback_data="exp_type:expense")],
        [InlineKeyboardButton("❌ Cancel",           callback_data="exp_type:cancel")],
    ])


def _range_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🕰 All Time",          callback_data="exp_range:all")],
        [InlineKeyboardButton("📅 This Month",        callback_data="exp_range:this_month")],
        [InlineKeyboardButton("📅 Last Month",        callback_data="exp_range:last_month")],
        [InlineKeyboardButton("📆 This Year",         callback_data="exp_range:this_year")],
        [InlineKeyboardButton("📆 Last Year",         callback_data="exp_range:last_year")],
        [InlineKeyboardButton("✏️ Custom Date Range", callback_data="exp_range:custom")],
        [
            InlineKeyboardButton("⬅️ Back",   callback_data="exp_range:back"),
            InlineKeyboardButton("❌ Cancel", callback_data="exp_range:cancel"),
        ],
    ])

# ─────────────────────────────────────────────────────────────────────────────
# Date range helpers
# ─────────────────────────────────────────────────────────────────────────────

def _date_range_for(key: str) -> tuple[Optional[date], Optional[date]]:
    today = datetime.now(_IST).date()
    if key == "all":          return None, None
    if key == "this_month":   return today.replace(day=1), today
    if key == "last_month":
        first = today.replace(day=1)
        last  = first - timedelta(days=1)
        return last.replace(day=1), last
    if key == "this_year":    return today.replace(month=1, day=1), today
    if key == "last_year":
        y = today.year - 1
        return date(y, 1, 1), date(y, 12, 31)
    return None, None


def _range_label(key: str, start: Optional[date], end: Optional[date]) -> str:
    if key == "all":    return "All Time"
    if key == "custom": return f"{start.strftime('%d-%m-%Y')} to {end.strftime('%d-%m-%Y')}"
    base = {"this_month": "This Month", "last_month": "Last Month",
            "this_year": "This Year", "last_year": "Last Year"}.get(key, key)
    if start and end:
        return f"{base} ({start.strftime('%d-%m-%Y')} to {end.strftime('%d-%m-%Y')})"
    return base

# ─────────────────────────────────────────────────────────────────────────────
# Transaction filtering
# ─────────────────────────────────────────────────────────────────────────────

def _filter_transactions(
    rows: list[dict],
    txn_type: str,
    start: Optional[date],
    end: Optional[date],
) -> list[dict]:
    result = []
    for row in rows:
        t = str(row.get("Type", row.get("type", ""))).strip().lower()
        if txn_type == "income"  and t != "income":  continue
        if txn_type == "expense" and t not in ("expense", "expenses"): continue
        if start or end:
            raw_date = str(row.get("Date", row.get("date", ""))).strip()
            try:
                row_date = datetime.strptime(raw_date, "%d-%m-%Y").date()
            except ValueError:
                continue
            if start and row_date < start: continue
            if end   and row_date > end:   continue
        result.append(row)
    return result

# ─────────────────────────────────────────────────────────────────────────────
# Font registration (Poppins from fonts/ subdirectory, fallback to Helvetica)
# ─────────────────────────────────────────────────────────────────────────────

_fonts_registered = False

def _register_fonts():
    global _fonts_registered
    if _fonts_registered:
        return
    font_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")
    weights   = {"Regular": "Regular", "Medium": "Medium", "Bold": "Bold"}
    all_ok    = True
    for weight, rl_name in weights.items():
        path = os.path.join(font_dir, f"Poppins-{weight}.ttf")
        if os.path.exists(path):
            try:
                pdfmetrics.registerFont(TTFont(rl_name, path))
                try:
                    from matplotlib import font_manager
                    font_manager.fontManager.addfont(path)
                except Exception:
                    pass
            except Exception as exc:
                logger.warning(f"Could not register font {path}: {exc}")
                all_ok = False
        else:
            logger.warning(f"Font not found: {path}  — falling back to Helvetica")
            all_ok = False
    if not all_ok:
        # Map weight names to built-in Helvetica variants so the rest of the
        # code can always refer to "Regular", "Medium", "Bold"
        for rl_name, hv in [("Regular", "Helvetica"), ("Medium", "Helvetica"),
                              ("Bold", "Helvetica-Bold")]:
            try:
                pdfmetrics.registerFont(TTFont(rl_name,
                    pdfmetrics.getFont(hv).face.filename))
            except Exception:
                pass   # already registered or not needed
    _fonts_registered = True


def _font(weight: str) -> str:
    """Return ReportLab font name, falling back gracefully."""
    try:
        pdfmetrics.getFont(weight)
        return weight
    except Exception:
        return {"Regular": "Helvetica", "Medium": "Helvetica",
                "Bold": "Helvetica-Bold"}.get(weight, "Helvetica")

# ─────────────────────────────────────────────────────────────────────────────
# Indian number formatting
# ─────────────────────────────────────────────────────────────────────────────

def inr(v) -> str:
    """₹1,23,456.78 — Indian digit grouping."""
    v = Decimal(str(v)).quantize(Decimal("0.01"), ROUND_HALF_UP)
    s = f"{abs(v):.2f}"
    i, d = s.split(".")
    if len(i) > 3:
        head, tail = i[:-3], i[-3:]
        parts: list[str] = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        i = ",".join([head] + parts + [tail]) if head else ",".join(parts + [tail])
    sign = "-" if v < 0 else ""
    suffix = "" if d == "00" else "." + d
    return f"{sign}₹{i}{suffix}"

# ─────────────────────────────────────────────────────────────────────────────
# PDF layout primitives  (adapted from premium_report.py)
# ─────────────────────────────────────────────────────────────────────────────

NAVY, GOLD, GREEN, RED = "#0B1426", "#B8892F", "#12805C", "#C2413B"
INK, MUTED, LINE, SOFT = "#101828", "#667085", "#E4E7EC", "#F7F8FA"
PALETTE = [NAVY, GOLD, "#3E7CB1", "#7A9E7E", "#9B6A9E", "#D9795D", "#5F6B7A", "#C9B458"]

W_PAGE, H_PAGE = A4
MARGIN_L = 42
CW_PDF   = W_PAGE - 2 * MARGIN_L   # usable content width


def _sty(name, size=9, weight="Regular", color=INK, align=0, lead=None):
    return ParagraphStyle(
        name, fontName=_font(weight), fontSize=size,
        leading=lead or size * 1.4,
        textColor=HexColor(color), alignment=align, splitLongWords=1,
    )


def _P(text, style, color=None):
    text = escape(str(text))
    if color:
        text = f'<font color="{color}">{text}</font>'
    return Paragraph(text, style)


def _make_table(head, rows, widths, right=()):
    HEAD_S  = _sty("th",  8, "Medium", "#FFFFFF")
    HEADR_S = _sty("thr", 8, "Medium", "#FFFFFF", align=2)
    CELL_S  = _sty("tc",  8.5, "Regular", INK)
    CELLR_S = _sty("tcr", 8.5, "Regular", INK, align=2)

    data = [[_P(h, HEADR_S if i in right else HEAD_S) for i, h in enumerate(head)]]
    for row in rows:
        data.append([
            c if isinstance(c, Paragraph)
            else _P(c, CELLR_S if i in right else CELL_S)
            for i, c in enumerate(row)
        ])
    t = Table(data, colWidths=[w * CW_PDF for w in widths], repeatRows=1, splitInRow=1)
    t.setStyle([
        ("BACKGROUND",    (0, 0), (-1, 0),  HexColor(NAVY)),
        ("VALIGN",        (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS",(0, 1), (-1, -1), [white, HexColor(SOFT)]),
        ("LINEBELOW",     (0, 1), (-1, -1), .5, HexColor(LINE)),
        ("LEFTPADDING",   (0, 0), (-1, -1), 5),
        ("RIGHTPADDING",  (0, 0), (-1, -1), 5),
        ("TOPPADDING",    (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ])
    return t


def _cards(items, cols):
    wide  = CW_PDF / cols
    cells = []
    for label, value, note, color in items:
        size = 17 if len(str(value)) < 12 else 12
        cells.append([
            _P(label.upper(), _sty("cl", 7.5, "Medium", MUTED)),
            _P(value,         _sty("cv", size, "Bold",  color, lead=23)),
            _P(note,          _sty("cn", 7.5, "Regular", MUTED)),
        ])
    while len(cells) % cols:
        cells.append("")
    t = Table(
        [cells[i:i + cols] for i in range(0, len(cells), cols)],
        colWidths=[wide] * cols,
    )
    st = [
        ("VALIGN",        (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING",    (0, 0), (-1, -1), 9),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 9),
        ("GRID",          (0, 0), (-1, -1), 5, white),
    ]
    for i, c in enumerate(cells):
        if c != "":
            col, row = i % cols, i // cols
            st.append(("BACKGROUND", (col, row), (col, row), HexColor("#F1F3F7")))
    t.setStyle(st)
    return t


def _section_title(text):
    return [
        CondPageBreak(150),
        Spacer(1, 10),
        Paragraph(text, _sty("st", 15, "Bold", NAVY)),
        Spacer(1, 6),
    ]


def _sub(text):
    return [
        CondPageBreak(110),
        Spacer(1, 8),
        Paragraph(text, _sty("ss", 10.5, "Medium", GOLD)),
        Spacer(1, 4),
    ]


def _axes(h_px):
    fig, ax = plt.subplots(figsize=(CW_PDF / 72, h_px / 72), layout="constrained")
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.spines["bottom"].set_color(LINE)
    ax.tick_params(length=0, colors=MUTED)
    ax.grid(axis="y", color=LINE, lw=0.6)
    ax.set_axisbelow(True)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: inr(round(v))))
    return fig, ax


def _fig_to_image(fig, w, h):
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=240)
    plt.close(fig)
    buf.seek(0)
    return Image(buf, width=w, height=h)


def _bar_chart(labels, series, h=190):
    """series = list of (name, values, color)."""
    fig, ax = _axes(h)
    n  = len(series)
    bw = 0.6 / n
    for i, (name, vals, color) in enumerate(series):
        xs   = [x - 0.3 + bw * (i + 0.5) for x in range(len(labels))]
        bars = ax.bar(xs, [float(v) for v in vals], bw * 0.92, color=color, label=name)
        if len(labels) <= 10:
            ax.bar_label(bars, [inr(v) for v in vals], fontsize=7, padding=2)
    step = max(1, len(labels) // 9)
    ax.set_xticks(range(0, len(labels), step), labels[::step])
    ax.set_xlim(-0.6, max(len(labels), 3) - 0.4)
    ax.margins(y=0.15)
    if n > 1:
        ax.legend(frameon=False, ncols=n, loc="lower right",
                  bbox_to_anchor=(1, 1))
    return _fig_to_image(fig, CW_PDF, h)


def _donut(pairs, total_):
    if len(pairs) > 8:
        pairs = pairs[:7] + [("All other", sum((v for _, v in pairs[7:]), ZERO))]
    fig = plt.figure(figsize=(CW_PDF / 72, 200 / 72))
    ax  = fig.add_axes([0, 0, 0.42, 1])
    wedges, _ = ax.pie(
        [float(v) for _, v in pairs],
        colors=PALETTE, startangle=90, counterclock=False,
        wedgeprops={"width": 0.36, "edgecolor": "white", "linewidth": 2},
    )
    ax.text(0,  0.08, inr(total_), ha="center", fontsize=12, fontweight="bold")
    ax.text(0, -0.18, "total expenses", ha="center", fontsize=8, color=MUTED)
    fig.legend(
        wedges,
        [
            f"{(k[:24] + '…') if len(k) > 25 else k}   {inr(v)}  ({v / total_:.1%})"
            for k, v in pairs
        ],
        loc="center left", bbox_to_anchor=(0.45, 0.5),
        frameon=False, fontsize=9,
    )
    return _fig_to_image(fig, CW_PDF, 200)

# ─────────────────────────────────────────────────────────────────────────────
# Data helpers
# ─────────────────────────────────────────────────────────────────────────────

def _total(rs) -> Decimal:
    return sum((r["amt"] for r in rs), ZERO)


def _group(rs, key_fn) -> dict:
    g: dict = defaultdict(list)
    for r in rs:
        g[key_fn(r)].append(r)
    return g


def _ranked(g: dict) -> list[tuple]:
    return sorted(g.items(), key=lambda kv: -_total(kv[1]))


def _parse_rows(raw_rows: list[dict]) -> tuple[list[dict], list[dict]]:
    """
    Validate raw dicts from sheets_handler.
    Returns (valid_rows, invalid_rows).
    Each valid row gets extra keys: amt (Decimal), day (date), kind (str).
    Each invalid row gets: row (sheet row number), why (str).
    """
    valid, bad = [], []
    for idx, raw in enumerate(raw_rows, 2):   # row 1 = header
        r    = {k: (raw.get(k) or raw.get(k.lower()) or "").strip() for k in
                ("Date", "Timestamp", "Type", "Category", "Amount", "Note", "User")}
        why  = []

        try:
            day = datetime.strptime(r["Date"], "%d-%m-%Y").date()
        except ValueError:
            day = None
            why.append("invalid date")

        amt = None
        try:
            amt = Decimal(r["Amount"].replace(",", "").replace("₹", ""))
            if not amt.is_finite() or amt <= 0:
                why.append("amount not positive")
                amt = None
        except (InvalidOperation, AttributeError):
            why.append("invalid amount")

        for k in ("Type", "Category"):
            if not r[k]:
                why.append(f"missing {k.lower()}")

        r.update(row=idx, day=day, amt=amt, kind=r["Type"].strip().lower())
        if why:
            r["why"] = ", ".join(why)
            bad.append(r)
        else:
            valid.append(r)

    return valid, bad

# ─────────────────────────────────────────────────────────────────────────────
# PDF builder
# ─────────────────────────────────────────────────────────────────────────────

def generate_pdf(raw_rows: list[dict], txn_type: str, range_label_str: str) -> bytes:
    """
    Build the premium PDF report and return it as bytes.
    raw_rows  — already date/type filtered by _filter_transactions()
    txn_type  — "all" | "income" | "expense"
    """
    _register_fonts()

    try:
        plt.rcParams.update({"font.family": "Poppins", "font.size": 9})
    except Exception:
        pass

    # ── Parse and validate rows ───────────────────────────────────────────────
    rows, bad = _parse_rows(raw_rows)

    if not rows:
        raise ValueError("No valid transactions found after validation.")

    inc = [r for r in rows if r["kind"] == "income"]
    exp = [r for r in rows if r["kind"] == "expense"]
    oth = [r for r in rows if r["kind"] not in ("income", "expense")]

    ti, te = _total(inc), _total(exp)
    net    = ti - te

    first = min(r["day"] for r in rows)
    last  = max(r["day"] for r in rows)
    ndays = (last - first).days + 1
    days  = [first + timedelta(i) for i in range(ndays)]

    months     = sorted({(d.year, d.month) for d in days})
    mlab       = [datetime(y, m, 1).strftime("%b %Y") for y, m in months]
    dI = _group(inc, lambda r: r["day"])
    dE = _group(exp, lambda r: r["day"])
    mI = _group(inc, lambda r: (r["day"].year, r["day"].month))
    mE = _group(exp, lambda r: (r["day"].year, r["day"].month))
    icat = _group(inc, lambda r: r["Category"])
    ecat = _group(exp, lambda r: r["Category"])

    period = f"{first:%d %b %Y} to {last:%d %b %Y}"
    made   = datetime.now(_IST).strftime("%d %b %Y, %I:%M %p IST")

    def avg(rs): return inr(_total(rs) / len(rs)) if rs else "N/A"
    def top(rs, fn=max): return fn(rs, key=lambda r: r["amt"]) if rs else None

    hi, he, lo = top(inc), top(exp), top(exp, min)
    amt_s  = lambda r: inr(r["amt"]) if r else "N/A"
    what_s = lambda r: f"{r['Note'] or r['Category']} · {r['day']:%d %b}" if r else "No record"

    BODY_S = _sty("body", 9.5, "Regular", INK)
    CELL_S = _sty("cell", 8.5, "Regular", INK)
    CELLR_S= _sty("cellr",8.5, "Regular", INK, align=2)

    # ── Story ─────────────────────────────────────────────────────────────────
    story = [Spacer(1, 1), NextPageTemplate("body"), PageBreak()]

    # ══════════════════════════════════════════════════════════════════════════
    # INDEX PAGE
    # ══════════════════════════════════════════════════════════════════════════
    story.append(Paragraph("Table of Contents", _sty("toc_title", 18, "Bold", NAVY, lead=24)))
    story.append(Spacer(1, 6))

    toc_items = [
        ("1", "Executive Financial Summary",  "Overview of income, expenses and net cash flow"),
        ("2", "Income Analysis",              "Sources, categories, daily trend and monthly breakdown"),
        ("3", "Expense Analysis",             "Distribution, category chart, daily and monthly trends"),
        ("4", "Category-wise Analysis",       "Income vs expenses ranked by category"),
        ("5", "Complete Transaction History", "Every transaction in original sheet order"),
    ]

    for num, section, desc in toc_items:
        # Number + title row
        row_data = [[
            Paragraph(num,     _sty(f"tni{num}", 11, "Bold",    NAVY)),
            Paragraph(section, _sty(f"tns{num}", 11, "Medium",  INK)),
        ]]
        row_tbl = Table(row_data, colWidths=[0.06 * CW_PDF, 0.94 * CW_PDF])
        row_tbl.setStyle([
            ("VALIGN",        (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING",    (0, 0), (-1, -1), 8),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ("LEFTPADDING",   (0, 0), (-1, -1), 0),
            ("RIGHTPADDING",  (0, 0), (-1, -1), 0),
        ])
        story.append(row_tbl)
        story.append(Paragraph(
            desc,
            _sty(f"tnd{num}", 9, "Regular", MUTED, lead=13),
        ))
        # Divider
        story.append(HRFlowable(
            width=CW_PDF, thickness=0.5,
            color=HexColor(LINE), spaceAfter=2,
        ))

    story.append(Spacer(1, 16))
    story.append(Paragraph(
        f"Report covers {len(rows)} valid transaction(s)  ·  {period}",
        _sty("toc_note", 8.5, "Regular", MUTED),
    ))

    # ══════════════════════════════════════════════════════════════════════════
    # 1. Executive Financial Summary
    # ══════════════════════════════════════════════════════════════════════════
    story += _section_title("Executive Financial Summary")
    story.append(_cards([
        ("Total income",   inr(ti), f"{len(inc)} transactions", GREEN),
        ("Total expenses", inr(te), f"{len(exp)} transactions", RED),
        ("Net cash flow",  inr(net),"Income minus expenses",    GREEN if net >= 0 else RED),
    ], 3))
    story.append(_cards([
        ("Total transactions",   str(len(rows)), "Valid records",           INK),
        ("Average transaction",  avg(rows),      "All valid records",       INK),
        ("Avg daily spending",   inr(te / ndays) if te else "₹0",
                                                 f"Over {ndays} day(s)",    INK),
        ("Income transactions",  str(len(inc)),  "Count",                   INK),
        ("Expense transactions", str(len(exp)),  "Count",                   INK),
    ], 3))
    story += [
        Spacer(1, 6),
        _P("Net cash flow covers only the recorded transactions. It is not your bank or cash balance.",
           BODY_S),
    ]
    if bad:
        story.append(_P(
            f"⚠ {len(bad)} row(s) were skipped (invalid date, amount, or missing type/category). "
            f"Sheet rows: {', '.join(str(r['row']) for r in bad[:20])}"
            f"{'…' if len(bad) > 20 else ''}.",
            _sty("warn", 9, "Regular", RED),
        ))

    # ══════════════════════════════════════════════════════════════════════════
    # 2. Income Analysis
    # ══════════════════════════════════════════════════════════════════════════
    story += [PageBreak()] + _section_title("Income Analysis")
    story.append(_cards([
        ("Total income",    inr(ti),   "",  GREEN),
        ("Transactions",    str(len(inc)), "", INK),
        ("Average income",  avg(inc),  "",  INK),
    ], 4))

    if inc:
        story += _sub("Income sources ranked")
        srcs     = _ranked(_group(inc, lambda r: (r["Note"], r["Category"])))
        src_rows = [
            [i, (k[0] or "(no note)")[:80], k[1], inr(_total(v)),
             f"{_total(v) / ti:.1%}"]
            for i, (k, v) in enumerate(srcs[:15], 1)
        ]
        if len(srcs) > 15:
            rest = sum((_total(v) for _, v in srcs[15:]), ZERO)
            src_rows.append(["", f"{len(srcs)-15} smaller sources", "-",
                              inr(rest), f"{rest / ti:.1%}"])
        story.append(_make_table(
            ["#", "Source (note)", "Category", "Amount", "Share"],
            src_rows, [.07, .43, .22, .16, .12], (3, 4),
        ))

        story += _sub("Income by category")
        story.append(_make_table(
            ["Category", "Count", "Amount", "Share"],
            [[k, len(v), inr(_total(v)), f"{_total(v)/ti:.1%}"]
             for k, v in _ranked(icat)],
            [.46, .14, .24, .16], (1, 2, 3),
        ))

        if len(days) > 1:
            story.append(KeepTogether(
                _sub("Daily income trend") + [
                    _bar_chart(
                        [f"{d:%d %b}" for d in days],
                        [("Income", [_total(dI.get(d, [])) for d in days], GREEN)],
                    )
                ]
            ))

        story += _sub("Income by month")
        story.append(_make_table(
            ["Month", "Count", "Income"],
            [[l, len(mI.get(m, [])), inr(_total(mI.get(m, [])))]
             for l, m in zip(mlab, months)],
            [.5, .2, .3], (1, 2),
        ))
    else:
        story.append(_P("No income records in the selected range.", BODY_S))

    # ══════════════════════════════════════════════════════════════════════════
    # 3. Expense Analysis
    # ══════════════════════════════════════════════════════════════════════════
    story += [PageBreak()] + _section_title("Expense Analysis")
    story.append(_cards([
        ("Total expenses",   inr(te),   "",  RED),
        ("Transactions",     str(len(exp)), "", INK),
        ("Average expense",  avg(exp),  "",  INK),
    ], 3))

    if exp:
        cats = [(k, _total(v)) for k, v in _ranked(ecat)]
        lead = [k for k, v in cats if v == cats[0][1]]

        story.append(KeepTogether(
            _sub("Expense distribution (donut chart)") + [_donut(cats, te)]
        ))
        story.append(_P(
            f"Highest spending: {', '.join(lead)} at {inr(cats[0][1])} "
            f"({cats[0][1]/te:.1%} of expenses).",
            BODY_S,
        ))

        # Horizontal bar chart
        show = cats[:12][::-1]
        fig, ax = _axes(max(120, 24 * min(len(cats), 12) + 30))
        ax.grid(False)
        b = ax.barh(range(len(show)), [float(v) for _, v in show],
                    color=NAVY, height=0.55)
        ax.set_yticks(range(len(show)), [k[:22] for k, _ in show])
        ax.bar_label(b, [inr(v) for _, v in show], padding=4, fontsize=8)
        ax.set_xticks([])
        ax.spines["bottom"].set_visible(False)
        ax.margins(x=0.14)
        story.append(KeepTogether(
            _sub("Spending by category" + (" (top 12)" if len(cats) > 12 else "")) + [
                _fig_to_image(fig, CW_PDF, max(120, 24 * len(show) + 30))
            ]
        ))

        if len(days) > 1:
            story.append(KeepTogether(
                _sub("Daily spending trend") + [
                    _bar_chart(
                        [f"{d:%d %b}" for d in days],
                        [("Expenses", [_total(dE.get(d, [])) for d in days], RED)],
                    )
                ]
            ))

    else:
        story.append(_P("No expense records in the selected range.", BODY_S))

    # ══════════════════════════════════════════════════════════════════════════
    # 4. Category-wise Analysis
    # ══════════════════════════════════════════════════════════════════════════
    story += [PageBreak()] + _section_title("Category-wise Analysis")

    all_cats = list(dict.fromkeys(r["Category"] for r in inc + exp))
    flow     = {k: (_total(icat.get(k, [])), _total(ecat.get(k, [])))
                for k in all_cats}
    cat_rows = [
        [i, k, inr(a), inr(b), inr(a - b),
         f"{b / te:.1%}" if te and b else "—"]
        for i, (k, (a, b)) in enumerate(
            sorted(flow.items(), key=lambda kv: -(kv[1][0] + kv[1][1])), 1
        )
    ]
    story.append(_make_table(
        ["Rank", "Category", "Income", "Expenses", "Net", "% of expenses"],
        cat_rows, [.09, .29, .15, .15, .15, .17], (2, 3, 4, 5),
    ))
    story += [
        Spacer(1, 4),
        _P("Ranked by total money moved (income + expenses) through each category.", BODY_S),
    ]

    # ══════════════════════════════════════════════════════════════════════════
    # 5. Complete Transaction History
    # ══════════════════════════════════════════════════════════════════════════
    story += [PageBreak()] + _section_title("Complete Transaction History")

    hist_rows = []
    for r in rows:
        color = GREEN if r["kind"] == "income" else RED if r["kind"] == "expense" else MUTED
        sign  = "+" if r["kind"] == "income" else "-" if r["kind"] == "expense" else ""
        hist_rows.append([
            r["Date"],
            r["Timestamp"],
            _P(r["Type"],       CELL_S,  color),
            r["Category"],
            _P(sign + inr(r["amt"]), CELLR_S, color),
            (r["Note"] or "—")[:80],
        ])
    story.append(_make_table(
        ["Date", "Time", "Type", "Category", "Amount", "Note"],
        hist_rows,
        [.138, .138, .10, .14, .12, .364],
        (4,),
    ))
    story += [
        Spacer(1, 4),
        _P("Original row order preserved. Green + = income, Red − = expense.", BODY_S),
    ]
    if oth:
        story.append(_P(
            f"{len(oth)} record(s) have an unrecognised type and appear here but are "
            f"excluded from income and expense totals.",
            _sty("oths", 9, "Regular", MUTED),
        ))

    # ── Page callbacks (cover + body) ─────────────────────────────────────────
    def _cover_page(canvas, doc):
        canvas.saveState()
        canvas.setFillColor(HexColor(NAVY))
        canvas.rect(0, 0, W_PAGE, H_PAGE, fill=1, stroke=0)

        canvas.setFillColor(HexColor(GOLD))
        canvas.rect(MARGIN_L, H_PAGE - 190, 46, 4, fill=1, stroke=0)

        canvas.setFillColor(white)
        canvas.setFont(_font("Bold"), 34)
        canvas.drawString(MARGIN_L, H_PAGE - 250, "PERSONAL")
        canvas.drawString(MARGIN_L, H_PAGE - 292, "FINANCIAL REPORT")

        canvas.setFont(_font("Regular"), 12.5)
        canvas.setFillColor(HexColor("#B8C0D4"))
        canvas.drawString(MARGIN_L, H_PAGE - 325,
                          "Comprehensive Transaction & Spending Analysis")

        y = 300
        for label, value in [
            ("ACCOUNT",          ACCOUNT_NAME),
            ("REPORTING PERIOD", period),
            ("TRANSACTIONS",     f"{len(rows)} valid"),
            ("GENERATED",        made),
        ]:
            canvas.setFont(_font("Medium"), 8)
            canvas.setFillColor(HexColor(GOLD))
            canvas.drawString(MARGIN_L, y, label)

            # Truncate value if too wide
            v = value
            while pdfmetrics.stringWidth(v, _font("Regular"), 11) > W_PAGE - 250:
                v = v[:-2] + "…"
            canvas.setFont(_font("Regular"), 11)
            canvas.setFillColor(white)
            canvas.drawString(210, y, v)

            canvas.setStrokeColor(HexColor("#27324A"))
            canvas.line(MARGIN_L, y - 14, W_PAGE - MARGIN_L, y - 14)
            y -= 40
        canvas.restoreState()

    def _body_page(canvas, doc):
        canvas.saveState()
        canvas.setFont(_font("Medium"), 8)
        canvas.setFillColor(HexColor(NAVY))
        canvas.drawString(MARGIN_L, H_PAGE - 30, "PERSONAL FINANCIAL REPORT")
        canvas.setFont(_font("Regular"), 8)
        canvas.setFillColor(HexColor(MUTED))
        canvas.drawRightString(W_PAGE - MARGIN_L, H_PAGE - 30, period)
        canvas.setStrokeColor(HexColor(LINE))
        canvas.line(MARGIN_L, H_PAGE - 38, W_PAGE - MARGIN_L, H_PAGE - 38)
        canvas.line(MARGIN_L, 38,           W_PAGE - MARGIN_L, 38)
        canvas.drawString(MARGIN_L,         25, "Amounts in Indian Rupees (INR)")
        canvas.drawRightString(W_PAGE - MARGIN_L, 25, f"Page {doc.page}")
        canvas.restoreState()

    # ── Build document ────────────────────────────────────────────────────────
    buf = io.BytesIO()
    doc = BaseDocTemplate(
        buf, pagesize=A4,
        title=f"Personal Financial Report, {period}",
        author=ACCOUNT_NAME,
    )
    doc.addPageTemplates([
        PageTemplate("cover", [Frame(0, 0, W_PAGE, H_PAGE)],           onPage=_cover_page),
        PageTemplate("body",  [Frame(MARGIN_L, 46, CW_PDF, H_PAGE - 92,
                                     0, 0, 0, 0)],                     onPage=_body_page),
    ])
    doc.build(story)
    return buf.getvalue()

# ─────────────────────────────────────────────────────────────────────────────
# Telegram conversation handlers  (unchanged from previous version)
# ─────────────────────────────────────────────────────────────────────────────

async def export_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = str(update.effective_user.id)
    if not is_authenticated(user_id):
        await update.message.reply_text("🔐 Please /start and log in first.")
        return ConversationHandler.END
    context.user_data.pop("export", None)
    await update.message.reply_text(
        "📊 *Export Transactions as PDF*\n\nWhich transactions would you like to export?",
        parse_mode="Markdown",
        reply_markup=_type_keyboard(),
    )
    return SELECT_TYPE


async def select_type_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user_id = str(query.from_user.id)
    if not is_authenticated(user_id):
        await query.edit_message_text("🔐 Session expired. Please /export again.")
        return ConversationHandler.END
    data = query.data.replace("exp_type:", "")
    if data == "cancel":
        await query.edit_message_text("❌ Export cancelled.")
        return ConversationHandler.END
    context.user_data["export"] = {"txn_type": data}
    type_label = {"all": "All Transactions", "income": "Income Only",
                  "expense": "Expenses Only"}.get(data, data)
    await query.edit_message_text(
        f"✅ Type: *{type_label}*\n\n📅 Select the date range for your financial report.",
        parse_mode="Markdown",
        reply_markup=_range_keyboard(),
    )
    return SELECT_RANGE


async def select_range_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user_id = str(query.from_user.id)
    if not is_authenticated(user_id):
        await query.edit_message_text("🔐 Session expired. Please /export again.")
        return ConversationHandler.END
    data = query.data.replace("exp_range:", "")
    exp  = context.user_data.get("export", {})
    if data == "cancel":
        await query.edit_message_text("❌ Export cancelled.")
        context.user_data.pop("export", None)
        return ConversationHandler.END
    if data == "back":
        await query.edit_message_text(
            "📊 Which transactions would you like to export?",
            reply_markup=_type_keyboard(),
        )
        return SELECT_TYPE
    if data == "custom":
        await query.edit_message_text(
            "✏️ *Custom Date Range*\n\nEnter the *start date* in `DD-MM-YYYY` format:",
            parse_mode="Markdown",
        )
        exp["range_key"] = "custom"
        context.user_data["export"] = exp
        return ENTER_START_DATE
    start, end = _date_range_for(data)
    exp.update(range_key=data, start_date=start, end_date=end)
    context.user_data["export"] = exp
    await _show_confirmation(query, exp, edit=True)
    return ENTER_PASSWORD


async def enter_start_date(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = str(update.effective_user.id)
    if not is_authenticated(user_id):
        await update.message.reply_text("🔐 Session expired. Please /export again.")
        return ConversationHandler.END
    text = update.message.text.strip()
    try:
        start = datetime.strptime(text, "%d-%m-%Y").date()
    except ValueError:
        await update.message.reply_text(
            "❌ Invalid format. Please use `DD-MM-YYYY` e.g. `01-12-2026`:",
            parse_mode="Markdown",
        )
        return ENTER_START_DATE
    context.user_data["export"]["start_date"] = start
    await update.message.reply_text(
        f"✅ Start date: *{text}*\n\nNow enter the *end date* in `DD-MM-YYYY` format:",
        parse_mode="Markdown",
    )
    return ENTER_END_DATE


async def enter_end_date(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = str(update.effective_user.id)
    if not is_authenticated(user_id):
        await update.message.reply_text("🔐 Session expired. Please /export again.")
        return ConversationHandler.END
    text  = update.message.text.strip()
    try:
        end = datetime.strptime(text, "%d-%m-%Y").date()
    except ValueError:
        await update.message.reply_text(
            "❌ Invalid format. Please use `DD-MM-YYYY` e.g. `14-12-2026`:",
            parse_mode="Markdown",
        )
        return ENTER_END_DATE
    exp   = context.user_data.get("export", {})
    start = exp.get("start_date")
    if start and end < start:
        await update.message.reply_text(
            f"❌ End date cannot be before start date ({start.strftime('%d-%m-%Y')}).\n"
            "Please enter a valid end date:",
        )
        return ENTER_END_DATE
    exp["end_date"] = end
    context.user_data["export"] = exp
    await _show_confirmation(update, exp, edit=False)
    return ENTER_PASSWORD


async def _show_confirmation(target, exp: dict, edit: bool):
    txn_type  = exp.get("txn_type", "all")
    range_key = exp.get("range_key", "all")
    start     = exp.get("start_date")
    end       = exp.get("end_date")
    rl        = _range_label(range_key, start, end)
    type_lbl  = {"all": "All Transactions", "income": "Income Only",
                 "expense": "Expenses Only"}.get(txn_type, txn_type)
    text = (
        f"📋 *EXPORT SUMMARY*\n"
        f"{'─' * 30}\n"
        f"📊 *Type:* {type_lbl}\n"
        f"📅 *Range:* {rl}\n"
        f"{'─' * 30}\n\n"
        f"Report sections:\n"
        f"• Executive Financial Summary\n"
        f"• Income Analysis\n"
        f"• Expense Analysis\n"
        f"• Category-wise Analysis\n"
        f"• Complete Transaction History\n\n"
        f"🔐 Enter your *export password* to generate the PDF:\n"
        f"_(Your message will be deleted immediately)_"
    )
    if edit:
        await target.edit_message_text(text, parse_mode="Markdown")
    else:
        await target.message.reply_text(text, parse_mode="Markdown")


async def enter_password(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = str(update.effective_user.id)
    if not is_authenticated(user_id):
        await update.message.reply_text("🔐 Session expired. Please /export again.")
        return ConversationHandler.END

    try:
        await update.message.delete()
    except Exception:
        pass

    allowed, msg = _check_rate_limit(user_id)
    if not allowed:
        await update.effective_chat.send_message(f"⏳ {msg}")
        context.user_data.pop("export", None)
        return ConversationHandler.END

    entered = update.message.text.strip()
    if not _verify_export_password(entered):
        _record_failure(user_id)
        fails, _ = _rate.get(user_id, (0, None))
        remaining = MAX_ATTEMPTS - fails
        if remaining <= 0:
            await update.effective_chat.send_message(
                f"🔒 Too many failed attempts. Locked for {LOCKOUT_MINS} minutes."
            )
            context.user_data.pop("export", None)
            return ConversationHandler.END
        await update.effective_chat.send_message(
            f"❌ Wrong password. {remaining} attempt(s) remaining.\n"
            "Please re-enter your export password:"
        )
        return ENTER_PASSWORD

    _clear_rate(user_id)
    exp = context.user_data.get("export", {})

    processing_msg = await update.effective_chat.send_message(
        "⏳ Fetching transactions and generating your PDF report…"
    )

    try:
        all_rows = await asyncio.to_thread(get_all_transactions)

        txn_type  = exp.get("txn_type", "all")
        start     = exp.get("start_date")
        end       = exp.get("end_date")
        range_key = exp.get("range_key", "all")
        rl        = _range_label(range_key, start, end)

        filtered = _filter_transactions(all_rows, txn_type, start, end)

        if not filtered:
            await processing_msg.edit_text(
                "⚠️ No transactions found for the selected filters.\n"
                "Try a different date range or transaction type."
            )
            context.user_data.pop("export", None)
            return ConversationHandler.END

        pdf_bytes = await asyncio.to_thread(generate_pdf, filtered, txn_type, rl)

        # Quick summary stats for caption (re-parse valid rows)
        valid, bad = _parse_rows(filtered)
        total_inc  = float(_total([r for r in valid if r["kind"] == "income"]))
        total_exp  = float(_total([r for r in valid if r["kind"] == "expense"]))

        now_str = datetime.now(_IST).strftime("%b_%Y")
        fname   = f"Finance_Report_{now_str}.pdf"

        caption = (
            f"✅ Your financial report is ready!\n\n"
            f"📄 {fname}\n"
            f"📊 Valid transactions: {len(valid)}"
            + (f"  ({len(bad)} skipped)" if bad else "") + "\n"
            f"💰 Income: {inr(total_inc)}\n"
            f"💸 Expenses: {inr(total_exp)}\n"
            f"💳 Net: {inr(total_inc - total_exp)}"
        )

        await processing_msg.delete()
        await update.effective_chat.send_document(
            document=io.BytesIO(pdf_bytes),
            filename=fname,
            caption=caption,
        )

    except Exception as exc:
        logger.error(f"Export error: {exc}", exc_info=True)
        try:
            await processing_msg.edit_text(
                f"⚠️ Could not generate report: {type(exc).__name__}. Please try again."
            )
        except Exception:
            pass

    context.user_data.pop("export", None)
    return ConversationHandler.END


async def export_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.pop("export", None)
    if update.message:
        await update.message.reply_text("❌ Export cancelled.")
    return ConversationHandler.END


def build_export_conv() -> ConversationHandler:
    return ConversationHandler(
        entry_points=[CommandHandler("export", export_start)],
        states={
            SELECT_TYPE:      [CallbackQueryHandler(select_type_callback,  pattern="^exp_type:")],
            SELECT_RANGE:     [CallbackQueryHandler(select_range_callback, pattern="^exp_range:")],
            ENTER_START_DATE: [MessageHandler(filters.TEXT & ~filters.COMMAND, enter_start_date)],
            ENTER_END_DATE:   [MessageHandler(filters.TEXT & ~filters.COMMAND, enter_end_date)],
            ENTER_PASSWORD:   [MessageHandler(filters.TEXT & ~filters.COMMAND, enter_password)],
        },
        fallbacks=[
            CommandHandler("cancel", export_cancel),
            CommandHandler("export", export_start),
        ],
        per_message=False,
    )
