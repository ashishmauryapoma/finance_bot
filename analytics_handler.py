"""
analytics_handler.py — Unified professional dashboard reports.

Generates one complete dashboard image per report (weekly/monthly/yearly).
Layout: header → 4 metric cards → 2×2 chart grid → insights bar.
"""

import io
import logging
from datetime import datetime, timezone, timedelta, date

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import matplotlib.gridspec as gridspec
import matplotlib.ticker as mticker
import matplotlib.font_manager as _fm
# Pre-warm the font cache at import time so it doesn't stall the first request
try:
    _fm.fontManager.findfont("DejaVu Sans")
except Exception:
    pass
import pandas as pd
import numpy as np

logger = logging.getLogger(__name__)

_IST = timezone(timedelta(hours=5, minutes=30))

# ── Dashboard theme ───────────────────────────────────────────────────────────
_HEADER_BG    = "#1e3a5f"
_DASHBOARD_BG = "#f4f6f9"
_CARD_BG      = "#ffffff"
_TEXT_DARK    = "#2c3e50"
_TEXT_LIGHT   = "#ecf0f1"
_INCOME_GREEN = "#27ae60"
_EXPENSE_RED  = "#e74c3c"
_SAVINGS_TEAL = "#16a085"
_AVG_PURPLE   = "#8e44ad"
_GRID_LIGHT   = "#d5dbdb"

_CAT_COLORS = [
    "#e74c3c", "#3498db", "#f39c12", "#9b59b6", "#1abc9c",
    "#e67e22", "#2ecc71", "#e91e63", "#00bcd4", "#95a5a6",
]


# ─────────────────────────────────────────────────────────────────────────────
# Utilities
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


def _fig_to_bytes(fig) -> io.BytesIO:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=130, bbox_inches="tight",
                facecolor=_DASHBOARD_BG, edgecolor="none")
    buf.seek(0)
    plt.close(fig)
    return buf


# ─────────────────────────────────────────────────────────────────────────────
# Date range helpers
# ─────────────────────────────────────────────────────────────────────────────

def _week_range():
    today = _ist_today()
    start = today - timedelta(days=today.weekday())
    return start, start + timedelta(days=6)


def _prev_week_range():
    start, _ = _week_range()
    end   = start - timedelta(days=1)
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
    by_date = (df[df["type"] != "income"]
               .groupby(df["date"].dt.date)["amount"].sum().to_dict())
    return {"income": round(inc, 2), "expense": round(exp, 2),
            "net": round(inc - exp, 2), "count": len(df),
            "by_category": by_cat, "by_date": by_date}


# ─────────────────────────────────────────────────────────────────────────────
# Dashboard drawing helpers
# ─────────────────────────────────────────────────────────────────────────────

def _draw_header(ax, title: str, subtitle: str, generated_at: str):
    ax.set_xlim(0, 1); ax.set_ylim(0, 1); ax.axis("off")
    rect = mpatches.FancyBboxPatch((0, 0), 1, 1, boxstyle="square,pad=0",
                                   facecolor=_HEADER_BG, edgecolor="none")
    ax.add_patch(rect)
    ax.text(0.5, 0.78, "\U0001f4b0 Finance Assistant",
            ha="center", va="center", fontsize=10, color="#aed6f1")
    ax.text(0.5, 0.48, title,
            ha="center", va="center", fontsize=18, color=_TEXT_LIGHT, weight="bold")
    ax.text(0.5, 0.20, subtitle,
            ha="center", va="center", fontsize=10, color="#aed6f1")
    ax.text(0.98, 0.08, f"Generated {generated_at}",
            ha="right", va="center", fontsize=7, color="#6c8ebf")


def _draw_metric_card(ax, label: str, value: str, color: str, sub: str = ""):
    ax.set_xlim(0, 1); ax.set_ylim(0, 1); ax.axis("off")
    rect = mpatches.FancyBboxPatch(
        (0.05, 0.08), 0.90, 0.84, boxstyle="round,pad=0.025",
        facecolor=_CARD_BG, edgecolor=color, linewidth=2.5)
    ax.add_patch(rect)
    ax.text(0.5, 0.78, label, ha="center", va="center",
            fontsize=9.5, color="#7f8c8d")
    ax.text(0.5, 0.48, value, ha="center", va="center",
            fontsize=17, color=color, weight="bold")
    if sub:
        ax.text(0.5, 0.22, sub, ha="center", va="center",
                fontsize=8, color="#95a5a6", style="italic")


def _style_ax(ax, title: str = ""):
    ax.set_facecolor("#fafbfc")
    ax.tick_params(colors=_TEXT_DARK, labelsize=8)
    for spine in ax.spines.values():
        spine.set_edgecolor(_GRID_LIGHT)
    ax.yaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: _inr(x)))
    ax.grid(axis="y", color=_GRID_LIGHT, linestyle="--", alpha=0.6, zorder=0)
    if title:
        ax.set_title(title, fontsize=10.5, color=_TEXT_DARK, weight="bold", pad=8)


