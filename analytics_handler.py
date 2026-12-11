"""
analytics_handler.py — Visual financial reports using Pandas + Matplotlib.

Provides:
  - Data aggregation for weekly / monthly / yearly / custom-month periods
  - Chart generation (bar, donut, line, comparison) as BytesIO PNG images
  - Formatted text summaries
"""

import io
import logging
from datetime import datetime, timezone, timedelta, date
from collections import defaultdict

import matplotlib
matplotlib.use("Agg")  # non-interactive backend — required on Render
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
import pandas as pd

logger = logging.getLogger(__name__)

_IST = timezone(timedelta(hours=5, minutes=30))

# ── Colour palette ────────────────────────────────────────────────────────────
_INCOME_COLOR  = "#2ecc71"
_EXPENSE_COLOR = "#e74c3c"
_BG_COLOR      = "#1a1a2e"
_CARD_COLOR    = "#16213e"
_TEXT_COLOR    = "#eaeaea"
_GRID_COLOR    = "#2d2d4e"
_ACCENT        = "#0f3460"

_CAT_COLORS = [
    "#e74c3c", "#3498db", "#2ecc71", "#f39c12", "#9b59b6",
    "#1abc9c", "#e67e22", "#e91e63", "#00bcd4", "#8bc34a",
    "#ff5722", "#607d8b", "#795548", "#9c27b0", "#03a9f4",
]


# ── Helpers ───────────────────────────────────────────────────────────────────

def _inr(amount: float) -> str:
    """Format a number as ₹X,XX,XXX."""
    if amount >= 1_00_000:
        return f"₹{amount/1_00_000:.1f}L"
    if amount >= 1_000:
        return f"₹{amount:,.0f}"
    return f"₹{amount:.0f}"


def _ist_today() -> date:
    return datetime.now(_IST).date()


def _parse_date(date_str: str) -> date | None:
    """Parse dd-mm-yyyy date string into a date object."""
    try:
        return datetime.strptime(date_str.strip(), "%d-%m-%Y").date()
    except (ValueError, AttributeError):
        return None


def _build_df(raw_rows: list[dict]) -> pd.DataFrame:
    """
    Convert raw transaction dicts (from sheets_handler.get_all_transactions)
    into a clean DataFrame with typed columns.
    """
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


def _apply_style(fig, ax_list):
    """Apply dark financial theme to figure and axes."""
    fig.patch.set_facecolor(_BG_COLOR)
    for ax in (ax_list if isinstance(ax_list, (list, tuple)) else [ax_list]):
        ax.set_facecolor(_CARD_COLOR)
        ax.tick_params(colors=_TEXT_COLOR, labelsize=8)
        ax.xaxis.label.set_color(_TEXT_COLOR)
        ax.yaxis.label.set_color(_TEXT_COLOR)
        ax.title.set_color(_TEXT_COLOR)
        for spine in ax.spines.values():
            spine.set_edgecolor(_GRID_COLOR)
        ax.yaxis.set_major_formatter(
            mticker.FuncFormatter(lambda x, _: _inr(x))
        )


def _fig_to_bytes(fig) -> io.BytesIO:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=150, bbox_inches="tight",
                facecolor=fig.get_facecolor())
    buf.seek(0)
    plt.close(fig)
    return buf


# ── Date range helpers ────────────────────────────────────────────────────────

def _week_range() -> tuple[date, date]:
    today = _ist_today()
    start = today - timedelta(days=today.weekday())   # Monday
    end   = start + timedelta(days=6)                  # Sunday
    return start, end


def _prev_week_range() -> tuple[date, date]:
    start, _ = _week_range()
    prev_end   = start - timedelta(days=1)
    prev_start = prev_end - timedelta(days=6)
    return prev_start, prev_end


def _month_range(year: int, month: int) -> tuple[date, date]:
    start = date(year, month, 1)
    if month == 12:
        end = date(year + 1, 1, 1) - timedelta(days=1)
    else:
        end = date(year, month + 1, 1) - timedelta(days=1)
    return start, end


