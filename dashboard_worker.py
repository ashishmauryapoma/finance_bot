"""
dashboard_worker.py — Isolated matplotlib renderer.

Invoked as a subprocess by analytics_handler.py.
Reads JSON payload from stdin, writes PNG bytes to stdout.
Crashes here don't affect the gunicorn worker.
"""

import sys
import json
import io
import gc
from datetime import date, datetime, timezone, timedelta

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import matplotlib.gridspec as gridspec
import matplotlib.ticker as mticker
import numpy as np

_IST = timezone(timedelta(hours=5, minutes=30))

# ── Theme ─────────────────────────────────────────────────────────────────────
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
_CAT_COLORS   = [
    "#e74c3c", "#3498db", "#f39c12", "#9b59b6", "#1abc9c",
    "#e67e22", "#2ecc71", "#e91e63", "#00bcd4", "#95a5a6",
]


def _inr(amount: float) -> str:
    if amount >= 1_00_000:
        return f"\u20b9{amount/1_00_000:.1f}L"
    if amount >= 1_000:
        return f"\u20b9{amount:,.0f}"
    return f"\u20b9{amount:.0f}"


def _style_ax(ax, title: str = ""):
    ax.set_facecolor("#fafbfc")
    ax.tick_params(colors=_TEXT_DARK, labelsize=7)
    for spine in ax.spines.values():
        spine.set_edgecolor(_GRID_LIGHT)
    ax.yaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: _inr(x)))
    ax.grid(axis="y", color=_GRID_LIGHT, linestyle="--", alpha=0.6, zorder=0)
    if title:
        ax.set_title(title, fontsize=9, color=_TEXT_DARK, weight="bold", pad=6)


def _draw_header(ax, title, subtitle, generated_at):
    ax.set_xlim(0, 1); ax.set_ylim(0, 1); ax.axis("off")
    ax.add_patch(mpatches.FancyBboxPatch(
        (0, 0), 1, 1, boxstyle="square,pad=0",
        facecolor=_HEADER_BG, edgecolor="none"))
    ax.text(0.5, 0.78, "\U0001f4b0 Finance Assistant",
            ha="center", va="center", fontsize=9, color="#aed6f1")
    ax.text(0.5, 0.48, title,
            ha="center", va="center", fontsize=15, color=_TEXT_LIGHT, weight="bold")
    ax.text(0.5, 0.20, subtitle,
            ha="center", va="center", fontsize=9, color="#aed6f1")
    ax.text(0.98, 0.08, f"Generated {generated_at}",
            ha="right", va="center", fontsize=6.5, color="#6c8ebf")


def _draw_card(ax, label, value, color, sub=""):
    ax.set_xlim(0, 1); ax.set_ylim(0, 1); ax.axis("off")
    ax.add_patch(mpatches.FancyBboxPatch(
        (0.05, 0.08), 0.90, 0.84, boxstyle="round,pad=0.025",
        facecolor=_CARD_BG, edgecolor=color, linewidth=2))
    ax.text(0.5, 0.78, label, ha="center", va="center", fontsize=8.5, color="#7f8c8d")
    ax.text(0.5, 0.48, value, ha="center", va="center", fontsize=14, color=color, weight="bold")
    if sub:
        ax.text(0.5, 0.20, sub, ha="center", va="center", fontsize=7, color="#95a5a6", style="italic")


