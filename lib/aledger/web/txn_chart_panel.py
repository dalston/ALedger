"""web.txn_chart_panel — transaction chart component markup.

Purpose: ONE chart component (static/txn-chart-core.js) in
three homes: the Transactions toolbar panel, the right-hand
panel Chart tab, and (cloned state, JS-built) the central
"sent" view. This module renders the first two; both carry
the same controls (categorize dropdown, bar/pie toggle,
commodity), the same /api/transactions/chart URL carrying
the current filter query, and a scope line naming exactly
which transactions are charted.
Inputs: page ``data`` (filter state, as in shell.page_qs)
plus optional ``data["txn_chart"]`` initial aggregate from
services.txn_chart.aggregate.
Invariants: all strings escaped; initial JSON embedded with
<, >, & unicode-escaped so a label can never break out of
the <script type="application/json"> block. Ids are unique
per instance (txn-chart-* central, panel-chart-* right tab);
JS finds parts by class inside each section, never by id.
"""
from __future__ import annotations

import json
from urllib.parse import urlencode

from .html import esc

__all__ = ["chart_panel_html", "chart_tab_html",
           "panel_actions_html", "chart_scope",
           "scope_text", "CATEGORIZE_OPTIONS"]

CATEGORIZE_OPTIONS = (
    ("account", "Account"), ("date", "Date"),
    ("description", "Description"), ("tag", "Tag"),
    ("status", "Status"), ("amount", "Amount"),
)

_ICON_ATTRS = ('viewBox="0 0 24 24" fill="none" '
               'stroke="currentColor" stroke-width="2" '
               'stroke-linecap="round" aria-hidden="true" '
               'focusable="false"')
_BAR_ICON = (f'<svg {_ICON_ATTRS}><path d="M4 4v16h16"/>'
             '<path d="M8 16v-5M12 16V8M16 16v-8"/></svg>')
_PIE_ICON = (f'<svg {_ICON_ATTRS} stroke-linejoin="round">'
             '<path d="M12 3v9l7.8 4.5A10 10 0 1 1 12 3Z"/>'
             '<path d="M15.5 2.8A10 10 0 0 1 21.2 8.5'
             'L12 12Z"/></svg>')
# Send-to-main: arrow into a panel. Fullscreen: corners.
_SEND_ICON = (f'<svg {_ICON_ATTRS} stroke-linejoin="round">'
              '<rect x="3" y="4" width="18" height="16" rx="2"/>'
              '<path d="M8 12h7M12 8l4 4-4 4"/></svg>')
_FULL_ICON = (f'<svg {_ICON_ATTRS} stroke-linejoin="round">'
              '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5'
              'M20 15v5h-5"/></svg>')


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


def chart_scope(data: dict, count=None,
                selected: bool = False) -> dict:
    """The well-defined transaction set a chart shows.

    Filtered set = period/range + account filters + search +
    uncategorized-only (exactly parity_data's visible set);
    selected set = the checkbox-selected subset of it. The
    scope dict rides the initial JSON and the chart API so
    every instance can print the same scope line."""
    return {
        "selected": bool(selected),
        "count": count,
        "period": str(data.get("period") or ""),
        "period_label": str(data.get("period_label") or ""),
        "begin": str(_first(data, "begin", "begin_input")
                     or ""),
        "end": str(_first(data, "end", "end_input") or ""),
        "accounts": _accounts(data),
        "search": str(data.get("search") or "").strip(),
        "uncategorized": bool(data.get("uncategorized_only")
                              or data.get("uncategorized")),
    }


def scope_text(scope: dict, total_display: str = "") -> str:
    """Human scope line; JS mirror: txn-chart-core scopeText."""
    count = scope.get("count")
    noun = "transaction" if count == 1 else "transactions"
    head = ("Selected" if scope.get("selected")
            else "Filtered")
    parts = [f"{head} {count} {noun}" if count is not None
             else f"{head} transactions"]
    if scope.get("selected"):
        parts.append("checkbox selection")
    label = scope.get("period_label") or ""
    if not label and (scope.get("begin") or scope.get("end")):
        label = " – ".join(x for x in (scope.get("begin"),
                                       scope.get("end")) if x)
    if label:
        parts.append(label)
    elif scope.get("period"):
        parts.append(scope["period"])
    accounts = scope.get("accounts") or []
    if accounts:
        parts.append("accounts: " + ", ".join(accounts))
    if scope.get("search"):
        parts.append(f'search: "{scope["search"]}"')
    if scope.get("uncategorized"):
        parts.append("uncategorized only")
    if total_display:
        parts.append(f"total {total_display}")
    return " · ".join(parts)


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