def _prev_month_range(year: int, month: int) -> tuple[date, date]:
    if month == 1:
        return _month_range(year - 1, 12)
    return _month_range(year, month - 1)


def _year_range(year: int) -> tuple[date, date]:
    return date(year, 1, 1), date(year, 12, 31)


def _filter(df: pd.DataFrame, start: date, end: date) -> pd.DataFrame:
    if df.empty:
        return df
    s = pd.Timestamp(start)
    e = pd.Timestamp(end)
    return df[(df["date"] >= s) & (df["date"] <= e)].copy()


# ── Core aggregation ──────────────────────────────────────────────────────────

def _aggregate(df: pd.DataFrame) -> dict:
    """Return basic financial metrics for a filtered DataFrame."""
    if df.empty:
        return {"income": 0, "expense": 0, "net": 0, "count": 0,
                "by_category": {}, "by_date": {}}

    inc = df[df["type"] == "income"]["amount"].sum()
    exp = df[df["type"] != "income"]["amount"].sum()

    by_cat = (
        df[df["type"] != "income"]
        .groupby("category")["amount"]
        .sum()
        .sort_values(ascending=False)
        .to_dict()
    )

    by_date = (
        df[df["type"] != "income"]
        .groupby(df["date"].dt.date)["amount"]
        .sum()
        .to_dict()
    )

    return {
        "income":      round(float(inc), 2),
        "expense":     round(float(exp), 2),
        "net":         round(float(inc - exp), 2),
        "count":       len(df),
        "by_category": by_cat,
        "by_date":     by_date,
    }


# ── Chart generators ──────────────────────────────────────────────────────────

def _chart_daily_bar(by_date: dict, title: str, start: date, end: date) -> io.BytesIO:
    """Bar chart of daily expenses."""
    days   = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    values = [by_date.get(d, 0) for d in days]
    labels = [d.strftime("%d\n%a") for d in days]

    fig, ax = plt.subplots(figsize=(10, 4))
    colors  = [_EXPENSE_COLOR if v > 0 else _GRID_COLOR for v in values]
    bars    = ax.bar(labels, values, color=colors, width=0.6, zorder=3)

    for bar, val in zip(bars, values):
        if val > 0:
            ax.text(bar.get_x() + bar.get_width() / 2,
                    bar.get_height() + max(values) * 0.02,
                    _inr(val), ha="center", va="bottom",
                    fontsize=7, color=_TEXT_COLOR)

    ax.set_title(title, fontsize=12, pad=10, color=_TEXT_COLOR)
    ax.set_ylabel("Amount", color=_TEXT_COLOR)
    ax.grid(axis="y", color=_GRID_COLOR, linestyle="--", alpha=0.5, zorder=0)
    _apply_style(fig, ax)
    fig.tight_layout()
    return _fig_to_bytes(fig)


def _chart_donut(by_category: dict, title: str) -> io.BytesIO:
    """Donut chart of category-wise expenses."""
    if not by_category:
        fig, ax = plt.subplots(figsize=(6, 6))
        ax.text(0.5, 0.5, "No expense data", ha="center", va="center",
                transform=ax.transAxes, color=_TEXT_COLOR, fontsize=12)
        ax.axis("off")
        _apply_style(fig, ax)
        return _fig_to_bytes(fig)

    labels  = list(by_category.keys())
    values  = list(by_category.values())
    colors  = _CAT_COLORS[:len(labels)]
    total   = sum(values)

    fig, ax = plt.subplots(figsize=(8, 6))
    wedges, texts, autotexts = ax.pie(
        values, labels=None, colors=colors,
        autopct=lambda p: f"{p:.1f}%" if p > 3 else "",
        startangle=140, pctdistance=0.75,
        wedgeprops={"width": 0.55, "edgecolor": _BG_COLOR, "linewidth": 1.5},
    )
    for t in autotexts:
        t.set_color(_TEXT_COLOR)
        t.set_fontsize(8)

    ax.text(0, 0, f"Total\n{_inr(total)}", ha="center", va="center",
            fontsize=11, fontweight="bold", color=_TEXT_COLOR)

    legend = ax.legend(
        wedges,
        [f"{l}  {_inr(v)}" for l, v in zip(labels, values)],
        loc="lower center", bbox_to_anchor=(0.5, -0.15),
        ncol=2, fontsize=8, framealpha=0,
        labelcolor=_TEXT_COLOR,
    )

    ax.set_title(title, fontsize=12, pad=10, color=_TEXT_COLOR)
    _apply_style(fig, ax)
    fig.tight_layout()
    return _fig_to_bytes(fig)


