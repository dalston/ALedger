"""test_floating_bars — Dec 29 streamline slice.

Search floats (sticky, minimal) at the top of every view
that has search; Assign consolidates account/quick-tag/
actions into ONE bar under its search row inside the same
floating stack; no duplicated fields/sections remain.
"""
import os
import pathlib
import threading
import urllib.request
from http.server import ThreadingHTTPServer

from aledger.auth import ACL
from aledger.core.paths import journal_file
from aledger.org import create_organization
from aledger.web import make_handler
from aledger.web.assign_view import render_assign_content

STATIC = (pathlib.Path(__file__).parent.parent
          / "lib/aledger/web/static")
ORG = "organization-1"
TOKEN = "test-token"
_JOURNAL = (
    "2026-01-02 WALMART SUPERCENTER\n"
    "    assets:bank:checking         $-367.32\n"
    "    expenses:uncategorized       $367.32\n"
    "2026-01-15 ACME PAYROLL\n"
    "    assets:bank:checking         $2500.00\n"
    "    income:salary               $-2500.00\n")


def _serve(tmp_path):
    os.environ["ALEDGER_DATA"] = str(tmp_path)
    create_organization(None, ORG, name="Household One")
    journal_file(ORG).write_text(_JOURNAL)
    acl = ACL()
    acl.grant("local", ORG, "owner")
    srv = ThreadingHTTPServer(
        ("127.0.0.1", 0), make_handler(acl, TOKEN, True))
    threading.Thread(target=srv.serve_forever,
                     daemon=True).start()
    return srv


def _get(srv, path):
    req = urllib.request.Request(
        f"http://127.0.0.1:{srv.server_address[1]}{path}")
    req.add_header("Authorization", f"Bearer {TOKEN}")
    req.add_header("X-User", "local")
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.status, r.read().decode()


def test_search_floats_on_every_search_view(tmp_path):
    srv = _serve(tmp_path)
    try:
        for path in ("/", "/budget", "/burndown",
                     "/transactions", "/calendar",
                     "/workflows"):
            status, html = _get(srv, path)
            assert status == 200, path
            assert 'class="floating-stack search-stack"' in html, path
            assert html.count('id="search-box"') == 1, path
            # Stack precedes view content (top of #content).
            assert (html.index("floating-stack")
                    < html.index('id="content"') + 2000), path
        status, html = _get(srv, "/rules")
        assert status == 200
        assert 'class="floating-stack rules-stack"' in html
        assert 'id="rules-search"' in html
        assert 'id="rules-bulk"' in html  # floats with search
        # Import has no search: no useless floating search bar.
        status, html = _get(srv, "/import")
        assert status == 200
        assert "floating-stack" not in html
        status, _ = _get(srv, "/api/health")
        assert status == 200
    finally:
        srv.shutdown()


def _assign_html():
    return render_assign_content({
        "organization": ORG, "period": "month", "search": "",
        "accounts": ["expenses:food:grocery"],
        "assign_queue": [{
            "index": 0, "date": "2026-01-02",
            "description": "WALMART", "amount": "$367.32",
            "from_account": "assets:bank:checking",
            "account": "expenses:uncategorized", "tags": [],
            "suggestion": "expenses:food:grocery",
            "source": "rules", "confidence": 0.9}],
        "assign_total": 1}, can_write=True)


def test_assign_one_top_bar_no_duplicates():
    html = _assign_html()
    # Search row first, assignment bar directly under it,
    # both inside the one floating stack, before the list.
    assert (html.index('class="floating-stack assign-stack"')
            < html.index('id="search-box"')
            < html.index('class="assign-bar"')
            < html.index('class="assign-list-wrap"'))
    for single in ('id="assign-account"', 'id="assign-accept"',
                   'id="assign-ai"', 'id="assign-skip"',
                   'id="assign-undo"', 'id="assign-note"',
                   'id="assign-tag-input"',
                   'id="assign-tag-apply"',
                   'id="assign-selected-count"',
                   'id="assign-progress"', 'id="search-box"'):
        assert html.count(single) == 1, single
    # Removed scattered/duplicated sections.
    for gone in ("assign-thumb", "assign-bulk-account",
                 "assign-bulk-apply", "assign-quicktag",
                 'class="assign-bulk"'):
        assert gone not in html, gone
    # Duplicate selected-transaction card is gone entirely;
    # the list is the only transaction section.
    for gone in ('id="assign-card"', "assign-layout",
                 "assign-queue", 'id="assign-mode"'):
        assert gone not in html, gone
    assert "ASSIGN TO ACCOUNT" in html  # Account, not Category
    assert "CATEGORY" not in html.upper().replace(
        "UNCATEGORIZED", "")


def test_floating_stack_css_contract():
    comp = (STATIC / "components.css").read_text()
    assert ".floating-stack{position:sticky;top:0;z-index:60" in comp
    assert "box-shadow:var(--shadow)" in comp
    # Compact search row (minimal space).
    assert ".global-search-bar input{flex:1 1 160px" in comp
    assert "min-height:36px" in comp
    layout = (STATIC / "layout.css").read_text()
    # Period bar stays pinned above the stack (grid row).
    assert ".time-period-bar,#time-period-bar{position:sticky" in layout
    assign = (STATIC / "assign.css").read_text()
    assert ".assign-bar{" in assign
    assert "@media (max-width:720px)" in assign
    assert "min-height:48px" in assign  # phone bar actions
    assert "orientation:landscape" in assign
    assert "border:" not in assign.replace("border-radius", "")
    resp = (STATIC / "responsive.css").read_text()
    assert ".floating-stack{padding:5px 6px" in resp
    assert ".floating-stack," in resp  # hidden in print
    rules = (STATIC / "rules.css").read_text()
    assert ".rules-bulk{display:flex" in rules
    assert "position:sticky" not in rules.split(
        ".rules-bulk{")[1].split("}")[0]


def test_assign_interactions_still_wired():
    js = (STATIC / "assign.js").read_text()
    for needle in ("startTyping", '"expenses:" + ch',
                   'k === "I" && ev.shiftKey', "revertField",
                   "aiSuggest", "accept()", "applyTag",
                   "Remove temp tag", "Assign \" + nsel",
                   '$("assign-account").focus()'):
        assert needle in js, needle
    assert "assign-bulk-account" not in js
    assert "assign-thumb" not in js
    search = (STATIC / "search.js").read_text()
    # Swap preserves the whole floating stack (focus/caret);
    # Assign search submits instead of orphaning assign.js.
    assert 'closest(".floating-stack")' in search
    assert 'dataset.view === "assign"' in search
