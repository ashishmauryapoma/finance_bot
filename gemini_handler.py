"""
Gemini handler — extract structured transaction data from natural language.
Uses gemini-3.5-flash-lite (primary) with gemini-3.8-flash as fallback.
"""

import os
import json
import asyncio
import logging
import time
from google import genai
from google.genai import types
from dotenv import load_dotenv

load_dotenv()
logger = logging.getLogger(__name__)

# ─────────────────────────────────────────────────────────────────────────────
# Category lists
# ─────────────────────────────────────────────────────────────────────────────

EXPENSE_CATEGORIES = [
    "Rent",
    "Home Loan / Mortgage",
    "Electricity Bill",
    "Water Bill",
    "Gas Cylinder / Gas Bill",
    "Internet / Wi-Fi",
    "Mobile Recharge",
    "Groceries",
    "Vegetables & Fruits",
    "Milk & Dairy",
    "Eating Out / Restaurants",
    "Fast Food",
    "Tea / Coffee",
    "Snacks",
    "Fuel / Petrol",
    "Public Transport",
    "Cab / Taxi",
    "Vehicle Maintenance",
    "Car Insurance",
    "Bike Insurance",
    "Medical Bills",
    "Medicines",
    "Health Insurance",
    "Gym Membership",
    "Sports Expenses",
    "School Fees",
    "College Fees",
    "Online Courses",
    "Books & Stationery",
    "Clothing",
    "Shoes & Footwear",
    "Personal Care",
    "Haircut / Salon",
    "Cosmetics",
    "Entertainment",
    "OTT Subscriptions",
    "Movie Tickets",
    "Gaming",
    "Travel",
    "Hotel Stay",
    "Gifts",
    "Donations / Charity",
    "Festivals & Celebrations",
    "EMI Payments",
    "Credit Card Bill",
    "Taxes",
    "Household Items",
    "Furniture",
    "Electronics Repair",
    "Other",
]

INCOME_CATEGORIES = [
    "Salary",
    "Freelancing",
    "Side Hustle",
    "Bonus",
    "Overtime Pay",
    "Commission",
    "Incentives",
    "Tips",
    "Rental Income",
    "Interest from Bank",
    "Fixed Deposit Interest",
    "Dividends",
    "Stock Market Profit",
    "Mutual Fund Returns",
    "Cryptocurrency Profit",
    "Pension",
    "Scholarship",
    "Stipend",
    "Cashback Rewards",
    "Refunds",
    "Gift Received",
    "Pocket Money",
    "Allowance",
    "Royalties",
    "Affiliate Marketing",
    "YouTube Revenue",
    "Blogging Income",
    "Ad Revenue",
    "Online Course Sales",
    "E-book Sales",
    "Consulting Income",
    "Coaching / Tuition",
    "Farming Income",
    "Livestock Sales",
    "Reselling Profit",
    "Cashback from Credit Card",
    "Lottery Winnings",
    "Insurance Claim",
    "Government Benefits",
    "Tax Refund",
    "Crowdfunding Received",
    "Sponsorship Income",
    "Event Earnings",
    "Photography Income",
    "App Revenue",
    "Software Sales",
    "Donation Received",
    "Profit Sharing",
]

# ─────────────────────────────────────────────────────────────────────────────
# Prompt builder
# ─────────────────────────────────────────────────────────────────────────────

_EXPENSE_LIST = "\n".join(f"  - {c}" for c in EXPENSE_CATEGORIES)
_INCOME_LIST  = "\n".join(f"  - {c}" for c in INCOME_CATEGORIES)

SYSTEM_PROMPT = f"""You are a financial transaction parser. The user will send a message in English or Hindi (or a mix) describing a financial transaction.

Your job:
1. Determine if it is an "expense" or "income".
2. Extract the amount (numeric only, no currency symbols).
3. Pick the SINGLE best matching category from the relevant list below.
4. Write a short clean note summarising the transaction.

EXPENSE categories (use one of these exactly if type is expense):
{_EXPENSE_LIST}

INCOME categories (use one of these exactly if type is income):
{_INCOME_LIST}

Rules:
- Always pick the CLOSEST matching category from the list. Never invent a new category.
- If nothing fits even loosely, use "Other" for expense or "Business Income" for income.
- Amount must be a plain number (e.g. 500, 1200.50). No commas, no symbols.
- If no amount is mentioned, return null for amount.
- Note should be concise (max 10 words), in English.
- If the message is not a financial transaction at all, return null.

Respond ONLY with a valid JSON object in this exact format (no markdown, no explanation):
{{"type": "expense" or "income", "category": "<exact category name>", "amount": <number or null>, "note": "<short note>"}}"""