def _chart_income_expense_bar(income: float, expense: float,
                               prev_income: float, prev_expense: float,
                               label_cur: str, label_prev: str,
                               title: str) -> io.BytesIO:
    """Grouped bar chart comparing income/expense for two periods."""
    x     = [0, 1]
    cur   = [income, expense]
    prev  = [prev_income, prev_expense]

    fig, ax = plt.subplots(figsize=(8, 5))
    width   = 0.3
    x_pos   = range(2)
    b1 = ax.bar([p - width / 2 for p in x_pos], prev, width,
                label=label_prev, color="#7f8c8d", zorder=3)
    b2 = ax.bar([p + width / 2 for p in x_pos], cur, width,
                label=label_cur, color=[_INCOME_COLOR, _EXPENSE_COLOR], zorder=3)

    ax.set_xticks(list(x_pos))
    ax.set_xticklabels(["Income", "Expenses"], color=_TEXT_COLOR, fontsize=10)
    ax.set_title(title, fontsize=12, pad=10, color=_TEXT_COLOR)
    ax.grid(axis="y", color=_GRID_COLOR, linestyle="--", alpha=0.5, zorder=0)
    ax.legend(fontsize=9, framealpha=0, labelcolor=_TEXT_COLOR)

    for bar in list(b1) + list(b2):
        h = bar.get_height()
        if h > 0:
            ax.text(bar.get_x() + bar.get_width() / 2, h + max(income, expense) * 0.01,
                    _inr(h), ha="center", va="bottom", fontsize=7, color=_TEXT_COLOR)

    _apply_style(fig, ax)
    fig.tight_layout()
    return _fig_to_bytes(fig)


def _chart_trend_line(by_date: dict, title: str, start: date, end: date) -> io.BytesIO:
    """Cumulative spending trend line chart."""
    days   = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    daily  = [by_date.get(d, 0) for d in days]
    cum    = []
    total  = 0
    for v in daily:
        total += v
        cum.append(total)

    labels = [d.strftime("%d") for d in days]

    fig, ax = plt.subplots(figsize=(10, 4))
    ax.plot(labels, cum, color=_EXPENSE_COLOR, linewidth=2, zorder=3, marker="o",
            markersize=4, markerfacecolor=_EXPENSE_COLOR)
    ax.fill_between(labels, cum, alpha=0.15, color=_EXPENSE_COLOR)
    ax.set_title(title, fontsize=12, pad=10, color=_TEXT_COLOR)
    ax.set_ylabel("Cumulative Spend", color=_TEXT_COLOR)
    ax.grid(color=_GRID_COLOR, linestyle="--", alpha=0.5, zorder=0)
    if len(labels) > 15:
        ax.set_xticks(ax.get_xticks()[::3])
    _apply_style(fig, ax)
    fig.tight_layout()
    return _fig_to_bytes(fig)


