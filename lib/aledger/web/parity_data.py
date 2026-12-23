"""web.parity_data — data for the original-POC-parity pages.

Purpose: one dict per page render from shared services
  (accounts tree, filtering, filtered_views, reports, budget).
  No HTML, no second balance implementation, no financial logs.
Inputs: organization + query dict (period/begin/end/account/
  search/month/page/sort/uncategorized); account may repeat.
Invariants: Decimal money; per-commodity, never summed across
  commodities; corrupt journal raises (handler -> 500 JSON).
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal

from ..budget import show_budget
from ..core.money import Money, format_balances
from ..core.paths import journal_file
from ..entry.journal_text import comment_tags
from ..journal import parse_file
from ..reports import burndown
from ..services.accounts import build_tree, flatten_tree
from ..services.calendar import calendar_for_display
from ..services.filtered_views import (budget_filtered,
                                       dashboard_filtered)
from ..services.filtering import (parse_account_filters,
                                  parse_uncategorized, search_matches,
                                  txn_is_uncategorized, txn_matches)
from .dashboard_data import build_dashboard_data
from .date_range import (period_range, resolve_date_range,
                         shift_period as _shift)

__all__ = ["build_page_data", "period_range", "PERIODS",
           "txn_dict"]

PERIODS = ("day", "week", "month", "quarter", "year", "all")
PAGE_SIZE = 100  # original POC page size

def _txn_dict(index: int, txn) -> dict:
    postings = []
    for p in txn.postings:
        eff = p.effective()
        postings.append({"account": p.account,
            "amount": str(eff.amount) if eff else None,
            "commodity": eff.commodity if eff else None,
            "display": str(eff) if eff else ""})
    from ..services.txn_flow import flow_dict
    flow = flow_dict(txn)
    counter = next((p for p in postings if not p["account"]
        .startswith(("assets:", "liabilities:"))), None)
    # Inline account-assignment target: single non-bank counter
    # (tui.queue.counter_account's rule); "" for splits.
    counters = {p.account for p in txn.postings
                if not p.account.startswith("assets:bank:")}
    dest_amt = next((d["amount"] for d in flow["destinations"]
                     if d["account"] == flow["destination"]), "")
    return {"index": index + 1, "date": txn.date.isoformat(),
            "description": txn.description,
            "status": getattr(txn, "status", "") or "",
            "comment": ", ".join(
                x.strip() for x in (txn.comment or "").split(",")
                if x.strip() and not x.strip().startswith("tag:")),
            "tags": comment_tags(txn.comment),
            "postings": postings, "flow": flow,
            "account": flow["destination"],
            "amount": flow["amount"],
            "amount_value": dest_amt,
            "uncategorized": txn_is_uncategorized(txn),
            "categorize_account": (next(iter(counters))
                if len(counters) == 1 else "")}

txn_dict = _txn_dict  # panel indices scope


def _top(txns, key_fn, limit=8, account_fn=None) -> list[dict]:
    """Top expense groups per commodity (USD first, then alpha).
    ``account`` = drill-down account prefix, "" for payees."""
    totals: dict[tuple[str, str], Decimal] = defaultdict(Decimal)
    counts: dict[tuple[str, str], int] = defaultdict(int)
    for txn in txns:
        for p in txn.postings:
            eff = p.effective()
            if eff is None or not p.account.startswith("expenses:"):
                continue
            key = (key_fn(txn, p), eff.commodity)
            totals[key] += eff.amount
            counts[key] += 1
    rows = [{"label": k[0], "commodity": k[1],
             "account": account_fn(k[0]) if account_fn else "",
             "amount": str(Money(v, k[1])), "raw": v,
             "count": counts[k]}
            for k, v in totals.items() if v > 0]
    rows.sort(key=lambda r: (r["commodity"] != "USD", -r["raw"]))
    peak = max((r["raw"] for r in rows), default=Decimal(0))
    for r in rows:
        r["pct"] = float(r["raw"] / peak * 100) if peak else 0.0
        del r["raw"]
    return rows[:limit]

def build_page_data(organization: str, qs: dict) -> dict:
    """All data a parity page needs. qs values are first-values,
    except "account", which may be a list (repeatable param)."""
    data = build_dashboard_data(organization)
    path = journal_file(organization)
    txns = parse_file(path) if path.is_file() else []
    anchor = max((t.date for t in txns), default=date.today())
    period = qs.get("period", "month")
    if period not in PERIODS: period = "month"
    # Anchor may be shifted by ?offset=N periods (prev/next buttons).
    try:
        offset = int(qs.get("offset", "0"))
    except ValueError:
        offset = 0  # noqa: E701
    offset = max(-120, min(offset, 120))
    shifted = _shift(period, anchor, offset) \
        if period != "all" else anchor
    # Effective range: ?range=<fuzzy> (period-bar field) wins,
    # then explicit begin/end, then the period/offset preset.
    # Invalid fuzzy text keeps the previous range + error.
    resolved = resolve_date_range(
        qs, period_range(period, shifted))
    begin, end = resolved["begin"], resolved["end"]
    if resolved["range_custom"] and begin is None and end is None:
        period, offset = "all", 0  # links keep All Time
    # Account sidebar tree (ancestor rollups, per commodity).
    account_rows = [{
        "name": node.name, "depth": depth,
        "label": node.name.rsplit(":", 1)[-1],
        "balances": format_balances(node.balances),
        "amounts": ",".join(f"{v}:{c}" for c, v in
                            sorted(node.balances.items())),
        "has_children": bool(node.children), "count": node.count}
        for node, depth in flatten_tree(build_tree(txns))]
    accounts = sorted({p.account for t in txns for p in t.postings})
    # The one filtered set: period + search + account prefixes.
    # Every centre-panel figure derives from it (account_filter).
    filters = parse_account_filters(qs.get("account"))
    search_raw = qs.get("search", "") or ""
    search = search_raw.strip()
    from ..services.search import SearchError, compile_query
    try:
        compile_query(search); search_error = ""
    except SearchError as exc:
        search_error = str(exc)
    indexed = list(enumerate(txns))
    uncat_only = parse_uncategorized(qs.get("uncategorized"))
    visible = [(i, t) for i, t in indexed
               if (begin is None or t.date >= begin)
               and (end is None or t.date <= end)
               and txn_matches(t, filters)
               and search_matches(t, search)]
    # Badge count: uncategorized inside period+accounts+search
    # (what turning the toggle on would show).
    uncat_count = sum(1 for _i, t in visible
                      if txn_is_uncategorized(t))
    if uncat_only: visible = [(i, t) for i, t in visible
                              if txn_is_uncategorized(t)]
    period_txns = [t for _i, t in visible]
    # Accounts-panel totals: period + search + uncategorized,
    # deliberately NOT the account selection itself, so every
    # row stays comparable while picking. Title total: the
    # visible (fully filtered) set's destination amounts.
    from ..services.filtered_totals import apply_totals
    base_txns = [t for _i, t in indexed
                 if (begin is None or t.date >= begin)
                 and (end is None or t.date <= end)
                 and search_matches(t, search)
                 and (not uncat_only
                      or txn_is_uncategorized(t))]
    title_total, acct_all_total = apply_totals(
        account_rows, base_txns, period_txns)
    # Monthly trend: account + search, months up to the anchor
    # month (explicit end/begin wins over the shifted anchor).
    trend_anchor = end or begin or shifted
    trend = [t for t in txns
             if (t.date.year, t.date.month)
             <= (trend_anchor.year, trend_anchor.month)
             and txn_matches(t, filters)
             and search_matches(t, search)
             and (not uncat_only or txn_is_uncategorized(t))]
    data.update(dashboard_filtered(
        txns, period_txns, trend, filters))
    sort = qs.get("sort", "date")
    visible.sort(key=lambda it: (
        it[1].description.lower() if sort == "description"
        else it[1].date.isoformat()), reverse=(sort == "date"))
    try:
        page = max(1, int(qs.get("page", "1")))
    except ValueError:
        page = 1
    pages = max(1, (len(visible) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(page, pages)
    chunk = visible[(page - 1) * PAGE_SIZE:page * PAGE_SIZE]
    # Budget + burn-down + calendar share one month: ?month=,
    # else the explicit range's first month, else anchor month.
    month = qs.get("month") or (
        f"{begin.year:04d}-{begin.month:02d}" if begin else
        f"{shifted.year:04d}-{shifted.month:02d}")
    try:
        shown = show_budget(path, month=month)
        budget_lines, pace = budget_filtered(
            shown["lines"], txns, month, filters, search, uncat_only)
        budget_exists = shown["budget_path"] is not None
    except Exception:
        budget_lines, pace, budget_exists = [], {}, False
    month_txns = [t for t in txns if txn_matches(t, filters)
                  and search_matches(t, search) and
                  (not uncat_only or txn_is_uncategorized(t))]
    try:
        burn_rows = [{
            "day": r.day, "commodity": r.commodity,
            "spent": str(Money(r.cumulative, r.commodity)),
            "pace": str(Money(r.pace, r.commodity))
                    if r.pace is not None else "",
            "remaining": str(Money(r.remaining, r.commodity))
                         if r.remaining is not None else ""}
            for r in burndown(month_txns, month, pace or None)]
    except Exception:
        burn_rows = []
    # Statistics (detail pane): filtered-set aggregates.
    stats: dict[str, dict[str, Decimal]] = defaultdict(
        lambda: {"income": Decimal(0), "expenses": Decimal(0)})
    for txn in period_txns:
        for p in txn.postings:
            eff = p.effective()
            if eff is None: continue
            if p.account.startswith("income:"):
                stats[eff.commodity]["income"] += -eff.amount
            elif p.account.startswith("expenses:"):
                stats[eff.commodity]["expenses"] += eff.amount
    try:
        from ..ops.workflow import list_workflows
        workflows = list_workflows()
    except Exception:
        workflows = []
    try:  # <8d columns / >=8d grid / month fallback
        calendar_data = calendar_for_display(indexed, month, begin, end, bool(qs.get("month")), filters, search, uncat_only)
    except Exception:
        calendar_data = {"month": month, "days": [], "totals": {}, "transaction_count": 0, "layout": "grid", "weekdays": (0, 1, 2, 3, 4)}
    # Recent/detail lists: account + search filtered, but not
    # period-bound — "recent" means latest matching, any date.
    recent = sorted(
        [(i, t) for i, t in indexed
         if txn_matches(t, filters)
         and search_matches(t, search)
         and (not uncat_only or txn_is_uncategorized(t))],
        key=lambda it: (it[1].date, it[0]), reverse=True)[:50]
    from ..services.txn_chart import aggregate, default_categorize
    chart_pairs = [(i + 1, t) for i, t in visible]
    data["chart_pairs"] = chart_pairs
    data["txn_chart"] = aggregate(period_txns, default_categorize(period_txns))
    # Period comparisons: account/search/uncat filtered, not period-bound.
    from ..services.period_compare import comparisons as _cmp
    _cmp_txns = [t for _i, t in indexed if txn_matches(t, filters)
                 and search_matches(t, search)
                 and (not uncat_only or txn_is_uncategorized(t))]
    data["comparisons"] = _cmp(_cmp_txns, period, begin or shifted)
    data.update({
        "period": period, "offset": offset,
        "begin": begin.isoformat() if begin else "",
        "end": end.isoformat() if end else "",
        "begin_input": resolved["begin_input"],
        "end_input": resolved["end_input"], "month_input":
        qs.get("month") or "",
        "range_input": resolved["range_input"],
        "range_error": resolved["range_error"],
        "range_custom": resolved["range_custom"],
        "period_label": resolved["period_label"],
        "account_rows": account_rows, "accounts": accounts,
        "account_filters": filters, "search": search_raw,
        "search_error": search_error,
        "account_filter": filters[0] if filters else "",
        "uncategorized_only": uncat_only,
        "uncategorized_count": uncat_count,
        "sort": sort, "page": page, "pages": pages,
        "txn_title_total": title_total,
        "acct_all_total": acct_all_total,
        "txn_total": len(visible), "filtered_count":
        len(visible), "month_filtered_count":
        calendar_data["transaction_count"],
        "page_transactions": [_txn_dict(i, t) for i, t in chunk],
        "all_transactions": [_txn_dict(i, t) for i, t in recent],
        "entry_descriptions": sorted({t.description
                                      for t in txns}),
        "month": month, "calendar": calendar_data,
        "budget_lines": budget_lines, "budget_exists":
        budget_exists,
        "burndown": burn_rows, "workflows": workflows,
        "top_accounts": _top(period_txns, lambda t, p: ":".join(p.account.split(":")[:2]), account_fn=lambda label: label),
        "top_payees": _top(period_txns, lambda t, p: t.description),
        "stats": [{"commodity": c,
                   "income": str(Money(v["income"], c)),
                   "expenses": str(Money(v["expenses"], c)),
                   "net": str(Money(v["income"] - v["expenses"], c)),
                   "transactions": len(period_txns)}
                  for c, v in sorted(stats.items())],
        "txn_count": len(txns),
    })
    return data
