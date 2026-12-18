"""web.txn_chart_panel — Transactions chart toolbar + panel.

Purpose: server markup for the hand-rolled SVG bar/pie chart
of the currently filtered (or checkbox-selected) transactions:
a toolbar icon toggle plus a hidden panel that
static/txn-chart.js shows, fetches, and renders.
Inputs: page ``data`` (filter state, as in shell.page_qs) plus
optional ``data["txn_chart"]`` initial aggregate:
{categorize, commodity, commodities, total, count, bucket,
rows: [{label, account, value, display, count, pct, share}]}.
Outputs: HTML string — toggle button immediately followed by
section#txn-chart-panel (flex-basis 100%, so inside the
Transactions .toolbar it wraps to its own full-width row).
Invariants: all strings escaped; the initial JSON is embedded
with <, >, & unicode-escaped so a label can never break out of
the <script type="application/json"> block; the fetch URL is
/api/transactions/chart carrying the current filter query.
"""
from __future__ import annotations

import json
from urllib.parse import urlencode

from .html import esc

__all__ = ["chart_panel_html", "CATEGORIZE_OPTIONS"]

CATEGORIZE_OPTIONS = (
    ("account", "Account"), ("date", "Date"),
    ("description", "Description"), ("tag", "Tag"),
    ("status", "Status"), ("amount", "Amount"),
)

_BAR_ICON = (
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
    'stroke-width="2" stroke-linecap="round" aria-hidden="true" '
    'focusable="false"><path d="M4 4v16h16"/>'
    '<path d="M8 16v-5M12 16V8M16 16v-8"/></svg>')
_PIE_ICON = (
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
    'stroke-width="2" stroke-linecap="round" '
    'stroke-linejoin="round" aria-hidden="true" '
    'focusable="false"><path d="M12 3v9l7.8 4.5A10 10 0 1 1 '
    '12 3Z"/><path d="M15.5 2.8A10 10 0 0 1 21.2 8.5L12 12Z"/>'
    '</svg>')


def _first(data: dict, *keys):
    for key in keys:
        if data.get(key) not in (None, ""):
            return data[key]
    return None


def _accounts(data: dict) -> list:
    # NB: data["accounts"] is every account in the journal,
    # never a filter — only explicit filter keys count.
    accounts = data.get("account_filters")
    if not accounts:
        accounts = data.get("account")
    if not accounts and data.get("account_filter"):
        accounts = [data["account_filter"]]
    if isinstance(accounts, str):
        accounts = [accounts] if accounts else []
    return [str(a) for a in accounts or [] if a]


def _chart_url(data: dict) -> str:
    """Chart API URL + current filter query (page_qs-like).

    Explicit begin/end/month inputs win over the computed
    range, mirroring shell.page_qs; sort/page never ride."""
    pairs = []
    for key in ("organization", "period"):
        if data.get(key):
            pairs.append((key, data[key]))
    if data.get("offset"):
        pairs.append(("offset", data["offset"]))
    for key in ("begin", "end", "month"):
        value = _first(data, key + "_input", key)
        if value:
            pairs.append((key, value))
    if data.get("search"):
        pairs.append(("search", data["search"]))
    if data.get("uncategorized_only") or data.get("uncategorized"):
        pairs.append(("uncategorized", "1"))
    pairs += [("account", a) for a in _accounts(data)]
    return "/api/transactions/chart?" + urlencode(pairs)


def _json_block(chart: dict) -> str:
    raw = json.dumps(chart, ensure_ascii=False,
                     separators=(",", ":"), default=str)
    # Unicode-escape the HTML-significant chars: the payload
    # stays valid JSON (JSON.parse restores them) but can
    # never contain "</script>" or "<!--".
    safe = (raw.replace("&", "\\u0026").replace("<", "\\u003c")
            .replace(">", "\\u003e")
            .replace("\u2028", "\\u2028")
            .replace("\u2029", "\\u2029"))
    return ('<script type="application/json" '
            f'id="txn-chart-data">{safe}</script>')


def chart_panel_html(data: dict) -> str:
    """Toolbar chart toggle + hidden chart panel for ``data``."""
    chart = data.get("txn_chart")
    if not isinstance(chart, dict):
        chart = {}
    categorize = chart.get("categorize")
    if categorize not in dict(CATEGORIZE_OPTIONS):
        categorize = "account"
    by_options = "".join(
        f'<option value="{esc(value)}"'
        f'{" selected" if value == categorize else ""}>'
        f'{esc(label)}</option>'
        for value, label in CATEGORIZE_OPTIONS)
    commodities = [str(c) for c in chart.get("commodities") or []]
    commodity = str(chart.get("commodity") or "")
    if commodity and commodity not in commodities:
        commodities.append(commodity)
    commodity_options = "".join(
        f'<option value="{esc(c)}"'
        f'{" selected" if c == commodity else ""}>{esc(c)}</option>'
        for c in commodities)
    commodity_hidden = "" if len(commodities) > 1 else " hidden"
    count = chart.get("count")
    scope = f"Filtered {count}" if count is not None else ""
    # Drill-down range for txn-chart.js: computed begin/end
    # when known, else the explicit inputs / pinned month.
    attrs = [("data-chart-url", _chart_url(data))]
    for key, value in (
            ("data-organization", data.get("organization")),
            ("data-period", data.get("period")),
            ("data-offset", data.get("offset") or None),
            ("data-begin", _first(data, "begin", "begin_input")),
            ("data-end", _first(data, "end", "end_input")),
            ("data-month", _first(data, "month_input", "month"))):
        if value not in (None, ""):
            attrs.append((key, value))
    attr_html = " ".join(f'{k}="{esc(v)}"' for k, v in attrs)
    tip = "Show transaction chart (C)"
    return f"""<button id="txn-chart-toggle" class="txn-chart-toggle" type="button" aria-expanded="false" aria-controls="txn-chart-panel" aria-label="{tip}" data-tip="{tip}">{_BAR_ICON}</button>
<section id="txn-chart-panel" hidden aria-label="Transaction chart" {attr_html}>
<div class="txn-chart-controls">
<label class="txn-chart-by-label">By <select id="txn-chart-by" aria-label="Categorize chart by">{by_options}</select></label>
<button id="txn-chart-kind" type="button" aria-label="Switch to pie chart" data-tip="Switch to pie chart">{_PIE_ICON}</button>
<select id="txn-chart-commodity" aria-label="Chart commodity"{commodity_hidden}>{commodity_options}</select>
</div>
<p id="txn-chart-scope" role="status" aria-live="polite">{esc(scope)}</p>
<div id="txn-chart-body"></div>
<div id="txn-chart-legend"></div>
{_json_block(chart)}
</section>"""
