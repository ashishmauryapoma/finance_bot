"""
analytics_handler.py — Financial report builder.

Aggregates transaction data and delegates PNG generation to dashboard_worker.py
via subprocess — keeping matplotlib's heavy memory usage isolated from the
gunicorn worker process.
"""

import io
import sys
import os
import json
import logging
import subprocess
from datetime import datetime, timezone, timedelta, date

import pandas as pd

logger = logging.getLogger(__name__)

_IST = timezone(timedelta(hours=5, minutes=30))


# ─────────────────────────────────────────────────────────────────────────────
# Formatting helpers
# ─────────────────────────────────────────────────────────────────────────────

def _inr(amount: float) -> str:
    if amount >= 1_00_000:
        return f"\u20b9{amount/1_00_000:.1f}L"
    if amount >= 1_000:
        return f"\u20b9{amount:,.0f}"
    return f"\u20b9{amount:.0f}"


def _ist_today() -> date:
    return datetime.now(_IST).date()


def _parse_date(date_str: str):
    try:
        return datetime.strptime(date_str.strip(), "%d-%m-%Y").date()
    except (ValueError, AttributeError):
        return None


# ─────────────────────────────────────────────────────────────────────────────
# DataFrame builder
# ─────────────────────────────────────────────────────────────────────────────

def _build_df(raw_rows: list) -> pd.DataFrame:
    records = []
    for row in raw_rows:
        d = _parse_date(str(row.get("Date", "")))
        if d is None:
            continue
        try:
            amt = float(str(row.get("Amount", 0)).replace(",", "").strip())
        except (ValueError, TypeError):
            continue
        records.append({
            "date":     d,
            "type":     str(row.get("Type", "expense")).strip().lower(),
            "category": str(row.get("Category", "Other")).strip() or "Other",
            "amount":   amt,
            "note":     str(row.get("Note", "")),
        })
    if not records:
        return pd.DataFrame(columns=["date", "type", "category", "amount", "note"])
    df = pd.DataFrame(records)
    df["date"] = pd.to_datetime(df["date"])
    return df


# ─────────────────────────────────────────────────────────────────────────────
# Date range helpers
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
    end   = date(year + 1, 1, 1) - timedelta(days=1) if month == 12 \
            else date(year, month + 1, 1) - timedelta(days=1)
    return start, end


def _prev_month_range(year: int, month: int):
    return _month_range(year - 1, 12) if month == 1 else _month_range(year, month - 1)


def _year_range(year: int):
    return date(year, 1, 1), date(year, 12, 31)


def _filter(df: pd.DataFrame, start: date, end: date) -> pd.DataFrame:
    if df.empty:
        return df
    return df[(df["date"] >= pd.Timestamp(start)) &
              (df["date"] <= pd.Timestamp(end))].copy()


# ─────────────────────────────────────────────────────────────────────────────
# Aggregation
# ─────────────────────────────────────────────────────────────────────────────

def _aggregate(df: pd.DataFrame) -> dict:
    if df.empty:
        return {"income": 0, "expense": 0, "net": 0, "count": 0,
                "by_category": {}, "by_date": {}}
    inc = float(df[df["type"] == "income"]["amount"].sum())
    exp = float(df[df["type"] != "income"]["amount"].sum())
    by_cat = (df[df["type"] != "income"]
              .groupby("category")["amount"].sum()
              .sort_values(ascending=False).to_dict())
    by_date = {}
    for k, v in (df[df["type"] != "income"]
                 .groupby(df["date"].dt.date)["amount"].sum().items()):
        by_date[k.isoformat()] = float(v)
    return {"income": round(inc, 2), "expense": round(exp, 2),
            "net": round(inc - exp, 2), "count": len(df),
            "by_category": {k: float(v) for k, v in by_cat.items()},
            "by_date": by_date}


# ─────────────────────────────────────────────────────────────────────────────
# Subprocess dashboard renderer
# ─────────────────────────────────────────────────────────────────────────────

def _render_dashboard(payload: dict) -> io.BytesIO:
    """
    Spawn dashboard_worker.py as a subprocess, pass payload as JSON on stdin,
    receive PNG bytes on stdout.  Crashes in the worker don't affect the
    gunicorn process.
    """
    worker = os.path.join(os.path.dirname(__file__), "dashboard_worker.py")
    payload_bytes = json.dumps(payload).encode("utf-8")

    result = subprocess.run(
        [sys.executable, worker],
        input=payload_bytes,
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
    df = _build_df(raw_rows)
    start, end = _week_range()
    ps,   pe   = _prev_week_range()
    cur  = _aggregate(_filter(df, start, end))
    prev = _aggregate(_filter(df, ps, pe))

    today       = _ist_today()
    days_so_far = max((today - start).days + 1, 1)
    avg_daily   = cur["expense"] / days_so_far
    top_cat     = max(cur["by_category"], key=cur["by_category"].get) \
                  if cur["by_category"] else "\u2014"
    top_day_e   = max(cur["by_date"].items(), key=lambda x: x[1]) \
                  if cur["by_date"] else (None, 0)
    top_day     = top_day_e[0] if top_day_e[0] else "\u2014"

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
        "period":     "week",
        "chart_mode": "comparison",
    })
    return {"text": text, "dashboard": dashboard}


