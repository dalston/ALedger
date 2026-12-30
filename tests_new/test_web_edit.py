"""test_web_edit — dashboard edit features over real HTTP.

Routes: POST /api/recategorize (dry-run default, explicit confirm
to apply), POST /api/categories/rename, GET /api/calendar, plus the
dashboard add-entry/rename/recategorize forms, per-transaction
edit/tag/undo buttons and calendar grid. Synthetic journal only.
"""
import json
import os
import threading
import urllib.error
import urllib.request
from datetime import date
from http.server import ThreadingHTTPServer

from aledger.auth import ACL
from aledger.core.paths import journal_file, organization_root
from aledger.org import archive_organization, create_organization
from aledger.web import make_handler

ORG = "organization-1"
TOKEN = "test-token"  # noqa: S105 - synthetic test token

_JOURNAL = (
    "2026-01-02 WALMART SUPERCENTER  ; tag:household\n"
    "    assets:bank:checking         $-367.32\n"
    "    expenses:uncategorized       $367.32\n"
    "2026-01-03 ACME STORE\n"
    "    assets:bank:checking         $-20.00\n"
    "    expenses:uncategorized       $20.00\n"
    "2026-01-15 ACME PAYROLL\n"
    "    assets:bank:checking         $2500.00\n"
    "    income:salary               $-2500.00\n"
    "2026-02-03 RENT PAYMENT\n"
    "    assets:bank:checking         $-1200.00\n"
    "    expenses:housing:rent        $1200.00\n"
    "2026-02-04 <script>alert(1)</script>\n"
    "    assets:bank:checking         $-10.00\n"
    "    expenses:food:grocery        $10.00\n")

_RULES = ("if ACME STORE\n"
          "account2 expenses:household:supplies\n"
          "if RENT\n"
          "account2 expenses:housing:rent\n")


def _serve(tmp_path, journal=_JOURNAL):
    os.environ["ALEDGER_DATA"] = str(tmp_path)
    create_organization(None, ORG, name="Household One")
    create_organization(None, "organization-2", name="Household Two")
    journal_file(ORG).write_text(journal)
    rules_dir = organization_root(ORG) / "rules"
    rules_dir.mkdir(parents=True, exist_ok=True)
    (rules_dir / "test.rules").write_text(_RULES)
    acl = ACL()
    acl.grant("local", ORG, "owner")
    acl.grant("owner", ORG, "owner")
    acl.grant("editor", ORG, "editor")
    acl.grant("viewer", ORG, "viewer")
    srv = ThreadingHTTPServer(
        ("127.0.0.1", 0), make_handler(acl, TOKEN, True))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def _req(srv, method, path, body=None, user="editor", token=TOKEN,
         headers=None):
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
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.headers, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()


def _json(srv, method, path, body=None, **kw):
    code, _, raw = _req(srv, method, path, body, **kw)
    return code, json.loads(raw)


def _text():
    return journal_file(ORG).read_text()


# -- recategorize -------------------------------------------------------

def test_recategorize_dry_run_is_default_and_writes_nothing(tmp_path):
    srv = _serve(tmp_path)
    try:
        code, body = _json(srv, "POST", "/api/recategorize", {})
        assert code == 200
        assert body["dry_run"] is True and body["applied"] is False
        assert body["scanned"] == 5 and body["changed"] == 2
        assert {(c["index"], c["new_account"], c["source"])
                for c in body["changes"]} == {
            (1, "expenses:food:grocery", "keyword"),
            (2, "expenses:household:supplies", "rules")}
        # No descriptions or amounts in the response.
        dumped = json.dumps(body)
        assert "WALMART" not in dumped and "367.32" not in dumped
        assert _text() == _JOURNAL
    finally:
        srv.shutdown()


def test_recategorize_apply_requires_explicit_confirm(tmp_path):
    srv = _serve(tmp_path)
    try:
        code, _ = _json(srv, "POST", "/api/recategorize",
                        {"dry_run": False})
        assert code == 400 and _text() == _JOURNAL
        code, body = _json(srv, "POST", "/api/recategorize",
                           {"dry_run": False, "confirm": True})
        assert code == 200 and body["applied"] is True
        assert body["changed"] == 2 and "backup" not in body
        text = _text()
        assert "expenses:uncategorized" not in text
        assert "expenses:food:grocery" in text
        assert "expenses:household:supplies" in text
        history = (organization_root(ORG) / "config"
                   / "corrections.jsonl").read_text()
        assert "WALMART" not in history and "367.32" not in history
    finally:
        srv.shutdown()


# -- auth / ACL / validation ---------------------------------------------

