"""reports.tax — yearly income/expense totals by account group.

Purpose: tax-export — one row per (kind, category, account,
  commodity) for a calendar year, CSV or JSON.
Inputs: list[Transaction], year.
Outputs: TaxRow list; rendered text. Amounts are natural
  magnitudes (income positive) as Decimal strings; `category` is
  the second account segment (expenses:food:grocery -> food) so a
  spreadsheet can pivot by account group (`category` field,
kept for compatibility) or by full account.
Invariants:
  - Per-commodity: never summed across commodities.
  - CSV starts with a single `#` header comment (year + not-tax-
    advice disclaimer); no other prose in the output. JSON carries
    the same disclaimer as a field.
  - Read-only; Decimal only.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from decimal import Decimal

from ..journal import Transaction
from .compute import _natural, _postings, _section, year_bounds
from .render import delimited

__all__ = ["TaxRow", "tax_totals", "render_tax", "DISCLAIMER"]

DISCLAIMER = ("totals from journal postings; "
              "not tax advice — verify before filing")
_FIELDS = ["year", "kind", "category", "account", "commodity",
           "total", "postings"]


@dataclass(frozen=True)
class TaxRow:
    year: int
    kind: str            # "income" | "expense"
    category: str        # second account segment
    account: str
    commodity: str
    total: Decimal       # natural magnitude
    postings: int


def tax_totals(txns: list[Transaction], year: int) -> list[TaxRow]:
    """Yearly totals by income/expense account group + account."""
    start, end = year_bounds(year)
    agg: dict[tuple[str, str, str, str], list] = {}
    for txn in txns:
        if not start <= txn.date <= end:
            continue
        for account, money in _postings(txn):
            kind = _section(account)
            if kind is None:
                continue
            parts = account.split(":")
            category = parts[1] if len(parts) > 1 else parts[0]
            key = (kind, category, account, money.commodity)
            slot = agg.setdefault(key, [Decimal(0), 0])
            slot[0] += _natural(kind, money.amount)
            slot[1] += 1
    order = {"income": 0, "expense": 1}
    return [TaxRow(year, kind, cat, acct, comm, total, count)
            for (kind, cat, acct, comm), (total, count) in sorted(
                agg.items(),
                key=lambda kv: (order[kv[0][0]], kv[0][1],
                                kv[0][2], kv[0][3]))]


def render_tax(rows: list[TaxRow], year: int,
               fmt: str = "csv") -> str:
    """TaxRow list -> csv (with `#` header comment) | json."""
    dicts = [{"year": str(r.year), "kind": r.kind,
              "category": r.category, "account": r.account,
              "commodity": r.commodity, "total": str(r.total),
              "postings": str(r.postings)} for r in rows]
    if fmt == "csv":
        header = f"# aledger tax-export year={year}; {DISCLAIMER}\n"
        return header + delimited(dicts, _FIELDS)
    if fmt == "json":
        totals: dict[tuple[str, str], Decimal] = {}
        for r in rows:
            key = (r.kind, r.commodity)
            totals[key] = totals.get(key, Decimal(0)) + r.total
        doc = {
            "year": year,
            "disclaimer": DISCLAIMER,
            "rows": [{**d, "year": year,
                      "postings": int(d["postings"])}
                     for d in dicts],
            "totals": [{"kind": kind, "commodity": comm,
                        "total": str(total)}
                       for (kind, comm), total in sorted(
                           totals.items())],
        }
        return json.dumps(doc, indent=2) + "\n"
    raise ValueError(f"unknown tax-export format {fmt!r}")