def _chart_monthly_bars(months_data: list[tuple[str, float, float]]) -> io.BytesIO:
    """
    Monthly income vs expense chart for the year.
    months_data: list of (label, income, expense)
    """
    labels   = [m[0] for m in months_data]
    incomes  = [m[1] for m in months_data]
    expenses = [m[2] for m in months_data]

    x     = range(len(labels))
    width = 0.35

    fig, ax = plt.subplots(figsize=(12, 5))
    ax.bar([p - width / 2 for p in x], incomes, width,
           label="Income", color=_INCOME_COLOR, zorder=3)
    ax.bar([p + width / 2 for p in x], expenses, width,
           label="Expenses", color=_EXPENSE_COLOR, zorder=3)
    ax.set_xticks(list(x))
    ax.set_xticklabels(labels, fontsize=8, color=_TEXT_COLOR, rotation=30)
    ax.set_title("Monthly Income vs Expenses", fontsize=12, pad=10, color=_TEXT_COLOR)
    ax.grid(axis="y", color=_GRID_COLOR, linestyle="--", alpha=0.5, zorder=0)
    ax.legend(fontsize=9, framealpha=0, labelcolor=_TEXT_COLOR)
    _apply_style(fig, ax)
    fig.tight_layout()
    return _fig_to_bytes(fig)


# ── Public report builders ────────────────────────────────────────────────────

def build_weekly_report(raw_rows: list[dict]) -> dict:
    """
    Build weekly report data + charts.
    Returns dict with keys: text, charts (list of BytesIO)
    """
    df = _build_df(raw_rows)
    start, end = _week_range()
    ps,   pe   = _prev_week_range()

    cur  = _aggregate(_filter(df, start, end))
    prev = _aggregate(_filter(df, ps, pe))

    today    = _ist_today()
    days_so_far = max((today - start).days + 1, 1)
    avg_daily = cur["expense"] / days_so_far

    top_cat  = max(cur["by_category"], key=cur["by_category"].get) if cur["by_category"] else "—"
    top_day_entry = max(cur["by_date"].items(), key=lambda x: x[1]) if cur["by_date"] else (None, 0)
    top_day  = top_day_entry[0].strftime("%A, %d %b") if top_day_entry[0] else "—"

    exp_change = ""
    if prev["expense"] > 0:
        pct = ((cur["expense"] - prev["expense"]) / prev["expense"]) * 100
        arrow = "📈" if pct > 0 else "📉"
        exp_change = f"\n{arrow} vs last week: {abs(pct):.1f}% {'more' if pct > 0 else 'less'} spent"

    text = (
        f"📊 *WEEKLY FINANCIAL REPORT*\n"
        f"📅 {start.strftime('%d %b')} – {end.strftime('%d %b, %Y')}\n"
        f"{'─' * 32}\n"
        f"💰 *Total Income:*         {_inr(cur['income'])}\n"
        f"💸 *Total Expenses:*       {_inr(cur['expense'])}\n"
        f"💵 *Net Cash Flow:*        {_inr(cur['net'])}\n"
        f"📅 *Avg Daily Spending:*   {_inr(avg_daily)}\n"
        f"🏆 *Top Category:*         {top_cat}\n"
        f"📆 *Highest Spend Day:*    {top_day}\n"
        f"🧾 *Total Transactions:*   {cur['count']}"
        f"{exp_change}\n"
        f"{'─' * 32}"
    )

    charts = []
    try:
        charts.append(_chart_daily_bar(
            cur["by_date"], "Daily Expenses This Week", start, end))
        charts.append(_chart_donut(
            cur["by_category"], "Expense Categories This Week"))
        charts.append(_chart_income_expense_bar(
            cur["income"], cur["expense"],
            prev["income"], prev["expense"],
            "This Week", "Last Week",
            "Income vs Expenses — Weekly Comparison"))
        charts.append(_chart_trend_line(
            cur["by_date"], "Cumulative Spending Trend", start, end))
    except Exception as e:
        logger.error(f"Weekly chart error: {e}", exc_info=True)

    return {"text": text, "charts": charts}


