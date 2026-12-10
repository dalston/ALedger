"""Web balance tests — per-commodity, never summed across currencies."""
import os
import threading
import urllib.request
import urllib.error
import json

from aledger.core.paths import ensure_household, journal_file
from aledger.web import make_handler
from aledger.auth import ACL
from http.server import ThreadingHTTPServer


def _serve(tmp_path, token="test-token", journal=None):
    os.environ["ALEDGER_DATA"] = str(tmp_path)
    ensure_household("household-1")
    if journal is not None:
        journal_file("household-1").write_text(journal)
    acl = ACL()
    acl.grant("local", "household-1", "owner")
    handler = make_handler(acl, token, True)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, token


_GOOD_JOURNAL = (
    "2026-01-01 Opening\n"
    "    assets:bank:checking  $100.00\n"
    "    assets:cash:ils  ₪1000.00\n"
    "    assets:crypto:btc  0.02000000 BTC\n"
    "    equity:opening-balances  $-100.00\n"
    "    equity:opening-balances  ₪-1000.00\n"
    "    equity:opening-balances  -0.02000000 BTC\n")

# Not a journal at all: unparseable line + unbalanced txn. The old
# handler raised here and the connection reset (curl (56)); the new
# handler must answer 500 JSON on data routes and 200 on /api/health.
_CORRUPT_JOURNAL = (
    "2026-01-01 Opening\n"
    "    assets:bank:checking  $100.00\n"
    "    equity:opening-balances  $-50.00\n"
    "this line is not a journal line at all\n")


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
    srv, token = _serve(tmp_path, journal=_GOOD_JOURNAL)
    try:
        code, body = _get(
            srv, "/api/balance?household=household-1", token)
        assert code == 200
        eq = body["balances"]["equity:opening-balances"]
        # Three separate balances — NOT one summed number.
        assert eq == {"USD": "-100.00", "ILS": "-1000.00",
                      "BTC": "-0.02000000"}
    finally:
        srv.shutdown()


def test_balance_requires_token_and_acl(tmp_path):
    srv, token = _serve(tmp_path, journal=_GOOD_JOURNAL)
    try:
        code, _ = _get(srv, "/api/balance?household=household-1")
        assert code == 401
        code, _ = _get(srv, "/api/balance?household=household-2", token)
        assert code == 403
    finally:
        srv.shutdown()


def test_health_missing_journal_is_ok(tmp_path):
    # No journal file at all: liveness must still answer 200.
    srv, _ = _serve(tmp_path)
    try:
        code, body = _get(srv, "/api/health?household=household-1")
        assert code == 200
        assert body["status"] == "ok"
        assert body["transactions"] == 0
        assert body["journal_ok"] is False
    finally:
        srv.shutdown()


def test_health_corrupt_journal_is_ok(tmp_path):
    srv, _ = _serve(tmp_path, journal=_CORRUPT_JOURNAL)
    try:
        code, body = _get(srv, "/api/health?household=household-1")
        assert code == 200
        assert body["status"] == "ok"
        assert body["transactions"] == 0
        assert body["journal_ok"] is False
    finally:
        srv.shutdown()


def test_corrupt_journal_returns_500_json_not_reset(tmp_path):
    # Regression: an unparseable journal used to raise inside the
    # handler, closing the connection with no response (curl (56)).
    srv, token = _serve(tmp_path, journal=_CORRUPT_JOURNAL)
    try:
        code, body = _get(srv, "/api/balance?household=household-1", token)
        assert code == 500
        assert body == {"error": "internal_error"}
        # Raw journal content must never leak into the error body.
        assert "Opening" not in json.dumps(body)
        code, body = _get(srv, "/?household=household-1", token)
        assert code == 500
        assert body == {"error": "internal_error"}
    finally:
        srv.shutdown()


def test_config_web_host_defaults(monkeypatch, tmp_path):
    # Native: loopback. Inside Docker (ALEDGER_IN_DOCKER=1): all
    # interfaces, so the Docker port-mapping can reach the server.
    # An explicit ALEDGER_WEB_HOST still wins over the container default.
    from aledger.core.config import load_config
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    monkeypatch.delenv("ALEDGER_WEB_HOST", raising=False)
    monkeypatch.delenv("ALEDGER_IN_DOCKER", raising=False)
    assert load_config()["web"]["host"] == "127.0.0.1"
    monkeypatch.setenv("ALEDGER_IN_DOCKER", "1")
    assert load_config()["web"]["host"] == "0.0.0.0"
    monkeypatch.setenv("ALEDGER_WEB_HOST", "127.0.0.1")
    assert load_config()["web"]["host"] == "127.0.0.1"
