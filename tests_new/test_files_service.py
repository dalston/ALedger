"""test_files_service — services.files confined editor access.

Pins confinement (traversal/symlink escape), hard exclusions
(locked secrets, binary, size cap), tree shape, and the
backup + atomic write + re-lint save contract — including that
saving a still-broken file is allowed with lint returned.
"""
from __future__ import annotations

import os

import pytest

from aledger.core.errors import AledgerError
from aledger.services import files

JOURNAL = ("2026-01-02 STORE\n"
           "    expenses:food  $10.00\n"
           "    assets:cash  $-10.00\n")
BROKEN = JOURNAL + "orphaned description tail\n"


def _root(tmp_path):
    org = tmp_path / "organizations" / "org-1"
    (org / "journal").mkdir(parents=True)
    (org / "journal" / "main.journal").write_text(JOURNAL)
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "users.yaml").write_text("users: {}\n")
    (tmp_path / "config" / ".web-token").write_text("sekrit\n")
    (tmp_path / "config" / "aledger.yaml").write_text("web: {}\n")
    (org / "logo.png").write_bytes(b"\x89PNG\x00\x01")
    return tmp_path


def _by_relpath(node, out=None):
    out = {} if out is None else out
    out[node["relpath"]] = node
    for child in node["children"]:
        _by_relpath(child, out)
    return out


def test_file_tree_shape_and_types(tmp_path):
    root = _root(tmp_path)
    (root / ".git").mkdir()
    (root / ".git" / "config").write_text("[core]\n")
    tree = files.file_tree(root)
    assert tree["type"] == "dir" and tree["relpath"] == ""
    nodes = _by_relpath(tree)
    main = nodes["organizations/org-1/journal/main.journal"]
    assert main["type"] == "file"
    assert main["name"] == "main.journal"
    assert main["size"] == len(JOURNAL) and main["mtime"] > 0
    assert nodes["config/users.yaml"]["type"] == "locked"
    assert nodes["config/.web-token"]["type"] == "locked"
    assert nodes["config/aledger.yaml"]["type"] == "file"
    assert nodes["organizations/org-1/logo.png"]["type"] == "binary"
    assert nodes[".git"]["type"] == "dir"
    assert nodes[".git"]["children"] == []  # never expanded


def test_read_file(tmp_path):
    root = _root(tmp_path)
    got = files.read_file(
        root, "organizations/org-1/journal/main.journal")
    assert got["text"] == JOURNAL
    assert got["relpath"].endswith("main.journal")
    assert got["size"] == len(JOURNAL)


@pytest.mark.parametrize("relpath", [
    "../outside.journal",
    "organizations/../../outside.journal",
    "/etc/passwd",
    "",
])
def test_traversal_rejected(tmp_path, relpath):
    root = _root(tmp_path)
    with pytest.raises(AledgerError) as exc:
        files.read_file(root, relpath)
    assert exc.value.code == "bad-path"
    with pytest.raises(AledgerError):
        files.write_file(root, relpath, JOURNAL)


def test_symlink_escape_rejected(tmp_path):
    root = _root(tmp_path)
    outside = tmp_path.parent / "outside-secret.journal"
    outside.write_text(JOURNAL)
    link = root / "organizations/org-1/journal/link.journal"
    link.symlink_to(outside)
    nodes = _by_relpath(files.file_tree(root))
    assert nodes["organizations/org-1/journal/link.journal"][
        "type"] == "locked"
    with pytest.raises(AledgerError) as exc:
        files.read_file(
            root, "organizations/org-1/journal/link.journal")
    assert exc.value.code == "bad-path"
    with pytest.raises(AledgerError):
        files.write_file(
            root, "organizations/org-1/journal/link.journal",
            JOURNAL)


@pytest.mark.parametrize("relpath", [
    "config/users.yaml",
    "config/.web-token",
    "config/api.token",
    "config/my-secret-notes.txt",
    "config/server.key",
])
def test_locked_files_never_readable_or_writable(tmp_path, relpath):
    root = _root(tmp_path)
    (root / relpath).parent.mkdir(parents=True, exist_ok=True)
    (root / relpath).write_text("sekrit\n")
    assert files.is_locked_relpath(relpath)
    with pytest.raises(AledgerError) as exc:
        files.read_file(root, relpath)
    assert exc.value.code == "locked-file"
    with pytest.raises(AledgerError) as exc:
        files.write_file(root, relpath, "new\n")
    assert exc.value.code == "locked-file"
    assert (root / relpath).read_text() == "sekrit\n"


