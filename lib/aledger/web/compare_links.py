"""web.compare_links — bucket drill-down links + money text.

Purpose: the one link builder for dashboard comparison
buckets/bars/values and the Summary widget's money cells.
A bucket link is a real Transactions href (middle-click new
tab) carrying the bucket's exact begin/end plus the page's
account/search/uncategorized filters, classed chart-link so
static/chart-links.js routes a plain click to the right-panel
Transactions tab. Two scope fixes over a naive href:
  - period=all drops begin/end in the right-panel scope
    params, so an explicit bucket range rides period=month
    as carrier (explicit begin/end win server-side);
  - an income/expenses bar narrows the account filter to
    that root only when every current filter is already an
    income/expenses flow filter (union semantics stay exact);
    otherwise the current filters ride unchanged.
Offset is dropped: the bucket range is absolute.
"""
from __future__ import annotations

from decimal import Decimal
from urllib.parse import parse_qsl, urlencode, urlparse

from ..core.money import Money
from .html import esc
from .links import transactions_href

__all__ = ["bucket_link", "bucket_href", "money", "signed",
           "compact", "totals_cell", "delta_cell",
           "commodity_order"]


def _filters(data):
    return data.get("account_filters") or (
        [data["account_filter"]]
        if data.get("account_filter") else [])


def _narrowed(data, root):
    filters = _filters(data)
    if not root:
        return filters
    if not filters:
        return [root]
    flows = ("income", "expenses")
    if not all(f.split(":")[0] in flows for f in filters):
        return filters
    subset = [f for f in filters
              if f == root or f.startswith(root + ":")]
    return subset or filters


def bucket_href(data, bucket, root=None):
    href = transactions_href(
        data, _narrowed(data, root),
        search=(data.get("search") or "").strip(),
        begin=bucket["begin"].isoformat(),
        end=bucket["end"].isoformat())
    pairs = [(k, "month" if k == "period" and v == "all" else v)
             for k, v in parse_qsl(urlparse(href).query)
             if k != "offset"]
    if data.get("uncategorized_only"):
        pairs.append(("uncategorized", "1"))
    return "/transactions?" + urlencode(pairs)


def bucket_link(data, bucket, inner, root=None, hover=None,
                cls="chart-link compare-bucket"):
    """Chart/table link; hover defaults to the bucket's exact
    numerical identity + range (services.period_labels)."""
    title = hover or bucket.get("hover_label") or bucket["label"]
    aria = f"View transactions for {title}"
    label = bucket.get("table_label") or bucket["label"]
    focus = title.split(" — ", 1)[0]
    if focus in ("Income", "Expenses", "Net"):
        label = f"{focus} — {label}"
    return (f'<a class="{cls}" '
            f'href="{esc(bucket_href(data, bucket, root))}" '
            f'tabindex="0" focusable="true" '
            f'data-label="{esc(label)}" '
            f'data-begin="{bucket["begin"]}" '
            f'data-end="{bucket["end"]}" '
            f'title="{esc(aria)}" aria-label="{esc(aria)}">'
            f'{inner}</a>')


def money(value, comm):
    return esc(str(Money(value, comm)))


def signed(value, comm):
    return ("+" if value > 0 else "") + money(value, comm)


def compact(value, comm):
    """Short chart value label; exact value rides the hover."""
    sign = "-" if value < 0 else ""
    amount = abs(value)
    for limit, suffix in ((Decimal(1_000_000), "m"),
                          (Decimal(1_000), "k")):
        if amount >= limit:
            scaled = amount / limit
            text = f"{scaled:.1f}".rstrip("0").rstrip(".")
            break
    else:
        text, suffix = f"{amount:.0f}", ""
    symbol = {"USD": "$", "ILS": "₪", "EUR": "€",
              "GBP": "£"}.get(comm, f"{comm} ")
    return esc(f"{sign}{symbol}{text}{suffix}")


def commodity_order(totals):
    return sorted(totals, key=lambda c: (c != "USD", c))


def totals_cell(totals, key):
    if not totals:
        return "—"
    return "<br>".join(money(totals[c][key], c)
                       for c in commodity_order(totals))


def delta_cell(delta):
    if not delta:
        return "—"
    parts = []
    for comm in commodity_order(delta):
        d = delta[comm]
        pct = (f' ({d["net_pct"]:+.0f}%)'
               if d.get("net_pct") is not None else "")
        parts.append(f'net {signed(d["net"], comm)}{pct}')
    return "<br>".join(parts)