def test_viewer_may_preview_and_read_calendar_but_not_mutate(tmp_path):
    srv = _serve(tmp_path)
    try:
        code, body = _json(srv, "POST", "/api/recategorize", {},
                           user="viewer")
        assert code == 200 and body["dry_run"] is True
        code, _ = _json(srv, "POST", "/api/recategorize",
                        {"dry_run": False, "confirm": True},
                        user="viewer")
        assert code == 403
        code, _ = _json(srv, "POST", "/api/categories/rename",
                        {"old": "expenses:food",
                         "new": "expenses:groceries"}, user="viewer")
        assert code == 403
        code, _ = _json(srv, "GET", "/api/calendar?month=2026-01",
                        user="viewer")
        assert code == 200
        assert _text() == _JOURNAL
    finally:
        srv.shutdown()


def test_edit_routes_require_token_and_acl(tmp_path):
    srv = _serve(tmp_path)
    try:
        for method, path, body in [
                ("POST", "/api/recategorize", {}),
                ("POST", "/api/categories/rename",
                 {"old": "expenses:food", "new": "expenses:x"}),
                ("GET", "/api/calendar?month=2026-01", None)]:
            assert _json(srv, method, path, body, token=None)[0] == 401
            assert _json(srv, method, path, body,
                         user="stranger")[0] == 403
        # Login cookie also gates the API (browser path).
        code, headers, _ = _req(srv, "POST", "/login",
                                {"token": TOKEN}, user=None)
        assert code == 200
        cookie = headers.get("Set-Cookie").split(";")[0]
        code, _ = _json(srv, "GET", "/api/calendar?month=2026-01",
                        token=None, headers={"Cookie": cookie})
        assert code == 200
    finally:
        srv.shutdown()


def test_edit_route_validation_and_methods(tmp_path):
    srv = _serve(tmp_path)
    try:
        assert _json(srv, "POST", "/api/recategorize",
                     {"dry_run": "yes"})[0] == 400
        assert _json(srv, "POST", "/api/recategorize",
                     {"surprise": True})[0] == 400
        assert _json(srv, "POST", "/api/categories/rename",
                     {"old": "expenses:food"})[0] == 400
        assert _json(srv, "POST", "/api/categories/rename",
                     {"old": "expenses:food",
                      "new": "expenses:food"})[0] == 400
        assert _json(srv, "POST", "/api/categories/rename",
                     {"old": "expenses:food",
                      "new": "bad acct!"})[0] == 400
        assert _json(srv, "POST", "/api/categories/rename",
                     {"old": "expenses:food",
                      "new": "expenses:food:sub"})[0] == 400
        code, body = _json(srv, "POST", "/api/categories/rename",
                           {"old": "expenses:nope",
                            "new": "expenses:x"})
        assert code == 404 and body["error"] == "not-found"
        assert "expenses:nope" not in json.dumps(body)
        assert _json(srv, "GET", "/api/recategorize")[0] == 405
        assert _json(srv, "POST", "/api/calendar", {})[0] == 405
        assert _json(srv, "PATCH", "/api/calendar", {})[0] == 405
        assert _text() == _JOURNAL
    finally:
        srv.shutdown()


def test_archived_org_mutations_409_reads_ok(tmp_path):
    srv = _serve(tmp_path)
    try:
        archive_organization(None, ORG)
        code, body = _json(srv, "POST", "/api/recategorize",
                           {"dry_run": False, "confirm": True})
        assert code == 409 and body["code"] == "archived"
        code, body = _json(srv, "POST", "/api/categories/rename",
                           {"old": "expenses:food",
                            "new": "expenses:groceries"})
        assert code == 409 and body["code"] == "archived"
        assert _json(srv, "POST", "/api/recategorize", {})[0] == 200
        assert _json(srv, "GET",
                     "/api/calendar?month=2026-01")[0] == 200
        assert _text() == _JOURNAL
    finally:
        srv.shutdown()


# -- rename ---------------------------------------------------------------

def test_rename_account_rewrites_journal_and_rules(tmp_path):
    srv = _serve(tmp_path)
    try:
        code, body = _json(srv, "POST", "/api/categories/rename",
                           {"old": "expenses:housing",
                            "new": "expenses:home"})
        assert code == 200 and body["changed"] is True
        assert body["postings"] == 1 and body["rules_changed"] == 1
        assert "backup" not in body
        assert "expenses:home:rent" in _text()
        assert "expenses:housing" not in _text()
        rules = (organization_root(ORG) / "rules"
                 / "test.rules").read_text()
        assert "account2 expenses:home:rent" in rules
    finally:
        srv.shutdown()


# -- calendar ---------------------------------------------------------------

