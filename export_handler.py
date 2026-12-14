"""
Export handler — /export command
Generates a professional PDF financial statement from Google Sheets data.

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
  - Falls back to BOT_PASSWORD (plaintext or SHA-256) if EXPORT_PASSWORD_HASH
    is not set, so the feature works out of the box.
  - Password messages are deleted immediately after reading.
  - Max 5 wrong attempts, then 10-minute cooldown.
  - Only authenticated users (passed the main bot auth) can start an export.
  - Callback queries are validated to ensure they belong to the initiating user.
  - No financial data is shown before password is verified.
"""

import os
import io
import logging
import hashlib
import tempfile
import asyncio
from datetime import datetime, timezone, timedelta, date
from calendar import month_name
from collections import defaultdict
from typing import Optional

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    ContextTypes,
    ConversationHandler,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    filters,
)

from sheets_handler import get_all_transactions
from auth import is_authenticated

logger = logging.getLogger(__name__)

_IST = timezone(timedelta(hours=5, minutes=30))

# ─────────────────────────────────────────────────────────────────────────────
# Conversation states
# ─────────────────────────────────────────────────────────────────────────────

(
    SELECT_TYPE,
    SELECT_RANGE,
    ENTER_START_DATE,
    ENTER_END_DATE,
    ENTER_PASSWORD,
) = range(10, 15)   # start at 10 to avoid colliding with WAITING_PASSWORD = 1

# ─────────────────────────────────────────────────────────────────────────────
# Rate limiting: { user_id: (fail_count, lockout_until) }
# ─────────────────────────────────────────────────────────────────────────────

_rate: dict[str, tuple[int, Optional[datetime]]] = {}
MAX_ATTEMPTS   = 5
LOCKOUT_MINS   = 10

# ─────────────────────────────────────────────────────────────────────────────
# Password verification
# ─────────────────────────────────────────────────────────────────────────────

def _verify_export_password(entered: str) -> bool:
    """
    Verify against EXPORT_PASSWORD_HASH (bcrypt) if set,
    otherwise fall back to BOT_PASSWORD (plaintext or SHA-256).
    Never logs the entered value.
    """
    # Primary: bcrypt hash in EXPORT_PASSWORD_HASH
    stored_hash = os.getenv("EXPORT_PASSWORD_HASH", "").strip()
    if stored_hash:
        try:
            import bcrypt
            return bcrypt.checkpw(entered.encode(), stored_hash.encode())
        except Exception as exc:
            logger.error(f"bcrypt verification error: {exc}")
            return False

    # Fallback: reuse BOT_PASSWORD (same logic as auth.py)
    stored = os.getenv("BOT_PASSWORD", "")
    if not stored:
        logger.warning("No export password configured — rejecting all attempts.")
        return False
    if entered == stored:
        return True
    if hashlib.sha256(entered.encode()).hexdigest() == stored:
        return True
    return False


def _check_rate_limit(user_id: str) -> tuple[bool, str]:
    """
    Returns (allowed, message).
    allowed=True  → user may attempt a password.
    allowed=False → user is locked out; message explains when to retry.
    """
    now = datetime.now(_IST)
    fails, lockout_until = _rate.get(user_id, (0, None))
    if lockout_until and now < lockout_until:
        remaining = int((lockout_until - now).total_seconds() / 60) + 1
        return False, f"Too many failed attempts. Try again in {remaining} minute(s)."
    return True, ""


def _record_failure(user_id: str):
    now  = datetime.now(_IST)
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
# Date range calculation
# ─────────────────────────────────────────────────────────────────────────────

def _date_range_for(key: str) -> tuple[Optional[date], Optional[date]]:
    """Return (start_date, end_date) for a preset key. None means unbounded."""
    today = datetime.now(_IST).date()
    if key == "all":
        return None, None
    if key == "this_month":
        return today.replace(day=1), today
    if key == "last_month":
        first_this = today.replace(day=1)
        last_last  = first_this - timedelta(days=1)
        return last_last.replace(day=1), last_last
    if key == "this_year":
        return today.replace(month=1, day=1), today
    if key == "last_year":
        y = today.year - 1
        return date(y, 1, 1), date(y, 12, 31)
    return None, None


