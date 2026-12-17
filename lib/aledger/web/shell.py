"""web.shell — original-POC page shell (header/period/sidebar/
detail/footer/help/entry/toast) shared by every parity page.

Appearance parity with legacy hl_web_templates: inverted status
header with `hl` logo + Dashboards/Budget/Burn-down/Transactions/
Calendar/Workflows nav (that order), time-period bar, Accounts
sidebar tree, right detail pane (Details/Statistics/
Transactions/Agent; Settings is a gear-toggled panel mode),
shortcut footer, help overlay, Quick Entry slide-over.
All strings escaped; assets are local /static/* (no CDN).
"""
from __future__ import annotations

from .html import esc  # noqa: F401  (canonical)

import html
from urllib.parse import urlencode

from .shell_org import org_picker
from .shell_panels import HELP_HTML, account_sidebar, entry_panel
from .shell_settings import GEAR_HTML, settings_panel
from .txn_actions import mini_txn_rows

__all__ = ["esc", "render_page", "NAV", "STATIC_VERSION",
           "page_qs"]

STATIC_VERSION = "calendar1"
NAV = (("dashboards", "Dashboards", "/"), ("budget", "Budget", "/budget"),
       ("burndown", "Burn-down", "/burndown"),
       ("transactions", "Transactions", "/transactions"),
       ("calendar", "Calendar", "/calendar"), ("workflows", "Workflows", "/workflows"),
       ("rules", "Rules", "/rules"), ("import", "Import", "/import"),
       ("journal", "Journal", "/journal"))
# Font-size +/- right of Read-Only; theme.js wires + persists.
_FONT_CONTROLS = (
    '<span class="font-controls" role="group" aria-label="Font size">'
    '<button class="font-btn" id="font-decrease" type="button" aria-label="Decrease font size" title="Decrease font size">'
    '<svg viewBox="0 0 16 16" aria-hidden="true" focusable="false"><path d="M3 8h10" stroke="currentColor" stroke-width="2" stroke-linecap="round" fill="none"/></svg></button>'
    '<button class="font-btn" id="font-increase" type="button" aria-label="Increase font size" title="Increase font size">'
    '<svg viewBox="0 0 16 16" aria-hidden="true" focusable="false"><path d="M8 3v10M3 8h10" stroke="currentColor" stroke-width="2" stroke-linecap="round" fill="none"/></svg></button>'
    '<span class="visually-hidden" id="font-size-status" '
    'role="status" aria-live="polite"></span></span>')


def page_qs(data: dict, **over) -> str:
    """Query string preserving filter state across views/tabs.

    Carries organization, period/offset, explicit begin/end/
    month, search, uncategorized=1, non-default sort, accounts
    as a repeatable ``account=`` param. Overrides replace a key
    (``account=[]`` / ``search=""`` clears it); overriding
    ``offset`` is period navigation, so the explicit date range
    and pinned month drop instead of pinning the old range."""
    pairs = [("organization", data["organization"]), ("period", data["period"])]
    offset = over.pop("offset", data.get("offset"))
    if offset: pairs.append(("offset", offset))
    shifting = offset != data.get("offset")
    for key in ("begin", "end", "month"):
        value = over.pop(key, None if shifting else data.get(key + "_input"))
        if value: pairs.append((key, value))
    search = over.pop("search", data.get("search"))
    if search: pairs.append(("search", search))
    uncat = over.pop("uncategorized",
                     data.get("uncategorized_only"))
    if uncat: pairs.append(("uncategorized", "1"))
    sort = over.pop("sort", data.get("sort"))
    if sort and sort != "date": pairs.append(("sort", sort))
    accounts = over.pop("account", None)
    if accounts is None:
        accounts = data.get("account_filters") or ([data["account_filter"]]
            if data.get("account_filter") else [])
    if isinstance(accounts, str): accounts = [accounts] if accounts else []
    pairs += [("account", a) for a in accounts]
    pairs += [(k, v) for k, v in over.items() if v not in ("", None)]
    return "?" + urlencode(pairs)