def test_calendar_month_totals_and_transactions(tmp_path):
    srv = _serve(tmp_path)
    try:
        code, body = _json(srv, "GET", "/api/calendar?month=2026-01")
        assert code == 200 and body["month"] == "2026-01"
        assert len(body["days"]) == 31
        assert body["transaction_count"] == 3
        assert body["totals"] == {"USD": "387.32"}
        by_date = {d["date"]: d for d in body["days"]}
        day = by_date["2026-01-02"]
        assert day["count"] == 1 and day["totals"] == {"USD": "367.32"}
        txn = day["transactions"][0]
        assert txn["index"] == 1 and txn["tags"] == ["household"]
        assert txn["description"] == "WALMART SUPERCENTER"
        assert by_date["2026-01-04"]["count"] == 0
        assert by_date["2026-01-04"]["transactions"] == []
        # Income is not an expense total.
        assert by_date["2026-01-15"]["totals"] == {}
        assert _json(srv, "GET",
                     "/api/calendar?month=2026-13")[0] == 400
        assert _json(srv, "GET", "/api/calendar?month=jan")[0] == 400
        code, body = _json(srv, "GET", "/api/calendar")
        assert code == 200
        assert body["month"] == date.today().strftime("%Y-%m")
    finally:
        srv.shutdown()


# -- dashboard UI -----------------------------------------------------------

def _dashboard(srv):
    code, _, raw = _req(srv, "GET", "/", user="owner",
                        headers={"Accept": "text/html"})
    assert code == 200
    return raw.decode("utf-8")


def _page(srv, path):
    code, _, raw = _req(srv, "GET", path, user="owner",
                        headers={"Accept": "text/html"})
    assert code == 200
    return raw.decode("utf-8")


def test_dashboard_has_edit_forms_actions_and_calendar(tmp_path):
    """Parity shell: Quick Entry panel, rename, recategorize on
    Transactions, calendar page, static assets (no CDN)."""
    srv = _serve(tmp_path)
    try:
        html = _dashboard(srv)
        # Quick Entry slide-over (original POC workflow).
        assert 'id="entry-panel"' in html
        assert 'id="entry-form"' in html
        for field in ("entry-date", "entry-desc", "entry-amount",
                      "entry-account", "entry-from", "entry-note"):
            assert f'id="{field}"' in html
        assert "Save &amp; Continue" in html
        # Rename account + undo in the detail pane.
        assert 'id="rename-account-form"' in html
        assert 'id="undo-btn"' in html
        assert 'id="edit-status"' in html
        # Per-transaction edit/tag/delete, addressed by journal index.
        for action in ("edit", "tag", "delete"):
            assert f'data-action="{action}"' in html
        assert 'data-index="5"' in html
        assert "household" in html  # tag shown in the table
        # Recategorize preview/confirm lives on Transactions.
        txns = _page(srv, "/transactions")
        assert 'id="recategorize-preview"' in txns
        assert 'id="recategorize-confirm"' in txns
        # Calendar is its own page, latest month, prev/next.
        cal = _page(srv, "/calendar")
        assert 'id="calendar-grid"' in cal
        assert 'data-month="2026-02"' in cal
        assert "February 2026" in cal
        assert 'id="calendar-prev"' in cal
        assert 'id="calendar-next"' in cal
        # JS/CSS are local static assets; APIs referenced there.
        assert '<link rel="stylesheet" href="/static/themes.css' in html
        assert '<script src="/static/app.js' in html
        assert "http://" not in html.replace(
            "http://www.w3.org", "").replace(
            "http://127.0.0.1:11434", "").replace(
            "http://127.0.0.1:1", "").replace(  # conftest hermetic
            "http://host.docker.internal:11434", "")
        js = ""
        for asset in ("/static/app.js", "/static/interact.js",
                      "/static/entry.js"):
            code, _, raw = _req(srv, "GET", asset)
            assert code == 200
            js += raw.decode("utf-8")
        for path in ("/api/entry", "/api/recategorize",
                     "/api/accounts/rename"):
            assert path in js
        # Picker lists orgs the user may access (editor: only
        # organization-1); organization-2 is not leaked.
        assert 'data-org="organization-1"' in html
        assert 'data-org="organization-2"' not in html
    finally:
        srv.shutdown()


def test_dashboard_escapes_xss_everywhere(tmp_path):
    srv = _serve(tmp_path)
    try:
        html = _dashboard(srv)
        assert "<script>alert(1)</script>" not in html
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
        # JS never injects data via innerHTML.
        assert "innerHTML" not in html
        for asset in ("/static/app.js", "/static/interact.js",
                      "/static/entry.js"):
            code, _, raw = _req(srv, "GET", asset)
            assert code == 200
            js = raw.decode("utf-8")
            assert "innerHTML" not in js
        assert "textContent" in js
    finally:
        srv.shutdown()


def test_entry_add_through_server_then_calendar_shows_it(tmp_path):
    srv = _serve(tmp_path)
    try:
        code, body = _json(srv, "POST", "/api/entry", {
            "description": "COFFEE", "account": "expenses:food:dining",
            "amount": "4.25", "date": "2026-02-05", "tags": ["work"]})
        assert code == 201 and body["entry"]["index"] == 6
        code, body = _json(srv, "GET", "/api/calendar?month=2026-02")
        assert code == 200
        day = {d["date"]: d for d in body["days"]}["2026-02-05"]
        assert day["totals"] == {"USD": "4.25"}
        assert day["transactions"][0]["tags"] == ["work"]
    finally:
        srv.shutdown()
