"""
Gemini handler — extract structured transaction data from natural language.
Uses gemini-4-neon (primary) with gemini-4-hydrogen and gemini-4-carbon as fallbacks.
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
    "Food & Drinks",       # groceries, eating out, chai, snacks, milk, vegetables
    "Transport",           # fuel, cab, auto, bus, metro, vehicle maintenance
    "Housing & Utilities", # rent, electricity, water, gas, internet, mobile recharge
    "Health",              # medicines, doctor, hospital, gym, health insurance
    "Shopping",            # clothing, shoes, cosmetics, household items, electronics
    "Entertainment",       # movies, OTT, gaming, travel, hotel, outings
    "Other",               # anything that doesn't fit above
]

INCOME_CATEGORIES = [
    "Salary",              # monthly pay, wages
    "Business",            # freelancing, consulting, side hustle, reselling
    "Investment Returns",  # dividends, FD interest, mutual funds, stock profit
    "Pocket Money",        # allowance, cash from family
    "Refunds & Cashback",  # refunds, cashback, insurance claim, tax refund
    "Other Income",        # gifts, lottery, government benefits, misc
]

# ─────────────────────────────────────────────────────────────────────────────
# Prompt builder
# ─────────────────────────────────────────────────────────────────────────────

_EXPENSE_LIST = "\n".join(f"  - {c}" for c in EXPENSE_CATEGORIES)
_INCOME_LIST  = "\n".join(f"  - {c}" for c in INCOME_CATEGORIES)

SYSTEM_PROMPT = f"""You are a smart Indian personal finance assistant. Users message you in English, Hindi, Hinglish, or a mix of all three — sometimes with slang, abbreviations, or casual phrasing.

Your job:
1. Decide if it is an "expense" or "income".
2. Extract the amount as a plain number.
3. Pick the SINGLE best category from the list below.
4. Write a short English note (max 10 words).

EXPENSE categories:
{_EXPENSE_LIST}

INCOME categories:
{_INCOME_LIST}

--- LANGUAGE UNDERSTANDING GUIDE ---

Amount patterns to recognise:
- "50rs", "50 rs", "50 rupees", "50/-", "₹50", "pachaas rupaye" → 50
- "1k", "2k", "5k" → 1000, 2000, 5000
- "1.5k", "2.5k" → 1500, 2500
- "1 lakh", "1L", "50k" → 100000, 50000

Hindi / Hinglish expense phrases:
- "khana khaya", "lunch kiya", "dinner bahar khaya" → Food & Drinks
- "chai pi", "chai liya", "coffee pi" → Food & Drinks
- "sabzi li", "grocery liya", "ration laya" → Food & Drinks
- "petrol bhara", "petrol dala", "fuel liya" → Transport
- "auto liya", "cab se gaya", "uber liya", "rickshaw" → Transport
- "bijli bill", "light bill", "electricity", "paani ka bill" → Housing & Utilities
- "recharge kiya", "mobile recharge", "net pack dala" → Housing & Utilities
- "kiraya diya", "rent diya", "makaan ka kiraya" → Housing & Utilities
- "dawai li", "medicine kharidi", "doctor fees" → Health
- "kapde kharideday", "juta liya", "shopping ki" → Shopping
- "movie dekhi", "OTT", "gaming" → Entertainment

Hindi / Hinglish income phrases:
- "salary aayi", "salary mili", "payment mila" → Salary
- "kaam ka paisa mila", "freelance payment" → Business
- "pocket money mili", "papa ne diya", "ghar se paisa mila", "bhaiya ne diya", "dost ne diya" → Pocket Money
- "cashback mila", "refund aaya", "wapas mila" → Refunds & Cashback
- "byaaj mila", "interest credit" → Investment Returns

Borrowing / lending phrases (treat as expense for the borrower, income for receiver):
- "karj lena", "karj leni hai", "udhar lena", "borrow karna" → expense, Other
- "udhar diya", "paisa diya kisi ko" → expense, Other
- "karj wapas mila", "udhar wapas aaya" → income, Other Income

Rules:
- If the amount includes "k" multiply by 1000.
- If someone says "X rs lene hain", "X rs karj leni h", "X rs chahiye" — treat it as an EXPENSE (they are spending / borrowing).
- If nothing fits, use "Other" for expense or "Other Income" for income.
- If no amount is mentioned anywhere, return null for amount.
- If the message is clearly not about money at all, return null.
- Note should be in English, plain and short.

Respond ONLY with valid JSON, no markdown, no explanation:
{{"type": "expense" or "income", "category": "<exact category name>", "amount": <number or null>, "note": "<short note>"}}"""

GOAL_DETECT_PROMPT = """You are a financial assistant. The user sends messages in English, Hindi, or Hinglish.

Decide if the message is about saving money toward a personal goal (like a trip, gadget, emergency fund).

Examples that ARE goal deposits:
- "saved 2000 for trip", "goal mein 500 daala", "goa ke liye 1000 rakhe"
- "putting 1000 aside for new phone", "bike ke liye 500 bachaya"

Examples that are NOT goal deposits (regular transactions):
- "chai pi 10rs", "salary aayi", "petrol bhara 500"

If YES → {"is_goal_deposit": true, "amount": <number>, "goal_hint": "<keyword or null>"}
If NO  → {"is_goal_deposit": false, "amount": null, "goal_hint": null}

Rules:
- Amount as plain number. "2k" = 2000.
- goal_hint: short keyword like "trip", "phone", "goa" — or null if not mentioned.
- If no amount mentioned, return null for amount.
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

    primary  = os.getenv("GEMINI_MODEL", "gemini-4-neon").strip()
    fallback = chain_env  # single value

    chain = [primary]
    # Built-in fallbacks after the primary
    defaults = [
        "gemini-4-hydrogen",
        "gemini-4-carbon",
        "gemini-2.0-flash",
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
    return "Other" if txn_type == "expense" else "Other Income"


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