def _plot_daily_line(ax, by_date: dict, start: date, end: date, title: str):
    days   = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    values = [by_date.get(d, 0.0) for d in days]
    step   = max(1, len(days) // 10)
    labels = [d.strftime("%d\n%a") if len(days) <= 14 else d.strftime("%d") for d in days]
    x = np.arange(len(days))
    ax.fill_between(x, values, alpha=0.12, color=_EXPENSE_RED)
    ax.plot(x, values, color=_EXPENSE_RED, linewidth=2, zorder=3)
    ax.scatter(x, values, color=_EXPENSE_RED, s=25, zorder=4)
    ax.set_xticks(x[::step])
    ax.set_xticklabels(labels[::step], fontsize=7, color=_TEXT_DARK)
    _style_ax(ax, title)


def _plot_donut(ax, by_category: dict, title: str):
    if not by_category:
        ax.text(0.5, 0.5, "No expenses", ha="center", va="center",
                transform=ax.transAxes, color=_TEXT_DARK, fontsize=11)
        ax.axis("off")
        ax.set_title(title, fontsize=10.5, color=_TEXT_DARK, weight="bold", pad=8)
        return
    items = sorted(by_category.items(), key=lambda x: x[1], reverse=True)
    if len(items) > 8:
        rest = sum(v for _, v in items[8:])
        items = items[:8]
        if rest > 0:
            items.append(("Other", rest))
    cats, vals = [i[0] for i in items], [i[1] for i in items]
    colors     = _CAT_COLORS[:len(cats)]
    wedges, _, autotexts = ax.pie(
        vals, colors=colors, startangle=90, pctdistance=0.78,
        autopct=lambda p: f"{p:.0f}%" if p > 5 else "",
        wedgeprops={"width": 0.52, "edgecolor": "#fff", "linewidth": 1.5},
    )
    for t in autotexts:
        t.set_fontsize(7); t.set_color(_TEXT_DARK)
    ax.text(0, 0, _inr(sum(vals)), ha="center", va="center",
            fontsize=11, weight="bold", color=_TEXT_DARK)
    ax.legend(wedges, [f"{c}  {_inr(v)}" for c, v in zip(cats, vals)],
              loc="lower center", bbox_to_anchor=(0.5, -0.28),
              ncol=2, fontsize=7, framealpha=0, labelcolor=_TEXT_DARK)
    ax.set_title(title, fontsize=10.5, color=_TEXT_DARK, weight="bold", pad=8)


def _plot_income_expense_net(ax, income: float, expense: float, title: str):
    net    = income - expense
    labels = ["Income", "Expenses", "Net"]
    values = [income, expense, abs(net)]
    colors = [_INCOME_GREEN, _EXPENSE_RED,
               _SAVINGS_TEAL if net >= 0 else _EXPENSE_RED]
    bars = ax.bar(labels, values, color=colors, width=0.5, zorder=3)
    top  = max(income, expense) or 1
    for bar, val in zip(bars, [income, expense, net]):
        ax.text(bar.get_x() + bar.get_width() / 2,
                bar.get_height() + top * 0.025,
                _inr(val), ha="center", fontsize=8,
                color=_TEXT_DARK, weight="bold")
    ax.set_xticklabels(labels, fontsize=9, color=_TEXT_DARK)
    _style_ax(ax, title)


def _plot_comparison(ax, cur: dict, prev: dict,
                      label_cur: str, label_prev: str, title: str):
    x, w = np.arange(2), 0.3
    cv = [cur["income"],  cur["expense"]]
    pv = [prev["income"], prev["expense"]]
    b1 = ax.bar(x - w / 2, pv, w, label=label_prev,
                color=["#82e0aa", "#f1948a"], zorder=3, alpha=0.75)
    b2 = ax.bar(x + w / 2, cv, w, label=label_cur,
                color=[_INCOME_GREEN, _EXPENSE_RED], zorder=3)
    ax.set_xticks(x)
    ax.set_xticklabels(["Income", "Expenses"], fontsize=9, color=_TEXT_DARK)
    top = max(max(cv), max(pv)) if max(cv + pv) > 0 else 1
    for bar, val in zip(list(b1) + list(b2), pv + cv):
        if val > 0:
            ax.text(bar.get_x() + bar.get_width() / 2,
                    bar.get_height() + top * 0.02,
                    _inr(val), ha="center", fontsize=7, color=_TEXT_DARK)
    ax.legend(fontsize=8, framealpha=0.85)
    _style_ax(ax, title)


def _plot_monthly_trend(ax, months_data: list, title: str):
    labels   = [m[0] for m in months_data]
    incomes  = [m[1] for m in months_data]
    expenses = [m[2] for m in months_data]
    x, w = np.arange(len(labels)), 0.35
    ax.bar(x - w / 2, incomes,  w, color=_INCOME_GREEN, label="Income",   zorder=3)
    ax.bar(x + w / 2, expenses, w, color=_EXPENSE_RED,  label="Expenses", zorder=3)
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=7, rotation=30, color=_TEXT_DARK)
    ax.legend(fontsize=8, framealpha=0.85)
    _style_ax(ax, title)


