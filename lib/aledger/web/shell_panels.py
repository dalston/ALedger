"""web.shell_panels — help overlay, Accounts sidebar,
Quick Entry panel."""
from __future__ import annotations

from .html import esc  # noqa: F401  (canonical)

import html

__all__ = ["HELP_HTML", "entry_panel",
           "account_sidebar"]


HELP_HTML = """<div id="help-overlay" role="dialog"
 aria-modal="true" aria-labelledby="help-title"><div class="help-box">
<h2 id="help-title">Keyboard Shortcuts</h2>
<div class="help-section"><h4>Navigation</h4>
<div class="help-row"><span class="help-key"><kbd>j</kbd>/<kbd>↓</kbd>
</span><span>Move down</span></div>
<div class="help-row"><span class="help-key"><kbd>k</kbd>/<kbd>↑</kbd>
</span><span>Move up</span></div>
<div class="help-row"><span class="help-key"><kbd>g</kbd>/<kbd>G</kbd>
</span><span>First / last item</span></div>
<div class="help-row"><span class="help-key"><kbd>Enter</kbd></span>
<span>Select / expand</span></div></div>
<div class="help-section"><h4>Search &amp; Filter</h4>
<div class="help-row"><span class="help-key"><kbd>/</kbd></span>
<span>Focus search box</span></div>
<div class="help-row"><span class="help-key"><kbd>Esc</kbd></span>
<span>Clear search / close overlay</span></div>
<div class="help-row"><span class="help-key">Search syntax</span>
<span>Live filtering, every search field, case-insensitive.
<code>walmrt</code> fuzzy · <code>amzn mktp</code> spaces = AND ·
<code>"amazon mktp"</code> exact phrase ·
<code>/wal.*t|target/</code> extended regex (flags i,m,s,c) ·
<code>PAY -PAYPAL</code> exclude (-"phrase", -/regex/ too) ·
<code>$5.99</code> amount either sign, <code>-$5.99</code> signed,
<code>--$5.99</code> exclude amount. Combined:
<code>walmrt -$5.99 -"gift card"</code>. Fields: description,
accounts, comments/tags, date, amount columns</span></div>
<div class="help-row"><span class="help-key"><kbd>u</kbd></span>
<span>Transactions: toggle Uncategorized only (button right of
Read-Only; count = current period/filters). Alt+Shift+A clears it
with the other filters, date range kept</span></div>
<div class="help-row"><span class="help-key">Account button</span>
<span>Transactions, edit mode: click an uncategorized account
(or Enter on it) to assign an account inline — fuzzy
autocomplete, new accounts allowed, Enter commits, Esc reverts. AI
Suggestion only proposes; tick “Learn rule” only to save a
rule for that description</span></div></div>
<div class="help-section"><h4>Accounts</h4>
<div class="help-row"><span class="help-key"><kbd>a</kbd></span>
<span>Focus Accounts (outside the panel); inside Accounts,
a types into Filter accounts</span></div>
<div class="help-row"><span class="help-key"><kbd>↑</kbd>/
<kbd>↓</kbd></span><span>Move account highlight (wraps)</span>
</div>
<div class="help-row"><span class="help-key"><kbd>Space</kbd>/
<kbd>Enter</kbd></span><span>Toggle highlighted account in
the multi-select filter</span></div>
<div class="help-row"><span class="help-key"><kbd>⇧</kbd>
<kbd>Enter</kbd> / middle-click</span><span>Open selected
accounts in a new tab (highlighted/clicked if none selected)
</span></div>
<div class="help-row"><span class="help-key">Click</span>
<span>Select only that account; All Transactions clears the
selection</span></div>
<div class="help-row"><span class="help-key"><kbd>⇧</kbd>-click
</span><span>Toggle that account in the selection</span></div>
<div class="help-row"><span class="help-key"><kbd>Alt</kbd>+<kbd>⇧</kbd>+<kbd>A</kbd></span>
<span>Clear all filters except the date range</span></div>
<div class="help-row"><span class="help-key">Account link</span>
<span>Account names open Transactions for that account +
the current range; middle-click opens a new tab</span></div>
<div class="help-row"><span class="help-key">⇧/Ctrl-click chart</span>
<span>Click several chart bars/legend/progress bars while
holding Shift or Ctrl (⌘ on macOS), release to view them
together in Transactions; Esc cancels</span></div>
</div>
<div class="help-section"><h4>Panels &amp; Selection</h4>
<div class="help-row"><span class="help-key"><kbd>Alt</kbd>+<kbd>[</kbd></span>
<span>Focus Accounts panel</span></div>
<div class="help-row"><span class="help-key"><kbd>Alt</kbd>+<kbd>]</kbd></span>
<span>Focus right-hand panel (Details / Statistics /
Transactions / Agent, or the Settings sub-tab when the gear
has put the panel in Settings mode)</span></div>
<div class="help-row"><span class="help-key"><kbd>C</kbd></span>
<span>Transactions: show/hide the chart of the filtered (or
checkbox-selected) transactions; the Chart tab in the right-hand
panel shows the same chart. Its scope line names the exact set</span></div>
<div class="help-row"><span class="help-key"><kbd>Alt</kbd>+<kbd>⇧</kbd>+<kbd>C</kbd> /
<kbd>Alt</kbd>+<kbd>⇧</kbd>+<kbd>T</kbd></span>
<span>Send the right-panel Chart / Transactions tab to the main
panel in full (Back returns); <kbd>Alt</kbd>+<kbd>⇧</kbd>+<kbd>F</kbd>
full-screens the active Chart/Transactions tab, Esc exits</span></div>
<div class="help-row"><span class="help-key"><kbd>Alt</kbd>+<kbd>,</kbd></span>
<span>Toggle Settings mode (gear right of the font −/+):
right panel shows only Settings — Appearance (theme,
background image) and General sub-tabs. Gear again (or
Alt+,) returns to the previous tab</span></div>
<div class="help-row"><span class="help-key"><kbd>Alt</kbd>+<kbd>|</kbd></span>
<span>Focus middle/main panel of the current view</span></div>
<div class="help-row"><span class="help-key"><kbd>Space</kbd></span>
<span>Toggle selection of the highlighted transaction (also
Rules rows and Import Include); Ctrl-click toggles, Shift-click
selects a range. Checkboxes appear on hover, when selected, or
while anything is selected</span></div></div>
<div class="help-section"><h4>Transaction Actions</h4>
<div class="help-row"><span class="help-key">Icons</span>
<span>Row actions are icons; hover/focus shows action + shortcut (Edit ✎ · Ask AI ✦ · Tag · Note · Delete)</span></div>
<div class="help-row"><span class="help-key"><kbd>Shift</kbd>+<kbd>E</kbd></span>
<span>Toggle Editing mode (same as Read-Only/Editing button). Selections stay selected across mode switches</span></div>
<div class="help-row"><span class="help-key"><kbd>E</kbd> /
<kbd>T</kbd> / <kbd>I</kbd> / <kbd>N</kbd></span>
<span>Edit / Tag / Ask AI (auto-assigns To at 60%+ confidence, 80%+ new account; below that only proposes) / Note (multiline personal note, stored as # NOTE: lines after the header; hover/focus/long-press shows it without the prefix; viewable in Read-Only, saving needs Editing). From accounts never get AI.
Edit is inline in the row — every field, Enter saves,
Esc reverts, no dialog. Account column shows the
destination account only; hover/focus shows From;
Editing mode shows From + To fields</span></div>
<div class="help-row"><span class="help-key"><kbd>C</kbd></span>
<span>Transactions: toggle Chart of the current filtered
set (selected subset when rows are selected). Categorize
dropdown: Account / Date / Description / Tag / Status /
Amount; pie/bar icon switches chart type; click a slice
or bar to drill in</span></div>
<div class="help-row"><span class="help-key"><kbd>Delete</kbd></span>
<span>Delete highlighted transaction — always prompted,
Cancel is the safe default, Esc cancels</span></div>
<div class="help-row"><span class="help-key"><kbd>Alt</kbd>+<kbd>⇧</kbd>+<kbd>Delete</kbd></span>
<span>Delete immediately with NO prompt (still undoable:
Undo last entry)</span></div></div>
<div class="help-section"><h4>Transactions — Vim Motions</h4>
<div class="help-row"><span class="help-key"><kbd>j</kbd>/<kbd>k</kbd> <kbd>↓</kbd>/<kbd>↑</kbd></span><span>Move row cursor — also in Editing mode and from From/To or inline-edit fields (blur commits From/To), unless an account autocomplete menu is open: then <kbd>↑</kbd>/<kbd>↓</kbd> navigate the menu</span></div>
<div class="help-row"><span class="help-key"><kbd>g</kbd><kbd>g</kbd> / <kbd>G</kbd></span><span>First / last transaction</span></div>
<div class="help-row"><span class="help-key"><kbd>Ctrl</kbd>+<kbd>d</kbd> / <kbd>Ctrl</kbd>+<kbd>u</kbd></span><span>Half-page down / up</span></div>
<div class="help-row"><span class="help-key"><kbd>h</kbd>/<kbd>l</kbd></span><span>Editing: focus From / To account field of the cursor row</span></div>
<div class="help-row"><span class="help-key"><kbd>i</kbd> / <kbd>Enter</kbd></span><span>Editing: focus To field (inline edit for split rows)</span></div>
<div class="help-row"><span class="help-key"><kbd>v</kbd>/<kbd>V</kbd></span><span>Visual select rows: <kbd>j</kbd>/<kbd>k</kbd>/<kbd>↑</kbd>/<kbd>↓</kbd> extend (checkboxes follow, so bulk/chart see them), <kbd>Space</kbd> toggles a row inside the range, <kbd>Esc</kbd> ends visual and returns to row navigation, selection kept. Header select-all checkbox (Transactions, Assign list, Rules, Import) toggles all <em>visible</em> rows only, tri-state dash = some selected; checkbox column is only as wide as the box</span></div>
<div class="help-row"><span class="help-key"><kbd>y</kbd></span><span>Yank description + account of selected (or cursor) rows to the clipboard</span></div>
<div class="help-row"><span class="help-key"><kbd>d</kbd></span><span>Delete selected (or cursor) transactions — always prompted, like <kbd>Delete</kbd></span></div>
<div class="help-row"><span class="help-key"><kbd>u</kbd></span><span>Editing: undo last entry. Read-Only: <kbd>u</kbd> still toggles Uncategorized only</span></div>
<div class="help-row"><span class="help-key"><kbd>Ctrl</kbd>+<kbd>Z</kbd> / <kbd>Ctrl</kbd>+<kbd>⇧</kbd>+<kbd>Z</kbd></span><span>Undo / redo transaction editing (account, inline edit, bulk edit, AI auto-assign, delete, tag, date/status/comment). Session-persistent: survives reloads and view switches; status-bar ↩/↪ buttons name the action; a new edit clears redo; status-bar messages report results with a subtle Undo after AI Auto-Assign</span></div>
<div class="help-row"><span class="help-key"><kbd>.</kbd></span><span>Editing: repeat the last To-account change (From/To edit, inline edit, or bulk apply) on the cursor row</span></div>
<div class="help-row"><span class="help-key"><kbd>B</kbd></span><span>Bulk Edit panel for selected rows (Space/<kbd>v</kbd> visual): date (fuzzy), From, To (+ AI Suggestion; ✦ AI Auto-Assign selected assigns each selected transaction individually, one Undo), status, tags add/remove/replace, comment append/replace/clear — amount and description never bulk-edit. <kbd>Enter</kbd> applies, <kbd>Esc</kbd> back to rows; updated rows flash in place, selection + Editing kept, one Undo restores the batch</span></div></div>
<div class="help-section"><h4>Views</h4>
<div class="help-row"><span class="help-key"><kbd>1</kbd>–<kbd>9</kbd>,
<kbd>0</kbd></span><span>Dashboards / Budget / Burn-down /
Transactions / Assign / Calendar / Workflows / Rules /
Import, then <kbd>0</kbd> Files (owner/editor only)</span></div>
<div class="help-row"><span class="help-key">Assign</span>
<span>Rapid assign queue (5; /accounts redirects to /assign):
just start typing — ASSIGN TO ACCOUNT clears and starts as
<kbd>expenses:</kbd> + typing (overwrite freely), fuzzy
autocomplete, <kbd>Enter</kbd> assigns selected/current,
<kbd>Esc</kbd> reverts field (Quick Tag too). Command keys:
<kbd>j</kbd>/<kbd>k</kbd> next/prev, <kbd>E</kbd> edit,
<kbd>T</kbd> quick-tag, <kbd>⇧I</kbd> Ask AI, <kbd>⇧N</kbd>
note, <kbd>s</kbd> skip, <kbd>u</kbd> undo, <kbd>B</kbd> bulk,
<kbd>Space</kbd>/<kbd>v</kbd> select</span></div>
<div class="help-row"><span class="help-key"><kbd>n</kbd></span><span>Quick Entry (not in Assign: n types)</span></div>
<div class="help-row"><span class="help-key"><kbd>?</kbd></span><span>Toggle this help</span></div></div>
<div class="help-section"><h4>Calendar &amp; Period</h4>
<div class="help-row"><span class="help-key"><kbd>h</kbd>/<kbd>l</kbd>
</span><span>Previous / next month</span></div>
<div class="help-row"><span class="help-key"><kbd>t</kbd></span>
<span>Go to today</span></div>
<div class="help-row"><span class="help-key"><kbd>Alt</kbd>+<kbd>T</kbd></span>
<span>Edit date range (or click / Tab to the range in the
period bar). Type a fuzzy range — <code>last month</code>,
<code>last two weeks</code>, <code>yesterday</code>,
<code>ytd</code>, <code>mtd</code>, <code>2026-01</code>,
<code>2026-01-01 to 2026-01-31</code>, <code>all</code> —
Enter applies, Esc cancels; an unreadable range keeps the
previous one and says why</span></div>
<div class="help-row"><span class="help-key"><kbd>⇧</kbd><kbd>←</kbd>
<kbd>→</kbd></span><span>Previous / next period</span></div>
<div class="help-row"><span class="help-key"><kbd>⇧</kbd><kbd>↑</kbd>
<kbd>↓</kbd></span><span>Zoom period out / in</span></div></div>
<button id="help-close" type="button">Close (Esc)</button>
</div></div>"""
from .rules_page import RULES_HELP_HTML as _RULES_HELP
HELP_HTML = HELP_HTML.replace(
    '<button id="help-close"', _RULES_HELP +
    '<button id="help-close"')


