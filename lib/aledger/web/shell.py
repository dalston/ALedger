"""web.shell — original-POC page shell (header/period/sidebar/
detail/footer/help/entry/toast) shared by every parity page.

Appearance parity with legacy hl_web_templates: inverted status
header with `AL` logo + Dashboards/Budget/Burn-down/Transactions/
Calendar/Workflows nav (that order), time-period bar, Accounts
sidebar tree, right detail pane (Details/Statistics/Chart/
Transactions/Agent; Settings is a gear-toggled panel mode),
shortcut footer, help overlay, Quick Entry slide-over.
All strings escaped; assets are local /static/* (no CDN).
"""
from __future__ import annotations

from .html import esc  # noqa: F401  (canonical)

import html
from urllib.parse import urlencode

from .nav import NAV, nav_html  # noqa: F401  (NAV re-export)
from .period_bar import period_bar
from .shell_org import org_picker
from .shell_panels import HELP_HTML, account_sidebar, entry_panel
from .shell_settings import GEAR_HTML, settings_panel
from .txn_actions import mini_txn_rows
from .txn_chart_panel import chart_tab_html, panel_actions_html

__all__ = ["esc", "render_page", "NAV", "STATIC_VERSION",
           "page_qs"]

STATIC_VERSION = "aiendpoints1"
# NAV/nav_html live in web.nav (shared with Files + degraded).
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
    # Files (0) is raw-file access: owner/editor only, so
    # viewers get no nav entry at all (server also 403s).
    nav = nav_html(active, _qs(data), can_write)
    status = (f'{esc(data["org_display"])} · {data["txn_count"]} transactions · '
              f'journal: {"ok" if data["journal_ok"] else "error"}')
    return f"""<header id="header">
<span class="logo">AL <small>ALedger</small></span>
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
    return period_bar(data, active, can_write, NAV, _qs,
                      _FONT_CONTROLS, GEAR_HTML)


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
<button class="detail-tab" data-detail-tab="chart"
 type="button"><span class="tab-label">Chart</span></button>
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
<div class="detail-panel" id="bulk-edit-panel">
<div class="detail-panel-header">Bulk Edit</div>
<div class="detail-panel-body">
<p>Select transactions (Space / <kbd>v</kbd> visual), set only
the fields to change (amount + description never bulk-edit):
<span id="bulk-count" role="status">0 selected</span></p>
<label class="field"><span>Date (fuzzy, e.g. yesterday)</span>
<input id="bulk-date" class="bulk-field" type="text"
 autocomplete="off" placeholder="leave blank = unchanged"></label>
<label class="field"><span>From account</span>
<input id="bulk-from-account" class="bulk-field" type="text"
 list="entry-account-list" autocomplete="off"
 placeholder="leave blank = unchanged"></label>
<label class="field"><span>To account</span>
<span class="bulk-to-row"><input id="bulk-account"
 class="bulk-field" type="text" list="entry-account-list"
 autocomplete="off" placeholder="leave blank = unchanged">
<button id="bulk-ai" class="bulk-field" type="button"
 title="AI Suggestion for To account (proposal only)"
 aria-label="AI Suggestion for To account">✦</button></span></label>
<span id="bulk-ai-proposal" class="bulk-proposal"></span>
<button id="bulk-ai-assign" class="bulk-field" type="button" title="AI Auto-Assign selected transactions — each entry determined individually (never one account for all); applies per entry at 60%+ / 80%+ new, progress + Cancel, one Undo" aria-label="AI Auto-Assign selected transactions">✦ AI Auto-Assign selected</button>
<label class="field"><span>Status</span>
<select id="bulk-status" class="bulk-field">
<option value="">Leave unchanged</option>
<option value="cleared">Cleared *</option>
<option value="pending">Pending !</option>
<option value="unmarked">Unmarked</option></select></label>
<label class="field"><span>Tags</span>
<span class="bulk-mode-row"><select id="bulk-tags-mode"
 class="bulk-field" aria-label="Tags mode">
<option value="">Leave unchanged</option>
<option value="add">Add</option>
<option value="remove">Remove</option>
<option value="replace">Replace</option></select>
<input id="bulk-tags" class="bulk-field" type="text"
 autocomplete="off" placeholder="tag1, tag2"></span></label>
<label class="field"><span>Comment</span>
<span class="bulk-mode-row"><select id="bulk-comment-mode"
 class="bulk-field" aria-label="Comment mode">
<option value="">Leave unchanged</option>
<option value="append">Append</option>
<option value="replace">Replace</option>
<option value="clear">Clear</option></select>
<input id="bulk-comment" class="bulk-field" type="text"
 autocomplete="off" placeholder="comment text"></span></label>
<button id="bulk-apply" type="button"
 {"disabled" if not can_write else ""}
 title="Apply bulk edit to selected (Enter in panel)">Apply to selected</button>
<button id="bulk-clear" type="button">Clear fields</button>
<p class="bulk-hint"><kbd>B</kbd> focuses this panel ·
<kbd>Enter</kbd> applies · <kbd>Esc</kbd> back to rows ·
one Undo restores the whole batch</p>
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
<section data-detail-panel="chart" hidden>
{chart_tab_html(data)}</section>
<section data-detail-panel="chart-txns" hidden>
<div class="detail-panel"><div class="detail-panel-header panel-txns-header"><span id="panel-txns-head">Transactions</span>{panel_actions_html("transactions")}</div>
<p class="panel-txns-scope panel-scope" id="panel-txns-scope" role="status" aria-live="polite">Showing {min(20, len(data['all_transactions']))} most recent matching transactions</p>
<div class="detail-panel-body" id="panel-txns-body">
{mini_txn_rows(data['all_transactions'][:20], can_write)}
</div></div></section>
<section data-detail-panel="agent" hidden>
<div class="agent-head"><span>AI Agent</span><button id="agent-clear" type="button" title="Clear this conversation">Clear</button></div>
<div class="agent-chips" aria-label="Suggested prompts">
<button class="agent-chip" type="button" data-agent-prompt="What are my top expense accounts this period?">Top expenses</button>
<button class="agent-chip" type="button" data-agent-prompt="Which uncategorized transactions should I assign first, and to what accounts?">Assign uncategorized</button>
<button class="agent-chip" type="button" data-agent-prompt="Suggest rules I could learn from my recent descriptions.">Suggest rules</button>
<button class="agent-chip" type="button" data-agent-prompt="Any unusual spending this period?">Unusual spending</button>
</div>
<div id="agent-messages" aria-live="polite"></div>
<div id="agent-status" class="agent-status" hidden><span class="agent-spinner" aria-hidden="true"></span><span>Asking local Ollama…</span><button id="agent-cancel" type="button">Cancel</button></div>
<label class="field"><span>Ask the AI agent</span>
<textarea id="agent-input" rows="3"
 placeholder="Ask the AI agent... (Enter sends, Shift+Enter newline)"></textarea></label>
<button id="agent-submit" class="btn-primary" type="button">
Ask</button>
<p class="agent-note">Aggregate context only is sent to your local Ollama (totals/top accounts, never raw journal lines); optional. Proposals never apply themselves — Use only fills or navigates for your review.</p>
</section></div></div>
{settings_panel()}</aside>"""


