"""services.filtered_views — filtered dashboard/budget/calendar data.

Purpose: centre-panel computations over an already-filtered
  transaction set, so Web totals agree with displayed rows and
  any future interface reuses the same numbers.
Public API: dashboard_filtered, budget_filtered, calendar_filtered.
Depends on: core.money, entry.journal_text (tags), services.filtering.
Depended on by: web (via web.account_filter shim).
Invariants: Decimal, per-commodity except explicitly-USD cards;
  no HTML, nothing logged.
"""
from __future__ import annotations

import calendar as _cal
from collections import defaultdict
from datetime import date
from decimal import Decimal

from ..core.money import Money
from ..entry.journal_text import comment_tags
from .filtering import (account_matches, overlaps, search_matches,
                        txn_is_uncategorized, txn_matches)

__all__ = ["dashboard_filtered", "budget_filtered",
           "calendar_filtered"]


def _usd_flows(txns) -> tuple[Decimal, Decimal]:
    income = expenses = Decimal(0)
    for txn in txns:
        for p in txn.postings:
            eff = p.effective()
            if eff is None or eff.commodity != "USD":
                continue
            if p.account.startswith("income:"):
                income += -eff.amount
            elif p.account.startswith("expenses:"):
                expenses += eff.amount
    return income, expenses


def dashboard_filtered(all_txns, period_txns, trend_txns,
                       filters: list[str]) -> dict:
    """Summary / monthly trend / balances for the Dashboards view.

    Summary income/expenses/net: USD flows of the period set.
    Monthly: USD flows by month over the trend set (account +
    search, ending at the anchor month), last 6 months.
    Balances: all-time per-commodity totals for asset/liability
    accounts inside the selection (all of them when unfiltered).
    Checking/savings cards follow the same rule (blank when the
    account is outside the selection)."""
    balances: dict[str, dict[str, Decimal]] = defaultdict(
        lambda: defaultdict(Decimal))
    for txn in all_txns:
        for p in txn.postings:
            eff = p.effective()
            if eff is None:
                continue
            if not p.account.startswith(("assets:", "liabilities:")):
                continue
            if filters and not account_matches(p.account, filters):
                continue
            balances[p.account][eff.commodity] += eff.amount
    bals = {a: {c: str(v) for c, v in sorted(comms.items())}
            for a, comms in sorted(balances.items())}

    def card(account: str) -> str:
        amount = bals.get(account, {}).get("USD")
        return str(Money(Decimal(amount))) if amount else ""

    income, expenses = _usd_flows(period_txns)
    monthly: dict[str, dict[str, Decimal]] = defaultdict(
        lambda: {"income": Decimal(0), "expenses": Decimal(0)})
    for txn in trend_txns:
        key = f"{txn.date.year:04d}-{txn.date.month:02d}"
        inc, exp = _usd_flows([txn])
        monthly[key]["income"] += inc
        monthly[key]["expenses"] += exp
    months = [{"label": k, "income": v["income"],
               "expenses": v["expenses"]}
              for k, v in sorted(monthly.items())[-6:]]
    return {
        "balances": bals, "monthly": months,
        "summary": {
            "checking": card("assets:bank:checking"),
            "savings": card("assets:bank:savings"),
            "income_month": str(Money(income)),
            "expenses_month": str(Money(expenses)),
            "net_month": str(Money(income - expenses))}}


def budget_filtered(lines, txns, month: str,
                    filters: list[str], search_lower: str,
                    uncategorized: bool = False):
    """(budget line dicts, pace totals) for one month.

    ``lines`` are show_budget line dicts (budgeted = monthly
    Money). A line is shown when it overlaps the selection (or
    always, unfiltered). Actuals sum effective postings in the
    month matching the line prefix and, when filtering, the
    selection; search narrows by transaction. Pace totals sum
    the monthly budgeted amount of shown expense lines, per
    commodity — the same lines the Budget view displays."""
    year, mon = int(month[:4]), int(month[5:7])
    start = date(year, mon, 1)
    end = date(year, mon, _cal.monthrange(year, mon)[1])
    shown, pace = [], defaultdict(Decimal)
    for line in lines:
        account = line["account"]
        if filters and not any(overlaps(account, f)
                               for f in filters):
            continue
        budgeted = line["budgeted"]
        actual = Decimal(0)
        for txn in txns:
            if not start <= txn.date <= end:
                continue
            if not search_matches(txn, search_lower):
                continue
            if uncategorized and not txn_is_uncategorized(txn):
                continue
            for p in txn.postings:
                eff = p.effective()
                if eff is None or eff.commodity != budgeted.commodity:
                    continue
                if not (p.account == account
                        or p.account.startswith(account + ":")):
                    continue
                if filters and not account_matches(p.account,
                                                   filters):
                    continue
                actual += eff.amount
        shown.append({
            "account": account, "period": line["period"],
            "budgeted": str(budgeted),
            "actual": str(Money(actual, budgeted.commodity)),
            "diff": str(Money(actual - budgeted.amount,
                              budgeted.commodity)),
            "pct": float(actual / budgeted.amount)
                   if budgeted.amount else 0.0})
        if account.startswith("expenses:"):
            pace[budgeted.commodity] += budgeted.amount
    return shown, dict(pace)


def calendar_filtered(indexed_txns, month: str,
                      filters: list[str], search_lower: str,
                      uncategorized: bool = False) -> dict:
    """Month grid data from the filtered transaction set.

    Per-day count = filtered transactions that day; per-day and
    month totals = expense postings of those transactions, per
    commodity (month total is exactly the sum of the days)."""
    year, mon = int(month[:4]), int(month[5:7])
    days = {}
    for day in range(1, _cal.monthrange(year, mon)[1] + 1):
        iso = date(year, mon, day).isoformat()
        days[iso] = {"date": iso, "count": 0, "totals": {},
                     "transactions": []}
    month_totals: dict[str, Decimal] = defaultdict(Decimal)
    count = 0
    for i, txn in indexed_txns:
        if txn.date.year != year or txn.date.month != mon:
            continue
        if not txn_matches(txn, filters):
            continue
        if not search_matches(txn, search_lower):
            continue
        if uncategorized and not txn_is_uncategorized(txn):
            continue
        count += 1
        entry = days[txn.date.isoformat()]
        entry["count"] += 1
        entry["transactions"].append({
            "index": i + 1, "date": txn.date.isoformat(),
            "description": txn.description,
            "tags": comment_tags(txn.comment),
            "postings": [{
                "account": p.account,
                "amount": str(p.money.amount) if p.money else None,
                "commodity": p.money.commodity if p.money else None}
                for p in txn.postings]})
        totals = entry["totals"]
        for p in txn.postings:
            eff = p.effective()
            if eff is None or not p.account.startswith("expenses:"):
                continue
            totals[eff.commodity] = totals.get(
                eff.commodity, Decimal(0)) + eff.amount
            month_totals[eff.commodity] += eff.amount
    for entry in days.values():
        entry["totals"] = {k: str(v) for k, v in
                           sorted(entry["totals"].items())}
    return {"month": f"{year:04d}-{mon:02d}",
            "days": [days[k] for k in sorted(days)],
            "totals": {k: str(v) for k, v in
                       sorted(month_totals.items())},
            "transaction_count": count}
