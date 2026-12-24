"""web.dashboard_data — compute dashboard data from the journal.

Purpose: turn one org's journal (+ budget file) into the dicts
  web.dashboard.render_dashboard needs. No HTML here.
Inputs: organization id.
Outputs: dict(organization, org_display, balances, summary,
  monthly, budget, transactions, journal_ok, organizations).
  Transactions carry their 1-based journal index + tags (the
  /api/entry address for dashboard edit/tag buttons), and
  organizations lists the current org first so the switcher's
  selected value is the current org id even when its display
  name differs (dashboard JS reads it for API calls).
Invariants:
  - Money is Decimal; monthly income/expenses are Decimal magnitudes.
  - Balances come from web.util.balances (the one implementation).
  - "Current month" is the latest month present in the journal
    (a journal with no recent month would otherwise show all zeros).
  - A corrupt journal raises here — the handler turns that into a
    500 JSON, never a bare connection reset, and never rewrites data.
  - Amounts for display are Money strings ("$1,234.56"); the chart
    gets raw Decimals. No financial data is logged here.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal

from ..budget import show_budget
from ..core.money import Money
from ..core.paths import journal_file
from ..entry.journal_text import comment_tags
from ..journal import parse_file
from ..org import list_organizations, load_metadata
from ..services.accounts import balances

__all__ = ["build_dashboard_data"]


def _usd(bals: dict, account: str) -> str:
    """USD balance for an account, as a Money string, or ""."""
    amount = bals.get(account, {}).get("USD")
    return str(Money(Decimal(amount))) if amount is not None else ""


def _month_key(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def build_dashboard_data(organization: str) -> dict:
    path = journal_file(organization)
    txns = parse_file(path) if path.is_file() else []
    journal_ok = path.is_file()
    bals = balances(organization)
    # Latest month in the journal is the "current" month.
    latest = max((_month_key(t.date) for t in txns), default=None)
    income = Decimal(0)
    expenses = Decimal(0)
    monthly: dict[str, dict[str, Decimal]] = defaultdict(
        lambda: {"income": Decimal(0), "expenses": Decimal(0)})
    for txn in txns:
        key = _month_key(txn.date)
        for p in txn.postings:
            if p.money is None or p.money.commodity != "USD":
                continue
            if p.account.startswith("income:"):
                monthly[key]["income"] += -p.money.amount
                if key == latest:
                    income += -p.money.amount
            elif p.account.startswith("expenses:"):
                monthly[key]["expenses"] += p.money.amount
                if key == latest:
                    expenses += p.money.amount
    months = [{"label": k, "income": v["income"],
               "expenses": v["expenses"]}
              for k, v in sorted(monthly.items())[-6:]]
    budget_rows: list[dict] = []
    if latest:
        try:
            shown = show_budget(path, month=latest)
        except Exception:
            shown = {"lines": []}
        for line in shown["lines"]:
            budgeted = line["budgeted"].amount
            actual = line["actual"].amount
            pct = float(actual / budgeted) if budgeted else 0.0
            budget_rows.append({
                "account": line["account"],
                "budgeted": str(line["budgeted"]),
                "actual": str(line["actual"]), "pct": pct})
    start = max(0, len(txns) - 50)
    transactions = [{
        "index": i + 1, "date": str(t.date),
        "description": t.description, "tags": comment_tags(t.comment),
        "note": getattr(t, "note", "") or "",
        "postings": [{"account": p.account,
                      "amount": str(p.money.amount) if p.money else None,
                      "commodity": p.money.commodity if p.money else None}
                     for p in t.postings]}
        for i, t in reversed(list(enumerate(txns))[start:])]
    org_ids = [m["id"] for m in list_organizations()]
    if organization in org_ids:
        org_ids.remove(organization)
        org_ids.insert(0, organization)
    return {
        "organization": organization,
        "org_display": load_metadata(organization).get("name")
                       or organization,
        "balances": bals,
        "summary": {
            "checking": _usd(bals, "assets:bank:checking"),
            "savings": _usd(bals, "assets:bank:savings"),
            "income_month": str(Money(income)),
            "expenses_month": str(Money(expenses)),
            "net_month": str(Money(income - expenses))},
        "monthly": months,
        "budget": budget_rows,
        "transactions": transactions,
        "journal_ok": journal_ok,
        "organizations": org_ids,
    }