def entry_panel(data: dict) -> str:
    accounts = "".join(f'<option value="{esc(a)}">'
                       for a in data["accounts"])
    descs = data.get("entry_descriptions") or sorted(
        {t["description"] for t in data["all_transactions"]})
    desc_opts = "".join(f'<option value="{esc(d)}">' for d in descs)
    return f"""<aside id="entry-panel" aria-label="Quick Entry">
<div class="head"><h3>Quick Entry</h3>
<button id="entry-close" type="button" aria-label="Close">×</button>
</div>
<div class="receipt-drop">Drop receipt here or browse
<p class="not-migrated">Not yet migrated: receipt upload in web
(use <kbd>aledger receipt</kbd>).</p></div>
<form id="entry-form">
<label class="field"><span>Date</span>
<input id="entry-date" type="date"></label>
<label class="field"><span>Description</span>
<input id="entry-desc" type="text" list="entry-desc-list"
 autocomplete="off" required></label>
<datalist id="entry-desc-list">{desc_opts}</datalist>
<label class="field"><span>Amount</span>
<input id="entry-amount" type="text" inputmode="decimal"
 placeholder="0.00" required></label>
<label class="field"><span>Account</span>
<input id="entry-account" type="text" list="entry-account-list"
 autocomplete="off" required></label>
<datalist id="entry-account-list">{accounts}</datalist>
<div id="entry-cat-confidence"></div>
<label class="field"><span>From Account</span>
<input id="entry-from" type="text" list="entry-account-list"
 autocomplete="off" placeholder="assets:bank:checking"></label>
<label class="field"><span>Note / tag (optional)</span>
<input id="entry-note" type="text"></label>
<div id="entry-errors" class="amount-neg"></div>
<pre id="entry-preview"></pre>
<div class="toolbar">
<button class="btn-primary" type="submit">Save (Ctrl+Enter)</button>
<button id="entry-save-continue" type="button">
Save &amp; Continue</button></div></form></aside>"""


