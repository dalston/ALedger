"""data — shared journal loading + entry extraction for ai_surface.

Purpose: one place that turns Transactions into flat spend/income
  entries, so chat context, expert commands, anomaly detection and
  similarity all read the journal the same way.
Inputs: --journal FILE (explicit) or the organization's journal
  under $ALEDGER_DATA (--organization, else configured default).
Outputs: list[Transaction]; list[Entry] (Decimal amounts).
Invariants:
  - Spend = postings to expenses:* with amount > 0. Income =
    postings to income:* with amount < 0 (hledger sign convention:
    money earned is a negative income posting); Entry.amount for
    income is stored positive (amount received).
  - Amounts are Decimal, never float, never summed across
    commodities by callers (grouping keys include commodity).
  - grouping_key is a grouping heuristic only; the raw description
    is preserved on Entry for local display.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

from ..core.errors import AledgerError
from ..core.paths import journal_file
from ..journal import Transaction, parse_file

__all__ = ["Entry", "add_journal_arguments", "load_transactions",
           "spend_entries", "income_entries", "grouping_key",
           "merchant_key",  # alias, grouping semantics
           "category_of"]


@dataclass(frozen=True)
class Entry:
    """One expense or income posting, flattened for heuristics."""
    date: date
    description: str
    account: str
    amount: Decimal  # always positive: spent (expenses) / received (income)
    commodity: str

    @property
    def merchant(self) -> str:
        return grouping_key(self.description)


_NON_WORD = re.compile(r"[^A-Z0-9 ]+")
_DIGITS = re.compile(r"\d+")


def grouping_key(description: str) -> str:
    """Normalize a bank description for grouping (NOT the rules
    merchant_key pattern; digits/punctuation are dropped): upper-case, drop
    digits (store numbers, dates) and punctuation, collapse spaces.
    'WALMART SUPERCENTER #4521' -> 'WALMART SUPERCENTER'."""
    text = _DIGITS.sub(" ", (description or "").upper())
    text = _NON_WORD.sub(" ", text)
    return " ".join(text.split()) or "(unknown)"


merchant_key = grouping_key  # compat alias; grouping semantics


def category_of(account: str) -> str:
    """Two-level account group: 'expenses:food:grocery' -> 'expenses:food'.
    One-level accounts are their own group."""
    parts = account.split(":")
    return ":".join(parts[:2]) if len(parts) > 1 else account


def spend_entries(txns: list[Transaction]) -> list[Entry]:
    """Expense postings (expenses:*, amount > 0), date order."""
    out = [Entry(t.date, t.description, p.account,
                 p.effective().amount, p.effective().commodity)
           for t in txns for p in t.postings
           if p.effective() is not None
           and p.account.startswith("expenses:")
           and p.effective().amount > 0]
    return sorted(out, key=lambda e: (e.date, e.description))


def income_entries(txns: list[Transaction]) -> list[Entry]:
    """Income postings (income:*, amount < 0), stored positive."""
    out = [Entry(t.date, t.description, p.account,
                 -p.effective().amount, p.effective().commodity)
           for t in txns for p in t.postings
           if p.effective() is not None
           and p.account.startswith("income:")
           and p.effective().amount < 0]
    return sorted(out, key=lambda e: (e.date, e.description))


def add_journal_arguments(parser) -> None:
    """--journal FILE + --organization/--household, shared flags."""
    from ..org import add_organization_argument
    parser.add_argument("--journal", metavar="FILE",
                        help="journal file (default: the organization's "
                             "journal under $ALEDGER_DATA)")
    add_organization_argument(parser)


def load_transactions(args) -> tuple[list[Transaction], str, Path]:
    """Resolve + parse the journal for a parsed-args namespace.

    Returns (transactions, organization, path). --journal wins and
    organization is then reported as '' (not resolved). Raises
    AledgerError('no-journal') when the file does not exist.
    """
    journal = getattr(args, "journal", None)
    if journal:
        path, organization = Path(journal), ""
    else:
        from ..org import resolve_organization
        organization = resolve_organization(args)
        path = journal_file(organization)
    if not path.is_file():
        raise AledgerError("no-journal", f"no journal at {path}")
    return parse_file(path), organization, path
