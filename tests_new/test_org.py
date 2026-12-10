"""Organization CRUD + archive lifecycle + migration tests."""
import json
import os
import threading
import urllib.request
import urllib.error
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest
import yaml

from aledger.auth import ACL
from aledger.cli import main as cli_main
from aledger.core.paths import ensure_organization, journal_file
from aledger.org import (archive_organization, create_organization,
                         delete_organization, get_organization,
                         is_archived, legacy_layout_exists,
                         list_organizations, migrate_legacy,
                         rename_organization, restore_organization)
from aledger.org.cli import main as org_main
from aledger.web import make_handler


def _root(tmp_path, monkeypatch):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    return tmp_path


def test_create_list_show(tmp_path, monkeypatch):
    root = _root(tmp_path, monkeypatch)
    meta = create_organization(root, "acme", name="Acme Corp",
                               description="test org")
    assert meta["id"] == "acme" and meta["name"] == "Acme Corp"
    assert meta["created_at"] and meta["archived_at"] is None
    assert (root / "organizations" / "acme" / "config"
            / "metadata.yaml").is_file()
    assert [m["id"] for m in list_organizations(root)] == ["acme"]
    assert get_organization("acme", root)["notes"] == "test org"
    assert org_main(["create", "beta"]) == 0
    assert [m["id"] for m in list_organizations(root)] == ["acme", "beta"]
    with pytest.raises(FileExistsError):
        create_organization(root, "acme")
    with pytest.raises(ValueError):
        create_organization(root, "../escape")


def test_cli_create_list_show_rename(tmp_path, monkeypatch, capsys):
    _root(tmp_path, monkeypatch)
    assert cli_main(["org", "create", "acme", "--name", "Acme"]) == 0
    assert cli_main(["org", "list"]) == 0
    assert "acme" in capsys.readouterr().out
    assert cli_main(["org", "show", "acme"]) == 0
    assert cli_main(["org", "rename", "acme", "acme-2"]) == 0
    assert (tmp_path / "organizations" / "acme-2").is_dir()
    assert not (tmp_path / "organizations" / "acme").exists()
    meta = get_organization("acme-2", tmp_path)
    assert meta["id"] == "acme-2" and meta["name"] == "Acme"
    assert cli_main(["org", "rename", "acme-2", "acme-2"]) == 1
    assert cli_main(["org", "show", "missing"]) == 1


def test_rename_updates_acl_grants_and_default(tmp_path, monkeypatch):
    root = _root(tmp_path, monkeypatch)
    create_organization(root, "old")
    users = root / "config" / "users.yaml"
    users.parent.mkdir(parents=True, exist_ok=True)
    users.write_text(yaml.safe_dump(
        {"users": {"alice": {"organizations": {"old": "owner"}}}}))
    (root / "config" / "aledger.yaml").write_text(
        yaml.safe_dump({"organizations": {"default": "old"}}))
    rename_organization(root, "old", "new")
    acl = ACL.from_mapping(yaml.safe_load(users.read_text()))
    assert acl.role("alice", "new") == "owner"
    assert acl.role("alice", "old") is None
    assert yaml.safe_load(
        (root / "config" / "aledger.yaml").read_text()
    )["organizations"]["default"] == "new"


def test_archive_restore_excludes_from_default_list(tmp_path, monkeypatch):
    root = _root(tmp_path, monkeypatch)
    create_organization(root, "a")
    create_organization(root, "b")
    assert archive_organization(root, "a")["archived"] is True
    assert is_archived("a", root) is True
    assert [m["id"] for m in list_organizations(root)] == ["b"]
    assert [m["id"] for m in list_organizations(root, include_archived=True)] \
        == ["a", "b"]
    with pytest.raises(ValueError):
        archive_organization(root, "a")  # already archived
    assert restore_organization(root, "a")["archived"] is False
    assert [m["id"] for m in list_organizations(root)] == ["a", "b"]
    with pytest.raises(ValueError):
        restore_organization(root, "a")  # not archived


def test_delete_moves_to_trash_not_rm(tmp_path, monkeypatch):
    root = _root(tmp_path, monkeypatch)
    create_organization(root, "gone", name="Gone")
    journal_file("gone").write_text("2026-01-01 X\n    a  $1.00\n    b  $-1.00\n")
    result = delete_organization(root, "gone")
    assert not (root / "organizations" / "gone").exists()
    trashed = Path(result["trashed_to"])
    assert trashed.is_dir()
    assert (trashed / "journal" / "main.journal").is_file()
    assert (trashed / "DELETED.txt").is_file()
    assert "mv " in result["recovery"]
    # Recovery: move it back.
    trashed.rename(root / "organizations" / "gone")
    assert get_organization("gone", root)["name"] == "Gone"
    with pytest.raises(FileNotFoundError):
        delete_organization(root, "gone-missing")


def test_archived_org_blocks_cli_import_write(tmp_path, monkeypatch, capsys):
    root = _root(tmp_path, monkeypatch)
    create_organization(root, "arch")
    ensure_organization("arch")
    journal_file("arch").write_text(
        "2026-01-01 Opening\n    assets:bank:checking  $100.00\n"
        "    equity:opening-balances  $-100.00\n")
    archive_organization(root, "arch")
    csv = tmp_path / "in.csv"
    csv.write_text("date,description,check_number,amount,balance,order,"
                   "category\n01/02/2026,SHOP,,-5.00,95.00,1,\n")
    assert cli_main(["import", str(csv), "--organization", "arch",
                     "--write"]) == 1
    assert "archived" in capsys.readouterr().err
    # Preview (no write) still works.
    assert cli_main(["import", str(csv), "--organization", "arch"]) == 0


