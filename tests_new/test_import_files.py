"""test_import_files — Import Upload/Imports tabs: org import/
listing, source_file preview/confirm/undo, confinement,
symlink/oversize/viewer/archived gates. Synthetic data only."""
from __future__ import annotations

import json
import os
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from aledger.auth import ACL
from aledger.core.paths import (ensure_organization, journal_file,
                                organization_root)
from aledger.org import archive_organization
from aledger.services.import_files import (ImportFileError,
                                          list_import_files,
                                          read_import_file)
from aledger.web import make_handler
from aledger.web.import_page import render_import_content

ORG = "organization-1"
STATIC = Path(__file__).parent.parent / "lib/aledger/web/static"
CSV = ("Date,Description,Amount\n"
       "2026-01-03,EXAMPLE CORP PAYROLL,1000.00\n"
       "2026-01-04,UNKNOWN MERCHANT XYZ,-10.00\n")
JOURNAL = ("2026-01-02 WALMART\n"
           "    assets:bank:checking  $-90.41\n"
           "    expenses:food:grocery  $90.41\n")


def _org(tmp_path):
    os.environ["ALEDGER_DATA"] = str(tmp_path)
    ensure_organization(ORG)
    journal_file(ORG).write_text(JOURNAL)
    root = organization_root(ORG)
    (root / "import").mkdir(parents=True, exist_ok=True)
    return root


def _serve(tmp_path, role="owner"):
    root = _org(tmp_path)
    acl = ACL()
    acl.grant("local", ORG, role)
    srv = ThreadingHTTPServer(
        ("127.0.0.1", 0), make_handler(acl, "test-token", True))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, root


def _req(srv, method, path, body=None):
    req = urllib.request.Request(
        f"http://127.0.0.1:{srv.server_address[1]}{path}",
        data=json.dumps(body).encode() if body is not None else None,
        method=method,
        headers={"Content-Type": "application/json",
                 "Authorization": "Bearer " + "test" + "-token"})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


# -- service: listing / confinement --------------------------------

def test_list_newest_first_and_exclusions(tmp_path):
    root = _org(tmp_path)
    imp = root / "import"
    (imp / "old.csv").write_text(CSV)
    (imp / "new.csv").write_text(CSV)
    os.utime(imp / "old.csv", (1000, 1000))
    os.utime(imp / "new.csv", (2000, 2000))
    (imp / ".hidden.csv").write_text(CSV)
    (imp / "notes.md").write_text("x")
    (imp / "sub").mkdir()
    (imp / "link.csv").symlink_to(imp / "new.csv")
    files = list_import_files(root)
    assert [f["name"] for f in files] == ["new.csv", "old.csv"]
    assert files[0]["size"] == len(CSV.encode())
    assert files[0]["modified"] and not files[0]["too_large"]


def test_read_traversal_symlink_oversize(tmp_path):
    root = _org(tmp_path)
    imp = root / "import"
    (imp / "bank.csv").write_text(CSV)
    outside = tmp_path / "secret.csv"
    outside.write_text(CSV)
    (imp / "escape.csv").symlink_to(outside)
    (imp / "big.csv").write_bytes(b"x" * (5 * 1024 * 1024 + 1))
    assert read_import_file(root, "bank.csv")[1] == CSV
    for bad in ("../secret.csv", "sub/bank.csv", "..\\bank.csv",
                "/etc/passwd.csv", "escape.csv", ".hidden.csv",
                "bank.exe", ""):
        with pytest.raises(ImportFileError):
            read_import_file(root, bad)
    with pytest.raises(ImportFileError) as exc:
        read_import_file(root, "big.csv")
    assert exc.value.code == "csv-too-large"
    listed = {f["name"]: f for f in list_import_files(root)}
    assert listed["big.csv"]["too_large"] is True
    assert "escape.csv" not in listed


# -- API: list / preview / confirm / undo ---------------------------