def build_monthly_report(raw_rows: list, year: int, month: int) -> dict:
    df = _build_df(raw_rows)
    start, end = _month_range(year, month)
    ps,    pe  = _prev_month_range(year, month)
    cur  = _aggregate(_filter(df, start, end))
    prev = _aggregate(_filter(df, ps, pe))

    days_in     = (end - start).days + 1
    avg_daily   = cur["expense"] / days_in
    savings_pct = cur["net"] / cur["income"] * 100 if cur["income"] > 0 else 0
    top_cat     = max(cur["by_category"], key=cur["by_category"].get) \
                  if cur["by_category"] else "\u2014"
    top_day_e   = max(cur["by_date"].items(), key=lambda x: x[1]) \
                  if cur["by_date"] else (None, 0)
    top_day     = top_day_e[0] if top_day_e[0] else "\u2014"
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
        "period":     "month",
        "chart_mode": "comparison",
    })
    return {"text": text, "dashboard": dashboard}


def build_yearly_report(raw_rows: list, year: int) -> dict:
    df = _build_df(raw_rows)
    start, end = _year_range(year)
    cur  = _aggregate(_filter(df, start, end))

    monthly = []
    for m in range(1, 13):
        ms, me = _month_range(year, m)
        agg    = _aggregate(_filter(df, ms, me))
        monthly.append([date(year, m, 1).strftime("%b"), agg["income"], agg["expense"]])

    month_exp   = {m[0]: m[2] for m in monthly}
    hi_month    = max(month_exp, key=month_exp.get)
    lo_data     = {k: v for k, v in month_exp.items() if v > 0}
    lo_month    = min(lo_data, key=lo_data.get) if lo_data else "\u2014"
    avg_mon_exp = cur["expense"] / 12
    top_cat     = max(cur["by_category"], key=cur["by_category"].get) \
                  if cur["by_category"] else "\u2014"
    net_icon    = "🟢" if cur["net"] >= 0 else "🔴"

    prev_start, prev_end = _year_range(year - 1)
    prev = _aggregate(_filter(df, prev_start, prev_end))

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
        "period":       "year",
        "chart_mode":   "monthly_trend",
        "monthly_data": monthly,
    })
    return {"text": text, "dashboard": dashboard}


# ─────────────────────────────────────────────────────────────────────────────
# Transaction history helpers (unchanged)
# ─────────────────────────────────────────────────────────────────────────────

def build_transactions_text(raw_rows: list, year: int, month: int) -> list:
    df = _build_df(raw_rows)
    start, end  = _month_range(year, month)
    filtered    = _filter(df, start, end)
    month_label = start.strftime("%B %Y")

    if filtered.empty:
        return [f"📭 No transactions found for *{month_label}*."]

    filtered = filtered.sort_values("date", ascending=False)
    income   = float(filtered[filtered["type"] == "income"]["amount"].sum())
    expense  = float(filtered[filtered["type"] != "income"]["amount"].sum())
    net      = income - expense
    net_icon = "🟢" if net >= 0 else "🔴"

    header = (
        f"📋 *TRANSACTIONS \u2014 {month_label}*\n"
        f"{'─'*32}\n"
        f"💰 Income: {_inr(income)}  |  💸 Expenses: {_inr(expense)}\n"
        f"{net_icon} Net: {_inr(net)}  |  🧾 Count: {len(filtered)}\n"
        f"{'─'*32}\n"
    )

    lines = []
    for _, row in filtered.iterrows():
        t     = row["type"]
        sign  = "+" if t == "income" else "-"
        emoji = "💰" if t == "income" else "💸"
        d_str = row["date"].strftime("%d %b")
        note  = str(row["note"])[:30] if row["note"] else "\u2014"
        lines.append(
            f"{emoji} *{sign}{_inr(row['amount'])}*  _{row['category']}_\n"
            f"   📅 {d_str}  📝 {note}"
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
    df = _build_df(raw_rows)
    start, end = _month_range(year, month)
    filtered   = _filter(df, start, end)
    if filtered.empty:
        return None, ""
    filtered = filtered.sort_values("date", ascending=False).copy()
    filtered["date"] = filtered["date"].dt.strftime("%d-%m-%Y")
    buf = io.BytesIO()
    filtered.to_csv(buf, index=False)
    buf.seek(0)
    return buf, f"transactions_{year}_{month:02d}.csv"
