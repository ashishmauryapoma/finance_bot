"""
analytics_handler.py — Financial report builder.

Pure-Python data aggregation (no pandas/numpy) to stay within Render's
512 MB free-tier memory limit.  PNG generation is delegated to
dashboard_worker.py via subprocess so a crash there never kills the
gunicorn worker.
"""

import io
import sys
import os
import json
import logging
import subprocess
from datetime import datetime, timezone, timedelta, date
from collections import defaultdict

logger = logging.getLogger(__name__)

_IST = timezone(timedelta(hours=5, minutes=30))


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _inr(amount: float) -> str:
    if amount >= 1_00_000:
        return f"\u20b9{amount / 1_00_000:.1f}L"
    if amount >= 1_000:
        return f"\u20b9{amount:,.0f}"
    return f"\u20b9{amount:.0f}"


def _ist_today() -> date:
    return datetime.now(_IST).date()


def _parse_date(s: str):
    try:
        return datetime.strptime(s.strip(), "%d-%m-%Y").date()
    except (ValueError, AttributeError):
        return None


# ─────────────────────────────────────────────────────────────────────────────
# Date ranges
# ─────────────────────────────────────────────────────────────────────────────

def _week_range():
    today = _ist_today()
    start = today - timedelta(days=today.weekday())
    return start, start + timedelta(days=6)


def _prev_week_range():
    start, _ = _week_range()
    end = start - timedelta(days=1)
    return end - timedelta(days=6), end


def _month_range(year: int, month: int):
    start = date(year, month, 1)
    end   = (date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)) \
            - timedelta(days=1)
    return start, end


def _prev_month_range(year: int, month: int):
    return _month_range(year - 1, 12) if month == 1 else _month_range(year, month - 1)


def _year_range(year: int):
    return date(year, 1, 1), date(year, 12, 31)


# ─────────────────────────────────────────────────────────────────────────────
# Pure-Python aggregation  (replaces pandas entirely)
# ─────────────────────────────────────────────────────────────────────────────

def _aggregate(raw_rows: list, start: date, end: date) -> dict:
    income = 0.0
    expense = 0.0
    by_cat: dict[str, float] = defaultdict(float)
    by_date: dict[str, float] = defaultdict(float)
    count = 0

    for row in raw_rows:
        d = _parse_date(str(row.get("Date", "")))
        if d is None or not (start <= d <= end):
            continue
        try:
            amt = float(str(row.get("Amount", 0)).replace(",", "").strip())
        except (ValueError, TypeError):
            continue
        if amt <= 0:
            continue
        t = str(row.get("Type", "expense")).strip().lower()
        cat = str(row.get("Category", "Other")).strip() or "Other"
        count += 1
        if t == "income":
            income += amt
        else:
            expense += amt
            by_cat[cat] += amt
            by_date[d.isoformat()] += amt

    return {
        "income":      round(income, 2),
        "expense":     round(expense, 2),
        "net":         round(income - expense, 2),
        "count":       count,
        "by_category": dict(sorted(by_cat.items(), key=lambda x: x[1], reverse=True)),
        "by_date":     dict(by_date),
    }


# ─────────────────────────────────────────────────────────────────────────────
# Subprocess PNG renderer
# ─────────────────────────────────────────────────────────────────────────────

def _render_dashboard(payload: dict) -> io.BytesIO:
    worker = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dashboard_worker.py")
    data   = json.dumps(payload, default=str).encode("utf-8")

    result = subprocess.run(
        [sys.executable, worker],
        input=data,
        capture_output=True,
        timeout=60,
    )

    if result.returncode != 0:
        err = result.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"dashboard_worker failed (exit {result.returncode}): {err}")

    if not result.stdout:
        raise RuntimeError("dashboard_worker produced no output")

    buf = io.BytesIO(result.stdout)
    buf.seek(0)
    return buf


# ─────────────────────────────────────────────────────────────────────────────
# Public report builders
# ─────────────────────────────────────────────────────────────────────────────