def _range_label(key: str, start: Optional[date], end: Optional[date]) -> str:
    if key == "all":
        return "All Time"
    if key == "custom":
        return f"{start.strftime('%d-%m-%Y')} to {end.strftime('%d-%m-%Y')}"
    labels = {
        "this_month": "This Month",
        "last_month": "Last Month",
        "this_year":  "This Year",
        "last_year":  "Last Year",
    }
    base = labels.get(key, key)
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
    """Filter rows by type and date range. Preserves original order."""
    result = []
    for row in rows:
        # Type filter
        t = str(row.get("Type", row.get("type", ""))).strip().lower()
        if txn_type == "income"  and t != "income":
            continue
        if txn_type == "expense" and t not in ("expense", "expenses"):
            continue

        # Date filter
        if start or end:
            raw_date = str(row.get("Date", row.get("date", ""))).strip()
            try:
                row_date = datetime.strptime(raw_date, "%d-%m-%Y").date()
            except ValueError:
                continue   # skip rows with unparseable dates when filtering
            if start and row_date < start:
                continue
            if end   and row_date > end:
                continue

        result.append(row)
    return result


def _safe_amount(row: dict) -> float:
    raw = row.get("Amount", row.get("amount", "0"))
    try:
        return float(str(raw).replace(",", "").strip())
    except (ValueError, TypeError):
        return 0.0

# ─────────────────────────────────────────────────────────────────────────────
# PDF generation
# ─────────────────────────────────────────────────────────────────────────────

