#!/usr/bin/env python3
"""hl_models — shared data classes for hledger tools.

Provides the core domain objects used across all hl modules:
Transaction, Posting, CategoryNode, UndoEntry, UndoManager, and Spinner.

Usage as library:
    from hl.hl_models import Transaction, Posting, CategoryNode

Usage from CLI:
    python -m hl.hl_models --help
    python -m hl.hl_models --verify -f main.journal
"""

from __future__ import annotations

import argparse
import logging
import os
import re
import sys
import textwrap
import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Optional

__all__ = [
    "Posting",
    "Transaction",
    "DiffPosting",
    "DiffTransaction",
    "CategoryNode",
    "UndoEntry",
    "UndoManager",
    "Spinner",
    "ZERO",
    "format_amount",
    "set_default_currency",
    "get_default_currency",
    "build_category_tree",
    "flatten_tree",
]

logger = logging.getLogger(__name__)

ZERO = Decimal("0")

_CURRENCY_RE = re.compile(r"[\$\u00a3\u20ac\u00a5\u20b9\u20a1-\u20cf]")

_default_currency: str = "$"


def set_default_currency(symbol: str) -> None:
    """Set the currency symbol used for display formatting."""
    global _default_currency
    _default_currency = symbol


def get_default_currency() -> str:
    """Return the current default currency symbol."""
    return _default_currency


# ---------------------------------------------------------------------------
# Core domain objects
# ---------------------------------------------------------------------------


@dataclass
class Posting:
    """A single posting (account + amount) within a transaction."""

    account: str
    amount: str
    raw: str

    @property
    def is_expense(self) -> bool:
        return self.account.startswith("expenses:")

    @property
    def is_income(self) -> bool:
        return self.account.startswith("income:")

    @property
    def is_uncategorized(self) -> bool:
        return self.account == "expenses:uncategorized"

    @property
    def numeric_amount(self) -> Decimal:
        cleaned = _CURRENCY_RE.sub("", self.amount).replace(",", "").strip()
        try:
            return Decimal(cleaned)
        except (InvalidOperation, ValueError):
            return ZERO


@dataclass
class Transaction:
    """A complete journal transaction with header, postings, and metadata."""

    date: str
    description: str
    status: str  # '', '*', '!'
    code: str  # (CODE) if present
    postings: list = field(default_factory=list)
    line_number: int = 0
    end_line: int = 0
    raw_lines: list = field(default_factory=list)
    file_path: str = ""
    comment: str = ""
    tags: dict = field(default_factory=dict)

    @property
    def category(self) -> str:
        for p in self.postings:
            if (
                not p.account.startswith("assets:")
                and not p.account.startswith("equity:")
                and not p.account.startswith("liabilities:")
            ):
                return p.account
        return ""

    @property
    def amount(self) -> str:
        for p in self.postings:
            if p.account.startswith("assets:") or p.account.startswith(
                "liabilities:"
            ):
                amt = p.numeric_amount
                if amt < ZERO:
                    return f"{_default_currency}{abs(amt):,.2f}"
                elif amt > ZERO:
                    return f"{_default_currency}{amt:,.2f}"
        for p in self.postings:
            if p.numeric_amount > ZERO:
                return p.amount
        return ""

    @property
    def numeric_amount(self) -> Decimal:
        for p in self.postings:
            if p.account.startswith("assets:") or p.account.startswith(
                "liabilities:"
            ):
                return abs(p.numeric_amount)
        for p in self.postings:
            if p.numeric_amount > ZERO:
                return p.numeric_amount
        return ZERO

    @property
    def is_uncategorized(self) -> bool:
        return any(p.is_uncategorized for p in self.postings)

    @property
    def expense_posting_index(self) -> int:
        for i, p in enumerate(self.postings):
            if (
                not p.account.startswith("assets:")
                and not p.account.startswith("equity:")
                and not p.account.startswith("liabilities:")
            ):
                return i
        return -1


@dataclass
class DiffPosting:
    """A posting with Decimal amount, used by diff/comparison tools."""

    account: str
    amount: Decimal
    raw_line: str


@dataclass
class DiffTransaction:
    """A transaction variant for diff/comparison with Decimal-typed postings."""

    date: str
    description: str
    postings: list[DiffPosting] = field(default_factory=list)
    line_number: int = 0
    raw_lines: list[str] = field(default_factory=list)

    @property
    def fingerprint(self) -> str:
        parts = sorted(f"{p.account}|{p.amount}" for p in self.postings)
        return f"{self.date}|{self.description}|{'|'.join(parts)}"

    @property
    def posting_set(self) -> frozenset:
        return frozenset((p.account, p.amount) for p in self.postings)

    @property
    def amount_set(self) -> frozenset:
        return frozenset(abs(p.amount) for p in self.postings)


@dataclass
class CategoryNode:
    """A node in the account hierarchy tree."""

    name: str
    full_path: str
    children: dict = field(default_factory=dict)
    transaction_count: int = 0
    total_amount: Decimal = ZERO
    expanded: bool = False
    depth: int = 0


@dataclass
class UndoEntry:
    """Records a single recategorization for undo/redo."""

    old_account: str
    new_account: str
    file_path: str
    line_number: int
    txn_date: str
    txn_description: str
    timestamp: float = field(default_factory=time.time)