def build_weekly_report(raw_rows: list) -> dict:
    start, end = _week_range()
    ps,    pe  = _prev_week_range()
    cur  = _aggregate(raw_rows, start, end)
    prev = _aggregate(raw_rows, ps, pe)

    today       = _ist_today()
    days_so_far = max((today - start).days + 1, 1)
    avg_daily   = cur["expense"] / days_so_far
    top_cat     = max(cur["by_category"], key=cur["by_category"].get) \
                  if cur["by_category"] else "\u2014"
    top_day     = max(cur["by_date"], key=cur["by_date"].get) \
                  if cur["by_date"] else "\u2014"

    exp_change = ""
    if prev["expense"] > 0:
        pct = (cur["expense"] - prev["expense"]) / prev["expense"] * 100
        exp_change = (f"\n{'📈' if pct > 0 else '📉'} vs last week: "
                      f"{abs(pct):.1f}% {'more' if pct > 0 else 'less'} spent")

    text = (
        f"📊 *WEEKLY FINANCIAL REPORT*\n"
        f"📅 {start.strftime('%d %b')} \u2013 {end.strftime('%d %b, %Y')}\n"
        f"{'─'*32}\n"
        f"💰 *Income:*          {_inr(cur['income'])}\n"
        f"💸 *Expenses:*        {_inr(cur['expense'])}\n"
        f"💵 *Net:*             {_inr(cur['net'])}\n"
        f"📅 *Avg Daily:*       {_inr(avg_daily)}\n"
        f"🏆 *Top Category:*    {top_cat}\n"
        f"📆 *Highest Day:*     {top_day}\n"
        f"🧾 *Transactions:*    {cur['count']}"
        f"{exp_change}\n{'─'*32}"
    )

    dashboard = _render_dashboard({
        "title":      "Weekly Financial Report",
        "subtitle":   f"{start.strftime('%d %b')} \u2013 {end.strftime('%d %b, %Y')}",
        "cur":        cur, "prev": prev,
        "label_cur":  "This Week", "label_prev": "Last Week",
        "date_start": start.isoformat(), "date_end": end.isoformat(),
        "period":     "week", "chart_mode": "comparison",
    })
    return {"text": text, "dashboard": dashboard}


def build_monthly_report(raw_rows: list, year: int, month: int) -> dict:
    start, end = _month_range(year, month)
    ps,    pe  = _prev_month_range(year, month)
    cur  = _aggregate(raw_rows, start, end)
    prev = _aggregate(raw_rows, ps, pe)

    days_in     = (end - start).days + 1
    avg_daily   = cur["expense"] / days_in
    savings_pct = cur["net"] / cur["income"] * 100 if cur["income"] > 0 else 0
    top_cat     = max(cur["by_category"], key=cur["by_category"].get) \
                  if cur["by_category"] else "\u2014"
    top_day     = max(cur["by_date"], key=cur["by_date"].get) \
                  if cur["by_date"] else "\u2014"
    month_lbl   = start.strftime("%B %Y")
    prev_lbl    = date(ps.year, ps.month, 1).strftime("%b %Y")

    exp_change = ""
    if prev["expense"] > 0:
        pct = (cur["expense"] - prev["expense"]) / prev["expense"] * 100
        exp_change = (f"\n{'📈' if pct > 0 else '📉'} vs {prev_lbl}: "
                      f"{abs(pct):.1f}% {'more' if pct > 0 else 'less'} spent")

    net_icon = "🟢" if cur["net"] >= 0 else "🔴"
    text = (
        f"📊 *MONTHLY FINANCIAL REPORT*\n"
        f"📅 {month_lbl}\n"
        f"{'─'*32}\n"
        f"💰 *Income:*          {_inr(cur['income'])}\n"
        f"💸 *Expenses:*        {_inr(cur['expense'])}\n"
        f"{net_icon} *Net:*             {_inr(cur['net'])}\n"
        f"💹 *Savings Rate:*    {savings_pct:.1f}%\n"
        f"📅 *Avg Daily:*       {_inr(avg_daily)}\n"
        f"🏆 *Top Category:*    {top_cat}\n"
        f"📆 *Highest Day:*     {top_day}\n"
        f"🧾 *Transactions:*    {cur['count']}"
        f"{exp_change}\n{'─'*32}"
    )

    dashboard = _render_dashboard({
        "title":      "Monthly Financial Report",
        "subtitle":   month_lbl,
        "cur":        cur, "prev": prev,
        "label_cur":  month_lbl, "label_prev": prev_lbl,
        "date_start": start.isoformat(), "date_end": end.isoformat(),
        "period":     "month", "chart_mode": "comparison",
    })
    return {"text": text, "dashboard": dashboard}