def generate_pdf(
    rows: list[dict],
    txn_type: str,
    range_label: str,
) -> bytes:
    """Generate a professional PDF and return it as bytes."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import cm
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.platypus import (
        SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle,
        HRFlowable, PageBreak, KeepTogether,
    )
    from reportlab.graphics.shapes import Drawing, Rect, String
    from reportlab.graphics.charts.piecharts import Pie
    from reportlab.graphics.charts.barcharts import VerticalBarChart
    from reportlab.graphics import renderPDF

    buf      = io.BytesIO()
    PAGE_W, PAGE_H = A4
    MARGIN   = 2 * cm

    # ── Colour palette ────────────────────────────────────────────────────────
    COL_DARK   = colors.HexColor("#1A237E")   # dark navy
    COL_BLUE   = colors.HexColor("#283593")
    COL_ACCENT = colors.HexColor("#1565C0")
    COL_GREEN  = colors.HexColor("#2E7D32")
    COL_RED    = colors.HexColor("#C62828")
    COL_LIGHT  = colors.HexColor("#E8EAF6")
    COL_ROW1   = colors.HexColor("#FFFFFF")
    COL_ROW2   = colors.HexColor("#EEF2FF")
    COL_BORDER = colors.HexColor("#9FA8DA")
    COL_GRAY   = colors.HexColor("#546E7A")
    COL_HEAD   = colors.HexColor("#E3F2FD")

    styles = getSampleStyleSheet()
    base_font = "Helvetica"

    def _style(name, font=None, **kw):
        return ParagraphStyle(name, fontName=font or base_font, **kw)

    s_title   = _style("Title",   fontSize=22, textColor=COL_DARK,   leading=28, spaceAfter=4)
    s_sub     = _style("Sub",     fontSize=13, textColor=COL_BLUE,   leading=18, spaceAfter=2)
    s_body    = _style("Body",    fontSize=10, textColor=colors.black, leading=14)
    s_small   = _style("Small",   fontSize=8,  textColor=COL_GRAY,   leading=11)
    s_section = _style("Section", font="Helvetica-Bold", fontSize=13, textColor=COL_DARK,
                        leading=18, spaceBefore=12, spaceAfter=6)
    s_cell    = _style("Cell",    fontSize=9,  textColor=colors.black, leading=12)
    s_cell_r  = _style("CellR",   fontSize=9,  textColor=colors.black, leading=12,
                        alignment=2)
    s_hdr     = _style("Hdr",     font="Helvetica-Bold", fontSize=9, textColor=COL_DARK,
                        leading=12, alignment=1)

    # ── Aggregates ────────────────────────────────────────────────────────────
    total_income  = 0.0
    total_expense = 0.0
    by_category:  dict[str, float] = defaultdict(float)
    by_month:     dict[str, dict]  = defaultdict(lambda: {"income": 0.0, "expense": 0.0})

    for row in rows:
        amt = _safe_amount(row)
        t   = str(row.get("Type", row.get("type", ""))).strip().lower()
        cat = str(row.get("Category", row.get("category", "Other"))).strip() or "Other"
        raw_date = str(row.get("Date", row.get("date", ""))).strip()

        if t == "income":
            total_income += amt
        else:
            total_expense += amt
            by_category[cat] += amt

        try:
            d       = datetime.strptime(raw_date, "%d-%m-%Y")
            mkey    = d.strftime("%b %Y")
            by_month[mkey]["income"  if t == "income" else "expense"] += amt
        except ValueError:
            pass

    net_balance  = total_income - total_expense
    gen_time     = datetime.now(_IST).strftime("%d %B %Y, %I:%M %p IST")
    type_label   = {"all": "All Transactions", "income": "Income Only",
                    "expense": "Expenses Only"}.get(txn_type, "All Transactions")

    # ── Page numbering ────────────────────────────────────────────────────────
    _page_state = {"n": 0}

    def _on_page(canvas, doc):
        _page_state["n"] += 1
        canvas.saveState()
        canvas.setFont(base_font, 8)
        canvas.setFillColor(COL_GRAY)
        canvas.drawString(MARGIN, 1.2 * cm,
                          f"Finance Assistant  •  Generated {gen_time}  •  Page {_page_state['n']}")
        canvas.restoreState()

    doc = SimpleDocTemplate(
        buf, pagesize=A4,
        leftMargin=MARGIN, rightMargin=MARGIN,
        topMargin=2.5 * cm, bottomMargin=2 * cm,
        onLaterPages=_on_page, onFirstPage=_on_page,
    )

    story = []
    W = PAGE_W - 2 * MARGIN   # usable width

    # ══════════════════════════════════════════════════════════════════════════
    # PAGE 1 — Cover & Financial Overview
    # ══════════════════════════════════════════════════════════════════════════

    story.append(Spacer(1, 0.5 * cm))
    story.append(Paragraph("FINANCE ASSISTANT", s_title))
    story.append(Paragraph("Personal Financial Statement", s_sub))
    story.append(HRFlowable(width=W, thickness=2, color=COL_ACCENT, spaceAfter=10))
    story.append(Spacer(1, 0.3 * cm))

    # Meta info table
    meta_data = [
        ["Report Generated:", gen_time],
        ["Transaction Type:", type_label],
        ["Date Range:",       range_label],
        ["Total Records:",    str(len(rows))],
    ]
    meta_tbl = Table(meta_data, colWidths=[4 * cm, W - 4 * cm])
    meta_tbl.setStyle(TableStyle([
        ("FONTNAME",  (0, 0), (0, -1), "Helvetica-Bold"),
        ("FONTNAME",  (1, 0), (1, -1), base_font),
        ("FONTSIZE",  (0, 0), (-1, -1), 10),
        ("TEXTCOLOR", (0, 0), (0, -1), COL_DARK),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING",    (0, 0), (-1, -1), 5),
    ]))
    story.append(meta_tbl)
    story.append(Spacer(1, 0.6 * cm))

    # Summary cards (2×2 grid)
    def _card(label, value, color):
        inner = Table(
            [[Paragraph(label, _style("cl", font="Helvetica-Bold", fontSize=9,
                                       textColor=colors.white, leading=12)),
              Paragraph(value, _style("cv", font="Helvetica-Bold", fontSize=14,
                                       textColor=colors.white, leading=18, alignment=2))]],
            colWidths=[(W / 2 - 0.5 * cm) * 0.5, (W / 2 - 0.5 * cm) * 0.5],
        )
        inner.setStyle(TableStyle([
            ("BACKGROUND",    (0, 0), (-1, -1), color),
            ("ROUNDEDCORNERS", [6]),
            ("TOPPADDING",    (0, 0), (-1, -1), 10),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
            ("LEFTPADDING",   (0, 0), (-1, -1), 10),
            ("RIGHTPADDING",  (0, 0), (-1, -1), 10),
        ]))
        return inner

    bal_color = COL_GREEN if net_balance >= 0 else COL_RED
    card_row1 = [
        _card("💰 Total Income",    f"₹{total_income:,.2f}",  COL_GREEN),
        _card("💸 Total Expenses",  f"₹{total_expense:,.2f}", COL_RED),
    ]
    card_row2 = [
        _card("📊 Net Balance",     f"₹{net_balance:,.2f}",   bal_color),
        _card("🔢 Transactions",    str(len(rows)),             COL_ACCENT),
    ]
    card_tbl = Table(
        [card_row1, ["", ""], card_row2],
        colWidths=[W / 2 - 0.25 * cm, W / 2 - 0.25 * cm],
    )
    card_tbl.setStyle(TableStyle([
        ("ALIGN",      (0, 0), (-1, -1), "CENTER"),
        ("VALIGN",     (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 1), (-1, 1),  4),
    ]))
    story.append(card_tbl)

    # ══════════════════════════════════════════════════════════════════════════
    # PAGE 2 — Combined Analysis (Expense + Monthly on one page)
    # ══════════════════════════════════════════════════════════════════════════

    story.append(PageBreak())
    story.append(Paragraph("Financial Analysis", s_section))
    story.append(HRFlowable(width=W, thickness=1, color=COL_BORDER, spaceAfter=6))

    # ── Expense Analysis (left: compact table, right: pie chart) ──────────────
    if by_category:
        sorted_cats = sorted(by_category.items(), key=lambda x: x[1], reverse=True)
        top_cat, top_amt = sorted_cats[0]

        pie_colors = [
            colors.HexColor(h) for h in [
                "#1565C0","#C62828","#2E7D32","#F57F17","#6A1B9A",
                "#00695C","#4E342E","#37474F","#AD1457","#0277BD",
            ]
        ]

        # Compact category table (top 7 rows max to save space)
        cat_hdr = [
            Paragraph("Category", s_hdr),
            Paragraph("₹ Amount", s_hdr),
            Paragraph("%", s_hdr),
        ]
        cat_rows = [cat_hdr]
        for cat, amt in sorted_cats[:7]:
            pct = (amt / total_expense * 100) if total_expense else 0
            cat_rows.append([
                Paragraph(cat[:18], s_cell),
                Paragraph(f"₹{amt:,.0f}", s_cell_r),
                Paragraph(f"{pct:.0f}%", s_cell_r),
            ])
        cat_rows.append([
            Paragraph("Total", _style("tot2", font="Helvetica-Bold", fontSize=8, leading=11)),
            Paragraph(f"₹{total_expense:,.0f}",
                      _style("totR2", font="Helvetica-Bold", fontSize=8, leading=11, alignment=2)),
            Paragraph("100%",
                      _style("totP2", font="Helvetica-Bold", fontSize=8, leading=11, alignment=2)),
        ])
        col_left = W * 0.42
        cat_tbl = Table(cat_rows, colWidths=[col_left * 0.52, col_left * 0.28, col_left * 0.20])
        cat_tbl.setStyle(TableStyle([
            ("BACKGROUND",    (0, 0), (-1, 0),  COL_LIGHT),
            ("BACKGROUND",    (0, -1),(-1, -1), COL_LIGHT),
            ("ROWBACKGROUNDS",(0, 1), (-1, -2), [COL_ROW1, COL_ROW2]),
            ("GRID",          (0, 0), (-1, -1), 0.4, COL_BORDER),
            ("ALIGN",         (1, 0), (-1, -1), "RIGHT"),
            ("TOPPADDING",    (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ("LEFTPADDING",   (0, 0), (-1, -1), 5),
            ("RIGHTPADDING",  (0, 0), (-1, -1), 5),
            ("FONTSIZE",      (0, 0), (-1, -1), 8),
        ]))

        # Pie chart (compact)
        pie_col_w = W - col_left - 0.4 * cm
        pie_h     = 5.5 * cm
        d_pie = Drawing(pie_col_w, pie_h)
        pie = Pie()
        pie.x      = 0.3 * cm
        pie.y      = 0.3 * cm
        pie.width  = 4.2 * cm
        pie.height = 4.2 * cm
        pie.data   = [amt for _, amt in sorted_cats[:8]]
        pie.labels = [
            f"{cat[:10]} {(amt/total_expense*100):.0f}%"
            for cat, amt in sorted_cats[:8]
        ]
        pie.simpleLabels  = False
        pie.sideLabels    = True
        pie.sideLabelsOffset = 0.04
        for i, c in enumerate(pie_colors[:len(pie.data)]):
            pie.slices[i].fillColor    = c
            pie.slices[i].labelRadius  = 1.25
            pie.slices[i].fontSize     = 6
        d_pie.add(pie)

        # Side-by-side: table | pie
        analysis_top = Table(
            [[cat_tbl, d_pie]],
            colWidths=[col_left, pie_col_w + 0.4 * cm],
        )
        analysis_top.setStyle(TableStyle([
            ("VALIGN",       (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING",  (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ("TOPPADDING",   (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING",(0, 0), (-1, -1), 0),
        ]))

        story.append(Paragraph("Expense Breakdown", _style("ea", font="Helvetica-Bold",
                                fontSize=10, textColor=COL_DARK, leading=14, spaceAfter=4)))
        story.append(analysis_top)
        story.append(Paragraph(
            f"Top category: {top_cat} — ₹{top_amt:,.0f}",
            _style("tc", fontSize=8, textColor=COL_GRAY, leading=11, spaceAfter=6)))
    else:
        story.append(Paragraph("No expense data for this selection.", s_small))

    story.append(Spacer(1, 0.3 * cm))
    story.append(HRFlowable(width=W, thickness=0.5, color=COL_BORDER, spaceAfter=6))

    # ── Monthly Analysis (compact table + bar chart side by side) ─────────────
    story.append(Paragraph("Monthly Breakdown", _style("ma", font="Helvetica-Bold",
                            fontSize=10, textColor=COL_DARK, leading=14, spaceAfter=4)))

    if by_month:
        def _month_key(m):
            try:
                return datetime.strptime(m, "%b %Y")
            except ValueError:
                return datetime.min

        sorted_months = sorted(by_month.keys(), key=_month_key)

        # Compact monthly table (last 8 months max)
        display_months = sorted_months[-8:]
        m_hdr = [
            Paragraph("Month",  s_hdr),
            Paragraph("Inc ₹",  s_hdr),
            Paragraph("Exp ₹",  s_hdr),
            Paragraph("Net ₹",  s_hdr),
        ]
        m_rows = [m_hdr]
        for mkey in display_months:
            inc = by_month[mkey]["income"]
            exp = by_month[mkey]["expense"]
            net = inc - exp
            net_col = COL_GREEN if net >= 0 else COL_RED
            m_rows.append([
                Paragraph(mkey, s_cell),
                Paragraph(f"₹{inc:,.0f}", s_cell_r),
                Paragraph(f"₹{exp:,.0f}", s_cell_r),
                Paragraph(f"₹{net:,.0f}",
                          _style(f"mn{mkey}", fontSize=8, leading=11,
                                 alignment=2, textColor=net_col)),
            ])
        m_col_w = W * 0.44
        m_tbl = Table(m_rows, colWidths=[m_col_w*0.32, m_col_w*0.24,
                                          m_col_w*0.24, m_col_w*0.20])
        m_tbl.setStyle(TableStyle([
            ("BACKGROUND",    (0, 0), (-1, 0),  COL_LIGHT),
            ("ROWBACKGROUNDS",(0, 1), (-1, -1), [COL_ROW1, COL_ROW2]),
            ("GRID",          (0, 0), (-1, -1), 0.4, COL_BORDER),
            ("ALIGN",         (1, 0), (-1, -1), "RIGHT"),
            ("TOPPADDING",    (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ("LEFTPADDING",   (0, 0), (-1, -1), 5),
            ("RIGHTPADDING",  (0, 0), (-1, -1), 5),
            ("FONTSIZE",      (0, 0), (-1, -1), 8),
        ]))

        # Bar chart (compact, right side)
        bar_col_w = W - m_col_w - 0.4 * cm
        bar_h     = 4.5 * cm
        chart_months = sorted_months[-8:]
        inc_vals = [by_month[m]["income"]  for m in chart_months]
        exp_vals = [by_month[m]["expense"] for m in chart_months]

        d_bar = Drawing(bar_col_w, bar_h + 0.8 * cm)
        bc    = VerticalBarChart()
        bc.x, bc.y = 0.5 * cm, 0.8 * cm
        bc.width   = bar_col_w - 0.8 * cm
        bc.height  = bar_h - 0.5 * cm
        bc.data    = [inc_vals, exp_vals]
        bc.categoryAxis.categoryNames  = [m.split()[0] for m in chart_months]
        bc.categoryAxis.labels.angle   = 30 if len(chart_months) > 4 else 0
        bc.categoryAxis.labels.fontSize = 6
        bc.valueAxis.labels.fontSize    = 6
        bc.bars[0].fillColor = COL_GREEN
        bc.bars[1].fillColor = COL_RED
        bc.groupSpacing = 3
        bc.barSpacing   = 1
        d_bar.add(bc)

        monthly_row = Table(
            [[m_tbl, d_bar]],
            colWidths=[m_col_w, bar_col_w + 0.4 * cm],
        )
        monthly_row.setStyle(TableStyle([
            ("VALIGN",       (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING",  (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING",   (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING",(0, 0), (-1, -1), 0),
        ]))
        story.append(monthly_row)
        if len(sorted_months) == 1:
            story.append(Paragraph(
                "Only one month of data in the selected range.",
                _style("om", fontSize=8, textColor=COL_GRAY, leading=11)))
    else:
        story.append(Paragraph("No monthly data for this selection.", s_small))

    # ══════════════════════════════════════════════════════════════════════════
    # REMAINING PAGES — Transaction History
    # ══════════════════════════════════════════════════════════════════════════

    story.append(PageBreak())
    story.append(Paragraph("Complete Transaction History", s_section))
    story.append(HRFlowable(width=W, thickness=1, color=COL_BORDER, spaceAfter=8))
    story.append(Paragraph(
        f"Showing {len(rows)} transaction(s) · {type_label} · {range_label}", s_small))
    story.append(Spacer(1, 0.3 * cm))

    if rows:
        # Table header — columns: Date | Type | Category | Note | Amount
        txn_hdr = [
            Paragraph("Date",     s_hdr),
            Paragraph("Type",     s_hdr),
            Paragraph("Category", s_hdr),
            Paragraph("Note",     s_hdr),
            Paragraph("Amount",   s_hdr),
        ]
        col_w = [W * 0.14, W * 0.11, W * 0.20, W * 0.37, W * 0.18]
        txn_rows = [txn_hdr]

        for row in rows:
            amt  = _safe_amount(row)
            t    = str(row.get("Type", row.get("type", ""))).strip().lower()
            cat  = str(row.get("Category", row.get("category", ""))).strip() or "—"
            note = str(row.get("Note", row.get("note", ""))).strip() or "—"
            d    = str(row.get("Date", row.get("date", ""))).strip() or "—"
            amt_color = COL_GREEN if t == "income" else COL_RED
            type_disp = "Income" if t == "income" else "Expense"

            txn_rows.append([
                Paragraph(d,         s_cell),
                Paragraph(type_disp, _style(f"tt{d}", fontSize=9, leading=12,
                                             textColor=amt_color)),
                Paragraph(cat,       s_cell),
                Paragraph(note[:60] + ("…" if len(note) > 60 else ""), s_cell),
                Paragraph(f"₹{amt:,.2f}",
                          _style(f"ta{d}", fontSize=9, leading=12, alignment=2,
                                 textColor=amt_color)),
            ])

        txn_tbl = Table(txn_rows, colWidths=col_w, repeatRows=1)
        txn_tbl.setStyle(TableStyle([
            ("BACKGROUND",    (0, 0), (-1, 0),  COL_LIGHT),
            ("ROWBACKGROUNDS",(0, 1), (-1, -1), [COL_ROW1, COL_ROW2]),
            ("GRID",          (0, 0), (-1, -1), 0.4, COL_BORDER),
            ("ALIGN",         (4, 0), (4, -1),  "RIGHT"),
            ("TOPPADDING",    (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("LEFTPADDING",   (0, 0), (-1, -1), 6),
            ("RIGHTPADDING",  (0, 0), (-1, -1), 6),
            ("FONTSIZE",      (0, 0), (-1, -1), 9),
            ("VALIGN",        (0, 0), (-1, -1), "MIDDLE"),
        ]))
        story.append(txn_tbl)
    else:
        story.append(Paragraph("No transactions found for the selected filters.", s_body))

    doc.build(story)
    return buf.getvalue()

# ─────────────────────────────────────────────────────────────────────────────
# Conversation handlers
# ─────────────────────────────────────────────────────────────────────────────

async def export_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Entry point: /export"""
    user_id = str(update.effective_user.id)
    if not is_authenticated(user_id):
        await update.message.reply_text("🔐 Please /start and log in first.")
        return ConversationHandler.END

    # Clear any leftover state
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

    # Validate the callback belongs to the user who started the export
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

    # Preset range
    start, end = _date_range_for(data)
    exp["range_key"]  = data
    exp["start_date"] = start
    exp["end_date"]   = end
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
            "❌ Invalid date format. Please use `DD-MM-YYYY` (e.g. `01-12-2026`):",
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

    text = update.message.text.strip()
    try:
        end = datetime.strptime(text, "%d-%m-%Y").date()
    except ValueError:
        await update.message.reply_text(
            "❌ Invalid date format. Please use `DD-MM-YYYY` (e.g. `14-12-2026`):",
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
    """Send or edit the confirmation + password prompt message."""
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
        f"📊 *Transaction Type:* {type_lbl}\n"
        f"📅 *Date Range:* {rl}\n"
        f"{'─' * 30}\n\n"
        f"The report will include:\n"
        f"• Total Income & Expenses\n"
        f"• Net Balance\n"
        f"• Category-wise breakdown\n"
        f"• Monthly analysis\n"
        f"• Complete transaction table\n\n"
        f"🔐 Please enter your *export password* to generate the PDF:\n"
        f"_(Type your password — it will be deleted immediately)_"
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

    # Delete the password message immediately for security
    try:
        await update.message.delete()
    except Exception:
        pass

    # Rate limit check
    allowed, msg = _check_rate_limit(user_id)
    if not allowed:
        await update.effective_chat.send_message(f"⏳ {msg}")
        context.user_data.pop("export", None)
        return ConversationHandler.END

    entered = update.message.text.strip()

    if not _verify_export_password(entered):
        _record_failure(user_id)
        fails, lockout = _rate.get(user_id, (0, None))
        remaining = MAX_ATTEMPTS - fails
        if remaining <= 0:
            await update.effective_chat.send_message(
                f"🔒 Too many failed attempts. Export locked for {LOCKOUT_MINS} minutes."
            )
            context.user_data.pop("export", None)
            return ConversationHandler.END
        await update.effective_chat.send_message(
            f"❌ Wrong password. {remaining} attempt(s) remaining.\n"
            "Please re-enter your export password:"
        )
        return ENTER_PASSWORD

    # Password correct
    _clear_rate(user_id)
    exp = context.user_data.get("export", {})

    processing_msg = await update.effective_chat.send_message(
        "⏳ Verifying... fetching transactions and generating your PDF report..."
    )

    try:
        # Fetch data (read-only)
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

        # Generate PDF
        pdf_bytes = await asyncio.to_thread(generate_pdf, filtered, txn_type, rl)

        # Compute summary stats
        total_inc = sum(_safe_amount(r) for r in filtered
                        if str(r.get("Type", r.get("type",""))).lower() == "income")
        total_exp = sum(_safe_amount(r) for r in filtered
                        if str(r.get("Type", r.get("type",""))).lower() != "income")

        # Build filename
        now_str = datetime.now(_IST).strftime("%b_%Y")
        fname   = f"Finance_Statement_{now_str}.pdf"

        # Send PDF
        caption = (
            f"✅ Your financial report is ready!\n\n"
            f"📄 Report: {fname}\n"
            f"📊 Transactions: {len(filtered)}\n"
            f"💰 Total Income: ₹{total_inc:,.2f}\n"
            f"💸 Total Expenses: ₹{total_exp:,.2f}\n"
            f"💳 Net Balance: ₹{total_inc - total_exp:,.2f}"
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
                f"⚠️ Failed to generate the report: {type(exc).__name__}. Please try again."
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


# ─────────────────────────────────────────────────────────────────────────────
# ConversationHandler factory — import and add to bot.py
# ─────────────────────────────────────────────────────────────────────────────

def build_export_conv() -> ConversationHandler:
    return ConversationHandler(
        entry_points=[CommandHandler("export", export_start)],
        states={
            SELECT_TYPE: [
                CallbackQueryHandler(select_type_callback, pattern="^exp_type:"),
            ],
            SELECT_RANGE: [
                CallbackQueryHandler(select_range_callback, pattern="^exp_range:"),
            ],
            ENTER_START_DATE: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, enter_start_date),
            ],
            ENTER_END_DATE: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, enter_end_date),
            ],
            ENTER_PASSWORD: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, enter_password),
            ],
        },
        fallbacks=[
            CommandHandler("cancel", export_cancel),
            CommandHandler("export", export_start),  # restart
        ],
        per_message=False,
    )