def test_binary_and_oversize_rejected(tmp_path):
    root = _root(tmp_path)
    with pytest.raises(AledgerError) as exc:
        files.read_file(root, "organizations/org-1/logo.png")
    assert exc.value.code == "binary-file"
    with pytest.raises(AledgerError) as exc:
        files.write_file(root, "organizations/org-1/logo.png",
                         JOURNAL)
    assert exc.value.code == "binary-file"

    big = root / "organizations/org-1/journal/big.journal"
    big.write_bytes(b"; x\n" * (files.MAX_FILE_BYTES // 4 + 1))
    with pytest.raises(AledgerError) as exc:
        files.read_file(
            root, "organizations/org-1/journal/big.journal")
    assert exc.value.code == "file-too-large"
    with pytest.raises(AledgerError) as exc:
        files.write_file(
            root, "organizations/org-1/journal/new.journal",
            "x" * (files.MAX_FILE_BYTES + 1))
    assert exc.value.code == "file-too-large"


def test_missing_and_directory(tmp_path):
    root = _root(tmp_path)
    with pytest.raises(AledgerError) as exc:
        files.read_file(root, "organizations/org-1/journal/nope")
    assert exc.value.code == "not-found"
    with pytest.raises(AledgerError):
        files.write_file(root, "no/such/dir/file.journal", JOURNAL)


def test_write_backup_atomic_and_relint(tmp_path):
    root = _root(tmp_path)
    rel = "organizations/org-1/journal/main.journal"
    path = root / rel
    os.chmod(path, 0o640)
    result = files.write_file(root, rel, BROKEN)
    # Broken save is ALLOWED (repair tool); lint is returned.
    assert path.read_text() == BROKEN
    assert [d["code"] for d in result["lint"]] == ["journal-parse"]
    assert result["lint"][0]["line"] == 4
    assert result["backup"] is not None
    backup = root / result["backup"]
    assert ".bak-" in backup.name
    assert backup.read_text() == JOURNAL
    assert (path.stat().st_mode & 0o777) == 0o640  # mode kept

    fixed = files.write_file(root, rel, JOURNAL)
    assert fixed["lint"] == []


def test_write_new_file(tmp_path):
    root = _root(tmp_path)
    rel = "organizations/org-1/journal/2027.journal"
    result = files.write_file(root, rel, JOURNAL)
    assert result["backup"] is None
    assert result["lint"] == []
    assert (root / rel).read_text() == JOURNAL


def test_write_through_symlink_rejected(tmp_path):
    root = _root(tmp_path)
    rel = "organizations/org-1/journal/main.journal"
    link = root / "organizations/org-1/journal/alias.journal"
    link.symlink_to(root / rel)
    # Reading an in-root symlink is fine; writing through it is
    # not (atomic replace would destroy the link).
    assert files.read_file(
        root, "organizations/org-1/journal/alias.journal"
    )["text"] == JOURNAL
    with pytest.raises(AledgerError) as exc:
        files.write_file(
            root, "organizations/org-1/journal/alias.journal",
            BROKEN)
    assert exc.value.code == "locked-file"
    assert link.is_symlink()


def test_iter_lintable_exclusions(tmp_path):
    root = _root(tmp_path)
    org = root / "organizations/org-1"
    (org / "cache").mkdir()
    (org / "cache" / "x.journal").write_text(JOURNAL)
    (org / "journal" / "main.journal.bak-20260101-000000") \
        .write_text(JOURNAL)
    (org / "README.md").write_text("# hi\n")
    assert files.iter_lintable(root) == [
        "config/aledger.yaml",
        "organizations/org-1/journal/main.journal",
    ]


def test_archived_org_helper(tmp_path):
    root = _root(tmp_path)
    meta_dir = root / "organizations/org-1/config"
    meta_dir.mkdir()
    (meta_dir / "metadata.yaml").write_text(
        "id: org-1\nname: Org One\n"
        "created_at: '2026-01-01'\narchived_at: '2026-06-01'\n")
    rel = "organizations/org-1/journal/main.journal"
    assert files.org_id_for_relpath(rel) == "org-1"
    assert files.org_id_for_relpath("config/aledger.yaml") is None
    assert files.is_archived_relpath(root, rel) is True
    assert files.is_archived_relpath(
        root, "config/aledger.yaml") is False
