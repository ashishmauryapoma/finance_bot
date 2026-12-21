#!/usr/bin/env python3
"""Quick test script for dual-balance system"""

from sheets_handler import normalize_payment_method
from balance_config import load_balance_config

print("=" * 60)
print("DUAL-BALANCE SYSTEM TEST")
print("=" * 60)

print("\n1. Payment Method Normalization Tests:")
print("-" * 60)
test_cases = [
    ("upi", "Online"),
    ("gpay", "Online"),
    ("Google Pay", "Online"),
    ("phonepe", "Online"),
    ("paytm", "Online"),
    ("NEFT", "Online"),
    ("credit card", "Online"),
    ("cash", "Cash"),
    ("in cash", "Cash"),
    ("", "Cash"),
    (None, "Cash"),
    ("random_text", "Cash"),
]

for input_val, expected in test_cases:
    result = normalize_payment_method(input_val)
    status = "✅" if result == expected else "❌"
    print(f"{status} normalize_payment_method({repr(input_val):20s}) -> {result:8s} (expected: {expected})")

print("\n2. Balance Config Test:")
print("-" * 60)
config = load_balance_config()
print("Cash opening balance:", config["cash"]["opening_balance"])
print("Online opening balance:", config["online"]["opening_balance"])
print("Bank name:", config["online"]["bank_name"])
print("Account number:", config["online"]["account_number"])

print("\n" + "=" * 60)
print("TEST COMPLETE")
print("=" * 60)