def build_yearly_report(raw_rows: list, year: int) -> dict:
    start, end   = _year_range(year)
    ps,    pe    = _year_range(year - 1)
    cur  = _aggregate(raw_rows, start, end)
    prev = _aggregate(raw_rows, ps, pe)

    monthly = []
    for m in range(1, 13):
        ms, me = _month_range(year, m)
        agg    = _aggregate(raw_rows, ms, me)
        monthly.append([date(year, m, 1).strftime("%b"), agg["income"], agg["expense"]])

    month_exp   = {m[0]: m[2] for m in monthly}
    hi_month    = max(month_exp, key=month_exp.get)
    lo_data     = {k: v for k, v in month_exp.items() if v > 0}
    lo_month    = min(lo_data, key=lo_data.get) if lo_data else "\u2014"
    avg_mon_exp = cur["expense"] / 12
    top_cat     = max(cur["by_category"], key=cur["by_category"].get) \
                  if cur["by_category"] else "\u2014"
    net_icon    = "🟢" if cur["net"] >= 0 else "🔴"

    text = (
        f"📊 *YEARLY FINANCIAL REPORT — {year}*\n"
        f"{'─'*32}\n"
        f"💰 *Income:*            {_inr(cur['income'])}\n"
        f"💸 *Expenses:*          {_inr(cur['expense'])}\n"
        f"{net_icon} *Net:*               {_inr(cur['net'])}\n"
        f"📅 *Avg Monthly Exp:*   {_inr(avg_mon_exp)}\n"
        f"📈 *Highest Month:*     {hi_month}\n"
        f"📉 *Lowest Month:*      {lo_month}\n"
        f"🏆 *Top Category:*      {top_cat}\n"
        f"🧾 *Transactions:*      {cur['count']}\n"
        f"{'─'*32}"
    )

    dashboard = _render_dashboard({
        "title":        f"Yearly Financial Report — {year}",
        "subtitle":     f"January \u2013 December {year}",
        "cur":          cur, "prev": prev,
        "label_cur":    str(year), "label_prev": str(year - 1),
        "date_start":   start.isoformat(), "date_end": end.isoformat(),
        "period":       "year", "chart_mode": "monthly_trend",
        "monthly_data": monthly,
    })
    return {"text": text, "dashboard": dashboard}


# ─────────────────────────────────────────────────────────────────────────────
# Transaction history helpers
# ─────────────────────────────────────────────────────────────────────────────

def build_transactions_image(raw_rows: list, year: int, month: int) -> io.BytesIO:
    """
    Build a transactions dashboard image for the given month.
    Returns a BytesIO PNG, or raises on failure.
    """
    start, end  = _month_range(year, month)
    month_label = start.strftime("%B %Y")

    rows = []
    for row in raw_rows:
        d = _parse_date(str(row.get("Date", "")))
        if d is None or not (start <= d <= end):
            continue
        try:
            amt = float(str(row.get("Amount", 0)).replace(",", "").strip())
        except (ValueError, TypeError):
            continue
        rows.append({
            "date":     d.isoformat(),
            "type":     str(row.get("Type", "expense")).strip().lower(),
            "category": str(row.get("Category", "Other")).strip() or "Other",
            "amount":   amt,
            "note":     str(row.get("Note", ""))[:40],
        })

    rows.sort(key=lambda r: r["date"], reverse=True)

    income  = sum(r["amount"] for r in rows if r["type"] == "income")
    expense = sum(r["amount"] for r in rows if r["type"] != "income")

    by_cat: dict[str, float] = defaultdict(float)
    by_date: dict[str, float] = defaultdict(float)
    for r in rows:
        if r["type"] != "income":
            by_cat[r["category"]] += r["amount"]
            by_date[r["date"]]    += r["amount"]

    return _render_dashboard({
        "mode":        "transactions",
        "month_label": month_label,
        "date_start":  start.isoformat(),
        "date_end":    end.isoformat(),
        "income":      round(income, 2),
        "expense":     round(expense, 2),
        "net":         round(income - expense, 2),
        "count":       len(rows),
        "by_category": dict(sorted(by_cat.items(), key=lambda x: x[1], reverse=True)),
        "by_date":     dict(by_date),
        "rows":        rows[:30],   # top 30 for the table (keep payload small)
    })


