"""Remote client tests — fake HTTP server on 127.0.0.1, no network/Docker.

Happy paths run against the real web handler (make_handler) over a
synthetic journal; error paths use a stub handler or a closed port.
"""
import json
import threading
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from aledger.auth import ACL
from aledger.core.paths import ensure_organization, journal_file
from aledger.remote import (RemoteClient, RemoteError, mask_token,
                            resolve_base_url, resolve_token)
from aledger.remote_cmd import main as remote_main
from aledger.web import make_handler

TOKEN = "test-token-abcdef1234"

JOURNAL = (
    "2026-01-01 Opening\n"
    "    assets:bank:checking  $1000.00\n"
    "    equity:opening-balances  $-1000.00\n"
    "2026-01-02 GROCERY STORE\n"
    "    assets:bank:checking  $-50.00\n"
    "    expenses:food:grocery  $50.00\n"
    "2026-01-03 SALARY\n"
    "    assets:bank:checking  $2000.00\n"
    "    income:salary  $-2000.00\n")


def _serve(tmp_path, monkeypatch):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    ensure_organization("organization-1")
    journal_file("organization-1").write_text(JOURNAL)
    acl = ACL()
    acl.grant("local", "organization-1", "owner")
    acl.grant("local", "organization-2", "viewer")
    handler = make_handler(acl, TOKEN, True)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def _client(url):
    return RemoteClient(base_url=url, token=TOKEN)


def test_health_balance_transactions_organizations(tmp_path, monkeypatch):
    srv, url = _serve(tmp_path, monkeypatch)
    try:
        client = _client(url)
        health = client.health()
        assert health["status"] == "ok"
        assert health["organization"] == "organization-1"
        assert health["transactions"] == 3

        bal = client.balance()
        checking = bal["balances"]["assets:bank:checking"]["USD"]
        assert isinstance(checking, Decimal)
        assert checking == Decimal("2950.00")

        txns = client.transactions(limit=2)
        assert [t["date"] for t in txns["transactions"]] == [
            "2026-01-03", "2026-01-02"]  # newest first
        first = txns["transactions"][0]
        assert first["description"] == "SALARY"
        amounts = [p["amount"] for p in first["postings"]]
        assert all(isinstance(a, Decimal) for a in amounts)
        assert amounts[0] == Decimal("2000.00")

        rows = client.organizations()
        assert rows == [{"organization": "organization-1", "role": "owner",
                         "name": "organization-1", "archived": False},
                        {"organization": "organization-2", "role": "viewer",
                         "name": "organization-2", "archived": False}]

        chk = client.check()
        assert chk["status"] == "ok" and chk["transactions"] == 3
    finally:
        srv.shutdown()


def test_401_actionable_and_403_cross_organization(tmp_path, monkeypatch):
    srv, url = _serve(tmp_path, monkeypatch)
    try:
        bad = RemoteClient(base_url=url, token="wrong-token")
        with pytest.raises(RemoteError) as exc:
            bad.balance()
        assert "401" in str(exc.value)
        assert "ALEDGER_WEB_TOKEN" in str(exc.value)
        assert "wrong-token" not in str(exc.value)  # never echoed
    finally:
        srv.shutdown()


def test_403_denied_organization(tmp_path, monkeypatch):
    srv, url = _serve(tmp_path, monkeypatch)
    try:
        with pytest.raises(RemoteError) as exc:
            _client(url).balance("organization-9")
        assert "403" in str(exc.value)
        assert "cross-organization" in str(exc.value)
    finally:
        srv.shutdown()


def test_connection_refused_names_docker_compose():
    client = RemoteClient(base_url="http://127.0.0.1:1", token="x",
                          timeout=2)
    with pytest.raises(RemoteError) as exc:
        client.health()
    assert "docker compose up" in str(exc.value)
    assert "127.0.0.1:1" in str(exc.value)


def test_token_masking_in_cli_output(tmp_path, monkeypatch, capsys):
    srv, url = _serve(tmp_path, monkeypatch)
    try:
        rc = remote_main(["--url", url, "--token", TOKEN, "status"])
        assert rc == 0
        out = capsys.readouterr().out
        assert TOKEN not in out
        assert TOKEN[-4:] in out  # only last 4 chars shown
        assert mask_token(TOKEN) == f"…{TOKEN[-4:]}"
        assert mask_token(None) == "(none)"
    finally:
        srv.shutdown()