def _plot_daily_line(ax, by_date_raw, start_str, end_str, title):
    start = date.fromisoformat(start_str)
    end   = date.fromisoformat(end_str)
    # by_date_raw has string keys (JSON serialised dates)
    by_date = {date.fromisoformat(k): v for k, v in by_date_raw.items()}
    days   = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    values = [by_date.get(d, 0.0) for d in days]
    step   = max(1, len(days) // 8)
    labels = [d.strftime("%d\n%a") if len(days) <= 14 else d.strftime("%d") for d in days]
    x = np.arange(len(days))
    ax.fill_between(x, values, alpha=0.12, color=_EXPENSE_RED)
    ax.plot(x, values, color=_EXPENSE_RED, linewidth=1.5, zorder=3)
    ax.scatter(x, values, color=_EXPENSE_RED, s=18, zorder=4)
    ax.set_xticks(x[::step])
    ax.set_xticklabels(labels[::step], fontsize=6.5, color=_TEXT_DARK)
    _style_ax(ax, title)


def _plot_donut(ax, by_category, title):
    if not by_category:
        ax.text(0.5, 0.5, "No expenses", ha="center", va="center",
                transform=ax.transAxes, color=_TEXT_DARK, fontsize=10)
        ax.axis("off")
        ax.set_title(title, fontsize=9, color=_TEXT_DARK, weight="bold", pad=6)
        return
    items = sorted(by_category.items(), key=lambda x: x[1], reverse=True)[:8]
    if len(by_category) > 8:
        rest = sum(v for k, v in sorted(by_category.items(), key=lambda x: x[1], reverse=True)[8:])
        if rest > 0:
            items.append(("Other", rest))
    cats  = [i[0] for i in items]
    vals  = [i[1] for i in items]
    wedges, _, autotexts = ax.pie(
        vals, colors=_CAT_COLORS[:len(cats)], startangle=90, pctdistance=0.78,
        autopct=lambda p: f"{p:.0f}%" if p > 6 else "",
        wedgeprops={"width": 0.52, "edgecolor": "#fff", "linewidth": 1.2},
    )
    for t in autotexts:
        t.set_fontsize(6.5); t.set_color(_TEXT_DARK)
    ax.text(0, 0, _inr(sum(vals)), ha="center", va="center",
            fontsize=9, weight="bold", color=_TEXT_DARK)
    ax.legend(wedges, [f"{c}  {_inr(v)}" for c, v in zip(cats, vals)],
              loc="lower center", bbox_to_anchor=(0.5, -0.28),
              ncol=2, fontsize=6, framealpha=0, labelcolor=_TEXT_DARK)
    ax.set_title(title, fontsize=9, color=_TEXT_DARK, weight="bold", pad=6)


def _plot_bar3(ax, income, expense, title):
    net    = income - expense
    labels = ["Income", "Expenses", "Net"]
    values = [income, expense, abs(net)]
    colors = [_INCOME_GREEN, _EXPENSE_RED,
              _SAVINGS_TEAL if net >= 0 else _EXPENSE_RED]
    bars = ax.bar(labels, values, color=colors, width=0.45, zorder=3)
    top  = max(income, expense) or 1
    for bar, val in zip(bars, [income, expense, net]):
        ax.text(bar.get_x() + bar.get_width() / 2,
                bar.get_height() + top * 0.025,
                _inr(val), ha="center", fontsize=7, color=_TEXT_DARK, weight="bold")
    ax.set_xticklabels(labels, fontsize=8, color=_TEXT_DARK)
    _style_ax(ax, title)


def _plot_comparison(ax, cur, prev, label_cur, label_prev, title):
    x, w = np.arange(2), 0.28
    cv   = [cur["income"],  cur["expense"]]
    pv   = [prev["income"], prev["expense"]]
    b1   = ax.bar(x - w / 2, pv, w, label=label_prev,
                  color=["#82e0aa", "#f1948a"], zorder=3, alpha=0.75)
    b2   = ax.bar(x + w / 2, cv, w, label=label_cur,
                  color=[_INCOME_GREEN, _EXPENSE_RED], zorder=3)
    ax.set_xticks(x)
    ax.set_xticklabels(["Income", "Expenses"], fontsize=8, color=_TEXT_DARK)
    top = max(max(cv), max(pv)) if max(cv + pv) > 0 else 1
    for bar, val in zip(list(b1) + list(b2), pv + cv):
        if val > 0:
            ax.text(bar.get_x() + bar.get_width() / 2,
                    bar.get_height() + top * 0.02,
                    _inr(val), ha="center", fontsize=6.5, color=_TEXT_DARK)
    ax.legend(fontsize=7, framealpha=0.85)
    _style_ax(ax, title)


def _plot_monthly_trend(ax, months_data, title):
    labels   = [m[0] for m in months_data]
    incomes  = [m[1] for m in months_data]
    expenses = [m[2] for m in months_data]
    x, w = np.arange(len(labels)), 0.32
    ax.bar(x - w / 2, incomes,  w, color=_INCOME_GREEN, label="Income",   zorder=3)
    ax.bar(x + w / 2, expenses, w, color=_EXPENSE_RED,  label="Expenses", zorder=3)
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=6.5, rotation=30, color=_TEXT_DARK)
    ax.legend(fontsize=7, framealpha=0.85)
    _style_ax(ax, title)


