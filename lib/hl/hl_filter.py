#!/usr/bin/env python3
"""hl_filter — transaction search, filtering, and date parsing.

Provides query parsing, fuzzy matching, category/date/text filtering,
and noise-word stripping for hledger transaction descriptions.

Usage as library:
    from hl.hl_filter import filter_transactions, parse_date, parse_search_query

Usage from CLI:
    python -m hl.hl_filter --help
    python -m hl.hl_filter -f main.journal --query "grocery"
    python -m hl.hl_filter -f main.journal --begin 2026-01 --uncategorized
"""

from __future__ import annotations

import argparse
import logging
import os
import re
import sys
import textwrap
from datetime import datetime
from typing import Optional

from hl.hl_rules_gen import strip_noise  # noqa: F401 -- re-exported

__all__ = [
    "parse_date",
    "parse_search_query",
    "filter_transactions",
    "match_categories",
    "match_amount",
    "description_to_search_query",
    "strip_noise",
    "NOISE_WORDS",
    "strip_specials",
]

logger = logging.getLogger(__name__)


# ── Date parsing ─────────────────────────────────────────────────────────

_DATE_FORMATS = ("%Y-%m-%d", "%Y-%m", "%Y/%m/%d", "%Y/%m", "%Y")


def parse_date(s: str) -> Optional[datetime]:
    """Parse a date string in common hledger formats.

    Supported formats: YYYY-MM-DD, YYYY-MM, YYYY/MM/DD, YYYY/MM, YYYY.
    Returns *None* if no format matches.
    """
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


# ── Query parsing ────────────────────────────────────────────────────────

def parse_search_query(query: str) -> tuple[list[str], list[str], list[str]]:
    """Parse search text into ``(category_filters, amount_filters, text_terms)``.

    Category filters are prefixed with ``#`` (e.g. ``#food``,
    ``#expenses:food``).  Multiple ``#`` tokens use **OR** logic — a
    transaction matches if its category matches *any* of them.
    Subcategories are included: ``#food`` matches ``food:grocery``,
    ``food:dining``, etc.

    Amount filters are prefixed with ``$`` (e.g. ``$50.00``, ``$90``).
    They perform **exact** matching against the transaction's display
    amount — ``$50`` will *not* match ``$250.00``.

    Everything else is treated as a case-insensitive regex or plain term.
    """
    cat_filters: list[str] = []
    amt_filters: list[str] = []
    text_parts: list[str] = []
    for token in query.split():
        if token.startswith("#") and len(token) > 1:
            cat_filters.append(token[1:].lower())
        elif token.startswith("$") and len(token) > 1:
            amt_filters.append(token[1:])
        else:
            text_parts.append(token)
    return cat_filters, amt_filters, text_parts


# ── Core filter ──────────────────────────────────────────────────────────

def filter_transactions(
    txns: list,
    query: str = "",
    begin: str = "",
    end: str = "",
    account_filter: str = "",
    uncategorized_only: bool = False,
    category_filter: str = "",
) -> list:
    """Apply date, category, account, text, and query filters to a list of
    :class:`~hl.hl_models.Transaction` objects.  Returns a new list.
    """
    result = txns

    if begin:
        bd = parse_date(begin)
        if bd:
            result = [t for t in result if parse_date(t.date) and parse_date(t.date) >= bd]

    if end:
        ed = parse_date(end)
        if ed:
            result = [t for t in result if parse_date(t.date) and parse_date(t.date) < ed]

    if uncategorized_only:
        result = [t for t in result if t.is_uncategorized]

    if account_filter:
        af = account_filter.lower()
        result = [
            t for t in result
            if any(af in p.account.lower() for p in t.postings)
        ]

    if category_filter:
        cf = category_filter.lower()
        result = [
            t for t in result
            if t.category.lower().startswith(cf) or cf in t.category.lower()
        ]

    if query:
        cat_filters, amt_filters, text_parts = parse_search_query(query)

        if cat_filters:
            filtered = []
            for t in result:
                cat_lower = t.category.lower()
                if match_categories(cat_lower, cat_filters):
                    filtered.append(t)
            result = filtered

        if amt_filters:
            for af in amt_filters:
                result = [t for t in result if match_amount(t.amount or "", af)]

        if text_parts:
            regex_str = ".*".join(
                _build_fuzzy_pattern(p) if not _is_regex(p) else p
                for p in text_parts
            )
            try:
                pattern = re.compile(regex_str, re.IGNORECASE)
            except re.error:
                pattern = re.compile(re.escape(" ".join(text_parts)), re.IGNORECASE)

            filtered = []
            for t in result:
                blob = f"{t.date} {t.description} {t.category} {t.amount} {t.code}"
                if pattern.search(blob):
                    filtered.append(t)
            result = filtered

    return result