GOAL_DETECT_PROMPT = """You are a financial assistant. The user will send a message in English or Hindi (or a mix).

Your job: Decide if the message is about saving money toward a goal (like "saved 2000 for trip", "goal mein 500 daala", "putting 1000 aside for goa").

If YES — return JSON with the amount and optional goal name/hint. Example:
{"is_goal_deposit": true, "amount": 2000, "goal_hint": "trip"}

If NO (it's a regular expense/income, or unrelated) — return:
{"is_goal_deposit": false, "amount": null, "goal_hint": null}

Rules:
- Amount must be a plain number. No symbols.
- goal_hint should be a short keyword or name if mentioned, otherwise null.
- If no amount is mentioned, return null for amount.
- Respond ONLY with valid JSON. No markdown, no explanation."""

# ─────────────────────────────────────────────────────────────────────────────
# Gemini client (lazy singleton)
# ─────────────────────────────────────────────────────────────────────────────

_client: genai.Client | None = None


def _get_client() -> genai.Client:
    global _client
    if _client is None:
        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key:
            raise ValueError("GEMINI_API_KEY is not set.")
        _client = genai.Client(api_key=api_key)
    return _client


def _get_model_chain() -> list[str]:
    """
    Returns the ordered list of models to try, primary first.
    Reads from env vars; falls back to sensible defaults.

    GEMINI_MODEL          — primary (default: gemini-3.5-flash-lite)
    GEMINI_FALLBACK_MODEL — override the entire chain as comma-separated list,
                            e.g. "gemini-3.5-flash-lite,gemini-3.8-flash,gemini-3.6-flash,gemini-2.0-flash-exp"
    """
    chain_env = os.getenv("GEMINI_FALLBACK_MODEL", "").strip()
    if chain_env:
        # If the env var contains commas, treat it as the full chain
        if "," in chain_env:
            return [m.strip() for m in chain_env.split(",") if m.strip()]

    primary  = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
    fallback = chain_env  # single value

    chain = [primary]
    # Built-in fallbacks after the primary
    defaults = [
        "gemini-3.8-flash",
        "gemini-3.6-flash",
        "gemini-3.5-flash-lite",
        "gemini-2.0-flash-lite",
    ]
    if fallback and fallback not in chain:
        chain.append(fallback)
    for m in defaults:
        if m not in chain:
            chain.append(m)

    return chain


# ─────────────────────────────────────────────────────────────────────────────
# Category validator — ensure Gemini's response matches your list exactly
# ─────────────────────────────────────────────────────────────────────────────

def _validate_category(txn_type: str, category: str) -> str:
    """
    If Gemini returns a category not in the list, fall back to the closest
    match by checking if any list item contains the returned string or vice
    versa.  Falls back to 'Other' / 'Business Income' if nothing matches.
    """
    cat_lower  = category.strip().lower()
    candidates = EXPENSE_CATEGORIES if txn_type == "expense" else INCOME_CATEGORIES

    # Exact match (case-insensitive)
    for c in candidates:
        if c.lower() == cat_lower:
            return c

    # Partial match
    for c in candidates:
        if cat_lower in c.lower() or c.lower() in cat_lower:
            return c

    logger.warning(f"Category '{category}' not in list for type '{txn_type}', using fallback.")
    return "Other" if txn_type == "expense" else "Business Income"


# ─────────────────────────────────────────────────────────────────────────────
# Retry helper — exponential backoff for 429 / 5xx
# ─────────────────────────────────────────────────────────────────────────────

_RETRYABLE_STATUS = {429, 500, 502, 503, 504}


def _is_retryable(exc: Exception) -> bool:
    """Return True if the exception looks like a transient API error."""
    msg = str(exc).lower()
    for code in ("429", "500", "502", "503", "504", "rate limit", "quota",
                 "service unavailable", "timeout", "connection"):
        if code in msg:
            return True
    return False


def _call_with_chain(fn, *args, **kwargs):
    """
    Try each model in the chain in order.
    For each model:
      - Attempt up to 2 tries with a short backoff on transient errors.
      - On success, return immediately.
      - On a retryable error after all tries, move to the next model.
      - On a non-retryable error, raise immediately (no point trying other models).
    Raises the last exception if every model in the chain fails.
    """
    chain     = _get_model_chain()
    last_exc: Exception | None = None

    for model in chain:
        delay = 1.5
        for attempt in range(2):          # 2 tries per model before moving on
            try:
                logger.info(f"Gemini: trying model '{model}' (attempt {attempt + 1})")
                return fn(*args, model_override=model, **kwargs)
            except Exception as exc:
                last_exc = exc
                if not _is_retryable(exc):
                    # Hard error (auth, bad request, etc.) — stop immediately
                    raise
                if attempt == 0:
                    logger.warning(
                        f"Gemini model '{model}' attempt {attempt + 1} failed: "
                        f"{exc!r} — retrying in {delay:.1f}s"
                    )
                    time.sleep(delay)
                    delay = min(delay * 2, 10.0)
                else:
                    logger.warning(
                        f"Gemini model '{model}' exhausted after 2 attempts — "
                        f"switching to next model"
                    )

    raise last_exc


