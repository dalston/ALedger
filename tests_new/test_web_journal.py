"""Files Editor web slice (was Journal): page/API contract, ACL, degraded.

services.files / services.lint are slice A; mocked here via
sys.modules (routes import them lazily). At merge, the real
modules replace the mocks — the HTTP contract must not change.
"""
import json
import os
import sys
import threading
import types
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from aledger.auth import ACL
from aledger.core.paths import ensure_organization, journal_file
from aledger.org import save_metadata
from aledger.web import make_handler
from aledger.web.errors import error_html
from aledger.web.journal_page import build_vimrc

MAIN = "organizations/organization-1/journal/main.journal"
LINT = [{"file": MAIN, "line": 2, "col": 1, "severity": "error",
         "code": "bad-journal", "message": "cannot parse line",
         "hint": "fix the line"}]
WRITES = []


def _mock_services(monkeypatch):
    files = types.ModuleType("aledger.services.files")
    lint = types.ModuleType("aledger.services.lint")
    files.file_tree = lambda root: [
        {"name": "organizations", "kind": "dir", "children": [
            {"name": "organization-1", "kind": "dir",
             "children": [
                 {"name": "journal", "kind": "dir", "children": [
                     {"name": "main.journal", "kind": "file",
                      "relpath": MAIN}]}]}]},
        {"name": ".web-token", "kind": "file",
         "relpath": "config/.web-token", "locked": True},
        {"name": "blob.bin", "kind": "file",
         "relpath": "blob.bin", "binary": True}]
    files.read_file = lambda root, rel: {
        "relpath": rel, "text": "2026-01-01 X\nbroken\n"}
    def write_file(root, rel, text):
        WRITES.append((rel, text))
        return {"relpath": rel, "backup": rel + ".bak",
                "lint": LINT}
    files.write_file = write_file
    lint.lint_tree = lambda root: list(LINT)
    lint.lint_file = lambda root, rel: list(LINT)
    lint.lint_text = lambda rel, text: list(LINT)
    lint.format_quickfix = lambda items: "\n".join(
        f"{i['file']}:{i['line']}:{i['col']}: "
        f"{i['severity']}: {i['message']}" for i in items)
    monkeypatch.setitem(sys.modules,
                        "aledger.services.files", files)
    monkeypatch.setitem(sys.modules,
                        "aledger.services.lint", lint)
    # Routes do `from ..services import files` — the package
    # attribute wins over sys.modules once the real module loaded.
    import aledger.services as services_pkg
    monkeypatch.setattr(services_pkg, "files", files, raising=False)
    monkeypatch.setattr(services_pkg, "lint", lint, raising=False)


@pytest.fixture()
def srv(tmp_path, monkeypatch):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    _mock_services(monkeypatch)
    WRITES.clear()
    ensure_organization("organization-1")
    journal_file("organization-1").write_text("broken line\n")
    ensure_organization("organization-2")
    save_metadata("organization-2",
                  {"id": "organization-2", "name": "Old",
                   "archived_at": "2026-01-01T00:00:00Z"})
    acl = ACL()
    acl.grant("local", "organization-1", "owner")
    acl.grant("ed", "organization-1", "editor")
    acl.grant("view", "organization-1", "viewer")
    acl.grant("local", "organization-2", "owner")
    handler = make_handler(acl, "tok", True)
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever,
                     daemon=True).start()
    yield server
    server.shutdown()


def _req(srv, path, method="GET", user="local", body=None,
         headers=None, token="tok"):
    req = urllib.request.Request(
        f"http://127.0.0.1:{srv.server_address[1]}{path}",
        method=method,
        data=json.dumps(body).encode() if body is not None
        else (b"" if method == "POST" else None))
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    if user:
        req.add_header("X-User", user)
    if body is not None:
        req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    opener = urllib.request.build_opener(NoRedirect)
    try:
        with opener.open(req, timeout=5) as r:
            hdrs = {}
            for k, v in r.headers.items():
                hdrs[k] = hdrs[k] + ", " + v if k in hdrs else v
            return r.status, hdrs, r.read().decode()
    except urllib.error.HTTPError as e:
        hdrs = {}
        for k, v in e.headers.items():
            hdrs[k] = hdrs[k] + ", " + v if k in hdrs else v
        return e.code, hdrs, e.read().decode()


def test_journal_page_markup_and_headers(srv):
    # Old URL redirects to canonical /files, query preserved.
    code, headers, _ = _req(
        srv, "/journal?organization=organization-1",
        headers={"Accept": "text/html"})
    assert code == 303
    assert headers["Location"] == \
        "/files?organization=organization-1"
    code, headers, body = _req(
        srv, "/files?organization=organization-1",
        headers={"Accept": "text/html"})
    assert code == 200
    assert "Files Editor" in body
    assert 'data-view="files"' in body
    assert headers["Cross-Origin-Opener-Policy"] == "same-origin"
    assert headers["Cross-Origin-Embedder-Policy"] == \
        "require-corp"
    for marker in ('id="journal-tree"', 'id="journal-quickfix"',
                   'id="journal-text"', 'id="vim-canvas"',
                   'id="journal-readonly"', "Re-lint",
                   "/static/journal.js",
                   "/static/journal-editor.js",
                   "/static/journal-vim.js", "vim-wasm"):
        assert marker in body, marker
    # COOP/COEP only on the editor route, not app pages.
    code, headers, _ = _req(srv, "/api/health")
    assert "Cross-Origin-Embedder-Policy" not in headers


