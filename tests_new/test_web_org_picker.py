"""Organization drop-down CRUD: markup, gates, rename/delete."""
import json
import subprocess
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import yaml

from aledger.auth import ACL
from aledger.org import create_organization, get_organization
from aledger.web import make_handler
from aledger.web.shell_org import org_picker

REPO = Path(__file__).resolve().parents[1]
CSS = (REPO / "lib/aledger/web/static/org-picker.css").read_text()
JS = REPO / "lib/aledger/web/static/org-picker.js"


def _data(role="owner", can_create=True):
    return {"organization": "org-1", "org_display": "Org One",
            "organizations": ["org-1", "org-2"],
            "org_can_create": can_create,
            "org_rows": [
                {"organization": "org-1", "name": "Org One",
                 "role": role, "archived": False},
                {"organization": "org-2", "name": "Two",
                 "role": role, "archived": False}]}


def test_picker_markup_owner_icons_and_add():
    html = org_picker(_data())
    assert 'id="org-switcher"' in html
    assert 'aria-haspopup="menu"' in html
    assert "+ Add a new Organization" in html
    assert html.count("org-rename-btn") == 2
    assert html.count("org-delete-btn") == 2
    assert 'aria-label="Rename organization Org One"' in html
    assert 'aria-label="Delete organization Two"' in html
    assert 'aria-checked="true"' in html  # current marked
    assert "<svg" in html  # inline icons, not emoji
    # CRUD starts disabled (Read-Only until Editing is on).
    assert "org-rename-btn\" type=\"button\" data-org=\"org-1\"" in html
    assert "disabled" in html


def test_picker_hides_crud_for_non_owners():
    for role in ("viewer", "editor", None):
        html = org_picker(_data(role=role, can_create=False))
        assert "org-rename-btn" not in html
        assert "org-delete-btn" not in html
        assert "+ Add a new Organization" not in html
        assert "Org One" in html  # switching still offered


def test_css_contract():
    assert "min-height:44px" in CSS
    assert "border:" not in CSS.replace("border:0", "")
    assert "@media (max-width:720px)" in CSS  # phone sheet
    assert "var(--selected-bg)" in CSS


def test_slugify_and_valid_id_via_node():
    out = subprocess.run(
        ["node", "-e",
         f"const m=require({str(JS)!r});"
         "console.log(m.slugify('Acme Corp! 2026'));"
         "console.log(m.validId('acme-2'),m.validId('Acme'),"
         "m.validId('../x'),m.validId('-x'))"],
        capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    assert out.stdout.splitlines() == ["acme-corp-2026",
                                       "true false false false"]


def _serve(tmp_path, monkeypatch):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    create_organization(tmp_path, "org-1", name="Org One")
    acl = ACL()
    acl.grant("local", "org-1", "owner")
    acl.grant("ed-u", "org-1", "editor")
    acl.grant("viewer-u", "org-1", "viewer")
    (tmp_path / "config").mkdir(parents=True, exist_ok=True)
    (tmp_path / "config" / "users.yaml").write_text(yaml.safe_dump(
        {"users": {"local": {"organizations": {"org-1": "owner"}}}}))
    (tmp_path / "config" / "aledger.yaml").write_text(yaml.safe_dump(
        {"organizations": {"default": "org-1"}}))
    srv = ThreadingHTTPServer(("127.0.0.1", 0),
                              make_handler(acl, "tok", True))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def _req(url, method="GET", body=None, user=None):
    req = urllib.request.Request(
        url, method=method,
        data=json.dumps(body).encode() if body is not None else None)
    req.add_header("Authorization", "Bearer tok")
    if user:
        req.add_header("X-User", user)
    if body is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_api_create_rename_delete_flow(tmp_path, monkeypatch):
    srv, url = _serve(tmp_path, monkeypatch)
    try:
        # Editor/viewer cannot create, rename, or delete.
        for user in ("ed-u", "viewer-u"):
            assert _req(f"{url}/api/organizations", "POST",
                        {"id": "nope", "name": "Nope"}, user)[0] == 403
            assert _req(f"{url}/api/organizations/org-1", "PATCH",
                        {"name": "X"}, user)[0] == 403
            assert _req(f"{url}/api/organizations/org-1",
                        "DELETE", user=user)[0] == 403
        # Bad slug + duplicate are clear errors.
        assert _req(f"{url}/api/organizations", "POST",
                    {"id": "Bad Id", "name": "Bad"})[0] == 400
        assert _req(f"{url}/api/organizations", "POST",
                    {"id": "org-1", "name": "Dup"})[0] == 409
        # Create seeds directory, metadata, empty journal.
        code, body = _req(f"{url}/api/organizations", "POST",
                          {"id": "acme", "name": "Acme Corp"})
        assert code == 201 and body["organization"] == "acme"
        assert (tmp_path / "organizations/acme/journal"
                / "main.journal").is_file()
        assert get_organization("acme", tmp_path)["name"] == "Acme Corp"
        # Rename name + id: directory, metadata, ACL, default move.
        code, body = _req(f"{url}/api/organizations/org-1", "PATCH",
                          {"name": "Org Uno", "new_id": "org-uno"})
        assert code == 200 and body["organization"] == "org-uno"
        assert body["name"] == "Org Uno"
        assert (tmp_path / "organizations/org-uno").is_dir()
        assert not (tmp_path / "organizations/org-1").exists()
        assert get_organization("org-uno", tmp_path)["id"] == "org-uno"
        users = yaml.safe_load(
            (tmp_path / "config/users.yaml").read_text())
        assert users["users"]["local"]["organizations"] == \
            {"org-uno": "owner", "acme": "owner"}
        cfg = yaml.safe_load(
            (tmp_path / "config/aledger.yaml").read_text())
        assert cfg["organizations"]["default"] == "org-uno"
        # Collision with existing org refused, nothing moved.
        assert _req(f"{url}/api/organizations/org-uno", "PATCH",
                    {"new_id": "acme"})[0] == 409
        assert (tmp_path / "organizations/org-uno").is_dir()
        # Delete moves to trash and names a switch target.
        code, body = _req(f"{url}/api/organizations/acme", "DELETE")
        assert code == 200 and body["switch_to"] == "org-uno"
        assert not (tmp_path / "organizations/acme").exists()
        assert list((tmp_path / "trash/organizations").iterdir())
        # Last organization cannot be deleted.
        code, body = _req(f"{url}/api/organizations/org-uno", "DELETE")
        assert code == 409 and "last organization" in body["error"]
        assert (tmp_path / "organizations/org-uno").is_dir()
    finally:
        srv.shutdown()