# ── Category / amount match helpers ──────────────────────────────────────

def match_categories(cat_lower: str, cat_filters: list[str]) -> bool:
    """Return *True* if *cat_lower* matches **any** of *cat_filters* (OR).

    A filter matches when:
    - the full category equals the filter, OR
    - the full category starts with ``filter:`` (subcategory), OR
    - a colon-delimited segment of the category equals the filter or
      starts with ``filter:`` (partial-path match, e.g. ``food`` matches
      ``expenses:food:grocery``).
    """
    for cf in cat_filters:
        if cat_lower == cf or cat_lower.startswith(cf + ":"):
            return True
        probe = ":" + cf
        if probe in cat_lower:
            idx = cat_lower.index(probe)
            tail = cat_lower[idx + len(probe):]
            if tail == "" or tail.startswith(":"):
                return True
    return False


def match_amount(display_amount: str, filter_val: str) -> bool:
    """Return *True* if *display_amount* matches *filter_val*.

    Strips ``$`` and ``,`` from both sides before comparison.

    **Whole-dollar rule**: when the filter has no decimal point (e.g.
    ``50``), it matches any cents value from ``.00`` to ``.99``.  So
    ``$50`` matches ``$50.00``, ``$50.41``, ``$50.99`` but *not*
    ``$250.00`` or ``$500.00``.

    When the filter *has* a decimal (e.g. ``50.00``), it must match
    exactly.
    """
    from decimal import Decimal, InvalidOperation, ROUND_DOWN

    def _clean(s: str) -> str:
        return s.replace("$", "").replace(",", "").lstrip("-").strip()

    raw_display = _clean(display_amount)
    raw_filter = _clean(filter_val)
    if not raw_display or not raw_filter:
        return False

    try:
        d_amt = Decimal(raw_display)
    except InvalidOperation:
        return False

    if "." not in raw_filter:
        try:
            d_filt = Decimal(raw_filter)
        except InvalidOperation:
            return raw_display == raw_filter
        return d_amt.quantize(Decimal("1"), rounding=ROUND_DOWN) == d_filt
    else:
        try:
            d_filt = Decimal(raw_filter)
        except InvalidOperation:
            return raw_display == raw_filter
        return d_amt == d_filt


# ── Regex / fuzzy helpers ────────────────────────────────────────────────

def _is_regex(s: str) -> bool:
    """Return *True* if *s* appears to contain regex metacharacters."""
    return any(c in s for c in r".+*?[](){}|^$\\")


def _build_fuzzy_pattern(term: str) -> str:
    """Build a regex that matches *term* with optional non-alnum gaps."""
    _SKIP = r"\W*"
    parts: list[str] = []
    for ch in term:
        if ch.isalnum():
            parts.append(_SKIP + re.escape(ch))
        elif ch == " ":
            parts.append(".*")
        else:
            parts.append(re.escape(ch))
    return "".join(parts)


def strip_specials(text: str) -> str:
    """Remove non-alphanumeric characters (except spaces)."""
    return re.sub(r"[^\w ]", "", text)


# Keep backward-compatible private alias
_strip_specials = strip_specials


# ── Noise-word handling ──────────────────────────────────────────────────

NOISE_WORDS: frozenset[str] = frozenset({
    "the", "and", "for", "from", "with", "this", "that", "not",
    "but", "are", "was", "were", "been", "has", "have", "had",
    "its", "our", "you", "your", "all", "can", "will", "may",
    "debit", "card", "sig", "purchase", "pos", "ach", "web",
    "pmt", "pmnt", "payment", "online", "pin", "check",
})