_qs = page_qs


def _header(data: dict, active: str,
            can_write: bool = False) -> str:
    # Journal (9) is raw-file access: owner/editor only, so
    # viewers get no nav entry at all (server also 403s).
    entries = NAV if can_write else NAV[:-1]
    nav = "".join(f'<a class="nav-btn{" active" if key == active else ""}" '
        f'data-view="{key}" href="{path}{_qs(data)}">{label}</a>' for key, label, path in entries)
    status = (f'{esc(data["org_display"])} · {data["txn_count"]} transactions · '
              f'journal: {"ok" if data["journal_ok"] else "error"}')
    return f"""<header id="header">
<span class="logo">hl <small>ALedger</small></span>
<button id="nav-toggle" class="menu-toggle" type="button"
 aria-expanded="false" aria-controls="primary-nav"
 aria-label="Open navigation">☰ Menu</button>
<nav class="nav" id="primary-nav" aria-label="Primary">{nav}</nav>
<span class="status-info" id="status-info">{status}</span>
{org_picker(data)}
<button class="nav-btn print-hide" id="print-btn" type="button"
 title="Print / Save as PDF">🖶</button>
<button class="nav-btn" id="theme-toggle" type="button"
 title="Cycle color theme">☾</button>
<button class="nav-btn" id="help-open" type="button"
 aria-haspopup="dialog" aria-controls="help-overlay"
 aria-expanded="false" aria-label="Keyboard shortcuts help"
 title="Keyboard shortcuts (?)">?</button>
</header>"""