class UndoManager:
    """Manages undo/redo stacks for recategorization operations."""

    def __init__(self):
        self._undo_stack: list = []
        self._redo_stack: list = []

    @property
    def undo_count(self) -> int:
        return len(self._undo_stack)

    @property
    def redo_count(self) -> int:
        return len(self._redo_stack)

    @property
    def all_entries(self) -> list:
        return list(reversed(self._undo_stack)) + self._redo_stack

    def push_undo(self, entries: list):
        self._undo_stack.append(entries)
        self._redo_stack.clear()

    def pop_undo(self) -> list:
        if not self._undo_stack:
            return []
        entries = self._undo_stack.pop()
        self._redo_stack.append(entries)
        return entries

    def pop_redo(self) -> list:
        if not self._redo_stack:
            return []
        entries = self._redo_stack.pop()
        self._undo_stack.append(entries)
        return entries


class Spinner:
    """Thread-safe terminal spinner for long-running operations."""

    _FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"

    def __init__(self, message: str = ""):
        self.message = message
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self):
        self._stop.clear()
        self._thread = threading.Thread(target=self._spin, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
        sys.stderr.write("\r\033[K")
        sys.stderr.flush()

    def _spin(self):
        i = 0
        while not self._stop.is_set():
            frame = self._FRAMES[i % len(self._FRAMES)]
            sys.stderr.write(f"\r{frame} {self.message}")
            sys.stderr.flush()
            i += 1
            self._stop.wait(0.08)

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *_):
        self.stop()


# ---------------------------------------------------------------------------
# Utility functions
# ---------------------------------------------------------------------------


def format_amount(amt: Decimal) -> str:
    """Format a Decimal as a currency string like ``$1,234.56``."""
    if amt == ZERO:
        return f"{_default_currency}0.00"
    return f"{_default_currency}{amt:,.2f}"


def build_category_tree(transactions: list) -> CategoryNode:
    """Build a hierarchical CategoryNode tree from a list of transactions."""
    root = CategoryNode(name="(all)", full_path="", depth=-1)
    cat_stats: dict = defaultdict(lambda: {"count": 0, "amount": ZERO})

    for txn in transactions:
        cat = txn.category
        if cat:
            cat_stats[cat]["count"] += 1
            cat_stats[cat]["amount"] += txn.numeric_amount

    for account_path, stats in sorted(cat_stats.items()):
        parts = account_path.split(":")
        node = root
        for i, part in enumerate(parts):
            if part not in node.children:
                full = ":".join(parts[: i + 1])
                node.children[part] = CategoryNode(
                    name=part,
                    full_path=full,
                    depth=i,
                )
            node = node.children[part]
        node.transaction_count = stats["count"]
        node.total_amount = stats["amount"]

    _propagate_totals(root)
    return root


def _propagate_totals(node: CategoryNode):
    for child in node.children.values():
        _propagate_totals(child)
        node.transaction_count += child.transaction_count
        node.total_amount += child.total_amount


def flatten_tree(root: CategoryNode, depth: int = 0) -> list:
    """Flatten a CategoryNode tree into an ordered list of visible rows."""
    rows = []

    def _sort_key(name):
        return (0, name) if name == "uncategorized" else (1, name)

    for name in sorted(root.children.keys(), key=_sort_key):
        child = root.children[name]
        rows.append(child)
        if child.expanded and child.children:
            rows.extend(flatten_tree(child, depth + 1))
    return rows


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hl_models",
        description="Verify hledger data models against a journal file.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            examples:
              hl_models --verify -f main.journal    Parse and validate transactions
              hl_models --verify --verbose           Show details for each transaction
              hl_models --stats -f main.journal      Show category tree summary
        """),
    )
    parser.add_argument(
        "-f",
        "--file",
        help="path to hledger journal file (or set $LEDGER_FILE)",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="parse the journal and report any issues with transactions",
    )
    parser.add_argument(
        "--stats",
        action="store_true",
        help="show category tree summary statistics",
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="show detailed output for each item",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="parse and validate without modifying anything (default behavior)",
    )
    return parser


def main(argv: list = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    level = logging.DEBUG if args.verbose else logging.WARNING
    logging.basicConfig(
        level=level, format="%(levelname)s: %(message)s", stream=sys.stderr
    )

    if not args.verify and not args.stats:
        parser.print_help()
        return 0

    # Lazy import to avoid circular dependency at module level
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

    if args.verify:
        errors = 0
        for txn in txns:
            issues = []
            if not txn.postings:
                issues.append("no postings")
            elif len(txn.postings) < 2:
                issues.append("fewer than 2 postings")
            if not txn.date:
                issues.append("missing date")
            if issues:
                errors += 1
                loc = f"{txn.file_path}:{txn.line_number}"
                print(f"  WARN  {loc}  {txn.description[:50]}  [{', '.join(issues)}]")
            elif args.verbose:
                print(
                    f"  OK    {txn.file_path}:{txn.line_number}  "
                    f"{txn.date}  {txn.description[:40]}"
                )

        total = len(txns)
        ok = total - errors
        print(f"\n{'─' * 50}")
        print(f"  Transactions: {total}")
        print(f"  Valid:        {ok}")
        if errors:
            print(f"  Issues:       {errors}")
        else:
            print(f"  Issues:       0  ✓")
        return 1 if errors else 0

    if args.stats:
        tree = build_category_tree(txns)
        print(f"\n{'─' * 60}")
        print(f"  {'Category':<35s} {'Count':>6s}  {'Total':>12s}")
        print(f"{'─' * 60}")
        for row in flatten_tree(tree):
            indent = "  " * row.depth
            label = f"{indent}{row.name}"
            print(
                f"  {label:<35s} {row.transaction_count:>6d}  "
                f"{format_amount(row.total_amount):>12s}"
            )
        print(f"{'─' * 60}")
        print(
            f"  {'Total':<35s} {tree.transaction_count:>6d}  "
            f"{format_amount(tree.total_amount):>12s}"
        )
        return 0

    return 0


if __name__ == "__main__":
    sys.exit(main())
