"""web.account_filter — compatibility shim; logic in services.

Filter predicates: services.filtering. Filtered computations:
services.filtered_views. New code imports those directly.
Model doc: see services/filtering.py + services/filtered_views.py.
"""
from __future__ import annotations

from ..services.filtered_views import (budget_filtered,  # noqa: F401
                                       calendar_filtered,
                                       dashboard_filtered)
from ..services.filtering import (MAX_FILTERS, account_matches,  # noqa: F401
                                  is_uncategorized_account, overlaps,
                                  parse_account_filters,
                                  parse_uncategorized, search_matches,
                                  txn_is_uncategorized, txn_matches)

__all__ = ["parse_account_filters", "account_matches",
           "txn_matches", "search_matches", "overlaps",
           "dashboard_filtered", "budget_filtered",
           "calendar_filtered", "MAX_FILTERS",
           "is_uncategorized_account", "txn_is_uncategorized",
           "parse_uncategorized"]
