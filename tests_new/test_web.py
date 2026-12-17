"""Web balance tests — per-commodity, never summed across currencies."""
import os
import threading
import urllib.request
import urllib.error
import json

from aledger.core.paths import ensure_organization, journal_file
from aledger.web import make_handler
from aledger.auth import ACL
from http.server import ThreadingHTTPServer


def _serve(tmp_path, token="test-token"):
    os.environ["ALEDGER_DATA"] = str(tmp_path)
    ensure_organization("organization-1")
    journal_file("organization-1").write_text(
        "2026-01-01 Opening\n"
        "    assets:bank:checking  $100.00\n"
        "    assets:cash:ils  ₪1000.00\n"
        "    assets:crypto:btc  0.02000000 BTC\n"
        "    equity:opening-balances  $-100.00\n"
        "    equity:opening-balances  ₪-1000.00\n"
        "    equity:opening-balances  -0.02000000 BTC\n")
    acl = ACL()
    acl.grant("local", "organization-1", "owner")
    handler = make_handler(acl, token, True)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, token


def _get(srv, path, token=None):
    req = urllib.request.Request(
        f"http://127.0.0.1:{srv.server_address[1]}{path}")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_balances_never_sum_across_currencies(tmp_path):
    srv, token = _serve(tmp_path)
    try:
        code, body = _get(
            srv, "/api/balance?organization=organization-1", token)
        assert code == 200
        eq = body["balances"]["equity:opening-balances"]
        # Three separate balances — NOT one summed number.
        assert eq == {"USD": "-100.00", "ILS": "-1000.00",
                      "BTC": "-0.02000000"}
    finally:
        srv.shutdown()


def test_balance_requires_token_and_acl(tmp_path):
    srv, token = _serve(tmp_path)
    try:
        code, _ = _get(srv, "/api/balance?organization=organization-1")
        assert code == 401
        code, _ = _get(srv, "/api/balance?organization=organization-2", token)
        assert code == 403
    finally:
        srv.shutdown()


def _serve_journal(tmp_path, journal_text, token="test-token"):
    """Serve with a given journal body (or None for a missing journal)."""
    os.environ["ALEDGER_DATA"] = str(tmp_path)
    ensure_organization("organization-1")
    if journal_text is not None:
        journal_file("organization-1").write_text(journal_text)
    acl = ACL()
    acl.grant("local", "organization-1", "owner")
    handler = make_handler(acl, token, True)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, token


_CORRUPT = "this is not a journal line at all\n"


def test_health_missing_journal_is_200_journal_ok_false(tmp_path):
    srv, _ = _serve_journal(tmp_path, None)
    try:
        code, body = _get(srv, "/api/health?organization=organization-1")
        assert code == 200
        assert body["journal_ok"] is False
        assert body["transactions"] == 0
    finally:
        srv.shutdown()


def test_health_corrupt_journal_is_200_journal_ok_false(tmp_path):
    srv, _ = _serve_journal(tmp_path, _CORRUPT)
    try:
        code, body = _get(srv, "/api/health?organization=organization-1")
        assert code == 200
        assert body["journal_ok"] is False
    finally:
        srv.shutdown()


def test_corrupt_journal_balance_is_422_json_not_reset(tmp_path):
    srv, token = _serve_journal(tmp_path, _CORRUPT)
    try:
        code, body = _get(
            srv, "/api/balance?organization=organization-1", token)
        assert code == 422
        assert body["error"] == "bad-journal"
        assert body["message"] and body["hint"]
        assert "not a journal" not in json.dumps(body)
    finally:
        srv.shutdown()


def test_corrupt_journal_dashboard_is_422_json(tmp_path):
    srv, token = _serve_journal(tmp_path, _CORRUPT)
    try:
        code, body = _get(srv, "/", token)
        assert code == 422
        assert body["error"] == "bad-journal"
        assert body["message"] and body["hint"]
    finally:
        srv.shutdown()


def test_in_docker_defaults_web_host_to_all_interfaces(monkeypatch):
    monkeypatch.setenv("ALEDGER_IN_DOCKER", "1")
    monkeypatch.delenv("ALEDGER_WEB_HOST", raising=False)
    from aledger.core.config import load_config
    assert load_config()["web"]["host"] == "0.0.0.0"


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


def test_browser_root_without_token_gets_login_page(tmp_path):
    srv, token = _serve(tmp_path)
    try:
        code, _, body = _raw(srv, "/", {"Accept": "text/html"})
        assert code == 200
        assert b"Sign in" in body or b"web token" in body
        assert b"unauthorized" not in body
        # API clients still get the 401 JSON.
        code, _, body = _raw(srv, "/")
        assert code == 401
        assert json.loads(body) == {
            "error": "unauthorized: Bearer token required"}
    finally:
        srv.shutdown()


def test_login_sets_cookie_then_dashboard_loads(tmp_path):
    srv, token = _serve(tmp_path)
    try:
        code, _, _ = _raw(
            srv, "/login", {"Content-Type": "application/json"},
            json.dumps({"token": "wrong"}).encode(), "POST")
        assert code == 401
        code, headers, _ = _raw(
            srv, "/login", {"Content-Type": "application/json"},
            json.dumps({"token": token}).encode(), "POST")
        assert code == 200
        cookie = headers.get("Set-Cookie", "")
        assert "aledger-token=" in cookie and "HttpOnly" in cookie
        code, _, body = _raw(srv, "/", {"Cookie": cookie.split(";")[0]})
        assert code == 200
        assert b"ALedger" in body
        code, body = _get(srv, "/api/balance?organization=organization-1",
                          token=None)
        assert code == 401
    finally:
        srv.shutdown()


def test_single_user_bypasses_token_and_acl(tmp_path):
    """--single-user (testing only): no token, no users.yaml check —
    GET / and /api/balance work unauthenticated for local."""
    os.environ["ALEDGER_DATA"] = str(tmp_path)
    ensure_organization("organization-1")
    journal_file("organization-1").write_text(
        "2026-01-01 Opening\n"
        "    assets:bank:checking  $100.00\n"
        "    equity:opening-balances  $-100.00\n")
    acl = ACL()
    handler = make_handler(acl, "test-token", False, single_user=True)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        code, _, body = _raw(srv, "/")
        assert code == 200
        assert b"ALedger" in body
        code, body = _get(srv, "/api/balance?organization=organization-1")
        assert code == 200
        assert body["balances"]["assets:bank:checking"] == {"USD": "100.00"}
    finally:
        srv.shutdown()


def test_single_user_flag_parses_both_positions():
    from aledger.cli import _build_parser
    for argv in (["web", "--single-user"], ["--single-user", "web"]):
        assert _build_parser().parse_args(argv).single_user is True
    assert _build_parser().parse_args(["web"]).single_user is False


def test_explicit_web_host_wins_over_in_docker(monkeypatch):
    monkeypatch.setenv("ALEDGER_IN_DOCKER", "1")
    monkeypatch.setenv("ALEDGER_WEB_HOST", "127.0.0.1")
    from aledger.core.config import load_config
    assert load_config()["web"]["host"] == "127.0.0.1"
