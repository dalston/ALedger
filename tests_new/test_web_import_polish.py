"""test_web_import_polish — audit fixes for web CSV import:
discoverability, double-load guard, Esc/manual/mapping-dirty
JS behaviour (static invariants), strict API validation, and
auto-categorization from every *.rules file. Synthetic only."""
from __future__ import annotations

import json
import os
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from aledger.auth import ACL
from aledger.core.paths import (ensure_organization, journal_file,
                                organization_root)
from aledger.web import make_handler
from aledger.web.import_page import render_import_content

CSV = ("Date,Description,Amount\n"
       "2026-01-02,COFFEE SHOP,-5.00\n"
       "2026-01-03,MYSTERY MERCHANT,-9.00\n")
JOURNAL = ("2026-01-01 OPENING\n"
           "    assets:bank:checking  $100.00\n"
           "    equity:opening-balances  $-100.00\n")
STATIC = Path(__file__).parent.parent / "lib" / "aledger" \
    / "web" / "static"


def _serve(tmp_path, role="owner"):
    os.environ["ALEDGER_DATA"] = str(tmp_path)
    ensure_organization("organization-1")
    journal_file("organization-1").write_text(JOURNAL)
    acl = ACL()
    acl.grant("local", "organization-1", role)
    srv = ThreadingHTTPServer(
        ("127.0.0.1", 0), make_handler(acl, "test-token", True))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def _post(srv, path, body, token="test-token"):
    req = urllib.request.Request(
        f"http://127.0.0.1:{srv.server_address[1]}{path}",
        data=json.dumps(body).encode(), method="POST",
        headers={"Content-Type": "application/json"})
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


BASE = {"organization": "organization-1", "content": CSV}


# --- page discoverability / safety -----------------------------------

def test_page_explains_auto_and_manual_and_offers_sample():
    html = render_import_content(
        {"organization": "org 1&x",
         "accounts": ["expenses:food", "assets:bank",
                      "assets:bank:checking", "equity:opening",
                      42, "expenses:food"]},
        can_write=True)
    assert "auto &amp; manual account assignment" in html
    assert "How account assignment works" in html
    assert 'id="import-sample-btn"' in html
    assert "Try a sample CSV" in html
    assert "Esc reverts" in html
    assert "low confidence or" in html and "uncategorized" in html
    # Org is URL-encoded in links, not merely HTML-escaped.
    assert "/rules?organization=org%201%26x" in html
    assert "/transactions?organization=org%201%26x" in html
    # Error sits above the upload card, not buried at the bottom.
    assert html.index('id="import-error"') < \
        html.index('id="import-drop"')
    # Account candidates: no bank/equity/non-strings/dupes, and
    # no raw '<' can break out of the JSON script block.
    cats = json.loads(html.split('id="import-accounts">')[1]
                      .split("</script>")[0])
    assert cats.count("expenses:food") == 1
    assert not any(c.startswith(("assets:bank", "equity:"))
                   for c in cats)
    assert "<" not in html.split('id="import-accounts">')[1] \
        .split("</script>")[0]


def test_page_viewer_sample_and_controls_disabled():
    html = render_import_content(
        {"organization": "organization-1", "accounts": []},
        can_write=False)
    assert 'id="import-sample-btn" disabled' in html
    assert 'id="import-preview-btn" disabled' in html
    assert "Read-only" in html


# --- JS invariants (behaviour verified in audit harness) -------------

def test_js_double_load_busy_and_mapping_dirty_guards():
    js = (STATIC / "import.js").read_text() + (STATIC / "import-ai.js").read_text()
    # Shell and page both include import.js: second load no-ops,
    # so Preview/Confirm can never double-fire.
    assert "data-import-wired" in js
    assert "state.busy" in js  # preview/confirm/undo re-entry
    # Changing mapping after preview locks Confirm until the
    # checked rows are re-previewed.
    assert "mappingDirty" in js
    assert "import-mapping-dirty" in js
    # Client size cap before reading/sending a file.
    assert "5 * 1024 * 1024" in js
    assert "file.size > MAX_BYTES" in js
    # A missed drop must not navigate away to the file.
    assert 'window.addEventListener(name' in js


