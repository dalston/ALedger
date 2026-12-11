"""budget — periodic budget vs actuals. Reads journal, never edits it.

Purpose: parse `~ monthly` budget lines, compare to actual postings,
  generate a budget from actuals, and show budgeted vs actual.
Inputs: budget journal text, transactions (same period).
Outputs: list[BudgetLine] (account, budgeted Money, actual Money, diff);
  `budget_from_actuals` -> hledger-valid periodic-transaction text.
Invariants:
  - Budget accounts are virtual (parenthesised in hledger) — treat them
    as plain accounts here; the caller renders them with ().
  - Actuals sum postings for the account (and children) in the period.
  - Money is Decimal; no float. Averages are rounded to cents.
  - A generated budget balances: a checking plug absorbs rounding.
  - Only USD postings are budgeted (multi-currency budgets are out
    of scope for this slice); equity/opening balances are excluded.
"""
from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from ..core.atomic import atomic_write
from ..core.money import Money, parse_money
from ..journal import Transaction, parse_file

__all__ = ["BudgetLine", "parse_budget", "compare", "budget_from_actuals",
           "recommend_period", "show_budget", "write_budget_file",
           "parse_month", "rollover_budget", "PERIODS"]

PERIODS = ("daily", "weekly", "monthly", "quarterly", "yearly")

_PERIODIC_RE = re.compile(r"^~\s+(daily|weekly|monthly|quarterly|yearly)"
                           r"\s*$", re.I)
_POST_RE = re.compile(r"^\s+\(?([a-z0-9:_\-]+)\)?\s{2,}(\S.*)$", re.I)
_CENT = Decimal("0.01")

# Monthly scale factor per budget period (weekly = 52/12 months, etc.).
_PERIOD_TO_MONTHLY = {"daily": Decimal(365) / 12, "weekly": Decimal(52) / 12,
                      "monthly": Decimal(1), "quarterly": Decimal(1) / 3,
                      "yearly": Decimal(1) / 12}


@dataclass
class BudgetLine:
    account: str
    budgeted: Money
    actual: Money = None  # type: ignore[assignment]
    period: str = "monthly"

    @property
    def diff(self) -> Money:
        """Actual - budgeted (positive = over budget for expenses)."""
        return Money(self.actual.amount - self.budgeted.amount,
                     self.budgeted.commodity)

    @property
    def monthly_budgeted(self) -> Money:
        """Budgeted amount scaled to one month."""
        return Money(self.budgeted.amount * _PERIOD_TO_MONTHLY[self.period],
                     self.budgeted.commodity)


def parse_budget(text: str) -> list[BudgetLine]:
    """Parse `~ <period>` blocks. Each block: one budgeted amount per
    account. Lines keep the period of the block they came from."""
    lines: list[BudgetLine] = []
    period = "monthly"
    in_block = False
    for raw in text.splitlines():
        line = raw.rstrip()
        m = _PERIODIC_RE.match(line)
        if m:
            period, in_block = m.group(1).lower(), True
            continue
        if in_block:
            if not line.strip():
                in_block = False
                continue
            pm = _POST_RE.match(line)
            if pm:
                lines.append(BudgetLine(pm.group(1),
                                        parse_money(pm.group(2)), period))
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
                              Money(amt, line.budgeted.commodity),
                              line.period))
    return out


def _periods_in_range(start: date, end: date, period: str) -> Decimal:
    """Number of `period`s spanned by [start, end] (fractional ok)."""
    days = Decimal((end - start).days + 1)
    if period == "daily":
        return days
    if period == "weekly":
        return days / 7
    months = (Decimal((end.year - start.year) * 12
                      + (end.month - start.month) + 1))
    if period == "monthly":
        return months
    if period == "quarterly":
        return months / 3
    return months / 12  # yearly


def recommend_period(start: date, end: date) -> tuple[str, str]:
    """Auto-pick a budget period from the span; prints the reason too."""
    span = (end - start).days
    if span < 45:
        period = "weekly"
        reason = (f"short span ({span} days): monthly would hide "
                  f"variation, so weekly")
    elif span < 365:
        period = "monthly"
        reason = f"span of {span} days fits monthly budgeting"
    elif span < 730:
        period = "quarterly"
        reason = (f"span of {span} days (>= 1 year): quarterly keeps "
                  f"the budget readable")
    else:
        period = "yearly"
        reason = (f"span of {span} days (>= 2 years): yearly keeps "
                  f"the budget readable")
    print(f"period: {period} — {reason}")
    return period, reason


