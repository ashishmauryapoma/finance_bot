"""
Formatting helpers for Telegram message replies.
"""

from datetime import datetime

CATEGORY_EMOJI = {
    "Food & Drinks":        "🍽️",
    "Transport":            "🚗",
    "Housing & Utilities":  "💡",
    "Health":               "💊",
    "Shopping":             "🛍️",
    "Entertainment":        "🎬",
    "Salary":               "💼",
    "Business":             "💻",
    "Investment Returns":   "📈",
    "Pocket Money":         "👛",
    "Refunds & Cashback":   "💸",
    "Other":                "📌",
    "Other Income":         "📌",
    "Goal Saving":          "🎯",
    "Goal Refund":          "↩️",
}

TYPE_EMOJI = {
    "expense": "📤",
    "income":  "📥",
}


def _cat_emoji(category: str) -> str:
    return CATEGORY_EMOJI.get(category, "📌")


def _type_emoji(t: str) -> str:
    return TYPE_EMOJI.get(t.lower(), "💰")


def format_recent(rows: list) -> str:
    if not rows:
        return "📭 *No transactions found.*"

    lines = ["📋 *Recent Transactions*\n" + "─" * 28]

    for row in rows[:10]:
        t = str(row.get("Type", "expense")).lower()
        amount = row.get("Amount", 0)
        category = str(row.get("Category", "Other"))
        note = str(row.get("Note", ""))
        date = str(row.get("Date", ""))

        try:
            amount_fmt = f"₹{float(amount):,.0f}"
        except (ValueError, TypeError):
            amount_fmt = f"₹{amount}"

        sign = "+" if t == "income" else "-"
        emoji = _type_emoji(t)
        cat_icon = _cat_emoji(category)

        line = (
            f"{emoji} *{sign}{amount_fmt}*  {cat_icon} {category}\n"
            f"   📅 {date}  |  📝 {note[:30]}"
        )
        lines.append(line)

    lines.append("─" * 28)
    lines.append(f"_Showing last {len(rows)} transactions_")
    return "\n\n".join(lines)