def build_transactions_text(raw_rows: list, year: int, month: int) -> list:
    start, end  = _month_range(year, month)
    month_label = start.strftime("%B %Y")

    rows = []
    for row in raw_rows:
        d = _parse_date(str(row.get("Date", "")))
        if d is None or not (start <= d <= end):
            continue
        try:
            amt = float(str(row.get("Amount", 0)).replace(",", "").strip())
        except (ValueError, TypeError):
            continue
        rows.append({
            "date":     d,
            "type":     str(row.get("Type", "expense")).strip().lower(),
            "category": str(row.get("Category", "Other")).strip() or "Other",
            "amount":   amt,
            "note":     str(row.get("Note", "")),
        })

    if not rows:
        return [f"📭 No transactions found for *{month_label}*."]

    rows.sort(key=lambda r: r["date"], reverse=True)
    income  = sum(r["amount"] for r in rows if r["type"] == "income")
    expense = sum(r["amount"] for r in rows if r["type"] != "income")
    net     = income - expense
    net_icon = "🟢" if net >= 0 else "🔴"

    header = (
        f"📋 *TRANSACTIONS \u2014 {month_label}*\n"
        f"{'─'*32}\n"
        f"💰 Income: {_inr(income)}  |  💸 Expenses: {_inr(expense)}\n"
        f"{net_icon} Net: {_inr(net)}  |  🧾 Count: {len(rows)}\n"
        f"{'─'*32}\n"
    )

    lines = []
    for r in rows:
        sign  = "+" if r["type"] == "income" else "-"
        emoji = "💰" if r["type"] == "income" else "💸"
        note  = r["note"][:30] if r["note"] else "\u2014"
        lines.append(
            f"{emoji} *{sign}{_inr(r['amount'])}*  _{r['category']}_\n"
            f"   📅 {r['date'].strftime('%d %b')}  📝 {note}"
        )

    messages, current = [], header
    for line in lines:
        chunk = line + "\n\n"
        if len(current) + len(chunk) > 4000:
            messages.append(current)
            current = chunk
        else:
            current += chunk
    if current.strip():
        messages.append(current)
    return messages


def build_transactions_csv(raw_rows: list, year: int, month: int):
    start, end = _month_range(year, month)
    rows = []
    for row in raw_rows:
        d = _parse_date(str(row.get("Date", "")))
        if d is None or not (start <= d <= end):
            continue
        try:
            amt = float(str(row.get("Amount", 0)).replace(",", "").strip())
        except (ValueError, TypeError):
            continue
        rows.append({
            "date":     d.strftime("%d-%m-%Y"),
            "type":     str(row.get("Type", "expense")).strip().lower(),
            "category": str(row.get("Category", "Other")).strip() or "Other",
            "amount":   amt,
            "note":     str(row.get("Note", "")),
        })

    if not rows:
        return None, ""

    rows.sort(key=lambda r: r["date"], reverse=True)
    buf = io.BytesIO()
    header_line = "date,type,category,amount,note\n"
    buf.write(header_line.encode())
    for r in rows:
        line = f"{r['date']},{r['type']},{r['category']},{r['amount']},\"{r['note']}\"\n"
        buf.write(line.encode())
    buf.seek(0)
    return buf, f"transactions_{year}_{month:02d}.csv"