# ─────────────────────────────────────────────────────────────────────────────
# Raw JSON extractor — strips accidental markdown fences
# ─────────────────────────────────────────────────────────────────────────────

def _parse_json_response(raw: str) -> dict:
    """
    Parse a JSON string from Gemini.  Strips ```json ... ``` fences if present.
    Raises json.JSONDecodeError on malformed input.
    """
    text = raw.strip()
    if text.startswith("```"):
        lines = text.split("\n")
        # Drop first line (``` or ```json) and last line (```)
        inner = lines[1:-1] if lines[-1].strip() == "```" else lines[1:]
        text = "\n".join(inner).strip()
    return json.loads(text)


# ─────────────────────────────────────────────────────────────────────────────
# Public async API
# ─────────────────────────────────────────────────────────────────────────────

async def detect_goal_deposit(text: str) -> dict | None:
    """
    Check if the message is a goal saving intent.
    Returns {"is_goal_deposit": bool, "amount": float|None, "goal_hint": str|None}
    Returns None on API error.
    """
    if not text or not text.strip():
        return None

    client = _get_client()

    def _sync_call(model_override=None):
        response = client.models.generate_content(
            model=model_override,
            contents=text,
            config=types.GenerateContentConfig(
                system_instruction=GOAL_DETECT_PROMPT,
                response_mime_type="application/json",
                max_output_tokens=200,
            ),
        )
        # response.text is None when Gemini uses AFC / function-calling instead of text
        result = response.text
        if result is None:
            logger.warning("Gemini goal detect returned None (AFC response) — treating as not a goal deposit")
            return '{"is_goal_deposit": false, "amount": null, "goal_hint": null}'
        return result

    try:
        raw  = await asyncio.to_thread(_call_with_chain, _sync_call)
        logger.debug(f"Gemini goal detect response: {raw!r}")
        data = _parse_json_response(raw)
        return data
    except json.JSONDecodeError as e:
        logger.error(f"Goal detect JSON parse error: {e} | raw: {raw!r}")
        return None
    except ValueError as e:
        # GEMINI_API_KEY not set
        logger.error(f"Gemini configuration error: {e}")
        raise
    except Exception as e:
        logger.error(f"Goal detect API error: {e}")
        return None


async def extract_transaction(text: str) -> dict | None:
    """
    Parse a natural-language transaction message.
    Returns a dict with keys: type, category, amount, note
    Returns None if the message is not a transaction or amount is missing.
    Raises on non-retryable API errors (lets bot.py catch and report).
    """
    if not text or not text.strip():
        return None

    client = _get_client()

    def _sync_call(model_override=None):
        response = client.models.generate_content(
            model=model_override,
            contents=text,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                response_mime_type="application/json",
                max_output_tokens=300,
            ),
        )
        # response.text is None when Gemini uses AFC / function-calling instead of text
        result = response.text
        if result is None:
            logger.warning("Gemini extract_transaction returned None (AFC response) — treating as non-transaction")
            return "null"
        return result

    raw: str = ""
    try:
        raw  = await asyncio.to_thread(_call_with_chain, _sync_call)
        logger.debug(f"Gemini raw response: {raw!r}")
        data = _parse_json_response(raw)

        # Gemini may return JSON null for non-transactions
        if data is None or data.get("amount") is None:
            return None

        # Validate amount — must be a positive number
        try:
            amount = float(str(data.get("amount", 0)).replace(",", "").strip())
        except (ValueError, TypeError):
            return None

        if amount <= 0:
            return None

        txn_type = str(data.get("type", "expense")).strip().lower()
        if txn_type not in ("expense", "income"):
            txn_type = "expense"

        raw_category = str(data.get("category", "Other"))
        category     = _validate_category(txn_type, raw_category)

        return {
            "type":     txn_type,
            "category": category,
            "amount":   amount,
            "note":     str(data.get("note", text))[:100],
        }

    except json.JSONDecodeError as e:
        logger.error(f"Gemini JSON parse error: {e} | raw: {raw!r}")
        return None
    except ValueError as e:
        logger.error(f"Gemini configuration error: {e}")
        raise
    except Exception as e:
        logger.error(f"Gemini API error: {e}")
        raise