def build_monthly_report(raw_rows: list[dict], year: int, month: int) -> dict:
    """Build monthly report data + charts for given year/month."""
    df = _build_df(raw_rows)
    start, end = _month_range(year, month)
    ps,    pe  = _prev_month_range(year, month)

    cur  = _aggregate(_filter(df, start, end))
    prev = _aggregate(_filter(df, ps, pe))

    days_in_month = (end - start).days + 1
    avg_daily = cur["expense"] / days_in_month if days_in_month else 0
    savings_pct = (cur["net"] / cur["income"] * 100) if cur["income"] > 0 else 0

    top_cat  = max(cur["by_category"], key=cur["by_category"].get) if cur["by_category"] else "—"
    top_day_entry = max(cur["by_date"].items(), key=lambda x: x[1]) if cur["by_date"] else (None, 0)
    top_day  = top_day_entry[0].strftime("%d %b") if top_day_entry[0] else "—"

    exp_change = ""
    if prev["expense"] > 0:
        pct = ((cur["expense"] - prev["expense"]) / prev["expense"]) * 100
        arrow = "📈" if pct > 0 else "📉"
        prev_month_name = date(ps.year, ps.month, 1).strftime("%b %Y")
        exp_change = f"\n{arrow} vs {prev_month_name}: {abs(pct):.1f}% {'more' if pct > 0 else 'less'} spent"

    month_label = start.strftime("%B %Y")
    net_icon = "🟢" if cur["net"] >= 0 else "🔴"

    text = (
        f"📊 *MONTHLY FINANCIAL REPORT*\n"
        f"📅 {month_label}\n"
        f"{'─' * 32}\n"
        f"💰 *Total Income:*         {_inr(cur['income'])}\n"
        f"💸 *Total Expenses:*       {_inr(cur['expense'])}\n"
        f"{net_icon} *Net Cash Flow:*        {_inr(cur['net'])}\n"
        f"💹 *Savings Rate:*         {savings_pct:.1f}%\n"
        f"📅 *Avg Daily Spending:*   {_inr(avg_daily)}\n"
        f"🏆 *Top Category:*         {top_cat}\n"
        f"📆 *Highest Spend Day:*    {top_day}\n"
        f"🧾 *Total Transactions:*   {cur['count']}"
        f"{exp_change}\n"
        f"{'─' * 32}"
    )

    charts = []
    try:
        charts.append(_chart_trend_line(
            cur["by_date"], f"Daily Spending Trend — {month_label}", start, end))
        charts.append(_chart_donut(
            cur["by_category"], f"Expense Categories — {month_label}"))
        charts.append(_chart_income_expense_bar(
            cur["income"], cur["expense"],
            prev["income"], prev["expense"],
            month_label,
            date(ps.year, ps.month, 1).strftime("%b %Y"),
            "Monthly Income vs Expenses Comparison"))
        charts.append(_chart_daily_bar(
            cur["by_date"], f"Daily Expenses — {month_label}", start, end))
    except Exception as e:
        logger.error(f"Monthly chart error: {e}", exc_info=True)

    return {"text": text, "charts": charts}


