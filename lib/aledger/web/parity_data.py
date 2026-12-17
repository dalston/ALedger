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

import calendar as _cal
from collections import defaultdict
from datetime import date, timedelta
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

__all__ = ["build_page_data", "period_range", "PERIODS"]

PERIODS = ("day", "week", "month", "quarter", "year", "all")
PAGE_SIZE = 100  # original POC page size

def _parse_date(text: str | None) -> date | None:
    if not text: return None
    try: return date.fromisoformat(text.strip())
    except ValueError: return None

def period_range(period: str, anchor: date,
                 begin: str | None = None,
                 end: str | None = None) -> tuple[date | None, date | None]:
    """(begin, end) for a POC time-period selection. Explicit
    begin/end win; `anchor` is the latest journal date (or
    today), so example/historical journals show their data."""
    lo, hi = _parse_date(begin), _parse_date(end)
    if lo or hi: return lo, hi
    if period == "day": return anchor, anchor
    if period == "week":
        monday = anchor - timedelta(days=anchor.weekday())
        return monday, monday + timedelta(days=6)  # noqa
    if period == "month":
        last = _cal.monthrange(anchor.year, anchor.month)[1]
        return (date(anchor.year, anchor.month, 1),
                date(anchor.year, anchor.month, last))
    if period == "quarter":
        first = 3 * ((anchor.month - 1) // 3) + 1
        last_m = first + 2
        last = _cal.monthrange(anchor.year, last_m)[1]
        return (date(anchor.year, first, 1),
                date(anchor.year, last_m, last))
    if period == "year": return (date(anchor.year, 1, 1),
                                  date(anchor.year, 12, 31))
    return None, None  # all

def _shift(period: str, anchor: date, steps: int) -> date:
    if period == "day": return anchor + timedelta(days=steps)
    if period == "week": return anchor + timedelta(weeks=steps)
    if period == "year":
        return anchor.replace(year=anchor.year + steps)
    months = steps * (3 if period == "quarter" else 1)
    total = anchor.year * 12 + anchor.month - 1 + months
    year, month = divmod(total, 12)
    day = min(anchor.day, _cal.monthrange(year, month + 1)[1])
    return date(year, month + 1, day)

def _txn_dict(index: int, txn) -> dict:
    postings = []
    for p in txn.postings:
        eff = p.effective()
        postings.append({"account": p.account,
            "amount": str(eff.amount) if eff else None,
            "commodity": eff.commodity if eff else None,
            "display": str(eff) if eff else ""})
    counter = next((p for p in postings if not p["account"]
        .startswith(("assets:", "liabilities:"))), None)
    # Inline account-assignment target: single non-bank counter
    # (tui.queue.counter_account's rule); "" for splits.
    counters = {p.account for p in txn.postings
                if not p.account.startswith("assets:bank:")}
    return {"index": index + 1, "date": txn.date.isoformat(),
            "description": txn.description,
            "tags": comment_tags(txn.comment),
            "postings": postings,
            "account": counter["account"] if counter else "",
            "amount": counter["display"] if counter else "",
            "uncategorized": txn_is_uncategorized(txn),
            "categorize_account": (next(iter(counters))
                if len(counters) == 1 else "")}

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
    begin, end = period_range(period, shifted,
                              qs.get("begin"), qs.get("end"))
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
        calendar_data = calendar_for_display(
            indexed, month, begin, end, bool(qs.get("month")),
            filters, search, uncat_only)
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
    data.update({
        "period": period, "offset": offset,
        "begin": begin.isoformat() if begin else "",
        "end": end.isoformat() if end else "",
        "begin_input": qs.get("begin") or "",
        "end_input": qs.get("end") or "", "month_input":
        qs.get("month") or "",
        "period_label": ("All Time" if begin is None else
                         f"{begin.isoformat()} – {end.isoformat()}"),
        "account_rows": account_rows, "accounts": accounts,
        "account_filters": filters, "search": search_raw,
        "search_error": search_error,
        "account_filter": filters[0] if filters else "",
        "uncategorized_only": uncat_only,
        "uncategorized_count": uncat_count,
        "sort": sort, "page": page, "pages": pages,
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
        "top_accounts": _top(period_txns, lambda t, p:
            ":".join(p.account.split(":")[:2]),
            account_fn=lambda label: label),
        "top_payees": _top(period_txns, lambda t, p:
                           t.description),
        "stats": [{"commodity": c,
                   "income": str(Money(v["income"], c)),
                   "expenses": str(Money(v["expenses"], c)),
                   "net": str(Money(v["income"] - v["expenses"], c)),
                   "transactions": len(period_txns)}
                  for c, v in sorted(stats.items())],
        "txn_count": len(txns),
    })
    return data
