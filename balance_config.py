"""
balance_config.py — loads opening balances and bank metadata from
config/balance_config.json.

Balances are NEVER hardcoded here. The JSON file is the single place where
opening balances are configured; runtime balances are always computed
dynamically from the transaction ledger in Google Sheets.
"""

import json
import copy
import logging
import os

logger = logging.getLogger(__name__)

_DEFAULT_CONFIG = {
    "cash": {
        "opening_balance": 0.0,
        "currency": "INR",
    },
    "online": {
        "opening_balance": 0.0,
        "currency": "INR",
        "bank_name": "Union Bank of India",
        "account_number": "XXXX3291",
    },
}


def _config_path() -> str:
    return os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "config",
        "balance_config.json",
    )


def load_balance_config() -> dict:
    """
    Return the balance configuration.

    Reads config/balance_config.json when present. Any missing key falls back
    to the structural default above (opening balances default to 0).
    """
    cfg = copy.deepcopy(_DEFAULT_CONFIG)

    path = _config_path()
    if not os.path.exists(path):
        logger.warning("balance_config.json not found at %s — using defaults", path)
        return cfg

    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (json.JSONDecodeError, OSError) as e:
        logger.error("Could not read balance config (%s): %s", path, e)
        return cfg

    if not isinstance(data, dict):
        logger.error("balance_config.json root must be an object — using defaults")
        return cfg

    for section in ("cash", "online"):
        supplied = data.get(section)
        if isinstance(supplied, dict):
            cfg[section].update(supplied)

    # Coerce opening balances safely to float
    for section in ("cash", "online"):
        try:
            cfg[section]["opening_balance"] = float(cfg[section].get("opening_balance", 0) or 0)
        except (TypeError, ValueError):
            cfg[section]["opening_balance"] = 0.0

    return cfg