def build_yearly_report(raw_rows: list[dict], year: int) -> dict:
    """Build yearly report data + charts."""
    df = _build_df(raw_rows)
    start, end = _year_range(year)
    cur = _aggregate(_filter(df, start, end))

    # Monthly breakdown
    monthly = []
    for m in range(1, 13):
        ms, me = _month_range(year, m)
        agg    = _aggregate(_filter(df, ms, me))
        monthly.append((date(year, m, 1).strftime("%b"), agg["income"], agg["expense"]))

    month_expenses  = {m[0]: m[2] for m in monthly}
    highest_month   = max(month_expenses, key=month_expenses.get)
    lowest_expenses = {k: v for k, v in month_expenses.items() if v > 0}
    lowest_month    = min(lowest_expenses, key=lowest_expenses.get) if lowest_expenses else "—"
    avg_monthly_exp = cur["expense"] / 12
    top_cat = max(cur["by_category"], key=cur["by_category"].get) if cur["by_category"] else "—"
    net_icon = "🟢" if cur["net"] >= 0 else "🔴"

    text = (
        f"📊 *YEARLY FINANCIAL REPORT*\n"
        f"📅 {year}\n"
        f"{'─' * 32}\n"
        f"💰 *Total Income:*         {_inr(cur['income'])}\n"
        f"💸 *Total Expenses:*       {_inr(cur['expense'])}\n"
        f"{net_icon} *Net Cash Flow:*        {_inr(cur['net'])}\n"
        f"📅 *Avg Monthly Expense:*  {_inr(avg_monthly_exp)}\n"
        f"📈 *Highest Spend Month:*  {highest_month}\n"
        f"📉 *Lowest Spend Month:*   {lowest_month}\n"
        f"🏆 *Top Category:*         {top_cat}\n"
        f"🧾 *Total Transactions:*   {cur['count']}\n"
        f"{'─' * 32}"
    )

    charts = []
    try:
        # Monthly expenditure trend
        months  = [m[0] for m in monthly]
        exp_vals = [m[2] for m in monthly]
        fig, ax = plt.subplots(figsize=(12, 4))
        ax.plot(months, exp_vals, color=_EXPENSE_COLOR, linewidth=2,
                marker="o", markersize=5, zorder=3)
        ax.fill_between(months, exp_vals, alpha=0.15, color=_EXPENSE_COLOR)
        ax.set_title(f"Monthly Expense Trend — {year}", fontsize=12, pad=10, color=_TEXT_COLOR)
        ax.grid(color=_GRID_COLOR, linestyle="--", alpha=0.5, zorder=0)
        ax.set_xticklabels(months, rotation=30, color=_TEXT_COLOR, fontsize=8)
        _apply_style(fig, ax)
        fig.tight_layout()
        charts.append(_fig_to_bytes(fig))

        # Monthly income vs expenses
        charts.append(_chart_monthly_bars(monthly))

        # Annual category donut
        charts.append(_chart_donut(cur["by_category"], f"Annual Expense Categories — {year}"))

    except Exception as e:
        logger.error(f"Yearly chart error: {e}", exc_info=True)

    return {"text": text, "charts": charts}


def build_transactions_text(raw_rows: list[dict], year: int, month: int) -> list[str]:
    """
    Build paginated text messages for all transactions in a month.
    Returns a list of message strings (each ≤ 4000 chars).
    """
    df = _build_df(raw_rows)
    start, end = _month_range(year, month)
    filtered   = _filter(df, start, end)
    month_label = start.strftime("%B %Y")

    if filtered.empty:
        return [f"📭 No transactions found for *{month_label}*."]

    # Sort newest first
    filtered = filtered.sort_values("date", ascending=False)

    income  = filtered[filtered["type"] == "income"]["amount"].sum()
    expense = filtered[filtered["type"] != "income"]["amount"].sum()
    net     = income - expense
    net_icon = "🟢" if net >= 0 else "🔴"

    header = (
        f"📋 *TRANSACTIONS — {month_label}*\n"
        f"{'─' * 32}\n"
        f"💰 Income: {_inr(income)}  |  💸 Expenses: {_inr(expense)}\n"
        f"{net_icon} Net: {_inr(net)}  |  🧾 Count: {len(filtered)}\n"
        f"{'─' * 32}\n"
    )

    lines = []
    for _, row in filtered.iterrows():
        t      = row["type"]
        sign   = "+" if t == "income" else "-"
        emoji  = "💰" if t == "income" else "💸"
        d_str  = row["date"].strftime("%d %b")
        note   = row["note"][:30] if row["note"] else "—"
        amt    = _inr(row["amount"])
        lines.append(
            f"{emoji} *{sign}{amt}*  _{row['category']}_\n"
            f"   📅 {d_str}  📝 {note}"
        )

    # Paginate: build messages of ≤ 4000 chars
    messages = []
    current  = header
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


def build_transactions_csv(raw_rows: list[dict], year: int, month: int) -> tuple[io.BytesIO | None, str]:
    """
    Build a CSV file for all transactions in a month.
    Returns (BytesIO, filename) or (None, "") if no data.
    """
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
    fname = f"transactions_{year}_{month:02d}.csv"
    return buf, fname
