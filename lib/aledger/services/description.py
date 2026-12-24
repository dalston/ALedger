"""services.description — bank description normalisation.
Identity form only; stored descriptions are never rewritten.
Shared by pipeline.compare fingerprints and the import
conflict matcher so both agree on what "same merchant" means.
"""
from __future__ import annotations

import re

__all__ = ["normalize_description"]

# Leading bank-noise phrases stripped for identity (longest first).
_NOISE_PREFIXES = (
    "DEBIT CARD PURCHASE", "RECURRING PAYMENT", "ONLINE PAYMENT",
    "POS PURCHASE", "POS DEBIT", "VISA PURCHASE", "VISA DEBIT",
    "ACH CREDIT", "ACH DEBIT", "CHECKCARD", "BILL PAY",
    "PURCHASE", "WITHDRAWAL", "DEPOSIT", "DEBIT", "CREDIT", "ACH",
)


def normalize_description(description: str) -> str:
    """Uppercase, punctuation to spaces, bank-noise prefixes
    stripped, store/reference numbers dropped (pure-digit
    tokens of 3+ chars, mixed alphanumeric tokens with 2+
    digits). 'POS DEBIT WALMART SUPERCENTER #4521' and
    'Walmart Supercenter' both normalise to
    'WALMART SUPERCENTER'."""
    text = re.sub(r"[^A-Z0-9]+", " ", (description or "").upper())
    text = " ".join(text.split())
    for prefix in _NOISE_PREFIXES:
        if text.startswith(prefix + " ") and len(text) > len(prefix) + 1:
            text = text[len(prefix) + 1:]
            break
    kept = []
    for token in text.split():
        if token.isdigit() and len(token) >= 3:
            continue  # store / reference number
        if len(token) >= 6 and sum(c.isdigit() for c in token) >= 2:
            continue  # reference code, e.g. AB12CD34
        kept.append(token)
    return " ".join(kept) or text
