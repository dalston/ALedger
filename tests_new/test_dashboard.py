"""Dashboard tests — GET / renders the full dashboard.

Contract under test (see web/handlers.py "/" route, once
web/dashboard.py lands): handlers call
  render_dashboard(org, balances, summary, monthly, budget,
                   transactions, journal_ok, organizations)
from web.dashboard, with balances from web.util.balances and
summary/monthly/budget computed in handlers from the journal parse.

Tests assert on labels/elements, not CSS class names. Where a label
is a contract assumption (summary-card wording, budget heading), it
is noted inline; the parallel dashboard slice owns the exact wording.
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

TOKEN = "test-token"

# Balanced, two-month journal: income + expenses, distinctive strings
# for the log-leak test (amounts/descriptions must never reach stderr).
_JOURNAL = (
    "2026-01-02 WALMART SUPERCENTER #4521\n"
    "    assets:bank:checking         $-367.32\n"
    "    expenses:food:grocery         $367.32\n"
    "2026-01-15 ACME PAYROLL\n"
    "    assets:bank:checking         $2500.00\n"
    "    income:salary               $-2500.00\n"
    "2026-02-03 RENT PAYMENT\n"
    "    assets:bank:checking         $-1200.00\n"
    "    expenses:housing:rent         $1200.00\n")

_BUDGET = (
    "~ monthly\n"
    "    expenses:food:grocery  $400.00\n"
    "    expenses:housing:rent  $1200.00\n"
    "    income:salary  $-2500.00\n")

_CORRUPT = "this is not a journal line at all\n"


def _serve(tmp_path, journal_text=_JOURNAL, budget_text=_BUDGET,
           token=TOKEN, verbose=False):
    """Two orgs (switcher needs >1), owner ACL on both, token auth."""
    os.environ["ALEDGER_DATA"] = str(tmp_path)
    create_organization(None, "organization-1", name="Household One")
    create_organization(None, "organization-2", name="Household Two")
    if journal_text is not None:
        journal_file("organization-1").write_text(journal_text)
    if budget_text is not None:
        (journal_file("organization-1").parent
         / "budget-monthly.journal").write_text(budget_text)
    acl = ACL()
    acl.grant("local", "organization-1", "owner")
    acl.grant("local", "organization-2", "owner")
    handler = make_handler(acl, token, True, verbose=verbose)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, token


def _raw(srv, path, headers=None, data=None, method="GET"):
    req = urllib.request.Request(
        f"http://127.0.0.1:{srv.server_address[1]}{path}",
        data=data, method=method)
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.headers, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()


def _get_json(srv, path, token=None):
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    code, _, body = _raw(srv, path, headers)
    return code, json.loads(body)


def _dashboard_html(srv, token=TOKEN, extra_headers=None):
    headers = {"Authorization": f"Bearer {token}",
               "Accept": "text/html"}
    headers.update(extra_headers or {})
    code, resp_headers, body = _raw(srv, "/", headers)
    assert code == 200, f"GET / -> {code}: {body[:200]!r}"
    assert "text/html" in resp_headers.get("Content-Type", "")
    return body.decode("utf-8")


# -- contract -----------------------------------------------------------
def test_dashboard_module_contract_exists():
    """render_dashboard exists with the agreed signature.

    Fails with ModuleNotFoundError until the parallel dashboard slice
    lands web/dashboard.py + web/charts.py; that is the only
    acceptable failure for this test.
    """
    import inspect

    from aledger.web.dashboard import render_dashboard
    params = list(inspect.signature(render_dashboard).parameters)
    assert params == ["org", "balances", "summary", "monthly",
                      "budget", "transactions", "journal_ok",
                      "organizations"]
    from aledger.web import charts  # noqa: F401  (SVG chart helpers)


# -- dashboard with Bearer token ----------------------------------------
def test_dashboard_200_bearer(tmp_path):
    srv, token = _serve(tmp_path)
    try:
        html = _dashboard_html(srv, token)
        lower = html.lower()
        # Org identity: display name if handlers passes it, else the
        # org id — render_dashboard shows whatever `org` it receives.
        assert "Household One" in html or "organization-1" in html
        # Summary-card labels (contract wording: income / expenses /
        # net for the current period).
        assert "income" in lower
        assert "expense" in lower
        assert "net" in lower
        # Monthly chart is inline SVG (charts.py).
        assert "<svg" in html
        # Monthly data is labelled (ISO month or abbreviated month).
        assert "2026-01" in html or "Jan" in html
        # Budget vs actual section.
        assert "budget" in lower
        assert "expenses:food:grocery" in html
        # Transactions table: element + a real row (date + description).
        assert "<table" in html
        assert "WALMART SUPERCENTER #4521" in html
        assert "2026-01-02" in html
        # Org switcher: the other org is reachable from the page.
        assert "organization-2" in html
        assert ("?organization=organization-2" in html
                or "<select" in lower)
    finally:
        srv.shutdown()


def test_dashboard_200_with_login_cookie(tmp_path):
    srv, token = _serve(tmp_path)
    try:
        code, headers, _ = _raw(
            srv, "/login", {"Content-Type": "application/json"},
            json.dumps({"token": token}).encode(), "POST")
        assert code == 200
        cookie = headers.get("Set-Cookie", "")
        assert "aledger-token=" in cookie and "HttpOnly" in cookie
        code, _, body = _raw(
            srv, "/", {"Cookie": cookie.split(";")[0],
                      "Accept": "text/html"})
        assert code == 200
        body = body.decode("utf-8")
        assert "Household One" in body or "organization-1" in body
    finally:
        srv.shutdown()


# -- unauthenticated ------------------------------------------------------
def test_dashboard_no_token_html_gets_login_page(tmp_path):
    srv, _ = _serve(tmp_path)
    try:
        code, _, body = _raw(srv, "/", {"Accept": "text/html"})
        assert code == 200
        text = body.decode("utf-8")
        assert "Sign in" in text or "sign in" in text.lower()
        assert "unauthorized" not in text
    finally:
        srv.shutdown()


def test_dashboard_no_token_json_accept_gets_401(tmp_path):
    srv, _ = _serve(tmp_path)
    try:
        code, _, body = _raw(srv, "/",
                             {"Accept": "application/json"})
        assert code == 401
        assert json.loads(body) == {
            "error": "unauthorized: Bearer token required"}
    finally:
        srv.shutdown()


def test_dashboard_no_token_no_accept_gets_401(tmp_path):
    srv, _ = _serve(tmp_path)
    try:
        code, _, body = _raw(srv, "/")
        assert code == 401
        assert json.loads(body) == {
            "error": "unauthorized: Bearer token required"}
    finally:
        srv.shutdown()


# -- corrupt journal ------------------------------------------------------
def test_dashboard_corrupt_journal_is_422_not_reset(tmp_path):
    srv, token = _serve(tmp_path, journal_text=_CORRUPT,
                        budget_text=None)
    try:
        code, body = _get_json(srv, "/", token)
        assert code == 422
        assert body["error"] == "bad-journal"
        assert body["message"] and body["hint"]
        # The journal was not reset/rewritten by the failed render.
        assert journal_file("organization-1").read_text() == _CORRUPT
    finally:
        srv.shutdown()


def test_health_corrupt_journal_is_200_journal_ok_false(tmp_path):
    srv, _ = _serve(tmp_path, journal_text=_CORRUPT, budget_text=None)
    try:
        code, body = _get_json(
            srv, "/api/health?organization=organization-1")
        assert code == 200
        assert body["journal_ok"] is False
        assert body["transactions"] == 0
    finally:
        srv.shutdown()


# -- escaping -------------------------------------------------------------
def test_dashboard_escapes_script_in_description(tmp_path):
    journal = (
        "2026-01-05 <script>alert(1)</script>\n"
        "    assets:bank:checking  $-10.00\n"
        "    expenses:food:grocery  $10.00\n")
    srv, token = _serve(tmp_path, journal_text=journal, budget_text=None)
    try:
        html = _dashboard_html(srv, token)
        assert "<script>alert(1)</script>" not in html
        assert "&lt;script&gt;" in html
    finally:
        srv.shutdown()


# -- no financial data in logs --------------------------------------------
def test_dashboard_request_leaks_no_financial_data_to_stderr(
        tmp_path, capsys):
    srv, token = _serve(tmp_path, verbose=True)
    try:
        code, _, _ = _raw(srv, "/", {"Authorization": f"Bearer {token}",
                                     "Accept": "text/html"})
        assert code == 200
        err = capsys.readouterr().err
        for leaked in ("WALMART", "ACME PAYROLL", "367.32", "2500.00",
                       "expenses:food:grocery"):
            assert leaked not in err
    finally:
        srv.shutdown()
        srv.server_close()


def test_dashboard_422_leaks_no_journal_content_to_stderr(
        tmp_path, capsys):
    srv, token = _serve(tmp_path, journal_text=_CORRUPT,
                        budget_text=None, verbose=True)
    try:
        code, _ = _get_json(srv, "/", token)
        assert code == 422
        err = capsys.readouterr().err
        assert "not a journal" not in err
        assert "this is not a journal" not in err
    finally:
        srv.shutdown()
        srv.server_close()