def budget_from_actuals(transactions: list[Transaction], start: date,
                        end: date, period: str = "auto") -> str:
    """Generate a hledger periodic-transaction budget from actuals.

    One `~ <period>` rule; one line per expense/income account with the
    average amount per period over [start, end], rounded to cents.
    A checking plug line makes the rule balance exactly.
    """
    if period == "auto":
        period, _ = recommend_period(start, end)
    if period not in PERIODS:
        raise ValueError(f"unknown period {period!r}; use one of "
                         f"{', '.join(PERIODS)} or 'auto'")
    n = _periods_in_range(start, end, period)
    totals: dict[str, Decimal] = {}
    for txn in transactions:
        if not (start <= txn.date <= end):
            continue
        for p in txn.postings:
            if p.money is None or p.money.commodity != "USD":
                continue
            if p.account.startswith(("equity:", "assets:bank:checking")):
                continue  # opening balances / plug source, not budgeted
            if not (p.account.startswith(("expenses:", "income:"))):
                continue
            totals[p.account] = totals.get(p.account, Decimal(0)) \
                + p.money.amount
    lines: list[tuple[str, Money]] = []
    for account in sorted(totals):
        avg = (totals[account] / n).quantize(_CENT, rounding=ROUND_HALF_UP)
        if avg != 0:
            lines.append((account, Money(avg)))
    plug = -sum((m.amount for _, m in lines), Decimal(0))
    header = (f"; ALedger budget generated from actuals "
              f"{start.isoformat()} to {end.isoformat()}\n"
              f"; Period: {period} (average per period over the range; "
              f"USD only)\n"
              f"; Regenerate with: aledger budget init --from {start} "
              f"--to {end} --period {period}\n")
    body = [f"~ {period}"]
    width = max((len(a) for a, _ in lines), default=0)
    for account, money in lines:
        body.append(f"    {account:<{width}}  {money}")
    if plug != 0:
        body.append(f"    {'assets:bank:checking':<{width}}  {Money(plug)}")
    return header + "\n".join(body) + "\n"


def show_budget(journal_path: str | Path, month: str | None = None) -> dict:
    """Budgeted vs actual for one month.

    `journal_path` is the main journal; the budget journal is the
    `budget-*.journal` file in the same directory (preferring the
    month-specific budget-YYYY-MM.journal written by rollover, then
    budget-monthly.journal, then first match). `month` is 'YYYY-MM'
    or None
    (current month). Returns a dict with month, lines (account,
    budgeted/actual/diff as Money), and totals.
    """
    journal_path = Path(journal_path)
    if not journal_path.is_file():
        raise FileNotFoundError(f"no journal at {journal_path}")
    if month is None:
        today = date.today()
        month = f"{today.year:04d}-{today.month:02d}"
    year, mon = int(month[:4]), int(month[5:7])
    start = date(year, mon, 1)
    end = date(year, mon, calendar.monthrange(year, mon)[1])
    candidates = sorted(journal_path.parent.glob("budget-*.journal"))
    budget_path = None
    for preferred in (f"budget-{month}.journal",
                      "budget-monthly.journal"):
        candidate = journal_path.parent / preferred
        if candidate.is_file():
            budget_path = candidate
            break
    if budget_path is None and candidates:
        budget_path = candidates[0]
    budget = parse_budget(budget_path.read_text(encoding="utf-8")) \
        if budget_path else []
    txns = parse_file(journal_path)
    compared = compare(budget, txns, start, end)
    lines = [{"account": l.account,
              "period": l.period,
              "budgeted": l.monthly_budgeted,
              "actual": l.actual,
              "diff": Money(l.actual.amount - l.monthly_budgeted.amount,
                            l.actual.commodity)}
             for l in compared]
    total = lambda key: Money(sum((l[key].amount for l in lines),
                                  Decimal(0)))
    return {"month": month, "start": start, "end": end,
            "journal_path": str(journal_path),
            "budget_path": str(budget_path) if budget_path else None,
            "lines": lines,
            "totals": {"budgeted": total("budgeted"),
                       "actual": total("actual"),
                       "diff": total("diff")}}


def write_budget_file(path: str | Path, text: str) -> Path:
    """Write budget text atomically. Returns the path written."""
    path = Path(path)
    atomic_write(path, text)
    return path


# Rollover lives in budget/rollover.py (module-size limit);
# imported last: it reads BudgetLine/parse_budget from this module.
from .rollover import parse_month, rollover_budget  # noqa: E402,F401
