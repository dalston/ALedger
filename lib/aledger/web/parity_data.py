"""web.parity_data — data for the original-POC-parity pages.

Purpose: one dict per page render, built only from existing
  helpers (dashboard_data, tui.logic tree, reports.burndown,
  budget.show_budget, ops.list_workflows). No HTML, no second
  balance implementation, no logging of financial data.
Inputs: organization id + query dict (period/begin/end/account/
  search/month/page/sort).
Outputs: build_page_data(...) -> dict; period_range(...) helper.
Invariants: Decimal money; per-commodity, never summed across
  commodities; corrupt journal raises (handler -> 500 JSON).
"""
from __future__ import annotations

import calendar as _cal
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from ..budget import parse_budget, show_budget
from ..core.money import Money
from ..core.paths import journal_file
from ..entry.journal_text import comment_tags
from ..journal import parse_file
from ..reports import budget_monthly_totals, burndown
from ..tui.logic import build_tree, flatten_tree, format_balances
from .dashboard_data import build_dashboard_data

__all__ = ["build_page_data", "period_range", "PERIODS"]

PERIODS = ("day", "week", "month", "quarter", "year", "all")
PAGE_SIZE = 100  # original POC page size


def _parse_date(text: str | None) -> date | None:
    if not text:
        return None
    try:
        return date.fromisoformat(text.strip())
    except ValueError:
        return None


def period_range(period: str, anchor: date,
                 begin: str | None = None,
                 end: str | None = None) -> tuple[date | None, date | None]:
    """(begin, end) for a POC time-period selection.

    Explicit begin/end win. `anchor` is the latest journal date
    (or today), so example/historical journals show their data.
    """
    lo, hi = _parse_date(begin), _parse_date(end)
    if lo or hi:
        return lo, hi
    if period == "day":
        return anchor, anchor
    if period == "week":
        monday = anchor - timedelta(days=anchor.weekday())
        return monday, monday + timedelta(days=6)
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
    if period == "year":
        return date(anchor.year, 1, 1), date(anchor.year, 12, 31)
    return None, None  # all


def _shift(period: str, anchor: date, steps: int) -> date:
    if period == "day":
        return anchor + timedelta(days=steps)
    if period == "week":
        return anchor + timedelta(weeks=steps)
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
        postings.append({
            "account": p.account,
            "amount": str(eff.amount) if eff else None,
            "commodity": eff.commodity if eff else None,
            "display": str(eff) if eff else ""})
    counter = next((p for p in postings
                    if not p["account"].startswith(
                        ("assets:", "liabilities:"))), None)
    return {"index": index + 1, "date": txn.date.isoformat(),
            "description": txn.description,
            "tags": comment_tags(txn.comment),
            "postings": postings,
            "category": counter["account"] if counter else "",
            "amount": counter["display"] if counter else ""}


