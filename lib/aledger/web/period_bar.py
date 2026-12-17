"""web.period_bar — the pinned time-period bar (every view).

The range is shown ONCE, as one button: click it, Tab to it,
or Alt+D and it becomes an editable text field (date-range.js)
prefilled with the typed fuzzy text or the canonical range.
Enter/blur applies via ?range=<text> (server round-trip to
core.fuzzy_dates; invalid keeps the previous range, sent as
hidden begin/end, and shows an in-page error). Esc cancels.
Preset buttons (day/week/month/quarter/year/all) stay in the
label dropdown; a custom range labels it 'custom'. Account /
search / uncategorized / sort state rides along hidden (JS
re-syncs search/sort/account from the live URL on submit).
"""
from __future__ import annotations

from .html import esc

__all__ = ["period_bar"]

_HINT = ("Date range examples: last month, last two weeks, "
         "yesterday, ytd, mtd, 2026-01, "
         "2026-01-01 to 2026-01-31, all. "
         "Enter applies, Esc cancels.")


def _hidden(name: str, value) -> str:
    return (f'<input type="hidden" name="{name}" '
            f'value="{esc(value)}">')


def _range_control(data: dict, path: str) -> str:
    label = data["period_label"]
    # Prefill: the fuzzy text as typed, else the canonical
    # range (which parses back to itself).
    prefill = data.get("range_input") or label
    error = data.get("range_error") or ""
    # Previous range rides along so an invalid edit keeps it;
    # All Time has no begin/end, so pin period=all instead.
    period = "all" if not data.get("begin") \
        and not data.get("end") else data["period"]
    hidden = [_hidden("organization", data["organization"]),
              _hidden("period", period),
              _hidden("begin", data.get("begin") or ""),
              _hidden("end", data.get("end") or "")]
    if data.get("uncategorized_only"):
        hidden.append(_hidden("uncategorized", "1"))
    if data.get("search"):
        hidden.append(_hidden("search", data["search"]))
    if data.get("sort") and data["sort"] != "date":
        hidden.append(_hidden("sort", data["sort"]))
    accounts = data.get("account_filters") or (
        [data["account_filter"]] if data.get("account_filter")
        else [])
    hidden += [_hidden("account", a) for a in accounts]
    return f"""<span class="tp-range">
<button class="tp-range-btn" id="tp-range" type="button"
 title="Edit date range (Alt+D) — {_HINT}"
 aria-label="Date range {esc(label)}. Activate to edit."
 aria-keyshortcuts="Alt+D">{esc(label)}</button>
<form class="tp-date-group" id="tp-date-form" method="get"
 action="{path}" hidden>{''.join(hidden)}
<label class="visually-hidden" for="tp-range-input">
Date range</label>
<input class="tp-range-input" id="tp-range-input" type="text"
 name="range" value="{esc(prefill)}" autocomplete="off"
 spellcheck="false" enterkeyhint="go"
 placeholder="last month · ytd · 2026-01-01 to 2026-01-31"
 aria-describedby="tp-range-hint tp-range-error"
 aria-invalid="{'true' if error else 'false'}">
<button class="tp-btn" type="submit">Go</button></form>
<span class="tp-range-error" id="tp-range-error" role="alert"
{' hidden' if not error else ''}>{esc(error)}</span>
<span class="visually-hidden" id="tp-range-hint">{_HINT}</span>
<noscript><style>#tp-date-form{{display:flex!important}}
#tp-range{{display:none}}</style></noscript></span>"""


def period_bar(data: dict, active: str, can_write: bool,
               nav, qs, font_controls: str, gear_html: str) -> str:
    path = dict((k, p) for k, _l, p in nav)[active]
    periods = "".join(
        f'<button type="button" data-period="{p}">{p}</button>'
        for p in ("day", "week", "month", "quarter", "year", "all"))
    edit = ('<button class="edit-mode-btn" id="edit-mode-btn" '
            'type="button" title="Toggle edit mode">Read-Only</button>'
            if can_write else
            '<span class="badge read-only-badge" '
            'title="Viewer role">Read-Only</span>')
    # Transactions only: Uncategorized-only toggle BUTTON (not a
    # checkbox), immediately right of Read-Only, font -/+ after
    # it. Default off; ?uncategorized=1; "u" toggles (JS). The
    # badge counts uncategorized in period+accounts+search.
    uncat = ""
    if active == "transactions":
        on = bool(data.get("uncategorized_only"))
        n = data.get("uncategorized_count", 0)
        uncat = (
            '<button class="uncat-toggle" '
            'id="uncategorized-toggle" type="button" '
            f'aria-pressed="{"true" if on else "false"}" '
            'title="Show only uncategorized transactions (u)">'
            'Uncategorized only '
            f'<span class="uncat-count" id="uncategorized-count" '
            f'data-count="{n}">{n}</span></button>')
    preset = "custom" if data.get("range_custom") \
        else data["period"]
    return f"""<div id="time-period-bar" class="time-period-bar">
<span class="panel-toggles">
<button id="accounts-toggle" type="button" aria-expanded="false"
 aria-controls="sidebar">Accounts</button>
<button id="detail-toggle" type="button" aria-expanded="false"
 aria-controls="detail">Details</button></span>
<span class="tp-nav"><a class="tp-btn" title="Previous period (Shift+←)"
 href="{path}{qs(data, offset=data['offset'] - 1)}">◀</a></span>
<span class="tp-period-wrap">
<button class="tp-label" id="tp-label" type="button"
 title="Click to change period preset">{esc(preset)}</button>
<span class="tp-period-select" id="tp-period-select">{periods}</span>
</span>
{_range_control(data, path)}
<span class="tp-nav">
<a class="tp-btn" title="Next period (Shift+→)"
 href="{path}{qs(data, offset=data['offset'] + 1)}">▶</a></span>
<button class="tp-btn" id="entry-open" type="button"
 title="Quick Entry (n)">+ Entry</button>
{edit}{uncat}{font_controls}{gear_html}</div>"""