def test_js_manual_esc_invalid_and_ai_invariants():
    js = (STATIC / "import.js").read_text() + (STATIC / "import-ai.js").read_text()
    assert "Escape" in js and "snapshot" in js  # Esc reverts edit
    assert '"manual"' in js  # manual edit clears check-me flag
    assert "ai (applied)" in js  # AI only on explicit Apply
    assert "aria-invalid" in js  # invalid account blocks confirm
    assert "validAccount" in js
    assert "uncategorized" in js  # counted + attention filter
    assert "innerHTML" not in js  # textContent only
    assert len((STATIC / "import.js").read_text().splitlines()) <= 300


def test_css_invariants():
    css = (STATIC / "import.css").read_text()
    assert "border:" not in css.replace("border:none", "") \
        .replace("border-radius", "")
    assert ".import-how" in css
    assert "focus-visible" in css  # underline on focus too
    assert "aria-invalid" in css
    assert len(css.splitlines()) <= 300


# --- API validation / auto-categorization ----------------------------

def test_preview_uses_every_rules_file(tmp_path):
    srv = _serve(tmp_path)
    try:
        rules = organization_root("organization-1") / "rules"
        rules.mkdir(parents=True, exist_ok=True)
        # A Rules-tab file under any name must auto-categorize.
        (rules / "bank.rules").write_text(
            "if COFFEE SHOP\naccount2 expenses:food:coffee\n")
        # Hand-written rules beat learned ones on conflict.
        (rules / "prosperity.rules").write_text(
            "if MYSTERY\naccount2 expenses:household\n")
        (rules / "learned.rules").write_text(
            "if MYSTERY\naccount2 expenses:shopping:online\n")
        code, preview = _post(srv, "/api/import/preview", BASE)
        assert code == 200, preview
        rows = {r["description"]: r for r in preview["rows"]}
        coffee = rows["COFFEE SHOP"]
        assert coffee["category"] == "expenses:food:coffee"
        assert coffee["source"] == "rules"
        assert coffee["confidence"] == 1.0
        assert rows["MYSTERY MERCHANT"]["category"] == \
            "expenses:household"
    finally:
        srv.shutdown()


def test_confirm_rejects_mistyped_rows_without_writing(tmp_path):
    srv = _serve(tmp_path)
    try:
        before = journal_file("organization-1").read_text()
        for rows in (
                [{"index": 0, "category": 123, "include": True}],
                [{"index": 0, "category": "expenses:food",
                  "include": "false"}],  # string must not import
                [{"index": True, "category": "expenses:food"}],
                [{"index": -1, "category": "expenses:food"}],
                "not-a-list"):
            code, body = _post(srv, "/api/import/confirm",
                               {**BASE, "rows": rows})
            assert code == 400, (rows, body)
            assert body["code"] == "csv-bad-rows"
        assert journal_file("organization-1").read_text() == before
    finally:
        srv.shutdown()


def test_preview_rejects_mistyped_mapping_and_date_format(tmp_path):
    srv = _serve(tmp_path)
    try:
        for extra in ({"mapping": {"date": 123}},
                      {"mapping": "Date"},
                      {"date_format": 123},
                      {"date_format": "%Q" * 100},
                      {"filename": {"x": 1}}):
            code, body = _post(srv, "/api/import/preview",
                               {**BASE, **extra})
            assert code == 400, (extra, body)
    finally:
        srv.shutdown()


def test_learn_rules_string_true_does_not_learn(tmp_path):
    srv = _serve(tmp_path)
    try:
        code, done = _post(srv, "/api/import/confirm", {
            **BASE, "learn_rules": "true",
            "rows": [{"index": 1,
                      "category": "expenses:household",
                      "include": True}]})
        assert code == 200, done
        assert done["learned_rules"] == 0
        learned = organization_root("organization-1") / "rules" \
            / "learned.rules"
        assert not learned.exists()
    finally:
        srv.shutdown()


def test_unknown_post_requires_token_first(tmp_path):
    srv = _serve(tmp_path)
    try:
        code, _ = _post(srv, "/api/nope", {}, token=None)
        assert code == 401
        code, _ = _post(srv, "/api/nope", {})
        assert code == 404
    finally:
        srv.shutdown()