def _top(txns, key_fn, limit: int = 8) -> list[dict]:
    """Top expense groups per commodity (USD first, then alpha)."""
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
    """All data a parity page needs. qs values are first-values."""
    data = build_dashboard_data(organization)
    path = journal_file(organization)
    txns = parse_file(path) if path.is_file() else []
    anchor = max((t.date for t in txns), default=date.today())
    period = qs.get("period", "month")
    if period not in PERIODS:
        period = "month"
    # Anchor may be shifted by ?offset=N periods (prev/next buttons).
    try:
        offset = int(qs.get("offset", "0"))
    except ValueError:
        offset = 0
    offset = max(-120, min(offset, 120))
    shifted = _shift(period, anchor, offset) \
        if period != "all" else anchor
    begin, end = period_range(period, shifted,
                              qs.get("begin"), qs.get("end"))
    in_period = [t for t in txns
                 if (begin is None or t.date >= begin)
                 and (end is None or t.date <= end)]
    # Account sidebar tree (ancestor rollups, per commodity).
    account_rows = [{
        "name": node.name, "depth": depth,
        "label": node.name.rsplit(":", 1)[-1],
        "balances": format_balances(node.balances),
        "has_children": bool(node.children), "count": node.count}
        for node, depth in flatten_tree(build_tree(txns))]
    accounts = sorted({p.account for t in txns for p in t.postings})
    # Transactions view: period + account + search, paginated.
    account_filter = qs.get("account", "")
    search = qs.get("search", "").strip().lower()
    indexed = list(enumerate(txns))
    in_ids = {id(t) for t in in_period}
    visible = [(i, t) for i, t in indexed if id(t) in in_ids]
    if account_filter:
        visible = [(i, t) for i, t in visible if any(
            p.account == account_filter
            or p.account.startswith(account_filter + ":")
            for p in t.postings)]
    if search:
        visible = [(i, t) for i, t in visible
                   if search in t.description.lower()
                   or any(search in p.account.lower()
                          for p in t.postings)]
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
    # Budget + burn-down for the anchor month.
    month = qs.get("month") or f"{shifted.year:04d}-{shifted.month:02d}"
    try:
        shown = show_budget(path, month=month)
        budget_lines = [{
            "account": l["account"], "period": l["period"],
            "budgeted": str(l["budgeted"]), "actual": str(l["actual"]),
            "diff": str(l["diff"]),
            "pct": float(l["actual"].amount / l["budgeted"].amount)
            if l["budgeted"].amount else 0.0}
            for l in shown["lines"]]
        budget_path = shown["budget_path"]
    except Exception:
        budget_lines, budget_path = [], None
    budget_totals = {}
    if budget_path:
        try:
            from pathlib import Path
            budget_totals = budget_monthly_totals(parse_budget(
                Path(budget_path).read_text(encoding="utf-8")))
        except Exception:
            budget_totals = {}
    try:
        burn_rows = [{
            "day": r.day, "commodity": r.commodity,
            "spent": str(Money(r.cumulative, r.commodity)),
            "pace": str(Money(r.pace, r.commodity))
                    if r.pace is not None else "",
            "remaining": str(Money(r.remaining, r.commodity))
                         if r.remaining is not None else ""}
            for r in burndown(txns, month, budget_totals or None)]
    except Exception:
        burn_rows = []
    # Statistics (detail pane): period aggregates per commodity.
    stats: dict[str, dict[str, Decimal]] = defaultdict(
        lambda: {"income": Decimal(0), "expenses": Decimal(0)})
    for txn in in_period:
        for p in txn.postings:
            eff = p.effective()
            if eff is None:
                continue
            if p.account.startswith("income:"):
                stats[eff.commodity]["income"] += -eff.amount
            elif p.account.startswith("expenses:"):
                stats[eff.commodity]["expenses"] += eff.amount
    try:
        from ..ops.workflow import list_workflows
        workflows = list_workflows()
    except Exception:
        workflows = []
    try:
        from .edit_routes import _calendar
        calendar_data = _calendar(organization, month)
    except Exception:
        calendar_data = {"month": month, "days": [], "totals": {}}
    data.update({
        "period": period, "offset": offset,
        "begin": begin.isoformat() if begin else "",
        "end": end.isoformat() if end else "",
        "period_label": ("All Time" if begin is None else
                         f"{begin.isoformat()} – {end.isoformat()}"),
        "account_rows": account_rows, "accounts": accounts,
        "account_filter": account_filter, "search": qs.get("search", ""),
        "sort": sort, "page": page, "pages": pages,
        "txn_total": len(visible),
        "page_transactions": [_txn_dict(i, t) for i, t in chunk],
        "all_transactions": [_txn_dict(i, t) for i, t in
                             reversed(indexed[-50:])],
        "month": month, "calendar": calendar_data,
        "budget_lines": budget_lines,
        "burndown": burn_rows, "workflows": workflows,
        "top_categories": _top(
            in_period, lambda t, p: ":".join(p.account.split(":")[:2])),
        "top_payees": _top(in_period, lambda t, p: t.description),
        "stats": [{"commodity": c,
                   "income": str(Money(v["income"], c)),
                   "expenses": str(Money(v["expenses"], c)),
                   "net": str(Money(v["income"] - v["expenses"], c)),
                   "transactions": len(in_period)}
                  for c, v in sorted(stats.items())],
        "txn_count": len(txns),
    })
    return data
