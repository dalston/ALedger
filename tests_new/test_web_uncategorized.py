"""test_web_uncategorized — Transactions Uncategorized-only
toggle button + inline manual categorization + Import
discoverability. Synthetic journal only.

Covers: the one uncategorized definition (is/ends
:uncategorized), filter composition (period/accounts/search),
count badge semantics, pagination, button placement right of
Read-Only with font -/+ after it (writer + viewer, default
off, Transactions only), filter pill / reset / page_qs
preservation, empty states, and POST
/api/transactions/categorize (ACL, learn only on explicit
true, stale-index 409, archived 409, backup + re-parse).
JS behaviour (u shortcut, Alt+Shift+A intercept, editor, queue
flow) is asserted on the shipped static file text; the file
needs a static_routes whitelist entry (coordinator).
"""
import json
import os
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from aledger.auth import ACL
from aledger.core.paths import journal_file, organization_root
from aledger.org import archive_organization, create_organization
from aledger.web import make_handler
from aledger.web.account_filter import (is_uncategorized_account,
                                        parse_uncategorized)
from aledger.web.parity_data import build_page_data
from aledger.web.shell import page_qs
from aledger.web.views import render_view

ORG = "organization-1"
TOKEN = "test-token-uncat"
_JOURNAL = (
    "2026-01-02 WALMART SUPERCENTER\n"
    "    assets:bank:checking         $-10.00\n"
    "    expenses:uncategorized       $10.00\n"
    "2026-01-03 ACME PAYROLL\n"
    "    assets:bank:checking         $100.00\n"
    "    income:uncategorized         $-100.00\n"
    "2026-01-04 CAFE\n"
    "    assets:bank:checking         $-5.00\n"
    "    expenses:food:cafe           $5.00\n"
    "2026-02-01 MYSTERY SHOP\n"
    "    assets:bank:checking         $-7.00\n"
    "    uncategorized                $7.00\n")


def _org(tmp_path, journal=_JOURNAL):
    os.environ["ALEDGER_DATA"] = str(tmp_path)
    create_organization(None, ORG, name="Household One")
    journal_file(ORG).write_text(journal)
    return ORG


def _serve(tmp_path, journal=_JOURNAL):
    _org(tmp_path, journal)
    acl = ACL()
    acl.grant("local", ORG, "owner")
    acl.grant("editor", ORG, "editor")
    acl.grant("viewer", ORG, "viewer")
    srv = ThreadingHTTPServer(
        ("127.0.0.1", 0), make_handler(acl, TOKEN, True))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def _req(srv, method, path, body=None, user="local", token=TOKEN):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        f"http://127.0.0.1:{srv.server_address[1]}{path}",
        data=data, method=method)
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    if user:
        req.add_header("X-User", user)
    if data:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def test_uncategorized_definition_is_single_and_broad():
    for acct in ("uncategorized", "expenses:uncategorized",
                 "income:uncategorized", "a:b:uncategorized",
                 "Expenses:Uncategorized"):
        assert is_uncategorized_account(acct), acct
    for acct in ("expenses:food", "expenses:uncategorized:x",
                 "uncategorized2", "", "assets:bank:checking"):
        assert not is_uncategorized_account(acct), acct
    assert parse_uncategorized("1") and parse_uncategorized("true")
    assert not parse_uncategorized("0")
    assert not parse_uncategorized(None)
    assert not parse_uncategorized("banana")


def test_filter_composes_period_accounts_search(tmp_path):
    _org(tmp_path)
    all_data = build_page_data(ORG, {"period": "all"})
    assert all_data["txn_total"] == 4
    assert all_data["uncategorized_count"] == 3
    assert all_data["uncategorized_only"] is False
    only = build_page_data(ORG, {"period": "all",
                                 "uncategorized": "1"})
    assert only["txn_total"] == 3
    assert only["uncategorized_count"] == 3
    assert {t["description"] for t in only["page_transactions"]} == {
        "WALMART SUPERCENTER", "ACME PAYROLL", "MYSTERY SHOP"}
    # Period narrows both list and badge count.
    month = build_page_data(ORG, {"period": "month",
                                  "uncategorized": "1"})
    assert month["txn_total"] == month["uncategorized_count"] == 1
    # Search and account prefixes intersect.
    found = build_page_data(ORG, {"period": "all",
                                  "uncategorized": "1",
                                  "search": "walmart"})
    assert found["txn_total"] == found["uncategorized_count"] == 1
    exp = build_page_data(ORG, {"period": "all",
                                "uncategorized": "1",
                                "account": ["expenses"]})
    assert exp["txn_total"] == 1
    assert exp["page_transactions"][0]["description"].startswith(
        "WALMART")
    # Inline target: single non-bank counter.
    row = exp["page_transactions"][0]
    assert row["uncategorized"] is True
    assert row["categorize_account"] == "expenses:uncategorized"


