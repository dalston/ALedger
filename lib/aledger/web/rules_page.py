"""web.rules_page — Rules tab markup (fragment for #content).

Toolbar order is contractual, left to right: Search, rules-file
dropdown, Save (rendered hidden; rules.js shows it only while
dirty AND the shell is in Editing mode, never for viewers).
Secondary actions (Add rule, Select, Undo) follow, also
Editing-only: the Read-Only toggle makes Rules view-only
(selection/search still work), exactly like Transactions.
Rows are built by rules.js from GET /api/rules. Viewer
(can_write=False): no Save/Add/Select/Undo in the DOM.

Coordinator wiring (shell/handlers/views/static_routes):
  NAV += ("rules", "Rules", "/rules") after Workflows;
  PAGE_PATHS["/rules"] = "rules"; views.VIEWS += "rules";
  render_view: "rules" -> render_rules_content(can_write);
  footer "1-6 views" -> "1-7"; interact.js VIEWS += "/rules"
  and digit range 1-7 (shortcut 7);
  shell_panels HELP: insert RULES_HELP_HTML, views row 1-7;
  static whitelist += rules.css/rules.js; render_page includes
  RULES_CSS/RULES_JS only when active == "rules" (both files
  are inert elsewhere: JS exits without #rules-app);
  handlers: handle_rules in GET + POST before entry/import;
  PAGE_PATHS membership gives /rules the login-page treatment.
"""
from __future__ import annotations

__all__ = ["render_rules_content", "RULES_HELP_HTML",
           "RULES_CSS", "RULES_JS"]

RULES_CSS = "/static/rules.css"
RULES_JS = "/static/rules.js"

# Rows for the shell ? overlay (shell_panels.HELP_HTML).
RULES_HELP_HTML = """<div class="help-section"><h4>Rules</h4>
<div class="help-row"><span class="help-key"><kbd>7</kbd></span>
<span>Rules view</span></div>
<div class="help-row"><span class="help-key"><kbd>/</kbd></span>
<span>Search rules (pattern, account, comment)</span></div>
<div class="help-row"><span class="help-key"><kbd>↑</kbd>/
<kbd>↓</kbd></span><span>Move between rules</span></div>
<div class="help-row"><span class="help-key"><kbd>⇧</kbd>+
<kbd>↑</kbd>/<kbd>↓</kbd></span>
<span>Extend selection</span></div>
<div class="help-row"><span class="help-key">Ctrl/⌘-click</span>
<span>Toggle a rule in the selection; Shift-click selects a
range (bulk assign account needs Editing mode)</span></div>
<div class="help-row"><span class="help-key"><kbd>Enter</kbd>
</span><span>Editing mode: edit pattern, account, or comment
(click them too; ↑/↓ in row actions change priority — first
match wins); Enter commits, Esc cancels. Read-Only mode is
view-only. ↗ beside an account opens its Transactions for the
current range. Matches is derived from the journal</span></div>
<div class="help-row"><span class="help-key"><kbd>PgUp</kbd>/
<kbd>PgDn</kbd> · <kbd>gg</kbd>/<kbd>G</kbd> ·
<kbd>Ctrl</kbd>+<kbd>D</kbd>/<kbd>U</kbd></span>
<span>Page / top / bottom / half-page between rules
(not while typing in a field)</span></div>
<div class="help-row"><span class="help-key">Select rules</span>
<span>Related transactions (union of pattern matches, current
range) show live in the right-panel Transactions tab</span></div>
<div class="help-row"><span class="help-key">✦ Ask AI</span>
<span>Analyze uncategorized transactions for suggested new
rules or additions to existing rules; accept into unsaved
state, Save diff writes</span></div>
<div class="help-row"><span class="help-key"><kbd>Ctrl</kbd>+
<kbd>S</kbd></span><span>Preview changes and save</span></div>
<div class="help-row"><span class="help-key"><kbd>Delete</kbd>
</span><span>Delete selected rule(s)</span></div>
<div class="help-row"><span class="help-key"><kbd>Esc</kbd></span>
<span>Cancel edit / clear selection</span></div></div>"""