def render_page(data: dict, active: str, title: str, content: str,
                can_write: bool = False) -> str:
    """Full parity page: shell + view content."""
    v = STATIC_VERSION
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>AL — {esc(title)} · {esc(data['org_display'])}</title><link rel="icon" type="image/svg+xml" href="/favicon.svg"><link rel="apple-touch-icon" href="/favicon.svg">
<link rel="stylesheet" href="/static/themes.css?v={v}">
<link rel="stylesheet" href="/static/layout.css?v={v}">
<link rel="stylesheet" href="/static/components.css?v={v}">
<link rel="stylesheet" href="/static/responsive.css?v={v}">
<link rel="stylesheet" href="/static/accounts.css?v={v}">
<link rel="stylesheet" href="/static/selection.css?v={v}">
<link rel="stylesheet" href="/static/actions.css?v={v}"><link rel="stylesheet" href="/static/calendar.css?v={v}">
<link rel="stylesheet" href="/static/settings.css?v={v}">
<link rel="stylesheet" href="/static/org-picker.css?v={v}">
<link rel="stylesheet" href="/static/rules.css?v={v}"><link rel="stylesheet" href="/static/import.css?v={v}"><link rel="stylesheet" href="/static/chart-links.css?v={v}"><link rel="stylesheet" href="/static/journal.css?v={v}"><link rel="stylesheet" href="/static/account-colors.css?v={v}"><link rel="stylesheet" href="/static/columns.css?v={v}"><link rel="stylesheet" href="/static/date-range.css?v={v}"><link rel="stylesheet" href="/static/txn-edit.css?v={v}"><link rel="stylesheet" href="/static/txn-chart.css?v={v}"><link rel="stylesheet" href="/static/assign.css?v={v}"><link rel="stylesheet" href="/static/status.css?v={v}"><link rel="stylesheet" href="/static/compare.css?v={v}">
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
<span><kbd>a</kbd> accounts</span>{'<span><kbd>u</kbd> uncategorized only</span>' if active == "transactions" else ""}<span>Click chart bars/widgets: transactions in right panel · ⇧/Ctrl-click bars, release to view</span>
<span><kbd>Space</kbd> toggle selection</span>
<span><kbd>Alt</kbd>+<kbd>⇧</kbd>+<kbd>A</kbd> clear filters</span>
<span><kbd>C</kbd> chart</span><span><kbd>Alt</kbd>+<kbd>[</kbd>/<kbd>]</kbd>/<kbd>|</kbd> panels</span>
<span><kbd>Alt</kbd>+<kbd>,</kbd> settings</span>
<span><kbd>⇧E</kbd> Editing on/off · <kbd>E</kbd> edit · <kbd>T</kbd> tag · <kbd>Delete</kbd> delete (prompted)</span>
<span><kbd>g</kbd><kbd>G</kbd> top/bottom</span>
<span><kbd>Esc</kbd> clear</span>
<span><kbd>?</kbd> help</span>
<span><kbd>⇧</kbd><kbd>↑↓←→</kbd> period</span><span><kbd>Alt</kbd>+<kbd>T</kbd> date range</span>
<span><kbd>1</kbd>–<kbd>9</kbd> views · <kbd>0</kbd> Files</span>
<span id="edit-status" role="status"></span>
</footer><div id="status-bar"><span class="status-undo-redo"><button id="status-undo" type="button" disabled title="Undo (Ctrl+Z)" aria-label="Undo">↩ Undo</button><button id="status-redo" type="button" disabled title="Redo (Ctrl+Shift+Z)" aria-label="Redo">↪ Redo</button></span><span id="status-messages" role="status" aria-live="polite"></span><button id="ai-activity" type="button" hidden aria-label="Using AI — click to cancel" title="Using AI — click to cancel"><span aria-hidden="true">✦</span><span class="ai-activity-label">AI</span><span class="ai-activity-count" aria-hidden="true"></span></button></div></div>
<div id="drawer-backdrop" class="drawer-backdrop" hidden></div>
{HELP_HTML}
{entry_panel(data)}
<script src="/static/keys.js?v={v}" defer></script>
<script src="/static/search-core.js?v={v}" defer></script>
<script src="/static/search.js?v={v}" defer></script>
<script src="/static/app.js?v={v}" defer></script>
<script src="/static/selection.js?v={v}" defer></script>
<script src="/static/settings.js?v={v}" defer></script><script src="/static/ai-activity.js?v={v}" defer></script><script src="/static/ai-settings.js?v={v}" defer></script>
<script src="/static/org-picker.js?v={v}" defer></script>
<script src="/static/ai-assign.js?v={v}" defer></script><script src="/static/txn-actions.js?v={v}" defer></script>
<script src="/static/calendar.js?v={v}" defer></script><script src="/static/interact.js?v={v}" defer></script>
<script src="/static/entry.js?v={v}" defer></script>
<script src="/static/accounts.js?v={v}" defer></script>
<script src="/static/right-panel.js?v={v}" defer></script><script src="/static/chart-links.js?v={v}" defer></script><script src="/static/widget-select.js?v={v}" defer></script><script src="/static/rules.js?v={v}" defer></script><script src="/static/rules-ai.js?v={v}" defer></script><script src="/static/import-ai.js?v={v}" defer></script><script src="/static/import.js?v={v}" defer></script><script src="/static/uncategorized.js?v={v}" defer></script><script src="/static/account-colors.js?v={v}" defer></script><script src="/static/transaction-colors.js?v={v}" defer></script><script src="/static/columns.js?v={v}" defer></script><script src="/static/date-range.js?v={v}" defer></script><script src="/static/txn-edit.js?v={v}" defer></script><script src="/static/txn-vim.js?v={v}" defer></script><script src="/static/bulk-edit.js?v={v}" defer></script><script src="/static/txn-chart-core.js?v={v}" defer></script><script src="/static/txn-chart.js?v={v}" defer></script><script src="/static/panel-send.js?v={v}" defer></script><script src="/static/assign.js?v={v}" defer></script><script src="/static/agent-chat.js?v={v}" defer></script><script src="/static/ai-suggest.js?v={v}" defer></script><script src="/static/status-bar.js?v={v}" defer></script><script src="/static/account-fit.js?v={v}" defer></script><script src="/static/compare.js?v={v}" defer></script>
</body></html>"""