def test_pagination_with_uncategorized(tmp_path):
    rows = "".join(
        f"2026-01-{(i % 28) + 1:02d} SHOP {i}\n"
        "    assets:bank:checking  $-1.00\n"
        "    expenses:uncategorized  $1.00\n" for i in range(105))
    _org(tmp_path, rows)
    page1 = build_page_data(ORG, {"period": "all",
                                  "uncategorized": "1"})
    assert (page1["txn_total"], page1["pages"]) == (105, 2)
    assert len(page1["page_transactions"]) == 100
    page2 = build_page_data(ORG, {"period": "all",
                                  "uncategorized": "1",
                                  "page": "2"})
    assert len(page2["page_transactions"]) == 5
    html = render_view(page2, "transactions", True)
    assert 'data-total="105"' in html
    assert "105 uncategorized transactions" in html
    assert "uncategorized=1" in html  # prev link keeps filter


def test_toggle_button_placement_and_states(tmp_path):
    _org(tmp_path)
    off = render_view(build_page_data(ORG, {"period": "all"}),
                      "transactions", True)
    # Immediately right of Read-Only, font controls after it.
    assert ('Read-Only</button><button class="uncat-toggle" '
            'id="uncategorized-toggle"') in off
    assert 'aria-pressed="false"' in off  # default off
    assert 'data-count="3">3</span></button>' \
        '<span class="font-controls"' in off
    assert 'type="checkbox" id="uncategorized' not in off
    on = render_view(build_page_data(
        ORG, {"period": "all", "uncategorized": "1"}),
        "transactions", True)
    assert 'aria-pressed="true"' in on
    # Viewer: badge Read-Only, toggle still usable, no editor.
    viewer = render_view(build_page_data(ORG, {"period": "all"}),
                         "transactions", False)
    assert ('title="Viewer role">Read-Only</span>'
            '<button class="uncat-toggle"') in viewer
    assert "uncat-cat-btn" not in viewer
    assert "uncat-cat-btn" in off  # writer inline button
    # Transactions only; other views keep font right of Read-Only.
    dash = render_view(build_page_data(ORG, {"period": "all"}),
                       "dashboards", True)
    assert "uncategorized-toggle" not in dash
    assert 'Read-Only</button><span class="font-controls"' in dash
    # Shortcut help + footer (Transactions).
    assert "<kbd>u</kbd> uncategorized only" in off
    assert "<kbd>u</kbd>" in off and "Uncategorized only" in off
    assert "/static/uncategorized.js" in off


def test_pill_reset_and_qs_preservation(tmp_path):
    _org(tmp_path)
    data = build_page_data(ORG, {"period": "all",
                                 "uncategorized": "1",
                                 "search": "shop"})
    html = render_view(data, "transactions", True)
    assert 'filter-pill uncat-pill">Uncategorized only' in html
    # Pill x and reset (Alt+Shift+A target) drop uncategorized, keep date.
    assert "uncategorized=1" not in html.split(
        "uncat-pill")[1].split("</span>")[0]
    assert 'name="uncategorized" value="1"' in html  # search form
    qs = page_qs(data)
    assert "uncategorized=1" in qs and "search=shop" in qs
    cleared = page_qs(data, uncategorized="", account=[],
                      search="", sort="")
    assert "uncategorized" not in cleared
    assert "period=all" in cleared  # date/period kept
    # Nav to another view preserves the filter.
    assert 'href="/budget?' in html
    assert "uncategorized=1" in html.split('href="/budget?')[1] \
        .split('"')[0]


def test_import_button_and_empty_states(tmp_path):
    _org(tmp_path)
    html = render_view(build_page_data(ORG, {"period": "all"}),
                       "transactions", True)
    toolbar = html.split('<div class="toolbar">')[1]
    assert 'class="import-btn"' in toolbar
    assert "Import CSV" in toolbar and 'href="/import?' in toolbar
    # Empty journal teaches import-or-add-entry.
    _org(tmp_path / "empty", journal="")
    empty = render_view(build_page_data(ORG, {"period": "all"}),
                        "transactions", True)
    assert "No transactions yet." in empty
    assert "Import a CSV from your bank" in empty
    assert "data-open-entry" in empty and "+ Entry" in empty
    # Uncategorized queue clear: turn-off + import actions.
    _org(tmp_path / "clear",
         "2026-01-04 CAFE\n    assets:bank:checking  $-5.00\n"
         "    expenses:food:cafe  $5.00\n")
    clear = render_view(build_page_data(
        ORG, {"period": "all", "uncategorized": "1"}),
        "transactions", True)
    assert "No uncategorized transactions" in clear
    assert "Turn off Uncategorized only" in clear
    assert "Import CSV" in clear
    assert 'data-count="0"' in clear