def _draw_insights(ax, insights):
    ax.set_xlim(0, 1); ax.set_ylim(0, 1); ax.axis("off")
    ax.add_patch(mpatches.FancyBboxPatch(
        (0.005, 0.08), 0.99, 0.84, boxstyle="round,pad=0.01",
        facecolor="#eaf4fb", edgecolor="#2980b9", linewidth=1.2))
    ax.text(0.012, 0.74, "\U0001f4a1 Key Insights",
            fontsize=9, color="#1a5276", weight="bold", va="center")
    for i, txt in enumerate(insights[:3]):
        ax.text(0.02 + i * 0.34, 0.33, f"\u2022 {txt}",
                fontsize=7.5, color=_TEXT_DARK, va="center")


def render(payload: dict) -> bytes:
    cur        = payload["cur"]
    prev       = payload["prev"]
    title      = payload["title"]
    subtitle   = payload["subtitle"]
    label_cur  = payload["label_cur"]
    label_prev = payload["label_prev"]
    date_start = payload["date_start"]
    date_end   = payload["date_end"]
    period     = payload["period"]
    chart_mode = payload.get("chart_mode", "comparison")   # "comparison" | "monthly_trend"
    monthly_data = payload.get("monthly_data", [])

    generated_at   = datetime.now(_IST).strftime("%d %b %Y, %I:%M %p IST")
    days_in_period = max(
        (date.fromisoformat(date_end) - date.fromisoformat(date_start)).days + 1, 1)
    avg_daily  = cur["expense"] / days_in_period
    savings_pct = cur["net"] / cur["income"] * 100 if cur["income"] > 0 else 0.0

    fig = plt.figure(figsize=(10, 7), facecolor=_DASHBOARD_BG)
    outer = gridspec.GridSpec(
        4, 1, figure=fig,
        height_ratios=[0.75, 0.95, 4.8, 0.75],
        hspace=0.32, left=0.04, right=0.96, top=0.97, bottom=0.03,
    )

    # Header
    _draw_header(fig.add_subplot(outer[0]), title, subtitle, generated_at)

    # Cards
    card_gs = gridspec.GridSpecFromSubplotSpec(1, 4, subplot_spec=outer[1], wspace=0.28)
    for col, (lbl, val, col_c, sub) in enumerate([
        ("Total Income",       _inr(cur["income"]),  _INCOME_GREEN, ""),
        ("Total Expenses",     _inr(cur["expense"]), _EXPENSE_RED,  ""),
        ("Net Savings",        _inr(cur["net"]),      _SAVINGS_TEAL, f"{savings_pct:.1f}% of income"),
        ("Avg Daily Spending", _inr(avg_daily),       _AVG_PURPLE,   f"over {days_in_period} days"),
    ]):
        _draw_card(fig.add_subplot(card_gs[col]), lbl, val, col_c, sub)

    # 2×2 charts
    chart_gs = gridspec.GridSpecFromSubplotSpec(
        2, 2, subplot_spec=outer[2], wspace=0.26, hspace=0.52)

    _plot_daily_line(fig.add_subplot(chart_gs[0, 0]),
                     cur["by_date"], date_start, date_end, "Daily Spending Trend")
    _plot_donut(fig.add_subplot(chart_gs[0, 1]),
                cur["by_category"], "Expense Categories")

    ax_bl = fig.add_subplot(chart_gs[1, 0])
    if chart_mode == "monthly_trend":
        _plot_monthly_trend(ax_bl, monthly_data, "Monthly Expense Trend")
    else:
        _plot_bar3(ax_bl, cur["income"], cur["expense"], "Income vs Expenses")

    ax_br = fig.add_subplot(chart_gs[1, 1])
    _plot_comparison(ax_br, cur, prev, label_cur, label_prev, f"vs {label_prev}")

    # Insights
    insights = []
    if cur["income"] > 0:
        pct = cur["net"] / cur["income"] * 100
        insights.append(
            f"Saved {_inr(cur['net'])} ({pct:.1f}%)" if cur["net"] >= 0
            else f"Overspent by {_inr(abs(cur['net']))}"
        )
    if cur["by_category"]:
        top = max(cur["by_category"], key=cur["by_category"].get)
        insights.append(f"{top}: {_inr(cur['by_category'][top])}")
    if prev["expense"] > 0 and cur["expense"] > 0:
        chg = (cur["expense"] - prev["expense"]) / prev["expense"] * 100
        insights.append(f"Spending {'up' if chg > 0 else 'down'} {abs(chg):.1f}% vs prev {period}")
    _draw_insights(fig.add_subplot(outer[3]), insights)

    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=90, bbox_inches="tight",
                facecolor=_DASHBOARD_BG, edgecolor="none")
    plt.close(fig)
    gc.collect()
    return buf.getvalue()


