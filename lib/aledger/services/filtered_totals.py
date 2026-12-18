"""services.filtered_totals — filter-scoped money totals.

Purpose: the one aggregation behind (a) Accounts-panel row
  totals and (b) the Transactions title total, so every
  interface shows the same numbers for the same filter.
Semantics:
  account_totals(txns): per-account, per-commodity sum of
    posting amounts (signed, effective/@ cost), rolled up to
    every ancestor — same sign convention as balances, but
    scoped to the transactions handed in (the caller applies
    period/search/uncategorized; account selection itself is
    deliberately NOT applied, so rows stay comparable while
    picking). Zero totals are kept (dimmed in the UI).
  destination_total(txns): per-commodity sum of destination
    (positive) posting amounts — i.e. the Amount column the
    Transactions list displays, totalled. Never summed
    across commodities; Decimal only.
Depends on: core.money only. No HTML, nothing logged.
"""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

from ..core.money import format_balances

__all__ = ["account_totals", "destination_total",
           "format_total", "apply_totals"]


def _ancestors(account: str):
    parts = account.split(":")
    for i in range(1, len(parts) + 1):
        yield ":".join(parts[:i])


def _signed_postings(txn):
    """(account, Decimal, commodity) per posting, inferred
    amount-less postings valued via services.txn_flow."""
    from .txn_flow import flow_dict
    flow = flow_dict(txn)
    for side in ("destinations", "sources"):
        for e in flow[side]:
            yield e["account"], Decimal(e["amount"]), \
                e["commodity"]


def account_totals(txns) -> dict:
    """{account: {commodity: Decimal}} incl. ancestor rollup."""
    totals: dict = defaultdict(lambda: defaultdict(Decimal))
    for txn in txns:
        for account, amount, commodity in _signed_postings(txn):
            for name in _ancestors(account):
                totals[name][commodity] += amount
    return {name: dict(comms) for name, comms in totals.items()}


def destination_total(txns) -> dict:
    """{commodity: Decimal} sum of destination amounts."""
    totals: dict = defaultdict(Decimal)
    for txn in txns:
        for _account, amount, commodity in _signed_postings(txn):
            if amount > 0:
                totals[commodity] += amount
    return dict(totals)


def format_total(totals: dict) -> str:
    """'$1,234.56' / '$1.00 · ₪2.00' / '$0.00' when empty."""
    if not totals:
        return format_balances({"USD": Decimal(0)})
    return format_balances(totals)


def apply_totals(rows, base_txns, visible_txns):
    """Stamp filtered totals onto account-tree rows in place;
    return (title_total, all_total) display strings. Rows with
    no/zero filtered total are dimmed, tree shape kept."""
    totals = account_totals(base_txns)
    for row in rows:
        comms = totals.get(row["name"], {})
        row["balances"] = format_total(comms) if comms else ""
        row["amounts"] = ",".join(
            f"{v}:{c}" for c, v in sorted(comms.items()))
        row["dim"] = not comms or all(
            v == 0 for v in comms.values())
    return (format_total(destination_total(visible_txns)),
            format_total(destination_total(base_txns)))
