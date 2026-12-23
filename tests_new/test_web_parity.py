"""test_web_parity — original-POC-parity pages/assets/security.

Every nav page 200 with token, login page without, viewer
cannot mutate, static whitelist + ETag, palette/nav/shell
markers present. Synthetic journal only.
"""
import json
import os
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

from aledger.auth import ACL
from aledger.core.paths import journal_file
from aledger.org import create_organization
from aledger.web import make_handler

ORG = "organization-1"
TOKEN = "parity-test-token"
_JOURNAL = (
    "2026-01-02 WALMART SUPERCENTER  ; tag:household\n"
    "    assets:bank:checking         $-367.32\n"
    "    expenses:food:grocery        $367.32\n"
    "2026-01-15 ACME PAYROLL\n"
    "    assets:bank:checking         $2500.00\n"
    "    income:salary               $-2500.00\n"
    "2026-02-03 RENT PAYMENT\n"
    "    assets:bank:checking         $-1200.00\n"
    "    expenses:housing:rent        $1200.00\n")


def _serve(tmp_path):
    os.environ["ALEDGER_DATA"] = str(tmp_path)
    create_organization(None, ORG, name="Household One")
    journal_file(ORG).write_text(_JOURNAL)
    acl = ACL()
    acl.grant("local", ORG, "owner")
    acl.grant("viewer", ORG, "viewer")
    srv = ThreadingHTTPServer(
        ("127.0.0.1", 0), make_handler(acl, TOKEN, True))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def _req(srv, method, path, body=None, user="local", token=TOKEN,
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


def test_all_nav_pages_render_with_original_shell(tmp_path):
    srv = _serve(tmp_path)
    try:
        for path, marker in (
                ("/", "Bank Account Balances"),
                ("/budget", "Budget vs Actual"),
                ("/burndown", "Burn-down"),
                ("/transactions", "WALMART"),
                ("/calendar", "February 2026"),
                ("/workflows", "Workflows")):
            code, _, raw = _req(srv, "GET", path)
            assert code == 200, path
            html = raw.decode()
            assert marker in html, path
            # Original shell: logo, nav order, period bar,
            # accounts sidebar, detail tabs, footer, help, entry.
            assert 'class="logo">AL' in html
            nav = [html.index(f">{label}<") for label in (
                "Dashboards", "Budget", "Burn-down",
                "Transactions", "Calendar", "Workflows")]
            assert nav == sorted(nav)
            for marker2 in ('id="time-period-bar"', 'id="sidebar"',
                            "Filter accounts", 'id="detail"',
                            "Statistics", "Settings", "Agent",
                            'id="footer"', 'id="help-overlay"',
                            'id="entry-panel"', "Quick Entry",
                            'id="status-bar"', 'id="status-messages"', "/static/themes.css"):
                assert marker2 in html, (path, marker2)
    finally:
        srv.shutdown()


def test_shell_only_features_are_marked_not_omitted(tmp_path):
    srv = _serve(tmp_path)
    try:
        for path in ("/", "/budget", "/workflows"):
            code, _, raw = _req(srv, "GET", path)
            assert code == 200
            assert "Not yet migrated" in raw.decode(), path
    finally:
        srv.shutdown()


def test_static_assets_whitelist_etag_and_palette(tmp_path):
    srv = _serve(tmp_path)
    try:
        code, headers, raw = _req(
            srv, "GET", "/static/themes.css", token=None, user=None)
        assert code == 200
        assert "text/css" in headers["Content-Type"]
        css = raw.decode()
        for hexvalue in ("#1e1e2e", "#252536", "#cdd6f4",
                         "#f5f5f5", "#12241a", "JetBrains Mono"):
            assert hexvalue in css
        etag = headers["ETag"]
        code, _, raw = _req(
            srv, "GET", "/static/themes.css", token=None, user=None,
            headers={"If-None-Match": etag})
        assert code == 304 and raw == b""
        for bad in ("/static/../handlers.py",
                    "/static/%2e%2e/handlers.py",
                    "/static/nope.css"):
            code, _, _ = _req(srv, "GET", bad,
                              token=None, user=None)
            assert code == 404, bad
    finally:
        srv.shutdown()


def test_pages_require_token_and_viewer_cannot_mutate(tmp_path):
    srv = _serve(tmp_path)
    try:
        code, _, raw = _req(
            srv, "GET", "/budget", token=None, user=None,
            headers={"Accept": "text/html"})
        assert code == 200 and b"sign in" in raw.lower()
        code, _, raw = _req(srv, "GET", "/budget",
                            token=None, user=None)
        assert code == 401
        code, _, _ = _req(srv, "POST", "/api/workflows/run",
                          {"name": "x"}, user="viewer")
        assert code == 403
        code, _, _ = _req(srv, "POST", "/api/entry",
                          {"description": "X",
                           "account": "expenses:food:grocery",
                           "amount": "1.00"}, user="viewer")
        assert code == 403
        # Viewer can still read every page.
        code, _, _ = _req(srv, "GET", "/", user="viewer")
        assert code == 200
    finally:
        srv.shutdown()


def test_period_search_and_account_filters(tmp_path):
    srv = _serve(tmp_path)
    try:
        code, _, raw = _req(
            srv, "GET", "/transactions?period=all&search=rent")
        assert code == 200
        html = raw.decode()
        assert "RENT PAYMENT" in html
        assert "WALMART" not in html.split(
            'id="txn-table"')[1].split("</table>")[0]
        code, _, raw = _req(
            srv, "GET",
            "/transactions?period=all&account=expenses:housing")
        assert code == 200
        assert "RENT PAYMENT" in raw.decode()
    finally:
        srv.shutdown()