def _period_bar(data: dict, active: str, can_write: bool) -> str:
    path = dict((k, p) for k, _l, p in NAV)[active]
    periods = "".join(f'<button type="button" data-period="{p}">{p}</button>'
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
    return f"""<div id="time-period-bar" class="time-period-bar">
<span class="panel-toggles">
<button id="accounts-toggle" type="button" aria-expanded="false"
 aria-controls="sidebar">Accounts</button>
<button id="detail-toggle" type="button" aria-expanded="false"
 aria-controls="detail">Details</button></span>
<span class="tp-nav"><a class="tp-btn" title="Previous period (Shift+←)"
 href="{path}{_qs(data, offset=data['offset'] - 1)}">◀</a></span>
<span class="tp-period-wrap">
<button class="tp-label" id="tp-label" type="button"
 title="Click to change period">{esc(data['period'])}</button>
<span class="tp-period-select" id="tp-period-select">{periods}</span>
</span>
<span class="tp-range" id="tp-range">{esc(data['period_label'])}</span>
<form class="tp-date-group" method="get" action="{path}">
<input type="hidden" name="organization" value="{esc(data['organization'])}">
<input type="hidden" name="period" value="{esc(data['period'])}">{'<input type="hidden" name="uncategorized" value="1">' if data.get("uncategorized_only") else ""}
<input class="tp-date-input" type="text" name="begin"
 placeholder="YYYY-MM-DD" title="Begin date" autocomplete="off"
 value="{esc(data['begin'])}">
<span>–</span>
<input class="tp-date-input" type="text" name="end"
 placeholder="YYYY-MM-DD" title="End date" autocomplete="off"
 value="{esc(data['end'])}">
<button class="tp-btn" type="submit">Go</button></form>
<span class="tp-nav">
<a class="tp-btn" title="Next period (Shift+→)"
 href="{path}{_qs(data, offset=data['offset'] + 1)}">▶</a></span>
<button class="tp-btn" id="entry-open" type="button"
 title="Quick Entry (n)">+ Entry</button>
{edit}{uncat}{_FONT_CONTROLS}{GEAR_HTML}</div>"""


def _detail(data: dict, can_write: bool) -> str:
    stats = "".join(
        f'<div class="detail-panel"><div class="detail-panel-header">{esc(s["commodity"])}</div>'
        f'<div class="detail-panel-body"><dl class="kv"><dt>Income</dt>'
        f'<dd class="amount-pos">{esc(s["income"])}</dd><dt>Expenses</dt>'
        f'<dd class="amount-neg">{esc(s["expenses"])}</dd><dt>Net</dt><dd>{esc(s["net"])}</dd>'
        f'<dt>Transactions</dt><dd>{s["transactions"]}</dd></dl></div></div>'
        for s in data["stats"]) or '<div class="empty">No statistics for this period</div>'
    return f"""<aside id="detail" aria-label="Details panel"
 data-panel-mode="normal">
<button class="drawer-close" type="button"
 aria-label="Close details panel">×</button>
<div id="detail-normal">
<div class="detail-tabs" role="tablist">
<button class="detail-tab active" data-detail-tab="details"
 type="button"><span class="tab-label">Details</span></button>
<button class="detail-tab" data-detail-tab="stats"
 type="button"><span class="tab-label">Statistics</span></button>
<button class="detail-tab" data-detail-tab="chart-txns"
 type="button"><span class="tab-label">Transactions</span></button>
<button class="detail-tab" data-detail-tab="agent"
 type="button"><span class="tab-label">Agent</span></button>
</div>
<div class="detail-body">
<section data-detail-panel="details">
<div class="detail-panel"><div class="detail-panel-header">
Transaction Details</div><div class="detail-panel-body"
 id="panel-txn-details-body">
<p class="empty">Select a transaction</p></div></div>
<div class="detail-panel"><div class="detail-panel-header">
Bulk Edit</div><div class="detail-panel-body">
<p>Select transactions (Space toggles the highlighted row),
then reassign accounts: <span id="bulk-count" role="status">0 selected</span></p>
<label class="field"><span>Account</span>
<input id="bulk-account" list="entry-account-list" autocomplete="off">
</label>
<button id="bulk-apply" type="button"
 {"disabled" if not can_write else ""}>Apply to selected</button>
</div></div>
<div class="detail-panel"><div class="detail-panel-header">
Rename Account</div><div class="detail-panel-body">
<form id="rename-account-form">
<label class="field"><span>Old account</span>
<input name="old" list="entry-account-list" autocomplete="off"
 required></label>
<label class="field"><span>New account</span>
<input name="new" autocomplete="off" required></label>
<button type="submit" {"disabled" if not can_write else ""}>
Rename</button></form>
<button id="undo-btn" type="button"
 {"disabled" if not can_write else ""}>Undo last entry</button>
</div></div></section>
<section data-detail-panel="stats" hidden>{stats}</section>
<section data-detail-panel="chart-txns" hidden>
<div class="detail-panel"><div class="detail-panel-header" id="panel-txns-head">Transactions</div><div class="detail-panel-body" id="panel-txns-body">
{mini_txn_rows(data['all_transactions'][:20], can_write)}
</div></div></section>
<section data-detail-panel="agent" hidden>
<div id="agent-messages"></div>
<label class="field"><span>Ask the AI agent</span>
<textarea id="agent-input" rows="3"
 placeholder="Ask the AI agent..."></textarea></label>
<button id="agent-submit" class="btn-primary" type="button">
Ask</button>
<p>Aggregate context only; local Ollama; optional.</p>
</section></div></div>
{settings_panel()}</aside>"""


def render_page(data: dict, active: str, title: str, content: str,
                can_write: bool = False) -> str:
    """Full parity page: shell + view content."""
    v = STATIC_VERSION
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>hl — {esc(title)} · {esc(data['org_display'])}</title>
<link rel="stylesheet" href="/static/themes.css?v={v}">
<link rel="stylesheet" href="/static/layout.css?v={v}">
<link rel="stylesheet" href="/static/components.css?v={v}">
<link rel="stylesheet" href="/static/responsive.css?v={v}">
<link rel="stylesheet" href="/static/accounts.css?v={v}">
<link rel="stylesheet" href="/static/selection.css?v={v}">
<link rel="stylesheet" href="/static/actions.css?v={v}"><link rel="stylesheet" href="/static/calendar.css?v={v}">
<link rel="stylesheet" href="/static/settings.css?v={v}">
<link rel="stylesheet" href="/static/org-picker.css?v={v}">
<link rel="stylesheet" href="/static/rules.css?v={v}"><link rel="stylesheet" href="/static/import.css?v={v}"><link rel="stylesheet" href="/static/chart-links.css?v={v}"><link rel="stylesheet" href="/static/journal.css?v={v}"><link rel="stylesheet" href="/static/account-colors.css?v={v}"><link rel="stylesheet" href="/static/columns.css?v={v}">
<script src="/static/theme.js?v={v}"></script></head>
<body data-view="{esc(active)}"
 data-organization="{esc(data['organization'])}"
 data-can-write="{'1' if can_write else '0'}">
<a class="skip-link" href="#content">Skip to content</a>
<div id="app">
{_header(data, active, can_write)}
{_period_bar(data, active, can_write)}
<div id="main">
{account_sidebar(data, active, NAV, page_qs)}
<section id="content" tabindex="-1">{content}</section>
{_detail(data, can_write)}
</div>
<footer id="footer">
<span><kbd>j</kbd><kbd>k</kbd> navigate</span>
<span><kbd>/</kbd> search</span>
<span><kbd>a</kbd> accounts</span>{'<span><kbd>u</kbd> uncategorized only</span>' if active == "transactions" else ""}<span>⇧/Ctrl-click chart bars, release to view</span>
<span><kbd>Space</kbd> toggle selection</span>
<span><kbd>Alt</kbd>+<kbd>⇧</kbd>+<kbd>A</kbd> clear filters</span>
<span><kbd>Alt</kbd>+<kbd>[</kbd>/<kbd>]</kbd>/<kbd>|</kbd> panels</span>
<span><kbd>Alt</kbd>+<kbd>,</kbd> settings</span>
<span><kbd>E</kbd> edit · <kbd>T</kbd> tag · <kbd>Delete</kbd> delete (prompted)</span>
<span><kbd>g</kbd><kbd>G</kbd> top/bottom</span>
<span><kbd>Esc</kbd> clear</span>
<span><kbd>?</kbd> help</span>
<span><kbd>⇧</kbd><kbd>↑↓←→</kbd> period</span>
<span><kbd>1</kbd>–<kbd>9</kbd> views</span>
<span id="edit-status" role="status"></span>
</footer></div>
<div id="drawer-backdrop" class="drawer-backdrop" hidden></div>
{HELP_HTML}
{entry_panel(data)}
<div id="toast" role="status"></div>
<script src="/static/keys.js?v={v}" defer></script>
<script src="/static/search-core.js?v={v}" defer></script>
<script src="/static/search.js?v={v}" defer></script>
<script src="/static/app.js?v={v}" defer></script>
<script src="/static/selection.js?v={v}" defer></script>
<script src="/static/settings.js?v={v}" defer></script>
<script src="/static/org-picker.js?v={v}" defer></script>
<script src="/static/txn-actions.js?v={v}" defer></script>
<script src="/static/calendar.js?v={v}" defer></script><script src="/static/interact.js?v={v}" defer></script>
<script src="/static/entry.js?v={v}" defer></script>
<script src="/static/accounts.js?v={v}" defer></script>
<script src="/static/chart-links.js?v={v}" defer></script><script src="/static/rules.js?v={v}" defer></script><script src="/static/import.js?v={v}" defer></script><script src="/static/uncategorized.js?v={v}" defer></script><script src="/static/account-colors.js?v={v}" defer></script><script src="/static/transaction-colors.js?v={v}" defer></script><script src="/static/columns.js?v={v}" defer></script>
</body></html>"""
