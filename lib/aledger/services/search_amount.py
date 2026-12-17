"""services.search_amount — $ amount terms for search.

Purpose: parse/match numeric-column search terms identically
  in Python (canonical) and static/search-core.js (mirror).
Syntax: $5.99 (absolute value, either sign) · -$5.99 / +$5.99
  (exact signed) · $5 · $5.9 · $1,234.56 · ₪5 (ILS) · €5 ·
  £5 · BTC0.01 · USD5.99 · 0.01BTC. Excluding an amount is
  --$5.99 (negation), because -$5.99 is the signed amount.
  Bare symbol ($, -$) = typing-incomplete, no term, no error.
  $abc = invalid amount (SearchError at compile time).
Matching: Decimal equality, never float. Commodity must match
  when the candidate carries one; generic numeric columns
  (match counts, balances passed without commodity) match any
  currency term. Sign mode abs compares absolute values.
Depends on: stdlib only. Depended on by: services.search.
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

__all__ = ["SYMBOLS", "CODES", "is_amount_start",
           "parse_amount", "amount_matches"]

SYMBOLS = {"$": "USD", "₪": "ILS", "€": "EUR", "£": "GBP"}
CODES = ("USD", "ILS", "EUR", "GBP", "BTC")
_NUM = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d*)?|\.\d+"


def is_amount_start(word: str) -> bool:
    """True when an unquoted word claims to be an amount term
    (so $abc errors instead of fuzzy-matching)."""
    w = word[1:] if word[:1] in "+-" else word
    if w[:1] in SYMBOLS:
        return True
    up = w.upper()
    return any(up.startswith(c) and len(w) > len(c)
               and (w[len(c)].isdigit() or w[len(c)] == ".")
               for c in CODES)


def parse_amount(word: str):
    """-> (Decimal, commodity, sign_mode) | None if incomplete
    (bare symbol). Raises ValueError with user-safe message."""
    sign_mode, rest = "abs", word
    if rest[:1] in "+-":
        sign_mode = "exact"
        rest = rest[1:]
    commodity = None
    if rest[:1] in SYMBOLS:
        commodity, rest = SYMBOLS[rest[0]], rest[1:]
    else:
        up = rest.upper()
        for code in CODES:
            if up.startswith(code):
                commodity, rest = code, rest[len(code):]
                break
            if up.endswith(code) and len(rest) > len(code):
                commodity, rest = code, rest[:-len(code)]
                break
    if commodity is None:
        raise ValueError(f"invalid amount: {word}")
    if rest == "":
        return None  # still typing: "$", "-$", "BTC"
    if not re.fullmatch(_NUM, rest):
        raise ValueError(
            f"invalid amount: {word} (try $5.99 or -$5.99)")
    try:
        value = Decimal(rest.replace(",", ""))
    except InvalidOperation:
        raise ValueError(f"invalid amount: {word}") from None
    if word.startswith("-"):
        value = -value
    return value, commodity, sign_mode


def amount_matches(term, amounts) -> bool:
    """term: (Decimal, commodity, sign_mode); amounts: iterable
    of (Decimal, commodity|None) or bare Decimal."""
    value, commodity, sign_mode = term
    for cand in amounts or ():
        amount, cand_commodity = (cand if isinstance(cand, tuple)
                                  else (cand, None))
        if cand_commodity and cand_commodity.upper() != commodity:
            continue
        if sign_mode == "abs":
            if abs(amount) == abs(value):
                return True
        elif amount == value:
            return True
    return False
