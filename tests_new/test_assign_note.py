"""test_assign_note — Assign Ask AI dispatch (was 501
'not implemented': POST handler never called handle_ai),
Accounts->Assign rename/redirect, type-to-assign, and the
transaction Note action (# NOTE: lines after the header)."""
from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from aledger.auth import ACL
from aledger.core.paths import ensure_organization, journal_file
from aledger.entry import logic
from aledger.journal import parse_file, parse_journal, \
    render_transaction
from aledger.services.lint import lint_text
from aledger.services.search import compile_query, query_matches
from aledger.web import make_handler
from aledger.web.txn_actions import ACTIONS, mini_txn_rows, \
    txn_actions_html

ORG = "organization-1"
ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "lib" / "aledger" / "web" / "static"
JOURNAL = """\
2026-01-03 MYSTERY SHOP
    assets:bank:checking  $-42.00
    expenses:uncategorized  $42.00

2026-01-04 WALMART
# NOTE: first line
# NOTE: second line
    assets:bank:checking  $-10.00
    expenses:food:grocery  $10.00
"""


@pytest.fixture()
def org(tmp_path, monkeypatch):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    ensure_organization(ORG)
    journal_file(ORG).write_text(JOURNAL, encoding="utf-8")
    return tmp_path


def _serve(org, role="owner"):
    acl = ACL()
    acl.grant("local", ORG, role)
    srv = ThreadingHTTPServer(
        ("127.0.0.1", 0), make_handler(acl, "test-token", True))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def _req(srv, path, method="GET", body=None):
    req = urllib.request.Request(
        f"http://127.0.0.1:{srv.server_address[1]}{path}",
        data=json.dumps(body).encode() if body is not None
        else None, method=method,
        headers={"Content-Type": "application/json",
                 "Authorization": "Bearer test-token"})

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    opener = urllib.request.build_opener(NoRedirect)
    try:
        with opener.open(req, timeout=5) as resp:
            return resp.status, resp.headers, resp.read().decode()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers, exc.read().decode()


# --- Ask AI dispatch regression -----------------------------

def test_assign_ask_ai_post_reaches_ai_route(org):
    srv = _serve(org)
    try:
        code, _h, body = _req(
            srv, "/api/ai/auto-assign", "POST",
            {"organization": ORG, "index": 1})
        # No Ollama here: coded 503 (or 200 if one happens to
        # run) — never the old 501 'not implemented' fallthrough
        # into the import fallback.
        assert code in (200, 502, 503), (code, body)
        assert "not implemented" not in body
        if code != 200:
            assert json.loads(body)["code"].startswith("ollama-")
        code, _h, body = _req(srv, "/api/nope", "POST",
                              {"organization": ORG})
        assert code == 404 and "not implemented" not in body
    finally:
        srv.shutdown()


def test_handlers_dispatch_ai_on_post():
    src = (ROOT / "lib" / "aledger" / "web"
           / "handlers.py").read_text()
    post = src.split("def _handle_post")[1]
    assert "from .ai_routes import handle_ai" in post
    assert "501" not in src


# --- Rename / redirect ---------------------------------------

def test_accounts_redirects_to_assign(org):
    srv = _serve(org)
    try:
        code, headers, _b = _req(
            srv, "/accounts?organization=" + ORG + "&period=all")
        assert code == 303
        assert headers["Location"] == \
            "/assign?organization=" + ORG + "&period=all"
        code, _h, body = _req(srv, "/assign?organization=" + ORG)
        assert code == 200
        assert 'data-view="assign"' in body
        assert "Assign — rapid assign" in body
        assert "ASSIGN TO ACCOUNT" in body
        # Left Accounts picker keeps its name.
        assert 'aria-label="Accounts"' in body
    finally:
        srv.shutdown()


# --- Type-to-assign contract ---------------------------------

def test_assign_type_to_assign_js_contract():
    js = (STATIC / "assign.js").read_text()
    for needle in ('field.value = "expenses:" + ch',
                   "snapshots[field.id] = field.value",
                   "revertField", "filterAccounts", "fuzzyHit",
                   'k === "I" && ev.shiftKey',
                   'k === "N" && ev.shiftKey',
                   "startTyping(k)",
                   'dataset.view !== "assign"',
                   '"/assign?"'):
        assert needle in js, needle
    # Plain i types (no plain-i AI branch left).
    assert 'k === "I" || k === "i"' not in js
    interact = (STATIC / "interact.js").read_text()
    assert 'dataset.view === "assign"' in interact  # n/g type
    assert '"/assign", "/calendar"' in interact