def test_migrate_legacy_layout(tmp_path, monkeypatch):
    root = _root(tmp_path, monkeypatch)
    legacy = root / "households" / "old-co"
    (legacy / "journal").mkdir(parents=True)
    (legacy / "journal" / "main.journal").write_text(
        "2026-01-01 X\n    a  $1.00\n    b  $-1.00\n")
    assert legacy_layout_exists(root) is True
    # Needs explicit confirmation.
    result = migrate_legacy(root, yes=False)
    assert result["ok"] is False and result.get("needs_confirmation")
    assert legacy.is_dir()
    result = migrate_legacy(root, yes=True)
    assert result == {"ok": True, "moved": ["old-co"], "skipped": []}
    assert not (root / "households").exists()
    assert (root / "organizations" / "old-co" / "MIGRATED").is_file()
    meta = get_organization("old-co", root)
    assert "Migrated from households/old-co" in meta["notes"]
    assert meta["created_at"]
    assert legacy_layout_exists(root) is False
    assert migrate_legacy(root, yes=True)["ok"] is False


def test_migrate_refuses_when_organizations_exist(tmp_path, monkeypatch):
    root = _root(tmp_path, monkeypatch)
    create_organization(root, "taken")
    legacy = root / "households" / "taken"
    legacy.mkdir(parents=True)
    result = migrate_legacy(root, yes=True)
    assert result["ok"] is False
    result = migrate_legacy(root, yes=True, force=True)
    assert result["ok"] is True and result["skipped"] == ["taken"]


def test_deprecated_household_flag_and_command(tmp_path, monkeypatch, capsys):
    root = _root(tmp_path, monkeypatch)
    create_organization(root, "org-1")
    # --household still selects the org (no note without --verbose).
    assert cli_main(["status", "--household", "org-1"]) == 0
    assert "deprecated" not in capsys.readouterr().err
    # --verbose prints the one-line deprecation note.
    assert cli_main(["--verbose", "status", "--household", "org-1"]) == 0
    assert "deprecated: --household" in capsys.readouterr().err
    # `aledger households` still lists orgs.
    assert cli_main(["households"]) == 0


def test_legacy_config_and_acl_keys(tmp_path, monkeypatch):
    root = _root(tmp_path, monkeypatch)
    (root / "config").mkdir(parents=True)
    (root / "config" / "aledger.yaml").write_text(
        "households:\n  default: legacy-1\n")
    from aledger.core.config import load_config
    assert load_config(root)["organizations"]["default"] == "legacy-1"
    acl = ACL.from_mapping(
        {"users": {"bob": {"households": {"legacy-1": "editor"}}}})
    assert acl.role("bob", "legacy-1") == "editor"
    assert acl.to_mapping() == {
        "users": {"bob": {"organizations": {"legacy-1": "editor"}}}}


def _serve(tmp_path, monkeypatch, token="<redacted>"):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    create_organization(tmp_path, "org-1", name="Org One")
    acl = ACL()
    acl.grant("local", "org-1", "owner")
    acl.grant("viewer-u", "org-1", "viewer")
    handler = make_handler(acl, token, True)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}", token


def _req(url, method="GET", token=None, body=None, headers=None):
    req = urllib.request.Request(url, method=method,
                                 data=json.dumps(body).encode()
                                 if body is not None else None)
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    if body is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_web_org_crud_and_archive(tmp_path, monkeypatch):
    srv, url, token = _serve(tmp_path, monkeypatch)
    try:
        code, body = _req(f"{url}/api/organizations", token=token)
        assert code == 200
        assert body["organizations"][0]["organization"] == "org-1"
        # Create needs a token + owner.
        code, body = _req(f"{url}/api/organizations", method="POST",
                          body={"id": "org-2", "name": "Two"})
        assert code == 401
        code, body = _req(f"{url}/api/organizations", method="POST",
                          token=token, body={"id": "org-2", "name": "Two"})
        assert code == 201 and body["organization"] == "org-2"
        # Viewer may not create.
        code, _ = _req(f"{url}/api/organizations", method="POST",
                       token=token, body={"id": "org-3"},
                       headers={"X-User": "viewer-u"})
        assert code == 403
        # PATCH name, then archive / restore.
        code, body = _req(f"{url}/api/organizations/org-2", method="PATCH",
                          token=token, body={"name": "Two Renamed"})
        assert code == 200 and body["name"] == "Two Renamed"
        code, body = _req(f"{url}/api/organizations/org-2/archive",
                          method="POST", token=token)
        assert code == 200 and body["archived"] is True
        code, body = _req(f"{url}/api/organizations?all=1", token=token)
        assert {r["organization"] for r in body["organizations"]} \
            == {"org-1", "org-2"}
        code, body = _req(f"{url}/api/organizations", token=token)
        assert {r["organization"] for r in body["organizations"]} == {"org-1"}
        code, body = _req(f"{url}/api/organizations/org-2/restore",
                          method="POST", token=token)
        assert code == 200 and body["archived"] is False
        # Deprecated /api/households alias, old shape.
        code, body = _req(f"{url}/api/households", token=token)
        assert code == 200
        assert body["households"][0] == {"household": "org-1",
                                         "role": "owner"}
        # Deprecated ?household= still selects the org.
        code, body = _req(f"{url}/api/health?household=org-1", token=token)
        assert code == 200 and body["organization"] == "org-1"
        # DELETE moves to trash.
        code, body = _req(f"{url}/api/organizations/org-2",
                          method="DELETE", token=token)
        assert code == 200 and "trashed_to" in body
        assert not (tmp_path / "organizations" / "org-2").exists()
        assert (tmp_path / "trash" / "organizations").is_dir()
    finally:
        srv.shutdown()