def _draw_insights(ax, insights: list):
    ax.set_xlim(0, 1); ax.set_ylim(0, 1); ax.axis("off")
    rect = mpatches.FancyBboxPatch(
        (0.005, 0.08), 0.99, 0.84, boxstyle="round,pad=0.01",
        facecolor="#eaf4fb", edgecolor="#2980b9", linewidth=1.5)
    ax.add_patch(rect)
    ax.text(0.012, 0.74, "\U0001f4a1 Key Insights",
            fontsize=10, color="#1a5276", weight="bold", va="center")
    for i, txt in enumerate(insights[:3]):
        ax.text(0.02 + i * 0.34, 0.33, f"\u2022 {txt}",
                fontsize=8.5, color=_TEXT_DARK, va="center")


def _build_insights(cur: dict, prev: dict, period: str) -> list:
    out = []
    if cur["income"] > 0:
        pct = cur["net"] / cur["income"] * 100
        if cur["net"] >= 0:
            out.append(f"You saved {_inr(cur['net'])} ({pct:.1f}% of income) this {period}")
        else:
            out.append(f"Overspent by {_inr(abs(cur['net']))} this {period}")
    if cur["by_category"]:
        top = max(cur["by_category"], key=cur["by_category"].get)
        out.append(f"{top} is your top expense ({_inr(cur['by_category'][top])})")
    if prev["expense"] > 0 and cur["expense"] > 0:
        chg = (cur["expense"] - prev["expense"]) / prev["expense"] * 100
        d   = "up" if chg > 0 else "down"
        out.append(f"Spending is {d} {abs(chg):.1f}% vs previous {period}")
    return out[:3]


# ─────────────────────────────────────────────────────────────────────────────
# Core dashboard builder
# ─────────────────────────────────────────────────────────────────────────────

def _build_dashboard(title: str, subtitle: str,
                     cur: dict, prev: dict,
                     label_cur: str, label_prev: str,
                     date_start: date, date_end: date,
                     period: str,
                     bottom_left_fn=None,
                     bottom_right_fn=None) -> io.BytesIO:
    """
    Render a full dashboard:
      Row 0 — header
      Row 1 — 4 metric cards
      Row 2 — 2×2 chart grid
      Row 3 — insights bar
    """
    generated_at   = datetime.now(_IST).strftime("%d %b %Y, %I:%M %p IST")
    days_in_period = max((date_end - date_start).days + 1, 1)
    avg_daily      = cur["expense"] / days_in_period
    savings_pct    = cur["net"] / cur["income"] * 100 if cur["income"] > 0 else 0.0

    fig = plt.figure(figsize=(16, 11), facecolor=_DASHBOARD_BG)
    outer = gridspec.GridSpec(
        4, 1, figure=fig,
        height_ratios=[0.9, 1.1, 5.5, 0.9],
        hspace=0.35, left=0.04, right=0.96, top=0.97, bottom=0.03,
    )

    # ── Header ────────────────────────────────────────────────────────────────
    ax_hdr = fig.add_subplot(outer[0])
    _draw_header(ax_hdr, title, subtitle, generated_at)

    # ── Metric cards ──────────────────────────────────────────────────────────
    card_gs = gridspec.GridSpecFromSubplotSpec(1, 4, subplot_spec=outer[1], wspace=0.3)
    cards = [
        ("Total Income",       _inr(cur["income"]),  _INCOME_GREEN, ""),
        ("Total Expenses",     _inr(cur["expense"]), _EXPENSE_RED,  ""),
        ("Net Savings",        _inr(cur["net"]),      _SAVINGS_TEAL,
         f"{savings_pct:.1f}% of income"),
        ("Avg Daily Spending", _inr(avg_daily),       _AVG_PURPLE,
         f"over {days_in_period} days"),
    ]
    for col, (lbl, val, col_c, sub) in enumerate(cards):
        _draw_metric_card(fig.add_subplot(card_gs[col]), lbl, val, col_c, sub)

    # ── 2×2 Charts ────────────────────────────────────────────────────────────
    chart_gs = gridspec.GridSpecFromSubplotSpec(
        2, 2, subplot_spec=outer[2], wspace=0.28, hspace=0.55)

    ax_tl = fig.add_subplot(chart_gs[0, 0])
    _plot_daily_line(ax_tl, cur["by_date"], date_start, date_end, "Daily Spending Trend")

    ax_tr = fig.add_subplot(chart_gs[0, 1])
    _plot_donut(ax_tr, cur["by_category"], "Expense Categories")

    ax_bl = fig.add_subplot(chart_gs[1, 0])
    if bottom_left_fn:
        bottom_left_fn(ax_bl)
    else:
        _plot_income_expense_net(ax_bl, cur["income"], cur["expense"], "Income vs Expenses")

    ax_br = fig.add_subplot(chart_gs[1, 1])
    if bottom_right_fn:
        bottom_right_fn(ax_br)
    else:
        _plot_comparison(ax_br, cur, prev, label_cur, label_prev,
                         f"vs {label_prev}")

    # ── Insights ──────────────────────────────────────────────────────────────
    ax_ins = fig.add_subplot(outer[3])
    _draw_insights(ax_ins, _build_insights(cur, prev, period))

    return _fig_to_bytes(fig)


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
    top_day     = top_day_e[0].strftime("%A, %d %b") if top_day_e[0] else "\u2014"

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

    dashboard = None
    try:
        dashboard = _build_dashboard(
            title="Weekly Financial Report",
            subtitle=f"{start.strftime('%d %b')} \u2013 {end.strftime('%d %b, %Y')}",
            cur=cur, prev=prev,
            label_cur="This Week", label_prev="Last Week",
            date_start=start, date_end=end,
            period="week",
        )
    except Exception as e:
        logger.error(f"Weekly dashboard error: {e}", exc_info=True)

    return {"text": text, "dashboard": dashboard}