def test_categorize_route_write_learn_and_acl(tmp_path):
    srv = _serve(tmp_path)
    try:
        # Viewer cannot edit; unauthenticated gets 401.
        code, _ = _req(srv, "POST", "/api/transactions/categorize",
                       {"organization": ORG, "index": 1,
                        "account": "expenses:food:grocery"},
                       user="viewer")
        assert code == 403
        code, _ = _req(srv, "POST", "/api/transactions/categorize",
                       {"organization": ORG, "index": 1,
                        "account": "expenses:food:grocery"},
                       token=None)
        assert code == 401
        # Validation: uncategorized target, unknown field, stale.
        for body, want in (
                ({"organization": ORG, "index": 1,
                  "account": "expenses:uncategorized"}, 400),
                ({"organization": ORG, "index": 1,
                  "account": "expenses:food", "bogus": 1}, 400),
                ({"organization": ORG, "index": 99,
                  "account": "expenses:food"}, 404),
                ({"organization": ORG, "index": 1,
                  "account": "expenses:food:grocery",
                  "expected_account": "expenses:other"}, 409)):
            code, raw = _req(srv, "POST",
                             "/api/transactions/categorize", body)
            assert code == want, (body, raw)
            assert b"WALMART" not in raw  # no journal data leaked
        # Editor categorizes; no learn without explicit true.
        code, raw = _req(srv, "POST", "/api/transactions/categorize",
                         {"organization": ORG, "index": 1,
                          "account": "expenses:food:grocery",
                          "expected_account":
                          "expenses:uncategorized"},
                         user="editor")
        assert code == 200, raw
        payload = json.loads(raw)
        assert payload["changed"] is True
        assert payload["rule_saved"] is False
        journal = journal_file(ORG).read_text()
        assert "expenses:food:grocery" in journal
        learned = organization_root(ORG) / "rules" / "learned.rules"
        assert not learned.is_file()
        backups = list(journal_file(ORG).parent.glob(
            "main.journal.bak-*"))
        assert backups, "backup written before rewrite"
        # Explicit learn_rule=true saves a rule (new category ok).
        code, raw = _req(srv, "POST", "/api/transactions/categorize",
                         {"organization": ORG, "index": 4,
                          "account": "expenses:shopping:mystery",
                          "learn_rule": True})
        assert code == 200, raw
        assert json.loads(raw)["rule_saved"] is True
        assert "expenses:shopping:mystery" in learned.read_text()
        # Queue shrank server-side.
        data = build_page_data(ORG, {"period": "all",
                                     "uncategorized": "1"})
        assert data["txn_total"] == 1  # income:uncategorized left
    finally:
        srv.shutdown()


def test_categorize_split_and_archived(tmp_path):
    split = ("2026-01-02 SPLIT SHOP\n"
             "    assets:bank:checking  $-10.00\n"
             "    expenses:uncategorized  $6.00\n"
             "    expenses:food:cafe  $4.00\n")
    srv = _serve(tmp_path, split)
    try:
        # Filter shows it, but no inline button (split counter).
        data = build_page_data(ORG, {"period": "all",
                                     "uncategorized": "1"})
        assert data["txn_total"] == 1
        assert data["page_transactions"][0][
            "categorize_account"] == ""
        html = render_view(data, "transactions", True)
        assert "uncat-cat-btn" not in html
        code, _ = _req(srv, "POST", "/api/transactions/categorize",
                       {"organization": ORG, "index": 1,
                        "account": "expenses:food:grocery"})
        assert code == 400
        archive_organization(None, ORG)
        code, _ = _req(srv, "POST", "/api/transactions/categorize",
                       {"organization": ORG, "index": 1,
                        "account": "expenses:food:grocery"})
        assert code == 409
    finally:
        srv.shutdown()


def test_uncategorized_js_contract():
    js = (Path(__file__).parent.parent / "lib" / "aledger" /
          "web" / "static" / "uncategorized.js").read_text()
    assert len(js.splitlines()) <= 300
    for marker in ('"u"', "uncategorized-toggle",
                   "Alt+Shift+A", "isClearFilters", "uncat-cat-btn",
                   "/api/transactions/categorize",
                   "/api/ai/suggest", "AI Suggestion",
                   "Learn rule for this description",
                   "learn_rule: learn.checked",
                   "expected_account: current",
                   "new category", "Escape", "Enter saves",
                   "queueNext", "data-open-entry"):
        assert marker in js, marker
    # AI never commits: Use only fills the input.
    assert "input.value = s" in js
    assert "innerHTML" not in js
