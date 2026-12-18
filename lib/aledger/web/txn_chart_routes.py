"""web.txn_chart_routes — GET /api/transactions/chart.

Aggregates the current filtered transaction set (same
query params as the Transactions page) via
services.txn_chart; indices= selects a subset. Read ACL;
Decimal per-commodity aggregation in the service."""
from __future__ import annotations

from urllib.parse import parse_qs

from .parity_data import build_page_data

__all__ = ["txn_chart"]


def txn_chart(handler, parsed, user, organization) -> None:
    """GET /api/transactions/chart — aggregate the CURRENT
    filtered set (same params as Transactions page), or the
    selected subset when indices=1,2,3 is given."""
    try:
        handler._require(user, organization, "read")
    except PermissionError as exc:
        handler._json(403, {"error": str(exc)})
        return
    raw = parse_qs(parsed.query)
    qs = {k: v[0] for k, v in raw.items()}
    qs["account"] = raw.get("account", [])
    data = build_page_data(organization, qs)
    pairs = data.get("chart_pairs") or []
    indices_raw = (raw.get("indices", [""])[0] or "").strip()
    selected = False
    if indices_raw:
        try:
            wanted = {int(x) for x in indices_raw.split(",")
                      if x.strip()}
        except ValueError:
            handler._json(400, {"error": "indices must be "
                                "comma-separated integers",
                                "code": "bad-input"})
            return
        pairs = [(i, t) for i, t in pairs if i in wanted]
        selected = True
    from ..services.txn_chart import (CATEGORIES as CATEGORIZE, aggregate,
                                      default_categorize)
    categorize = (raw.get("categorize", [""])[0] or "").strip()
    txns = [t for _i, t in pairs]
    if categorize not in CATEGORIZE:
        categorize = default_categorize(txns)
    commodity = (raw.get("commodity", [""])[0] or "").strip() or None
    chart = aggregate(txns, categorize, commodity)
    chart["selected"] = selected
    chart["scope_count"] = len(txns)
    # Scope line data: exactly which set this is (period +
    # accounts + search + uncategorized, or the selected
    # subset). Count = transactions in the set, even when
    # some contribute no row in the chosen commodity.
    from .txn_chart_panel import chart_scope
    chart["scope"] = chart_scope(data, len(txns), selected)
    handler._json(200, {"organization": organization,
                        "chart": chart})
