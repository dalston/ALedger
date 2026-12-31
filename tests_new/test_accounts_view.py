"""test_accounts_view — Assign rapid-assign view (5),
Agent chat UI, shared AI-suggest sparkle.

String/DOM contracts on shipped files + server render of
web.assign_view with synthetic data. Route /assign (/accounts redirects),
view-registry and static-whitelist wiring are the
coordinator's; these tests pin what that wiring must
serve (assign.js/css, agent-chat.js, ai-suggest.js).
"""
import shutil
import subprocess
from pathlib import Path

from aledger.web.assign_view import render_assign_content
from aledger.web.nav import NAV, NAV_GLYPHS, nav_html
from aledger.web.shell_panels import HELP_HTML

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "lib" / "aledger" / "web"
STATIC = WEB / "static"


def _read(path):
    return path.read_text(encoding="utf-8")


def _data(**over):
    data = {
        "organization": "org1", "period": "month", "search": "",
        "accounts": ["expenses:food:cafe",
                     "assets:bank:checking"],
        "assign_queue": [{
            "index": 3, "date": "2026-01-02",
            "description": "CAFE <b>ONE</b>", "amount": "$5.00",
            "from_account": "assets:bank:checking",
            "account": "expenses:uncategorized",
            "tags": ["tmp-trip"],
            "suggestion": {"suggestion": "expenses:food:cafe",
                           "confidence": 0.82, "source": "rules",
                           "rationale": "seen before"}}],
        "assign_total": 4,
        "assign_tag_counts": {"tmp-trip": 2, "work": 1},
        "quick_tags": ["tmp-trip"],
    }
    data.update(over)
    return data


# ---- 1. Nav + shortcut contract ---------------------------

def test_nav_order_assign_after_transactions():
    keys = [k for k, _label, _path in NAV]
    assert keys == ["dashboards", "budget", "burndown",
                    "transactions", "assign", "calendar",
                    "workflows", "rules", "import", "files"]
    assert ("assign", "Assign", "/assign") in NAV
    assert NAV_GLYPHS["assign"] == "\uf14a"


def test_viewer_exclusion_by_key_not_slice():
    src = _read(WEB / "nav.py")
    assert "NAV[:-1]" not in src
    viewer = nav_html("assign", "", can_write=False)
    assert 'data-view="files"' not in viewer
    assert 'data-view="assign"' in viewer
    writer = nav_html("files", "", can_write=True)
    assert 'data-view="files"' in writer


def test_digit_shortcuts_1_to_9_then_0_files():
    js = _read(STATIC / "interact.js")
    assert '"/assign", "/calendar", "/workflows", "/rules",' in js
    assert '"/import", "/files"]' in js
    assert 'ev.key >= "0" && ev.key <= "9"' in js
    assert 'ev.key === "0" ? 9' in js
    # Rules=8, Import=9 fall out of VIEWS order (index+1).
    views = ["/", "/budget", "/burndown", "/transactions",
             "/assign", "/calendar", "/workflows", "/rules",
             "/import", "/files"]
    assert views[7] == "/rules" and views[8] == "/import"
    shell = _read(WEB / "shell.py")
    assert "<kbd>0</kbd> Files" in shell
    assert "Assign / Calendar / Workflows / Rules" in HELP_HTML
    assert "<kbd>0</kbd> Files (owner/editor only)" in HELP_HTML


# ---- 2. Assign view markup --------------------------------

def test_assign_view_list_progress_filters_quicktag():
    html = render_assign_content(_data(), can_write=True)
    for needle in ('class="assign-list-wrap"',
                   "CAFE &lt;b&gt;ONE&lt;/b&gt;",
                   "$5.00", "assets:bank:checking",
                   "Suggested: expenses:food:cafe", "82%",
                   "seen before", 'id="assign-account"',
                   'list="assign-account-list"',
                   'id="assign-accept"', 'id="assign-ai"',
                   'id="assign-skip"', 'id="assign-undo"',
                   "1 of 4", "remaining",
                   "Uncategorized", ">All</a>", "tmp-trip (2)",
                   "work (1)", 'id="search-box"',
                   'id="assign-quick-chips"',
                   'data-quick-tag="tmp-trip"',
                   'id="assign-tag-input"',
                   'id="assign-select-tagged"',
                   'id="assign-learn"', 'class="assign-row cursor"',
                   'data-tags="tmp-trip"'):
        assert needle in html, needle
    assert "<b>ONE</b>" not in html
    assert "\\u003cb\\u003e" in html  # JSON payload escaped


def test_assign_view_shortcuts_help_and_top_bar():
    html = render_assign_content(_data(), can_write=True)
    for needle in ("<kbd>j</kbd>/<kbd>k</kbd>", "<kbd>Enter</kbd> assign selected/current",
                   "<kbd>E</kbd>/<kbd>B</kbd> edit account", "<kbd>T</kbd> quick-tag",
                   "<kbd>⇧I</kbd> Ask AI", "<kbd>s</kbd> skip",
                   "<kbd>u</kbd> undo",                    "<kbd>Space</kbd>/<kbd>v</kbd>",
                   'class="floating-stack assign-stack"',
                   'class="assign-bar"',
                   'id="assign-accept"', 'id="assign-skip"',
                   'id="assign-tag-apply"'):
        assert needle in html, needle