def description_to_search_query(desc: str) -> str:
    """Extract meaningful search words from a transaction description.

    Chains two complementary noise-removal stages:

    1. **Structural** — :func:`strip_noise` (from :mod:`hl.hl_rules_gen`)
       removes bank-added prefixes, transaction codes, phone numbers,
       location suffixes, and other regex-matched noise.
    2. **Semantic** — :data:`NOISE_WORDS` removes common stopwords and
       banking terms that survive structural cleaning.

    Returns space-separated terms suitable for the search bar filter.
    """
    cleaned = strip_noise(desc)
    stripped = re.sub(r"[^\w ]", " ", cleaned)
    words = stripped.split()
    kept: list[str] = []
    for w in words:
        if len(w) <= 2:
            continue
        if w.lower() in NOISE_WORDS:
            continue
        if w.isdigit():
            continue
        kept.append(w)
    return " ".join(kept)


# ── CLI ──────────────────────────────────────────────────────────────────

def _build_parser() -> argparse.ArgumentParser:
    return argparse.ArgumentParser(
        prog="hl_filter",
        description="Filter and search hledger transactions.",
        epilog=textwrap.dedent("""\
            examples:
              hl_filter -f main.journal --query "grocery"
              hl_filter -f main.journal --begin 2026-01 --end 2026-02
              hl_filter -f main.journal --uncategorized
              hl_filter -f main.journal --category food --query "walmart"
              hl_filter --noise "Debit Card - Sig Walmart.com BENTONVILLE"
        """),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )


def _add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "-f", "--file", default="",
        help="path to hledger journal file (or set $LEDGER_FILE)",
    )
    parser.add_argument(
        "--query", "-q", default="",
        help="search query (text terms and #category filters)",
    )
    parser.add_argument(
        "--begin", "-b", default="",
        help="start date (inclusive, e.g. 2026-01)",
    )
    parser.add_argument(
        "--end", "-e", default="",
        help="end date (exclusive, e.g. 2026-02)",
    )
    parser.add_argument(
        "--account", default="",
        help="filter by account name substring",
    )
    parser.add_argument(
        "--category", default="",
        help="filter by category prefix or substring",
    )
    parser.add_argument(
        "--uncategorized", action="store_true",
        help="show only uncategorized transactions",
    )
    parser.add_argument(
        "--noise", default="",
        help="strip noise words from a description (utility mode)",
    )
    parser.add_argument(
        "--verbose", "-v", action="store_true",
        help="show detailed output",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="read-only mode (default behavior for this module)",
    )


def _format_txn_line(txn) -> str:
    """Format a single transaction for terminal display."""
    amt = txn.amount if hasattr(txn, "amount") else ""
    cat = txn.category if hasattr(txn, "category") else ""
    desc = txn.description[:40] if hasattr(txn, "description") else ""
    return f"  {txn.date}  {amt:>12}  {cat:<30}  {desc}"


def main(argv: list = None) -> int:
    parser = _build_parser()
    _add_arguments(parser)
    args = parser.parse_args(argv)

    level = logging.DEBUG if args.verbose else logging.WARNING
    logging.basicConfig(
        level=level, format="%(levelname)s: %(message)s", stream=sys.stderr
    )

    if args.noise:
        cleaned = description_to_search_query(args.noise)
        print(f"  Input:   {args.noise}")
        print(f"  Cleaned: {cleaned}")
        return 0

    if not args.query and not args.begin and not args.end and not args.account \
            and not args.category and not args.uncategorized:
        parser.print_help()
        return 0

    try:
        from hl.hl_journal import resolve_journal, collect_all_transactions
    except ImportError:
        sys.path.insert(
            0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
        )
        from hl.hl_journal import resolve_journal, collect_all_transactions

    filepath = resolve_journal(args.file)
    if not os.path.isfile(filepath):
        print(f"Error: file not found: {filepath}", file=sys.stderr)
        return 1

    txns = collect_all_transactions(filepath)
    filtered = filter_transactions(
        txns,
        query=args.query,
        begin=args.begin,
        end=args.end,
        account_filter=args.account,
        uncategorized_only=args.uncategorized,
        category_filter=args.category,
    )

    print(f"\n  Matched {len(filtered)} of {len(txns)} transactions\n")

    if args.verbose:
        for t in filtered[:100]:
            print(_format_txn_line(t))
        if len(filtered) > 100:
            print(f"\n  ... and {len(filtered) - 100} more")
    else:
        for t in filtered[:25]:
            print(_format_txn_line(t))
        if len(filtered) > 25:
            print(f"\n  ... and {len(filtered) - 25} more (use --verbose to see all)")

    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