# --- Note storage --------------------------------------------

def test_note_parse_render_lint_search():
    txns = parse_journal(JOURNAL)
    assert txns[1].note == "first line\nsecond line"
    rendered = render_transaction(txns[1])
    assert "# NOTE: first line\n# NOTE: second line" in rendered
    assert parse_journal(rendered)[0].note == txns[1].note
    items = lint_text("main.journal", JOURNAL)
    assert not [i for i in items if i["severity"] == "error"]
    orphan = lint_text("main.journal", "# NOTE: stray\n" + JOURNAL)
    assert any(i["code"] == "journal-orphan-note" for i in orphan)
    assert query_matches(compile_query('"second line"'), txns[1])
    assert not query_matches(compile_query('"second line"'),
                             txns[0])


def test_set_note_roundtrip_undo_redo_clear(org):
    result = logic.set_note(ORG, 1, "call bank\nask about fee")
    assert result["changed"] is True
    text = journal_file(ORG).read_text()
    assert ("2026-01-03 MYSTERY SHOP\n# NOTE: call bank\n"
            "# NOTE: ask about fee\n    assets:") in text
    assert parse_file(journal_file(ORG))[0].note == \
        "call bank\nask about fee"
    assert logic.history_state(ORG)["undo_label"] == \
        "transaction note"
    logic.undo_last(ORG)
    assert parse_file(journal_file(ORG))[0].note == ""
    logic.redo_last(ORG)
    assert "call bank" in parse_file(journal_file(ORG))[0].note
    logic.set_note(ORG, 1, "")
    assert "# NOTE: call bank" not in \
        journal_file(ORG).read_text()


def test_note_survives_edit_and_delete_removes_it(org):
    logic.edit_transaction(ORG, 2, account="expenses:household")
    txn = parse_file(journal_file(ORG))[1]
    assert txn.note == "first line\nsecond line"
    assert "expenses:household" in \
        [p.account for p in txn.postings]
    logic.delete_transaction(ORG, 2)
    assert "# NOTE:" not in journal_file(ORG).read_text()


def test_note_excluded_from_import_dedupe_identity():
    from aledger.services.import_conflicts import _exact
    noted = parse_journal(JOURNAL)[1]
    plain = parse_journal(JOURNAL.replace(
        "# NOTE: first line\n# NOTE: second line\n", ""))[1]
    assert _exact(noted, plain) is True


def test_note_api_and_viewer_gate(org):
    srv = _serve(org)
    try:
        code, _h, body = _req(
            srv, "/api/entry/1/note", "POST",
            {"organization": ORG, "note": "via api\nline two"})
        assert code == 200, body
        assert json.loads(body)["entry"]["note"] == \
            "via api\nline two"
    finally:
        srv.shutdown()
    srv = _serve(org, role="viewer")
    try:
        code, _h, _b = _req(
            srv, "/api/entry/1/note", "POST",
            {"organization": ORG, "note": "nope"})
        assert code == 403
    finally:
        srv.shutdown()


# --- Note UI --------------------------------------------------

def test_note_action_tray_and_hover():
    assert ("note", "Add note", "N") in ACTIONS
    t = {"index": 2, "date": "2026-01-04", "description": "W",
         "note": "first line\nsecond line", "tags": []}
    html = txn_actions_html(t, True)
    assert 'data-action="note"' in html
    assert "has-note" in html
    assert 'data-tip="first line\nsecond line"' in html
    assert "# NOTE:" not in html
    viewer = txn_actions_html(t, False)
    assert 'data-action="note"' in viewer
    assert 'data-action="delete"' not in viewer
    assert txn_actions_html({**t, "note": ""}, False) == ""
    mini = mini_txn_rows([t], True)
    assert 'data-action="note"' in mini
    assert 'data-tip="first line\nsecond line"' in mini
    js = (STATIC / "txn-actions.js").read_text()
    for needle in ("openNote", "hlNote", "Ctrl+Enter",
                   '"/note"', "touchstart", "Clear note"):
        assert needle in js, needle
    keys = (STATIC / "keys.js").read_text()
    assert 'return "note"' in keys
    app = (STATIC / "app.js").read_text()
    assert "button:not([data-action=note])" in app
