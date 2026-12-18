"""services.txn_chart — chart aggregation over a filtered txn set.

Purpose: the one aggregation behind transaction charts (web first;
  TUI/CLI may reuse): group the *destination* side of each
  transaction (services.txn_flow's sign rule) by account, date,
  description, tag, status, or amount bucket.
Public API: aggregate(txns, categorize="account", commodity=None),
  default_categorize(txns), chart_kind(rows, categorize, width=900),
  CATEGORIES.
Inputs: journal Transactions, or dashboard-compat txn dicts
  ({date, description, status, tags|comment, postings:[...]}).
Invariants:
  - Decimal money; commodities are NEVER summed together. Rows
    cover one commodity: the requested one, else the dominant one
    (largest absolute destination total, USD winning ties).
    ``commodities`` lists every commodity present, dominant first,
    so a UI can offer the others instead of silently dropping them.
  - Account rows sum destination postings per account; every other
    grouping sums each transaction's destination total (chosen
    commodity) once per group it belongs to — a multi-tag txn
    counts its full total under each tag, so tag rows may sum to
    more than ``total``. ``count`` is distinct transactions per row;
    top-level ``count`` is transactions contributing to the chosen
    commodity, ``total`` their destination sum (Decimal string).
  - Rows sort by value descending (label breaks ties), except date
    rows, which are chronological and only for non-empty buckets.
    Date granularity (``bucket``) is automatic from the date span:
    day for <=31 days, week (Monday-start) for <=120, else month.
  - ``share`` is value/total as a fraction, ``pct`` is share*100
    (both plain floats — ratios, not money; 0.0 when total is 0).
Depends on: core.money, entry.journal_text (tags), txn_flow.
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from ..core.money import DEFAULT_COMMODITY, Money
from ..entry.journal_text import comment_tags
from .txn_flow import flow_dict, flow_from_posting_dicts

__all__ = ["aggregate", "default_categorize", "chart_kind",
           "CATEGORIES"]

CATEGORIES = ("account", "date", "description", "tag", "status",
              "amount")
_STATUS_LABELS = {"": "uncleared", "*": "cleared", "!": "pending"}
_AMOUNT_EDGES = (10, 25, 50, 100, 250, 500, 1000)


def _field(txn, name, default=""):
    if isinstance(txn, dict):
        return txn.get(name, default)
    return getattr(txn, name, default)


def _txn_date(txn) -> date:
    value = _field(txn, "date")
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def _txn_tags(txn) -> list[str]:
    tags = _field(txn, "tags", None)
    if isinstance(tags, (list, tuple)):
        return list(dict.fromkeys(str(t) for t in tags if str(t)))
    return comment_tags(str(_field(txn, "comment", "") or ""))


def _destinations(txn) -> list[tuple[str, Decimal, str]]:
    """(account, amount, commodity) destination postings."""
    if isinstance(txn, dict):
        flow = flow_from_posting_dicts(txn.get("postings") or [])
    else:
        flow = flow_dict(txn)
    return [(e["account"], Decimal(e["amount"]), e["commodity"])
            for e in flow["destinations"]]


def _amount_bucket(value: Decimal) -> str:
    """Destination-total bucket: '0', '<0', '<10', '10-25', ...,
    '>=1000'. Edges are [low, high) except the (0, 10) first band."""
    if value == 0:
        return "0"
    if value < 0:
        return "<0"
    low = Decimal(0)
    for edge in _AMOUNT_EDGES:
        if value < edge:
            return f"<{edge}" if low == 0 else f"{low}-{edge}"
        low = Decimal(edge)
    return f">={_AMOUNT_EDGES[-1]}"


def _date_bucket(day: date, granularity: str) -> tuple[date, str]:
    if granularity == "day":
        return day, day.isoformat()
    if granularity == "week":
        monday = day - timedelta(days=day.weekday())
        return monday, monday.isoformat()
    first = date(day.year, day.month, 1)
    return first, f"{day.year:04d}-{day.month:02d}"


def aggregate(txns, categorize: str = "account",
              commodity: str | None = None) -> dict:
    """Chart rows for ``txns`` grouped by ``categorize``.

    Returns {categorize, commodity, commodities, total,
    total_display, count, bucket, rows:[{label, account, value,
    display, count, pct, share}]}. ``account`` is the drill-down
    account for account rows, "" otherwise. ``bucket`` is the date
    granularity ("day"|"week"|"month") or None for other groups.
    Raises ValueError for an unknown categorize/commodity type."""
    if categorize not in CATEGORIES:
        raise ValueError(
            f"categorize must be one of {', '.join(CATEGORIES)}")
    if commodity is not None and (not isinstance(commodity, str)
                                  or not commodity.strip()):
        raise ValueError("commodity must be a non-empty string")
    txns = list(txns or [])
    per_txn = [_destinations(t) for t in txns]
    totals: dict[str, Decimal] = {}
    for destinations in per_txn:
        for _, amount, com in destinations:
            totals[com] = totals.get(com, Decimal(0)) + amount
    commodities = sorted(
        totals, key=lambda c: (-abs(totals[c]),
                               c != DEFAULT_COMMODITY, c))
    chosen = commodity.strip().upper() if commodity else (
        commodities[0] if commodities else DEFAULT_COMMODITY)
    dates = [_txn_date(t) for t in txns] if txns else []
    span = (max(dates) - min(dates)).days if dates else 0
    granularity = ("day" if span <= 31 else
                   "week" if span <= 120 else "month")
    groups: dict = {}

    def add(key, label, account, value, txn_index):
        row = groups.setdefault(
            key, {"label": label, "account": account,
                  "value": Decimal(0), "txns": set()})
        row["value"] += value
        row["txns"].add(txn_index)

    total = Decimal(0)
    contributing = 0
    for i, (txn, destinations) in enumerate(zip(txns, per_txn)):
        mine = [(a, amt) for a, amt, com in destinations
                if com == chosen]
        if not mine:
            continue
        contributing += 1
        txn_total = sum((amt for _, amt in mine), Decimal(0))
        total += txn_total
        if categorize == "account":
            for account, amount in mine:
                add(account, account, account, amount, i)
        elif categorize == "description":
            label = str(_field(txn, "description", "") or "") \
                or "(no description)"
            add(label, label, "", txn_total, i)
        elif categorize == "tag":
            for tag in _txn_tags(txn) or ["untagged"]:
                add(tag, tag, "", txn_total, i)
        elif categorize == "status":
            status = str(_field(txn, "status", "") or "")
            label = _STATUS_LABELS.get(status, status)
            add(label, label, "", txn_total, i)
        elif categorize == "amount":
            label = _amount_bucket(txn_total)
            add(label, label, "", txn_total, i)
        else:  # date
            key, label = _date_bucket(dates[i], granularity)
            add(key, label, "", txn_total, i)
    def _bucket_end(key):
        if categorize != "date":
            return None
        if granularity == "day":
            return key
        if granularity == "week":
            return key + timedelta(days=6)
        nxt = (date(key.year + 1, 1, 1) if key.month == 12
               else date(key.year, key.month + 1, 1))
        return nxt - timedelta(days=1)

    ordered = sorted(groups.items(),
                     key=lambda kv: kv[0] if categorize == "date"
                     else (-kv[1]["value"], kv[1]["label"]))
    rows = []
    for key, row in ordered:
        share = float(row["value"] / total) if total else 0.0
        money = Money(row["value"], chosen)
        rows.append({"label": row["label"], "account": row["account"],
                     "value": str(money.amount),
                     "display": str(money),
                     "count": len(row["txns"]),
                     "pct": share * 100, "share": share,
                     "begin": (key.isoformat()
                               if categorize == "date" else ""),
                     "end": (_bucket_end(key).isoformat()
                             if categorize == "date" else "")})
    total_money = Money(total, chosen)
    return {"categorize": categorize, "commodity": chosen,
            "commodities": commodities,
            "total": str(total_money.amount),
            "total_display": str(total_money),
            "count": contributing,
            "bucket": granularity if categorize == "date" else None,
            "rows": rows}


def default_categorize(txns) -> str:
    """'date' when a time trend is the interesting cut — at least
    8 transactions spanning >=14 days across <=3 distinct
    destination accounts — else 'account'."""
    txns = list(txns or [])
    if len(txns) < 8:
        return "account"
    destinations = {account for txn in txns
                    for account, _, _ in _destinations(txn)}
    if len(destinations) > 3:
        return "account"
    dates = [_txn_date(t) for t in txns]
    return "date" if (max(dates) - min(dates)).days >= 14 \
        else "account"


def chart_kind(rows, categorize: str, width: int = 900) -> str:
    """'pie' for a small non-date grouping on a wide-enough chart
    (2-7 rows, width >= 560), else 'bar'. ``rows`` is the row list
    or a whole aggregate() result."""
    if isinstance(rows, dict):
        rows = rows.get("rows") or []
    if isinstance(width, bool) \
            or not isinstance(width, (int, float)):
        raise ValueError("width must be a number")
    if categorize != "date" and 2 <= len(rows) <= 7 \
            and width >= 560:
        return "pie"
    return "bar"
