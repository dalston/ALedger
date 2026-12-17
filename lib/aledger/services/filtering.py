"""services.filtering — transaction filter predicates (one model).

Purpose: the single definition of account-prefix matching,
  uncategorized (broad, display filter), search matching, and
  ?account=/?uncategorized= parsing for every interface.
Public API: parse_account_filters, account_matches, overlaps,
  txn_matches, is_uncategorized_account, txn_is_uncategorized,
  parse_uncategorized, search_matches, filter_txns, MAX_FILTERS.
Depends on: journal types only (duck-typed txns).
Depended on by: web, tui, cli, services.filtered_views.
Invariants: colon-boundary prefix matching (expenses:food does
  not match expenses:foobar); union across selections; unknown
  accounts match nothing, never silently "all". Narrow
  classify-queue eligibility lives in services.classify.
"""
from __future__ import annotations

__all__ = ["parse_account_filters", "account_matches", "overlaps",
           "txn_matches", "is_uncategorized_account",
           "txn_is_uncategorized", "parse_uncategorized",
           "search_matches", "filter_txns", "MAX_FILTERS"]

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


def filter_txns(txns, filters: list[str] | None = None,
                search: str = "", uncat_only: bool = False,
                begin=None, end=None) -> list:
    """Compose account + search + uncategorized + date-range
    filters. The one composition every view calls."""
    search_lower = (search or "").lower()
    return [t for t in txns
            if txn_matches(t, filters or [])
            and search_matches(t, search_lower)
            and (not uncat_only or txn_is_uncategorized(t))
            and (begin is None or t.date >= begin)
            and (end is None or t.date <= end)]