def test_api_source_file_round_trip_archives_and_undo_restores(
        tmp_path):
    srv, root = _serve(tmp_path)
    try:
        (root / "import" / "bank.csv").write_text(CSV)
        code, body = _req(srv, "GET",
                          f"/api/import/files?organization={ORG}")
        assert code == 200, body
        assert [f["name"] for f in body["files"]] == ["bank.csv"]
        code, preview = _req(srv, "POST", "/api/import/preview", {
            "organization": ORG, "source_file": "bank.csv"})
        assert code == 200, preview
        assert preview["source_file"] == "bank.csv"
        assert preview["rows"][0]["account"]
        assert preview["accounts"] == preview["categories"]
        assert (root / "import" / "bank.csv").exists()  # preview
        code, done = _req(srv, "POST", "/api/import/confirm", {
            "organization": ORG, "source_file": "bank.csv",
            "rows": [{"index": 1,
                      "account": "expenses:household",
                      "include": True}]})
        assert code == 200, done
        assert done["imported"] == 2
        assert done["archived_to"] == "bank.csv"
        assert not (root / "import" / "bank.csv").exists()
        assert (root / "imported" / "bank.csv").exists()
        code, undone = _req(srv, "POST", "/api/import/undo", {
            "organization": ORG, "import_id": done["import_id"]})
        assert code == 200 and undone["removed"] == 2
        assert undone["restored_file"] == "bank.csv"
        assert (root / "import" / "bank.csv").exists()
    finally:
        srv.shutdown()


def test_api_traversal_and_oversize(tmp_path):
    srv, root = _serve(tmp_path)
    try:
        (root / "import" / "big.csv").write_bytes(
            b"x" * (5 * 1024 * 1024 + 1))
        code, _ = _req(srv, "POST", "/api/import/preview", {
            "organization": ORG, "source_file": "../bank.csv"})
        assert code == 400
        code, body = _req(srv, "POST", "/api/import/preview", {
            "organization": ORG, "source_file": "big.csv"})
        assert code == 413 and body["code"] == "csv-too-large"
        code, _ = _req(srv, "POST", "/api/import/preview", {
            "organization": ORG, "source_file": "missing.csv"})
        assert code == 404
    finally:
        srv.shutdown()


def test_api_viewer_and_archived_denied(tmp_path):
    srv, root = _serve(tmp_path, role="viewer")
    try:
        (root / "import" / "bank.csv").write_text(CSV)
        code, _ = _req(srv, "GET",
                       f"/api/import/files?organization={ORG}")
        assert code == 403  # same gate as upload
        code, _ = _req(srv, "POST", "/api/import/preview", {
            "organization": ORG, "source_file": "bank.csv"})
        assert code == 403
    finally:
        srv.shutdown()
    srv, root = _serve(tmp_path)
    try:
        (root / "import" / "bank.csv").write_text(CSV)
        archive_organization(None, ORG)
        code, _ = _req(srv, "GET",
                       f"/api/import/files?organization={ORG}")
        assert code in (400, 403, 409)
        code, _ = _req(srv, "POST", "/api/import/confirm", {
            "organization": ORG, "source_file": "bank.csv"})
        assert code in (400, 403, 409)
        assert (root / "import" / "bank.csv").exists()
    finally:
        srv.shutdown()


# -- page / JS contract ----------------------------------------------

def test_tabs_upload_default_and_imports_panel():
    html = render_import_content(
        {"organization": ORG, "accounts": []}, can_write=True)
    assert 'id="import-tab-btn-upload"' in html
    assert 'aria-selected="true" aria-controls="import-tab-upload"' \
        in html  # Upload is the default tab
    assert 'id="import-tab-imports" role="tabpanel" hidden' in html
    assert "CSV file from your bank (max 5 MB)" in html
    assert "Files in the Imports folder" in html
    assert "No CSV files in the" in html  # empty state
    assert "imported/" in html  # source-file fate stated
    assert "Category" not in html
    viewer = render_import_content(
        {"organization": ORG, "accounts": []}, can_write=False)
    assert 'id="import-files-refresh" disabled' in viewer
    js = (STATIC / "import.js").read_text()
    for needle in ("/api/import/files", "source_file",
                   "import-tab-btn-imports", "showTab",
                   "archived_to", "restored_file"):
        assert needle in js, needle
