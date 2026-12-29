"""web.panel_routes — GET /api/panel/transactions.

Purpose: resolve an externally-set right-panel scope
(chart element / widget / accumulated accounts) to the
right-panel Transactions list. The scope arrives as the
same query language as the Transactions page (organization,
period/offset, begin/end/month, repeatable account=,
search, uncategorized=1) and is resolved by the SAME
build_page_data filtering every centre view uses — no
duplicated aggregation or filter logic. Rows are the
existing mini_txn_rows component (same icon actions,
viewer-gated), returned as server-escaped HTML plus the
full count so the panel scope line can name label + count
(and truncation) honestly.
Auth: caller did token check; read ACL here, can_write
only decides whether mutating icons render.
"""
from __future__ import annotations

from urllib.parse import parse_qs

from .handler_base import can_write
from .parity_data import build_page_data, txn_dict
from .txn_actions import mini_txn_rows

__all__ = ["panel_transactions"]


def panel_transactions(handler, parsed, user,
                       organization) -> None:
    """GET /api/panel/transactions?<scope query>."""
    try:
        handler._require(user, organization, "read")
    except PermissionError as exc:
        handler._json(403, {"error": str(exc)})
        return
    raw = parse_qs(parsed.query)
    qs = {k: v[0] for k, v in raw.items()}
    qs["account"] = raw.get("account", [])
    qs["page"] = "1"  # panel shows the first page (100)
    qs.pop("sort", None)  # newest first, like the panel
    data = build_page_data(organization, qs)
    rows = data.get("page_transactions") or []
    patterns = [p for p in raw.get("rule_pattern", [])
                if p.strip()][:50]
    if patterns:
        # Rules selection scope: union of transactions whose
        # description matches any selected rule pattern,
        # inside the same period/account/search filtered
        # set (chart_pairs). Cap: first 100 shown, full
        # count reported; scope line names truncation.
        from ..rules import Rule
        matchers = []
        for pat in patterns:
            regex = pat.startswith("re:")
            try:
                matchers.append(Rule(
                    pat[3:] if regex else pat, "", regex))
            except Exception:
                continue
        pairs = [(i, t) for i, t in
                 data.get("chart_pairs") or []
                 if any(m.matches(t.description)
                        for m in matchers)]
        pairs.sort(key=lambda it: (it[1].date, it[0]),
                   reverse=True)
        rows = [txn_dict(i - 1, t) for i, t in pairs[:100]]
        data = {**data, "txn_total": len(pairs)}
    indices_raw = (raw.get("indices", [""])[0] or "").strip()
    if indices_raw:
        # Selected-subset scope (Transactions chart of the
        # checkbox selection): intersect the filtered pairs.
        try:
            wanted = {int(x) for x in indices_raw.split(",")
                      if x.strip()}
        except ValueError:
            handler._json(400, {"error": "indices must be "
                                "comma-separated integers",
                                "code": "bad-input"})
            return
        pairs = [(i, t) for i, t in
                 data.get("chart_pairs") or [] if i in wanted]
        pairs.sort(key=lambda it: (it[1].date, it[0]),
                   reverse=True)
        rows = [txn_dict(i - 1, t) for i, t in pairs[:100]]
        data = {**data, "txn_total": len(pairs)}
    handler._json(200, {
        "organization": organization,
        "count": data.get("txn_total", len(rows)),
        "shown": len(rows),
        "begin": data.get("begin") or "",
        "end": data.get("end") or "",
        "period_label": data.get("period_label") or "",
        "accounts": data.get("account_filters") or [],
        "search": (data.get("search") or "").strip(),
        "uncategorized": bool(data.get("uncategorized_only")),
        "rule_patterns": patterns,
        "html": mini_txn_rows(
            rows, can_write(handler, user, organization)),
    })
