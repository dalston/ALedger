"""reports.compute — pure aggregation over journal transactions.

Purpose: monthly income/expense by account, balances, monthly
  income/expense summaries (chart input), daily burn-down vs budget.
Inputs: list[Transaction] (journal package), period bounds,
  optional budget lines (budget package).
Outputs: dataclass rows / plain dicts; every amount is a Decimal.
Invariants:
  - Per-commodity: amounts are never summed across commodities.
  - Income/expense amounts are natural magnitudes: income is
    positive (-sum of income postings, stored negative in the
    journal), expenses positive (sum of expense postings); a
    refund/rebate keeps its sign. Balances stay signed, as stored.
  - A single amount-less (inferred) posting in a one-commodity
    transaction is resolved as the balancing amount; anything
    more ambiguous is skipped, never guessed.
  - No I/O, no float.
"""
from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from ..budget import BudgetLine
from ..core.money import Money
from ..journal import Transaction

__all__ = ["AccountRow", "BalanceRow", "MonthSummary", "BurndownRow",
           "parse_month", "month_bounds", "month_key", "year_bounds",
           "build_report", "monthly_summaries", "burndown",
           "budget_monthly_totals"]

_MONTH_RE = re.compile(r"^(\d{4})-(\d{2})$")
_ZERO = Decimal(0)


@dataclass(frozen=True)
class AccountRow:
    period: str          # "YYYY-MM" (monthly) or the report label
    section: str         # "income" | "expense"
    account: str
    commodity: str
    amount: Decimal      # natural magnitude (see module docstring)


@dataclass(frozen=True)
class BalanceRow:
    account: str
    commodity: str
    amount: Decimal      # signed, cumulative through the report end


@dataclass(frozen=True)
class MonthSummary:
    month: str           # "YYYY-MM"
    commodity: str
    income: Decimal      # positive magnitude
    expenses: Decimal    # positive magnitude

    @property
    def net(self) -> Decimal:
        return self.income - self.expenses


@dataclass(frozen=True)
class BurndownRow:
    day: date
    commodity: str
    spent: Decimal                 # expense postings that day
    cumulative: Decimal            # month-to-date spend
    budget: Decimal | None         # monthly budget, if known
    pace: Decimal | None           # linear pace: budget*day/days
    remaining: Decimal | None      # budget - cumulative


def parse_month(text: str) -> tuple[int, int]:
    """'YYYY-MM' -> (year, month). Raises ValueError otherwise."""
    m = _MONTH_RE.match(text or "")
    if not m:
        raise ValueError(f"bad month {text!r}; use YYYY-MM")
    year, month = int(m.group(1)), int(m.group(2))
    if year < 1 or not 1 <= month <= 12:
        raise ValueError(f"bad month {text!r}; use YYYY-MM")
    return year, month