def test_viewer_denied_everywhere(srv):
    for path, method, body in (
            ("/files?organization=organization-1", "GET", None),
            ("/api/files/tree?organization=organization-1",
             "GET", None),
            (f"/api/files/read?path={MAIN}"
             "&organization=organization-1", "GET", None),
            ("/api/files/write?organization=organization-1",
             "POST", {"path": MAIN, "text": "x"}),
            ("/api/lint?organization=organization-1",
             "GET", None)):
        code, _, raw = _req(srv, path, method, user="view",
                            body=body)
        assert code == 403, (path, code)
        assert json.loads(raw)["code"] == "forbidden"
    assert WRITES == []


def test_tree_read_write_lint_contract(srv):
    code, _, raw = _req(
        srv, "/api/files/tree?organization=organization-1",
        user="ed")
    data = json.loads(raw)
    assert code == 200 and data["counts"] == {"error": 1}
    flat = json.dumps(data["tree"])
    assert '"locked": true' in flat and '"binary": true' in flat
    code, _, raw = _req(
        srv, f"/api/files/read?path={MAIN}"
             "&organization=organization-1")
    data = json.loads(raw)
    assert data["text"].startswith("2026-01-01")
    assert data["lint"][0]["line"] == 2
    # Saving a broken file is allowed, with errors surfaced.
    code, _, raw = _req(
        srv, "/api/files/write?organization=organization-1",
        method="POST", body={"path": MAIN, "text": "still bad\n"})
    data = json.loads(raw)
    assert code == 200 and data["saved_with_errors"] is True
    assert data["backup"].endswith(".bak")
    assert WRITES == [(MAIN, "still bad\n")]
    code, _, raw = _req(
        srv, "/api/lint?organization=organization-1",
        method="POST", body={"path": MAIN, "text": "x"})
    assert json.loads(raw)["lint"][0]["code"] == "bad-journal"
    code, _, raw = _req(
        srv, "/api/lint?organization=organization-1")
    assert MAIN in json.loads(raw)["quickfix"]


def test_archived_org_files_read_only(srv):
    rel = "organizations/organization-2/journal/main.journal"
    code, _, raw = _req(
        srv, "/api/files/write?organization=organization-1",
        method="POST", body={"path": rel, "text": "x"})
    assert code == 409
    assert json.loads(raw)["code"] == "archived"
    assert WRITES == []


def test_error_page_buttons_and_ignore_flow(srv):
    page = error_html(422, "bad-journal", "line 2: cannot parse",
                      "fix it").decode()
    assert "Open Files Editor" in page
    assert "Ignore errors and continue" in page
    assert 'action="/files/ignore"' in page
    # Broken journal: dashboard 422s (HTML) without the flag.
    code, _, body = _req(
        srv, "/?organization=organization-1",
        headers={"Accept": "text/html"})
    assert code == 422 and "Open Files Editor" in body
    # Ignore: session cookie (no Max-Age), redirect home.
    code, headers, _ = _req(srv, "/files/ignore",
                            method="POST")
    assert code in (200, 303)
    cookie = headers.get("Set-Cookie", "")
    assert "aledger-ignore-errors=1" in cookie
    assert "Max-Age" not in cookie and "Expires" not in cookie
    flag = {"Cookie": "aledger-ignore-errors=1",
            "Accept": "text/html"}
    code, _, body = _req(srv, "/?organization=organization-1",
                         headers=flag)
    assert code == 200
    assert "Degraded" in body and "Revoke ignore" in body
    assert "Open Files Editor" in body
    code, _, raw = _req(
        srv, "/api/balance?organization=organization-1",
        headers={"Cookie": "aledger-ignore-errors=1"})
    data = json.loads(raw)
    assert code == 200 and data["degraded"] is True
    # Editor stays reachable regardless of journal state/flag.
    code, _, _ = _req(srv, "/files?organization=organization-1",
                      headers=flag)
    assert code == 200
    # Logout clears the ignore flag too.
    code, headers, _ = _req(srv, "/logout", method="POST")
    assert "aledger-ignore-errors=;" in \
        headers.get("Set-Cookie", "")


def test_nav_entry_only_for_writers(srv, tmp_path):
    journal_file("organization-1").write_text(
        "2026-01-01 Opening\n"
        "    assets:cash  $1.00\n"
        "    equity:opening-balances  $-1.00\n")
    code, _, body = _req(
        srv, "/?organization=organization-1",
        headers={"Accept": "text/html"})
    assert code == 200 and 'data-view="files"' in body
    assert 'aria-label="Files"' in body
    code, _, body = _req(
        srv, "/?organization=organization-1", user="view",
        headers={"Accept": "text/html"})
    assert code == 200 and 'data-view="files"' not in body


def test_vimrc_contract():
    vimrc = build_vimrc()
    for marker in ("BufWritePost", "jsevalfunc", "copen",
                   "tree.txt", "quickfix.txt", "AledgerEdit",
                   "hledger.vim", "aledger-rules.vim",
                   "runtimepath^=/.vim"):
        assert marker in vimrc, marker
    assert "set readonly" in build_vimrc(readonly=True)


def test_static_assets_whitelisted(srv):
    for name in ("journal.css", "journal.js",
                 "journal-core.js", "journal-cursor.js",
                 "journal-editor.js", "journal-vim.js"):
        code, _, body = _req(srv, f"/static/{name}", token=None,
                             user=None)
        assert code == 200 and body, name
    css = _req(srv, "/static/journal.css", token=None,
               user=None)[2]
    assert "44px" in css and "border:" not in css
    editor = _req(srv, "/static/journal-editor.js", token=None,
                  user=None)[2]
    for marker in ("marks", "registers", ":w"):
        assert marker in editor
