"""expert — deterministic expert-system commands. No LLM, ever.

Purpose: answer the common money questions with pure heuristics
  over the journal, so they work with Ollama down/absent/disabled.
Commands (`aledger ai expert <name>`):
  - top-expenses:  expense accounts by total (count, average),
                   plus the largest single transactions.
  - subscriptions: recurring charges — same merchant >= 3 times,
                   similar amounts, regular interval (weekly /
                   biweekly / monthly / quarterly / yearly).
  - unusual:       anomaly.detect_anomalies, as rows.
  - cashflow:      per month + commodity: income, expenses, net,
                   savings rate.
Inputs: organization journal (or --journal FILE), --limit.
Outputs: human table or --json; amounts are Decimal strings.
Invariants:
  - Decimal only; never summed across commodities (every grouping
    key includes commodity).
  - Same journal -> same output (sorted, no wall-clock dependence).
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from decimal import Decimal

from ..core.errors import AledgerError, guard, set_verbose
from ..journal import Transaction
from .anomaly import detect_anomalies
from .data import Entry, add_journal_arguments, income_entries, \
    load_transactions, spend_entries

__all__ = ["EXPERTS", "run_expert", "main"]

# (match centre in days, label, canonical period for monthly estimate)
_CADENCES = ((7, "weekly", Decimal(7)), (14, "biweekly", Decimal(14)),
             (30, "monthly", Decimal("365.25") / 12),
             (91, "quarterly", Decimal("365.25") / 4),
             (365, "yearly", Decimal("365.25")))


def _top_expenses(txns: list[Transaction], limit: int) -> dict:
    entries = spend_entries(txns)
    totals: dict[tuple[str, str], list] = defaultdict(
        lambda: [Decimal(0), 0])
    for e in entries:
        cell = totals[(e.account, e.commodity)]
        cell[0] += e.amount
        cell[1] += 1
    rows = [{"account": acct, "commodity": comm, "total": str(total),
             "count": count, "average": str(total / count)}
            for (acct, comm), (total, count) in totals.items()]
    rows.sort(key=lambda r: (-Decimal(r["total"]), r["account"]))
    largest = sorted(entries, key=lambda e: (-e.amount, e.date))[:limit]
    return {"rows": rows[:limit],
            "largest_transactions": [
                {"date": e.date.isoformat(),
                 "description": e.description, "account": e.account,
                 "amount": str(e.amount), "commodity": e.commodity}
                for e in largest]}


def _median_int(values: list[int]) -> int:
    ordered = sorted(values)
    return ordered[len(ordered) // 2]


def _subscription_row(merchant: str, group: list[Entry]) -> dict | None:
    """Recurring-charge verdict for one merchant's charges, or None."""
    if len(group) < 3:
        return None
    amounts = [e.amount for e in group]
    low, high = min(amounts), max(amounts)
    if low <= 0 or high > low * Decimal("1.2"):
        return None  # amounts wander: not a subscription
    gaps = [(b.date - a.date).days
            for a, b in zip(group, group[1:]) if b.date > a.date]
    if len(gaps) < 2:
        return None
    cadence_days = _median_int(gaps)
    match = next(((name, period) for days, name, period in _CADENCES
                  if abs(cadence_days - days) <= max(3, days // 5)),
                 None)
    if match is None:
        return None
    label, period = match
    if any(abs(g - cadence_days) > max(4, cadence_days // 3)
           for g in gaps):
        return None  # irregular interval
    typical = sorted(amounts)[len(amounts) // 2]
    # Canonical period, not the raw median gap: a monthly charge
    # estimates to its typical amount, not 28-31-day noise.
    monthly = typical * (Decimal("365.25") / 12) / period
    return {"merchant": merchant, "account": group[-1].account,
            "commodity": group[-1].commodity, "count": len(group),
            "typical_amount": str(typical), "cadence": label,
            "cadence_days": cadence_days,
            "estimated_monthly": str(monthly.quantize(Decimal("0.01"))),
            "first_date": group[0].date.isoformat(),
            "last_date": group[-1].date.isoformat()}


def _subscriptions(txns: list[Transaction], limit: int) -> dict:
    by_merchant: dict[tuple[str, str], list[Entry]] = defaultdict(list)
    for e in spend_entries(txns):
        by_merchant[(e.merchant, e.commodity)].append(e)
    rows = [row for (merchant, _c), group in sorted(by_merchant.items())
            if (row := _subscription_row(merchant, group)) is not None]
    rows.sort(key=lambda r: -Decimal(r["estimated_monthly"]))
    totals: dict[str, Decimal] = defaultdict(Decimal)
    for r in rows:
        totals[r["commodity"]] += Decimal(r["estimated_monthly"])
    return {"rows": rows[:limit],
            "estimated_monthly_by_commodity":
                {c: str(v) for c, v in sorted(totals.items())}}


def _unusual(txns: list[Transaction], limit: int) -> dict:
    found = detect_anomalies(txns)
    return {"rows": [a.to_dict() for a in found[:limit]],
            "count": len(found)}


def _cashflow(txns: list[Transaction], limit: int) -> dict:
    cells: dict[tuple[str, str], list] = defaultdict(
        lambda: [Decimal(0), Decimal(0)])
    for e in income_entries(txns):
        cells[(e.date.strftime("%Y-%m"), e.commodity)][0] += e.amount
    for e in spend_entries(txns):
        cells[(e.date.strftime("%Y-%m"), e.commodity)][1] += e.amount
    rows = []
    for (month, commodity), (income, expenses) in sorted(cells.items()):
        rate = ((income - expenses) / income * 100).quantize(
            Decimal("0.1")) if income > 0 else None
        rows.append({"month": month, "commodity": commodity,
                     "income": str(income), "expenses": str(expenses),
                     "net": str(income - expenses),
                     "savings_rate_pct": str(rate) if rate is not None
                     else None})
    return {"rows": rows[-limit:] if limit else rows}


EXPERTS = {
    "top-expenses": _top_expenses,
    "subscriptions": _subscriptions,
    "unusual": _unusual,
    "cashflow": _cashflow,
}


def run_expert(name: str, txns: list[Transaction],
               limit: int = 10) -> dict:
    """Run one expert command; result dict always has 'expert'+'rows'."""
    fn = EXPERTS.get(name)
    if fn is None:
        raise AledgerError(
            "usage", f"unknown expert {name!r}",
            hint="pick one of: " + ", ".join(sorted(EXPERTS)))
    return {"expert": name, **fn(txns, limit)}


def _print_rows(rows: list[dict]) -> None:
    if not rows:
        print("(none)")
        return
    keys = list(rows[0])
    widths = {k: max(len(k), *(len(str(r.get(k, ""))) for r in rows))
              for k in keys}
    print("  ".join(k.ljust(widths[k]) for k in keys))
    for r in rows:
        print("  ".join(str(r.get(k, "")).ljust(widths[k]) for k in keys))


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="aledger ai expert",
        description="Deterministic expert commands (heuristics only, "
                    "no LLM): " + ", ".join(sorted(EXPERTS)) + ", list")
    p.add_argument("name", nargs="?", default="list",
                   help="expert name, or 'list' (default)")
    p.add_argument("--limit", type=int, default=10,
                   help="max rows (default 10; cashflow: last N months)")
    p.add_argument("--json", action="store_true",
                   help="JSON output; amounts are Decimal strings")
    p.add_argument("--verbose", action="store_true")
    add_journal_arguments(p)
    return p


@guard
def main(argv: list[str] | None = None) -> int:
    """Entry point for `aledger ai expert <name>`."""
    from ..core.errors import extract_verbose
    if argv is None:
        argv = sys.argv[1:]
    verbose, argv = extract_verbose(list(argv))
    if verbose:
        set_verbose(True)
    args = _build_parser().parse_args(argv)
    if args.name == "list":
        names = sorted(EXPERTS)
        print(json.dumps({"experts": names}, indent=2) if args.json
              else "\n".join(names))
        return 0
    if args.limit < 1:
        raise AledgerError("usage", "--limit must be >= 1")
    txns, organization, _path = load_transactions(args)
    result = {"organization": organization,
              **run_expert(args.name, txns, limit=args.limit)}
    if args.json:
        print(json.dumps(result, indent=2))
        return 0
    print(f"expert: {args.name}")
    _print_rows(result["rows"])
    for key in ("largest_transactions",
                "estimated_monthly_by_commodity", "count"):
        if key in result:
            print(f"{key}: {result[key]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