def _json_block(chart: dict, element_id: str) -> str:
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
            f'class="txn-chart-data" id="{esc(element_id)}">'
            f'{safe}</script>')


def panel_actions_html(kind: str) -> str:
    """Send-to-main + fullscreen icon buttons for a right-
    panel tab (kind = "chart" | "transactions"). Wiring:
    static/panel-send.js; hovertext + aria carry shortcuts."""
    if kind == "chart":
        send_tip = ("Send chart to main panel "
                    "(Alt+Shift+C)")
        full_tip = "Full-screen chart (Alt+Shift+F)"
    else:
        send_tip = ("Send transactions to main panel "
                    "(Alt+Shift+T)")
        full_tip = "Full-screen transactions (Alt+Shift+F)"
    return (
        '<span class="panel-actions" role="group" '
        f'aria-label="{esc(kind)} panel actions">'
        f'<button type="button" class="panel-action-btn" '
        f'data-panel-send="{esc(kind)}" '
        f'data-tip="{esc(send_tip)}" '
        f'aria-label="{esc(send_tip)}">{_SEND_ICON}</button>'
        f'<button type="button" class="panel-action-btn" '
        f'data-panel-fullscreen="{esc(kind)}" '
        f'data-tip="{esc(full_tip)}" '
        f'aria-label="{esc(full_tip)}">{_FULL_ICON}</button>'
        '</span>')


def _chart_section(data: dict, prefix: str, *,
                   hidden: bool, actions: str = "") -> str:
    chart = data.get("txn_chart")
    chart = dict(chart) if isinstance(chart, dict) else {}
    if "scope" not in chart:
        chart["scope"] = chart_scope(data, chart.get("count"))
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
    scope = scope_text(chart["scope"],
                       str(chart.get("total_display") or ""))
    # Drill-down range for the JS: computed begin/end when
    # known, else the explicit inputs / pinned month.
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
    hidden_attr = " hidden" if hidden else ""
    return f"""<section id="{prefix}-panel" class="txn-chart-panel"{hidden_attr} aria-label="Transaction chart" {attr_html}>
<div class="txn-chart-controls">
<label class="txn-chart-by-label">By <select id="{prefix}-by" class="txn-chart-by" aria-label="Categorize chart by">{by_options}</select></label>
<button id="{prefix}-kind" class="txn-chart-kind" type="button" aria-label="Switch to pie chart" data-tip="Switch to pie chart">{_PIE_ICON}</button>
<select id="{prefix}-commodity" class="txn-chart-commodity" aria-label="Chart commodity"{commodity_hidden}>{commodity_options}</select>
{actions}</div>
<p id="{prefix}-scope" class="txn-chart-scope" role="status" aria-live="polite">{esc(scope)}</p>
<div id="{prefix}-body" class="txn-chart-body"></div>
<div id="{prefix}-legend" class="txn-chart-legend"></div>
{_json_block(chart, prefix + "-data")}
</section>"""


def chart_panel_html(data: dict) -> str:
    """Transactions toolbar toggle + hidden central panel.

    flex-basis 100% (txn-chart.css) wraps the panel to its
    own full-width row inside the Transactions .toolbar."""
    tip = "Show transaction chart (C)"
    toggle = (
        f'<button id="txn-chart-toggle" class="txn-chart-toggle" '
        f'type="button" aria-expanded="false" '
        f'aria-controls="txn-chart-panel" '
        f'aria-label="{tip}" data-tip="{tip}">'
        f'{_BAR_ICON}</button>')
    return toggle + "\n" + _chart_section(
        data, "txn-chart", hidden=True)


def chart_tab_html(data: dict) -> str:
    """Right-hand panel Chart tab body (same component).

    Always rendered (the tab section hides it); send-to-main
    + fullscreen buttons ride in its controls row."""
    return _chart_section(
        data, "panel-chart", hidden=False,
        actions=panel_actions_html("chart"))
