"""budget — periodic budget vs actuals. Reads journal, never edits it.

Purpose: parse `~ monthly` budget lines, compare to actual postings.
Inputs: budget journal text, transactions (same period).
Outputs: list[BudgetLine] (account, budgeted Money, actual Money, diff).
Invariants:
  - Budget accounts are virtual (parenthesised in hledger) — treat them
    as plain accounts here; the caller renders them with ().
  - Actuals sum postings for the account (and children) in the period.
  - Money is Decimal; no float.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from ..core.money import Money, parse_money
from ..journal import Transaction

__all__ = ["BudgetLine", "parse_budget", "compare"]

_PERIODIC_RE = re.compile(r"^~\s+monthly\s*$")
_POST_RE = re.compile(r"^\s+\(?([a-z0-9:_\-]+)\)?\s{2,}(\S.*)$", re.I)


@dataclass
class BudgetLine:
    account: str
    budgeted: Money
    actual: Money = None  # type: ignore[assignment]

    @property
    def diff(self) -> Money:
        """Actual - budgeted (positive = over budget for expenses)."""
        return Money(self.actual.amount - self.budgeted.amount,
                     self.budgeted.commodity)


def parse_budget(text: str) -> list[BudgetLine]:
    """Parse `~ monthly` blocks. Each block: one budgeted amount per account."""
    lines: list[BudgetLine] = []
    in_block = False
    for raw in text.splitlines():
        line = raw.rstrip()
        if _PERIODIC_RE.match(line):
            in_block = True
            continue
        if in_block:
            if not line.strip():
                in_block = False
                continue
            m = _POST_RE.match(line)
            if m:
                lines.append(BudgetLine(m.group(1), parse_money(m.group(2))))
    return lines


def compare(budget: list[BudgetLine], txns: list[Transaction],
            start: date, end: date) -> list[BudgetLine]:
    """Fill .actual for each budget line from txns in [start, end]."""
    actuals: dict[str, Decimal] = {}
    for txn in txns:
        if not (start <= txn.date <= end):
            continue
        for p in txn.postings:
            if p.money is None:
                continue
            # Expenses are stored positive in the journal; actual spend
            # is the sum for that account (children roll up to parents).
            parts = p.account.split(":")
            for i in range(1, len(parts) + 1):
                parent = ":".join(parts[:i])
                actuals[parent] = actuals.get(parent, Decimal(0)) \
                    + p.money.amount
    out = []
    for line in budget:
        amt = actuals.get(line.account, Decimal(0))
        out.append(BudgetLine(line.account, line.budgeted,
                              Money(amt, line.budgeted.commodity)))
    return out
