"""balances — per-account, per-commodity balances from the journal."""
from __future__ import annotations

from decimal import Decimal

from ..core.paths import journal_file
from ..journal import parse_file

__all__ = ["balances"]


def balances(household: str, account_prefix: str = ""
             ) -> dict[str, dict[str, str]]:
    """Balances per account AND commodity. Never sums across commodities
    (a USD + BTC + ILS account has three separate balances).

    Raises on an unreadable/corrupt journal — callers that must not
    fail (e.g. /api/health) catch it; other routes let the handler
    wrapper turn it into a 500 JSON response."""
    path = journal_file(household)
    if not path.is_file():
        return {}
    sums: dict[tuple[str, str], Decimal] = {}
    for txn in parse_file(path):
        for p in txn.postings:
            if p.money is None:
                continue
            if account_prefix and not p.account.startswith(account_prefix):
                continue
            key = (p.account, p.money.commodity)
            sums[key] = sums.get(key, Decimal(0)) + p.money.amount
    out: dict[str, dict[str, str]] = {}
    for (account, commodity), total in sorted(sums.items()):
        out.setdefault(account, {})[commodity] = str(total)
    return out