def render_rules_content(can_write: bool = False) -> str:
    """Rules editor fragment. rules.js fills #rules-list and the
    file dropdown; everything interactive carries a stable id."""
    write = "1" if can_write else "0"
    save = ('<button id="rules-save" class="btn-primary" '
            'type="button" hidden title="Preview and save '
            '(Ctrl+S)">Save</button>') if can_write else ""
    actions = (
        '<button id="rules-add" type="button" hidden '
        'title="Add a rule (Editing mode)">+ Rule</button>'
        '<button id="rules-select-mode" type="button" hidden '
        'aria-pressed="false" title="Select multiple rules">'
        'Select</button>'         '<button id="rules-undo" type="button" hidden '
        'title="Restore the backup from before the last save">'
        'Undo save</button>'
        '<button id="rules-ai" type="button" hidden '
        'title="Ask AI: analyze uncategorized transactions '
        'for suggested rules (proposals only; Save writes)">'
        '✦ Ask AI</button>') if can_write else ""
    bulk = (
        '<div id="rules-bulk" class="rules-bulk" hidden>'
        '<span id="rules-bulk-count" role="status"></span>'
        '<span class="rules-ac-wrap">'
        '<input id="rules-bulk-account" type="text" '
        'placeholder="Account for selected" autocomplete="off" '
        'aria-label="Account for selected rules">'
        '<span class="rules-ac" id="rules-bulk-ac" hidden>'
        '</span></span>'
        '<button id="rules-bulk-apply" type="button">Apply'
        '</button>'
        '<button id="rules-bulk-ai" type="button" '
        'aria-label="AI Suggestion for selected rules, determined individually per rule (I)">'
        '</button>'
        '<button id="rules-bulk-clear" type="button">Clear'
        '</button>'
        '<span id="rules-bulk-proposal" class="rules-proposal">'
        '</span></div>') if can_write else ""
    return f"""<section id="rules-app" data-can-write="{write}"
 aria-label="Rules editor">
<div class="floating-stack rules-stack">
<div class="rules-toolbar" role="toolbar" aria-label="Rules">
<input id="rules-search" type="search" placeholder="Search rules…"
 title="Fuzzy · &quot;exact phrase&quot; · /regex/ · -exclude · $matches"
 aria-label="Search rules by pattern, account, or comment"
 autocomplete="off">
<select id="rules-file" aria-label="Rules file"></select>
{save}{actions}
<span id="rules-status" class="rules-status" role="status"
 aria-live="polite"></span>
</div>
<div id="rules-banner" class="rules-banner" role="alert" hidden>
</div>
{bulk}
<div id="rules-ai-panel" class="rules-ai-panel" hidden></div></div>
<div class="rules-head"><span class="rules-check-col"><input type="checkbox" class="select-all-check" id="rules-select-all" aria-label="Select all visible rules" title="Select all visible rules"></span>
<span>Pattern</span><span>Account</span><span title="Derived from the journal; not editable">Matches</span>
<span></span></div>
<div id="rules-list" role="listbox" aria-multiselectable="true"
 aria-label="Rules"></div>
<p id="rules-empty" class="empty" hidden></p>
<p class="rules-foot" id="rules-foot"></p>
<div id="rules-diff" class="rules-diff" role="dialog"
 aria-modal="true" aria-labelledby="rules-diff-title" hidden>
<div class="rules-diff-box">
<h3 id="rules-diff-title">Save changes?</h3>
<div id="rules-diff-body"></div>
<div class="rules-diff-actions">
<button id="rules-diff-cancel" type="button">Cancel</button>
<button id="rules-diff-confirm" class="btn-primary"
 type="button">Save</button>
</div></div></div>
<noscript><p class="empty">The rules editor needs JavaScript;
rules files stay plain text under the organization rules/
directory.</p></noscript>
</section>"""