def month_key(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def month_bounds(year: int, month: int) -> tuple[date, date]:
    last = calendar.monthrange(year, month)[1]
    return date(year, month, 1), date(year, month, last)


def year_bounds(year: int) -> tuple[date, date]:
    if not 1 <= year <= 9999:
        raise ValueError(f"bad year {year!r}; use YYYY")
    return date(year, 1, 1), date(year, 12, 31)


def _postings(txn: Transaction) -> list[tuple[str, Money]]:
    """(account, Money) pairs, resolving one inferred posting."""
    known = [(p.account, p.money) for p in txn.postings
             if p.money is not None]
    missing = [p for p in txn.postings if p.money is None]
    if len(missing) == 1 and known and \
            len({m.commodity for _, m in known}) == 1:
        total = sum((m.amount for _, m in known), _ZERO)
        known.append((missing[0].account,
                      Money(-total, known[0][1].commodity)))
    return known


def _section(account: str) -> str | None:
    head = account.split(":", 1)[0]
    if head == "income":
        return "income"
    if head == "expenses":
        return "expense"
    return None


def _natural(section: str, amount: Decimal) -> Decimal:
    return -amount if section == "income" else amount


def build_report(txns: list[Transaction], start: date, end: date,
                 label: str, monthly: bool = False) -> dict:
    """Income/expense by account in [start, end] + balances at end.

    monthly=True keys each row by its YYYY-MM (year reports);
    otherwise every row carries `label` (month reports). Returns
    {period, start, end, rows, totals, balances}; totals are
    per (section, commodity) — never across commodities.
    """
    agg: dict[tuple[str, str, str, str], Decimal] = {}
    bals: dict[tuple[str, str], Decimal] = {}
    for txn in txns:
        if txn.date > end:
            continue
        period = month_key(txn.date) if monthly else label
        for account, money in _postings(txn):
            key = (account, money.commodity)
            bals[key] = bals.get(key, _ZERO) + money.amount
            section = _section(account)
            if section is None or txn.date < start:
                continue
            rkey = (period, section, account, money.commodity)
            agg[rkey] = agg.get(rkey, _ZERO) + _natural(
                section, money.amount)
    order = {"income": 0, "expense": 1}
    rows = [AccountRow(p, s, a, c, amt)
            for (p, s, a, c), amt in sorted(
                agg.items(),
                key=lambda kv: (kv[0][0], order[kv[0][1]],
                                kv[0][2], kv[0][3]))]
    totals_agg: dict[tuple[str, str], Decimal] = {}
    for row in rows:
        tkey = (row.section, row.commodity)
        totals_agg[tkey] = totals_agg.get(tkey, _ZERO) + row.amount
    totals = [{"section": s, "commodity": c, "amount": amt}
              for (s, c), amt in sorted(
                  totals_agg.items(),
                  key=lambda kv: (order[kv[0][0]], kv[0][1]))]
    balances = [BalanceRow(a, c, amt)
                for (a, c), amt in sorted(bals.items()) if amt != 0]
    return {"period": label, "start": start, "end": end,
            "rows": rows, "totals": totals, "balances": balances}


def _month_range(end_year: int, end_month: int,
                 count: int) -> list[tuple[int, int]]:
    idx = end_year * 12 + (end_month - 1)
    return [((i // 12), (i % 12) + 1)
            for i in range(idx - count + 1, idx + 1)]


def monthly_summaries(txns: list[Transaction], months: int,
                      end_month: str | None = None,
                      commodity: str | None = None
                      ) -> list[MonthSummary]:
    """Income/expense magnitudes for the last `months` months.

    The window ends at `end_month`, else the latest month in the
    journal, else the current month; empty months are zero-filled.
    One series per commodity present (or only `commodity`).
    """
    if months < 1:
        raise ValueError("months must be >= 1")
    if end_month:
        end_year, end_mon = parse_month(end_month)
    elif txns:
        latest = max(t.date for t in txns)
        end_year, end_mon = latest.year, latest.month
    else:
        today = date.today()
        end_year, end_mon = today.year, today.month
    window = [f"{y:04d}-{m:02d}"
              for y, m in _month_range(end_year, end_mon, months)]
    in_window = set(window)
    data: dict[tuple[str, str], list[Decimal]] = {}
    for txn in txns:
        key_month = month_key(txn.date)
        if key_month not in in_window:
            continue
        for account, money in _postings(txn):
            section = _section(account)
            if section is None:
                continue
            if commodity and money.commodity != commodity.upper():
                continue
            slot = data.setdefault((key_month, money.commodity),
                                   [_ZERO, _ZERO])
            slot[0 if section == "income" else 1] += _natural(
                section, money.amount)
    if commodity:
        commodities = [commodity.upper()]
    else:
        commodities = sorted({c for _, c in data}) or ["USD"]
    return [MonthSummary(month, comm,
                         *data.get((month, comm), [_ZERO, _ZERO]))
            for month in window for comm in commodities]


def budget_monthly_totals(lines: list[BudgetLine]
                          ) -> dict[str, Decimal]:
    """Monthly expense budget per commodity (lines scaled to a
    month via BudgetLine.monthly_budgeted; income/assets ignored)."""
    totals: dict[str, Decimal] = {}
    for line in lines:
        if _section(line.account) != "expense":
            continue
        money = line.monthly_budgeted
        totals[money.commodity] = totals.get(
            money.commodity, _ZERO) + money.amount
    return totals


def burndown(txns: list[Transaction], month: str,
             budget: dict[str, Decimal] | None = None
             ) -> list[BurndownRow]:
    """Daily cumulative expense spend vs budget / linear pace.

    One row per day per commodity (commodities from the month's
    expense postings plus any budget keys; USD when neither).
    budget/pace/remaining are None for a commodity with no budget.
    """
    year, mon = parse_month(month)
    start, end = month_bounds(year, mon)
    days = end.day
    daily: dict[tuple[int, str], Decimal] = {}
    commodities = set(budget or ())
    for txn in txns:
        if not start <= txn.date <= end:
            continue
        for account, money in _postings(txn):
            if _section(account) != "expense":
                continue
            commodities.add(money.commodity)
            key = (txn.date.day, money.commodity)
            daily[key] = daily.get(key, _ZERO) + money.amount
    if not commodities:
        commodities = {"USD"}
    rows: list[BurndownRow] = []
    cumulative = {c: _ZERO for c in commodities}
    for day in range(1, days + 1):
        for comm in sorted(commodities):
            spent = daily.get((day, comm), _ZERO)
            cumulative[comm] += spent
            limit = (budget or {}).get(comm)
            if limit is None:
                pace = remaining = None
            else:
                pace = Money(limit * day / days, comm).amount
                remaining = limit - cumulative[comm]
            rows.append(BurndownRow(
                date(year, mon, day), comm, spent,
                cumulative[comm], limit, pace, remaining))
    return rows