def account_sidebar(data: dict, active: str, nav, qs) -> str:
    """Accounts picker: listbox of account-prefix options.

    Selected = in the repeatable ?account= filter (exact entry;
    descendants are included by prefix). Highlighted = the
    keyboard cursor (accounts.js moves it, wrapping). Plain
    click (the href) selects only that account; All
    Transactions clears the selection. Both preserve search
    and the date range via qs()."""
    path = dict((k, p) for k, _l, p in nav)[active]
    filters = data.get("account_filters") or (
        [data["account_filter"]]
        if data.get("account_filter") else [])
    rows, highlighted = [], "acct-opt-all"
    for i, row in enumerate(data["account_rows"]):
        selected = row["name"] in filters
        if selected and highlighted == "acct-opt-all":
            highlighted = f"acct-opt-{i}"
        top = " top" if row["depth"] == 0 else ""
        toggle = "▾" if row["has_children"] else "·"
        href = f"{path}{qs(data, account=[row['name']])}"
        hl = " highlighted" if highlighted == f"acct-opt-{i}" \
            else ""
        rows.append(
            f'<a class="acct-row{top}'
            f'{" selected" if selected else ""}{hl}'
            f'{" dim" if row.get("dim") else ""}" '
            f'id="acct-opt-{i}" role="option" tabindex="-1" '
            f'aria-selected="{"true" if selected else "false"}" '
            f'data-account="{esc(row["name"])}" '
            f'data-amounts="{esc(row.get("amounts", ""))}" '
            f'style="padding-left:{6 + row["depth"] * 14}px" '
            f'href="{href}" title="{esc(row["name"])}">'
            f'<span class="toggle">{toggle}</span>'
            f'<span class="name">{esc(row["label"])}</span>'
            f'<span class="bal">{esc(row["balances"])}</span></a>')
    rows_html = "".join(rows)
    count = (f"{len(filters)} selected" if filters
             else "All Transactions")
    all_sel = " selected" if not filters else ""
    all_hl = " highlighted" if highlighted == "acct-opt-all" else ""
    return f"""<aside id="sidebar" aria-label="Accounts">
<div class="sidebar-header"><span>Accounts</span>
<span id="acct-selected-count" role="status">{esc(count)}</span>
<button class="drawer-close" type="button"
 aria-label="Close accounts panel">×</button>
<span class="sidebar-ctrl-icons">
<button id="btn-tree-lock" type="button"
 title="Lock/unlock account tree">🔒</button>
<button id="btn-expand-all" type="button"
 title="Expand all accounts">➕</button>
<button id="btn-collapse-one" type="button"
 title="Collapse one level">➖</button></span></div>
<div class="sidebar-search">
<input type="text" id="acct-search" placeholder="Filter accounts…"
 title="Fuzzy · \"exact phrase\" · /regex/ · -exclude · $balance"  role="combobox" aria-expanded="true" aria-controls="account-list"
 aria-activedescendant="{highlighted}" autocomplete="off"
 aria-label="Filter accounts"></div>
<div id="account-list" role="listbox" aria-multiselectable="true"
 aria-label="Accounts">
<a class="acct-row top{all_sel}{all_hl}" id="acct-opt-all"
 role="option" tabindex="-1"
 aria-selected="{'true' if not filters else 'false'}"
 data-account="" href="{path}{qs(data, account=[])}"
 title="Clear the account selection">
<span class="toggle">·</span><span class="name">All Transactions</span>
<span class="bal" id="acct-all-total"
 title="Filtered total (destination amounts)">{
 esc(data.get('acct_all_total') or data['txn_count'])}</span></a>
{rows_html or '<div class="empty">No accounts yet</div>'}
<div class="empty" id="acct-empty" hidden>
No accounts match the filter</div>
</div></aside>"""