def test_assign_view_viewer_readonly_and_empty_queue():
    html = render_assign_content(_data(), can_write=False)
    assert "Read-only: viewer role" in html
    assert 'id="assign-accept" class="btn-primary" type="button" disabled' in html
    empty = render_assign_content(
        _data(assign_queue=[], assign_total=0), can_write=True)
    assert "Queue clear" in empty and "0 of 0" in empty


def test_assign_js_contract():
    js = _read(STATIC / "assign.js")
    for needle in ('"/api/assign"', '"/api/assign/tag"',
                   '"/api/entry/undo"', "hlAiAssign.run(indexes",
                   "learn_rule", "aledger-quick-tags:",
                   "localStorage", "visual", "selectTagged",
                   "Remove temp tag", 'mode: "remove"',
                   "isClearFilters", "aledger-assign-proposal",
                   "textContent"):
        assert needle in js, needle
    assert "innerHTML" not in js


def test_assign_css_contract():
    css = _read(STATIC / "assign.css")
    assert "min-height:48px" in css
    assert "@media (max-width:720px)" in css
    assert ".assign-list-wrap{width:100%" in css  # full-width list
    # Dec 29: no thumb bar; actions float in the top bar
    assert "thumbbar" not in css
    assert ".assign-bar{" in css
    assert "min-height:48px" in css  # phone bar actions
    assert "orientation:landscape" in css
    assert "overflow-x:hidden" in css
    assert "border:" not in css.replace("border-radius", "")
    assert "var(--bg-surface)" in css and "var(--accent)" in css


# ---- 3. Agent chat -----------------------------------------

def test_agent_markup_and_js_contract():
    shell = _read(WEB / "shell.py")
    for needle in ('id="agent-messages"', 'id="agent-input"',
                   'id="agent-submit"', 'id="agent-clear"',
                   'id="agent-cancel"', "data-agent-prompt",
                   "Aggregate context only",
                   "Shift+Enter newline",
                   "/static/agent-chat.js", "/static/assign.js",
                   "/static/ai-suggest.js", "/static/assign.css"):
        assert needle in shell, needle
    js = _read(STATIC / "agent-chat.js")
    for needle in ('"/api/agent"', "history", "sessionStorage",
                   "aledger-agent-history:", "hlAiActivity.api",
                   "hlAiActivity.cancelAll", "Copy answer",
                   "agent-proposal", "Dismiss",
                   "aledger-assign-proposal",
                   "never applies", "err.code", "err.hint",
                   "ev.shiftKey"):
        assert needle in js, needle
    # Use never posts an assign/rule write.
    assert '"/api/assign"' not in js
    assert "innerHTML" not in js
    interact = _read(STATIC / "interact.js")
    assert '"/api/agent"' not in interact  # old weak JS removed


# ---- 4. AI suggest everywhere ------------------------------

def test_ai_suggest_coverage_selectors():
    js = _read(STATIC / "ai-suggest.js")
    # To-only: From accounts never get AI (Dec 22).
    for needle in ('"#entry-account"', '"#entry-account"',
                   '"/api/ai/suggest"', "MutationObserver",
                   "data-description", "#entry-desc",
                   "expenses|income", "cache",
                   "ev.altKey", "Use", "Dismiss"):
        assert needle in js, needle
    assert "innerHTML" not in js


def test_new_js_syntax():
    node = shutil.which("node")
    if not node:
        return
    for name in ("assign.js", "agent-chat.js", "ai-suggest.js",
                 "interact.js"):
        subprocess.run([node, "--check", str(STATIC / name)],
                       check=True, capture_output=True, text=True)


def test_rapid_assign_item_shape_accepted():
    # services.rapid_assign.build_queue / quick_tags shapes.
    html = render_assign_content(_data(
        assign_queue=[{"index": 1, "date": "2026-01-02",
                       "description": "CAFE", "amount": "5.00",
                       "commodity": "USD",
                       "from_account": "assets:bank:checking",
                       "to_account": "expenses:uncategorized",
                       "suggestion": "expenses:food:cafe",
                       "source": "learned", "confidence": 0.9,
                       "tags": ["tmp-trip"]}],
        assign_tag_counts=[("tmp-trip", 2)],
        quick_tags=[("tmp-trip", 2), ("work", 1)]),
        can_write=True)
    assert "5.00 USD" in html
    assert "Suggested: expenses:food:cafe" in html
    assert "learned" in html and "90%" in html
    assert 'data-quick-tag="work"' in html


def test_assign_route_wiring():
    """Coordinator wiring: /assign page, view registry,
    static whitelist, assign APIs in handlers."""
    from aledger.web.parity_routes import PAGE_PATHS
    from aledger.web.static_routes import STATIC_FILES
    from aledger.web.views import VIEWS, _RENDERERS, _TITLES
    assert PAGE_PATHS["/assign"] == "assign"
    assert "/accounts" not in PAGE_PATHS
    assert VIEWS.index("assign") == VIEWS.index("transactions") + 1
    assert "assign" in _RENDERERS and _TITLES["assign"] == "Assign"
    for name in ("assign.js", "assign.css", "agent-chat.js",
                 "ai-suggest.js"):
        assert f"/static/{name}" in STATIC_FILES
    handlers = _read(WEB / "handlers.py")
    assert "handle_assign" in handlers
    routes = _read(WEB / "assign_routes.py")
    assert '"/api/assign"' in routes and '"/api/assign/tag"' in routes
    assert '"write"' in routes  # viewer read-only server-side