def render_transactions(payload: dict) -> bytes:
    """
    Transactions dashboard layout:
      Row 0 — header (title + period)
      Row 1 — 3 summary cards (income / expenses / net)
      Row 2 — left: donut by category  |  right: daily spending bar
      Row 3 — recent transactions table
    """
    month_label = payload["month_label"]
    date_start  = payload["date_start"]
    date_end    = payload["date_end"]
    income      = payload["income"]
    expense     = payload["expense"]
    net         = payload["net"]
    count       = payload["count"]
    by_category = payload["by_category"]
    by_date     = payload["by_date"]
    rows        = payload["rows"]          # list of {date, type, category, amount, note}

    generated_at = datetime.now(_IST).strftime("%d %b %Y, %I:%M %p IST")
    net_color    = _SAVINGS_TEAL if net >= 0 else _EXPENSE_RED

    fig = plt.figure(figsize=(10, 10), facecolor=_DASHBOARD_BG)
    outer = gridspec.GridSpec(
        4, 1, figure=fig,
        height_ratios=[0.65, 0.75, 3.2, 4.0],
        hspace=0.30, left=0.04, right=0.96, top=0.97, bottom=0.03,
    )

    # ── Header ────────────────────────────────────────────────────────────────
    _draw_header(fig.add_subplot(outer[0]),
                 f"Transactions — {month_label}",
                 f"{count} transaction{'s' if count != 1 else ''}  •  "
                 f"{date_start} to {date_end}",
                 generated_at)

    # ── 3 summary cards ───────────────────────────────────────────────────────
    card_gs = gridspec.GridSpecFromSubplotSpec(1, 3, subplot_spec=outer[1], wspace=0.28)
    for col, (lbl, val, col_c) in enumerate([
        ("Total Income",   _inr(income),  _INCOME_GREEN),
        ("Total Expenses", _inr(expense), _EXPENSE_RED),
        ("Net",            _inr(net),     net_color),
    ]):
        _draw_card(fig.add_subplot(card_gs[col]), lbl, val, col_c)

    # ── Charts row ────────────────────────────────────────────────────────────
    chart_gs = gridspec.GridSpecFromSubplotSpec(1, 2, subplot_spec=outer[2], wspace=0.28)

    _plot_donut(fig.add_subplot(chart_gs[0]), by_category, "Expenses by Category")

    # Daily spending bar chart
    ax_bar = fig.add_subplot(chart_gs[1])
    if by_date:
        dates  = sorted(by_date.keys())
        values = [by_date[d] for d in dates]
        # Show only day numbers on x-axis
        labels = [d[8:10] for d in dates]  # "2026-12-05" → "05"
        step   = max(1, len(dates) // 10)
        x      = list(range(len(dates)))
        ax_bar.bar(x, values, color=_EXPENSE_RED, alpha=0.75, zorder=3)
        ax_bar.set_xticks(x[::step])
        ax_bar.set_xticklabels(labels[::step], fontsize=6.5, color=_TEXT_DARK)
        _style_ax(ax_bar, "Daily Spending")
    else:
        ax_bar.text(0.5, 0.5, "No expense data", ha="center", va="center",
                    transform=ax_bar.transAxes, color=_TEXT_DARK, fontsize=10)
        ax_bar.axis("off")
        ax_bar.set_title("Daily Spending", fontsize=9, color=_TEXT_DARK,
                         weight="bold", pad=6)

    # ── Transactions table ────────────────────────────────────────────────────
    ax_tbl = fig.add_subplot(outer[3])
    ax_tbl.axis("off")
    ax_tbl.set_facecolor(_DASHBOARD_BG)

    if rows:
        ax_tbl.text(0.0, 0.98, "📋  Recent Transactions",
                    fontsize=9, color=_TEXT_DARK, weight="bold",
                    va="top", transform=ax_tbl.transAxes)

        col_widths = [0.11, 0.09, 0.26, 0.14, 0.40]
        headers    = ["Date", "Type", "Category", "Amount", "Note"]
        col_x      = [0.0]
        for w in col_widths[:-1]:
            col_x.append(col_x[-1] + w)

        # Header row
        y = 0.90
        for hdr, cx in zip(headers, col_x):
            ax_tbl.text(cx, y, hdr, fontsize=7.5, color=_HEADER_BG,
                        weight="bold", va="top", transform=ax_tbl.transAxes)

        ax_tbl.plot([0.0, 1.0], [y - 0.015, y - 0.015],
                    color=_GRID_LIGHT, linewidth=0.8,
                    transform=ax_tbl.transAxes, clip_on=False)

        # Data rows — max 20 to keep readable
        row_h = 0.044
        for i, r in enumerate(rows[:20]):
            yr = y - 0.04 - i * row_h
            if yr < 0.02:
                break
            bg = "#f0f4f8" if i % 2 == 0 else _DASHBOARD_BG
            ax_tbl.add_patch(mpatches.FancyBboxPatch(
                (0.0, yr - 0.005), 1.0, row_h - 0.004,
                boxstyle="square,pad=0", facecolor=bg, edgecolor="none",
                transform=ax_tbl.transAxes, zorder=0,
            ))
            t_color = _INCOME_GREEN if r["type"] == "income" else _EXPENSE_RED
            sign    = "+" if r["type"] == "income" else "-"
            cells   = [
                r["date"][5:],          # MM-DD
                r["type"].capitalize(),
                r["category"][:22],
                f"{sign}{_inr(r['amount'])}",
                r["note"][:35] if r["note"] else "—",
            ]
            for cell, cx in zip(cells, col_x):
                ax_tbl.text(cx, yr + row_h * 0.35, cell,
                            fontsize=6.8, color=t_color if cx == col_x[3] else _TEXT_DARK,
                            va="center", transform=ax_tbl.transAxes)

        if len(rows) > 20:
            ax_tbl.text(0.5, 0.01, f"… and {len(rows) - 20} more transactions",
                        ha="center", fontsize=7, color="#7f8c8d",
                        style="italic", transform=ax_tbl.transAxes)
    else:
        ax_tbl.text(0.5, 0.5, "No transactions found for this period.",
                    ha="center", va="center", fontsize=11,
                    color="#7f8c8d", transform=ax_tbl.transAxes)

    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=90, bbox_inches="tight",
                facecolor=_DASHBOARD_BG, edgecolor="none")
    plt.close(fig)
    gc.collect()
    return buf.getvalue()


if __name__ == "__main__":
    try:
        payload   = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        mode      = payload.get("mode", "summary")
        if mode == "transactions":
            png_bytes = render_transactions(payload)
        else:
            png_bytes = render(payload)
        sys.stdout.buffer.write(png_bytes)
        sys.stdout.buffer.flush()
    except Exception as e:
        sys.stderr.write(f"dashboard_worker error: {e}\n")
        sys.exit(1)