def build_monthly_report(raw_rows: list, year: int, month: int) -> dict:
    df = _build_df(raw_rows)
    start, end = _month_range(year, month)
    ps,    pe  = _prev_month_range(year, month)
    cur  = _aggregate(_filter(df, start, end))
    prev = _aggregate(_filter(df, ps, pe))

    days_in = (end - start).days + 1
    avg_daily   = cur["expense"] / days_in
    savings_pct = cur["net"] / cur["income"] * 100 if cur["income"] > 0 else 0
    top_cat     = max(cur["by_category"], key=cur["by_category"].get) \
                  if cur["by_category"] else "\u2014"
    top_day_e   = max(cur["by_date"].items(), key=lambda x: x[1]) \
                  if cur["by_date"] else (None, 0)
    top_day     = top_day_e[0].strftime("%d %b") if top_day_e[0] else "\u2014"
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

    dashboard = None
    try:
        dashboard = _build_dashboard(
            title="Monthly Financial Report",
            subtitle=month_lbl,
            cur=cur, prev=prev,
            label_cur=month_lbl, label_prev=prev_lbl,
            date_start=start, date_end=end,
            period="month",
        )
    except Exception as e:
        logger.error(f"Monthly dashboard error: {e}", exc_info=True)

    return {"text": text, "dashboard": dashboard}


def build_yearly_report(raw_rows: list, year: int) -> dict:
    df = _build_df(raw_rows)
    start, end = _year_range(year)
    cur  = _aggregate(_filter(df, start, end))

    # Monthly breakdown for charts
    monthly = []
    for m in range(1, 13):
        ms, me = _month_range(year, m)
        agg    = _aggregate(_filter(df, ms, me))
        monthly.append((date(year, m, 1).strftime("%b"), agg["income"], agg["expense"]))

    month_exp   = {m[0]: m[2] for m in monthly}
    hi_month    = max(month_exp, key=month_exp.get)
    lo_data     = {k: v for k, v in month_exp.items() if v > 0}
    lo_month    = min(lo_data, key=lo_data.get) if lo_data else "\u2014"
    avg_mon_exp = cur["expense"] / 12
    top_cat     = max(cur["by_category"], key=cur["by_category"].get) \
                  if cur["by_category"] else "\u2014"
    net_icon    = "🟢" if cur["net"] >= 0 else "🔴"

    # Prev year for comparison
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

    dashboard = None
    try:
        def bl_fn(ax):
            _plot_monthly_trend(ax, monthly, "Monthly Expense Trend")

        def br_fn(ax):
            _plot_comparison(ax, cur, prev,
                             str(year), str(year - 1),
                             f"{year} vs {year - 1}")

        dashboard = _build_dashboard(
            title=f"Yearly Financial Report — {year}",
            subtitle=f"January \u2013 December {year}",
            cur=cur, prev=prev,
            label_cur=str(year), label_prev=str(year - 1),
            date_start=start, date_end=end,
            period="year",
            bottom_left_fn=bl_fn,
            bottom_right_fn=br_fn,
        )
    except Exception as e:
        logger.error(f"Yearly dashboard error: {e}", exc_info=True)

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
