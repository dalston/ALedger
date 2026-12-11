"""forecast_cmd — `aledger forecast`. Wired into cli.py by the
coordinator; this module owns the subcommand, not the top dispatch.

Purpose: CLI report over forecast.forecast_monthly (mean of the last
  N full months per account).
Inputs: organization journal under $ALEDGER_DATA; --months, --prefix.
Outputs: human table, or --json with Decimal amounts as strings.
Invariants:
  - Per-commodity: forecast_monthly is called once per commodity on
    postings filtered to that commodity, so amounts are never summed
    across commodities (the raw compute would mix them into one Money).
  - Totals are per commodity only. Money is Decimal; no float.
  - Colour only when stdout is a TTY and NO_COLOR is unset; never
    in --json output.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import defaultdict
from datetime import date
from decimal import Decimal

from .core.errors import AledgerError, guard, set_verbose
from .core.paths import journal_file
from .forecast import forecast_monthly
from .journal import Posting, Transaction, parse_file

__all__ = ["main", "forecast_rows"]

_PREFIX_RE = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9 _\-]*(:[A-Za-z0-9][A-Za-z0-9 _\-]*)*:?$")


def _bold(text: str) -> str:
    """Bold when colour is allowed: TTY stdout and NO_COLOR unset."""
    if sys.stdout.isatty() and "NO_COLOR" not in os.environ:
        return f"\033[1m{text}\033[0m"
    return text


def _window(months: int, today: date) -> set[tuple[int, int]]:
    """The `months` full (year, month) keys before today's month —
    same window forecast_monthly uses."""
    year, month, keys = today.year, today.month, set()
    for _ in range(months):
        month -= 1
        if month == 0:
            month, year = 12, year - 1
        keys.add((year, month))
    return keys


def forecast_rows(txns: list[Transaction], months: int = 3,
                  prefix: str = "expenses:",
                  today: date | None = None) -> list[dict]:
    """Forecast rows: {account, commodity, amount (Decimal),
    months_present}. One row per (account, commodity), sorted.
    months_present is how many window months the account appeared
    in — forecast_monthly averages over those, not over `months`."""
    today = today or date.today()
    wanted = _window(months, today)
    commodities = sorted({
        p.money.commodity for t in txns for p in t.postings
        if p.money is not None and p.account.startswith(prefix)
        and (t.date.year, t.date.month) in wanted})
    present: dict[tuple[str, str], set[tuple[int, int]]] = defaultdict(set)
    for t in txns:
        key = (t.date.year, t.date.month)
        if key not in wanted:
            continue
        for p in t.postings:
            if p.money is not None and p.account.startswith(prefix):
                present[(p.account, p.money.commodity)].add(key)
    rows: list[dict] = []
    for commodity in commodities:
        filtered = [
            Transaction(t.date, t.description,
                        [Posting(p.account, p.money)
                         for p in t.postings
                         if p.money is not None
                         and p.money.commodity == commodity])
            for t in txns]
        for account, money in forecast_monthly(
                filtered, months=months, prefix=prefix,
                today=today).items():
            rows.append({
                "account": account, "commodity": commodity,
                "amount": money.amount,
                "months_present": len(present[(account, commodity)]),
            })
    rows.sort(key=lambda r: (r["account"], r["commodity"]))
    return rows


def _totals(rows: list[dict]) -> dict[str, Decimal]:
    totals: dict[str, Decimal] = {}
    for r in rows:  # per commodity only — never across commodities
        totals[r["commodity"]] = totals.get(r["commodity"], Decimal(0)) \
            + r["amount"]
    return totals


def _build_parser() -> argparse.ArgumentParser:
    from .org import add_organization_argument
    p = argparse.ArgumentParser(
        prog="aledger forecast",
        description="Projected monthly amount per account: mean of "
                    "the last N full months.")
    p.add_argument("--months", type=int, default=3,
                   help="full months to average (1-60, default 3)")
    p.add_argument("--prefix", default="expenses:",
                   help="account prefix (default expenses:)")
    p.add_argument("--today", help="as-of date YYYY-MM-DD "
                   "(default: today; current month is excluded)")
    p.add_argument("--json", action="store_true",
                   help="JSON output; amounts are Decimal strings")
    p.add_argument("--verbose", action="store_true")
    add_organization_argument(p)
    return p


@guard
def main(argv: list[str] | None = None) -> int:
    """Entry point for `aledger forecast ...`. Returns an exit code."""
    from .core.errors import extract_verbose
    from .org import resolve_organization
    if argv is None:
        argv = sys.argv[1:]
    verbose, argv = extract_verbose(list(argv))
    if verbose:
        set_verbose(True)
    args = _build_parser().parse_args(argv)
    if not 1 <= args.months <= 60:
        raise AledgerError("usage", "--months must be between 1 and 60")
    if not _PREFIX_RE.match(args.prefix):
        raise AledgerError("bad-input",
                           f"invalid account prefix {args.prefix!r}")
    today = date.today()
    if args.today:
        try:
            today = date.fromisoformat(args.today)
        except ValueError as exc:
            raise AledgerError("bad-date",
                               f"invalid --today {args.today!r}") from exc
    organization = resolve_organization(args)
    path = journal_file(organization)
    if not path.is_file():
        raise AledgerError("no-journal", f"no journal at {path}")
    rows = forecast_rows(parse_file(path), months=args.months,
                         prefix=args.prefix, today=today)
    totals = _totals(rows)
    if args.json:
        print(json.dumps({
            "organization": organization, "months": args.months,
            "prefix": args.prefix, "as_of": today.isoformat(),
            "rows": [{"account": r["account"],
                      "commodity": r["commodity"],
                      "amount": str(r["amount"]),
                      "months_present": r["months_present"]}
                     for r in rows],
            "totals_by_commodity": {c: str(v) for c, v in
                                    sorted(totals.items())},
        }, indent=2))
        return 0
    print(_bold(f"Forecast — mean of last {args.months} full month(s) "
                f"for {args.prefix} (as of {today.isoformat()})"))
    if not rows:
        print("No forecast data in that window.")
        return 0
    print(f"{'account':<38} {'commodity':<10} {'per month':>14} "
          f"{'months':>6}")
    for r in rows:
        print(f"{r['account']:<38} {r['commodity']:<10} "
              f"{str(r['amount']):>14} {r['months_present']:>6}")
    for commodity, total in sorted(totals.items()):
        print(f"{'TOTAL ' + commodity:<38} {commodity:<10} "
              f"{str(total):>14}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
