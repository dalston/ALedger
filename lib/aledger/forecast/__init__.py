"""forecast — simple, explainable forecast. No ML, no black box.

Purpose: project next month's spend/income from history.
Method: mean of the last N months per account (default 3), with the
  count of months shown so the user can judge it.
Inputs: transactions, account prefix (e.g. 'expenses:'), months.
Outputs: dict[account, Money] — projected monthly amount.
Invariants:
  - Deterministic. Same history -> same forecast.
  - Only past months count; the current (partial) month is excluded
    unless include_partial=True.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal

from ..core.money import Money
from ..journal import Transaction

__all__ = ["forecast_monthly"]


def forecast_monthly(txns: list[Transaction], months: int = 3,
                     prefix: str = "expenses:",
                     today: date | None = None) -> dict[str, Money]:
    """Mean monthly total per account over the last `months` full months."""
    today = today or date.today()
    # Full months before the current month.
    year, month = today.year, today.month
    month_keys: list[tuple[int, int]] = []
    for _ in range(months):
        month -= 1
        if month == 0:
            month, year = 12, year - 1
        month_keys.append((year, month))
    wanted = set(month_keys)
    totals: dict[str, Decimal] = defaultdict(Decimal)
    seen_months: dict[str, set[tuple[int, int]]] = defaultdict(set)
    for txn in txns:
        key = (txn.date.year, txn.date.month)
        if key not in wanted:
            continue
        for p in txn.postings:
            if p.money is None or not p.account.startswith(prefix):
                continue
            totals[p.account] += p.money.amount
            seen_months[p.account].add(key)
    out: dict[str, Money] = {}
    for account, total in totals.items():
        n = max(len(seen_months[account]), 1)
        out[account] = Money(total / n)
    return out
