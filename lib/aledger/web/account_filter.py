"""web.account_filter — multi-account (category) filter model.

Model (one rule everywhere, server-side):
  * URL state is repeatable ``?account=A&account=B``. Each entry
    is an account prefix: it matches that account and descendants
    (``expenses:food`` matches ``expenses:food:grocery``).
  * A transaction is in the filtered set when ANY posting matches
    ANY selected prefix (union; a transaction counts once even
    when several selections match it). No selection = All
    Transactions = no account filter.
  * Centre-panel flows (summary/top/monthly/recent/statistics,
    calendar day totals, burn-down spend, transaction lists) are
    computed from that transaction set intersected with the
    period and the search text, so totals agree with the rows.
  * Account-specific views narrow further by account: budget
    lines overlapping the selection are shown and their actuals
    sum only postings matching both the line and the selection;
    the burn-down pace is the budgeted total of those same
    lines. Bank balances are state, not flow: the selection
    narrows which asset/liability balances are shown, each the
    true all-time balance of that account.
Uncategorized-only (?uncategorized=1) composes the same way:
  is_uncategorized_account is the single definition.
No HTML here; Decimal money, per-commodity, nothing logged.
"""
from __future__ import annotations

import calendar as _cal
from collections import defaultdict
from datetime import date
from decimal import Decimal

from ..core.money import Money
from ..entry.journal_text import comment_tags

__all__ = ["parse_account_filters", "account_matches",
           "txn_matches", "search_matches", "overlaps",
           "dashboard_filtered", "budget_filtered",
           "calendar_filtered", "MAX_FILTERS",
           "is_uncategorized_account", "txn_is_uncategorized",
           "parse_uncategorized"]

MAX_FILTERS = 50
_MAX_LEN = 200


def parse_account_filters(raw) -> list[str]:
    """Normalise ?account= values (str | list | None).

    Strips blanks, de-duplicates preserving order, caps count
    and length. Unknown accounts are kept: they match nothing
    and surface as a clear empty state, never as "all"."""
    if raw is None:
        values = []
    elif isinstance(raw, str):
        values = [raw]
    else:
        values = list(raw)
    out: list[str] = []
    for value in values:
        name = str(value).strip()
        if name and len(name) <= _MAX_LEN and name not in out:
            out.append(name)
        if len(out) >= MAX_FILTERS:
            break
    return out


def account_matches(account: str, filters: list[str]) -> bool:
    return any(account == f or account.startswith(f + ":")
               for f in filters)


def overlaps(a: str, b: str) -> bool:
    """True when prefix a and prefix b share any account."""
    return a == b or a.startswith(b + ":") or b.startswith(a + ":")


def txn_matches(txn, filters: list[str]) -> bool:
    if not filters:
        return True
    return any(account_matches(p.account, filters)
               for p in txn.postings)


def is_uncategorized_account(account: str) -> bool:
    """THE uncategorized definition (one place, web-wide): the
    account is ``uncategorized`` or ends ``:uncategorized``
    (expenses:/income:/any prefix). Case-insensitive."""
    name = (account or "").strip().lower()
    return name == "uncategorized" or \
        name.endswith(":uncategorized")


def txn_is_uncategorized(txn) -> bool:
    """Any posting uncategorized (split txns included)."""
    return any(is_uncategorized_account(p.account)
               for p in txn.postings)


def parse_uncategorized(raw) -> bool:
    """?uncategorized=1 (also true/yes/on); anything else off."""
    return str(raw or "").strip().lower() in (
        "1", "true", "yes", "on")


def search_matches(txn, search_lower: str) -> bool:
    if not search_lower:
        return True
    return (search_lower in txn.description.lower()
            or any(search_lower in p.account.lower()
                   for p in txn.postings))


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