def test_env_url_override_and_explicit_wins(tmp_path, monkeypatch):
    srv, url = _serve(tmp_path, monkeypatch)
    try:
        monkeypatch.setenv("ALEDGER_URL", url)
        assert resolve_base_url() == url
        assert RemoteClient(token=TOKEN).base_url == url
        # Explicit arg beats env.
        assert RemoteClient(base_url="http://127.0.0.1:9",
                            token=TOKEN).base_url == "http://127.0.0.1:9"
        monkeypatch.delenv("ALEDGER_URL")
        assert resolve_base_url() == "http://127.0.0.1:8080"
    finally:
        srv.shutdown()


def test_token_from_file(tmp_path, monkeypatch):
    monkeypatch.delenv("ALEDGER_WEB_TOKEN", raising=False)
    token_file = tmp_path / "config" / ".web-token"
    token_file.parent.mkdir(parents=True, exist_ok=True)
    token_file.write_text("file-token-zz99\n")
    assert resolve_token(data_root=tmp_path) == "file-token-zz99"
    monkeypatch.setenv("ALEDGER_WEB_TOKEN", "env-token-aa11")
    assert resolve_token(data_root=tmp_path) == "env-token-aa11"


class _ImportHandler(BaseHTTPRequestHandler):
    seen_auth = None
    seen_body = b""

    def log_message(self, *args):
        pass

    def do_POST(self):
        _ImportHandler.seen_auth = self.headers.get("Authorization")
        length = int(self.headers.get("Content-Length", "0"))
        _ImportHandler.seen_body = self.rfile.read(length)
        if _ImportHandler.seen_auth != f"Bearer {TOKEN}":
            self.send_response(401)
        else:
            self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"imported": 2}).encode())


def _stub_server(handler_cls):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def test_import_csv_posts_multipart_with_token(tmp_path):
    srv, url = _stub_server(_ImportHandler)
    try:
        csv_path = tmp_path / "in.csv"
        csv_path.write_text("date,description,amount\n01/02/2026,SHOP,-5\n")
        result = _client(url).import_csv(csv_path, organization="organization-1")
        assert result["imported"] == 2
        assert _ImportHandler.seen_auth == f"Bearer {TOKEN}"
        assert b"SHOP" in _ImportHandler.seen_body
        assert b"organization-1" in _ImportHandler.seen_body
    finally:
        srv.shutdown()


def test_import_csv_against_real_server(tmp_path, monkeypatch):
    """POST /api/import is token-gated and runs the CLI import pipeline."""
    srv, url = _serve(tmp_path, monkeypatch)
    try:
        src = (Path(__file__).resolve().parents[1] / "data-example"
               / "prosperity-2026-01.csv")
        csv_path = tmp_path / "prosperity-2026-01.csv"
        csv_path.write_bytes(src.read_bytes())
        result = _client(url).import_csv(csv_path, organization="organization-1")
        assert result["imported"] == 25
        assert result["skipped_duplicates"] == 0
        from aledger.journal import parse_file
        assert len(parse_file(journal_file("organization-1"))) == 3 + 25
        # The client's local CSV stays put (the server archives its
        # own uploaded copy under imported/).
        assert csv_path.is_file()
        assert list((tmp_path / "organizations" / "organization-1"
                     / "imported").glob("*.csv"))
        # Wrong token -> 401, no import.
        bad = RemoteClient(base_url=url, token="wrong-token")
        csv2 = tmp_path / "again.csv"
        csv2.write_bytes(src.read_bytes())
        with pytest.raises(RemoteError) as exc:
            bad.import_csv(csv2, organization="organization-1")
        assert "401" in str(exc.value)
    finally:
        srv.shutdown()


def test_remote_import_subcommand_imports(tmp_path, monkeypatch, capsys):
    srv, url = _serve(tmp_path, monkeypatch)
    try:
        src = (Path(__file__).resolve().parents[1] / "data-example"
               / "prosperity-2026-01.csv")
        csv_path = tmp_path / "prosperity-2026-01.csv"
        csv_path.write_bytes(src.read_bytes())
        rc = remote_main(["--url", url, "--token", TOKEN, "import",
                          str(csv_path), "--organization", "organization-1"])
        assert rc == 0
        out = capsys.readouterr().out
        assert "25 imported" in out
        assert "archived to" in out
    finally:
        srv.shutdown()
