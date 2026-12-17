"""services.files — confined file access for the journal editor.

Purpose: the ONE file-access layer behind the web editor, the TUI
  editor, and CLI lint. Everything lives under the $ALEDGER_DATA
  root handed in by the caller; nothing outside it is reachable.
Public API:
  file_tree(root)            nested {name, relpath, type, size,
                             mtime, children}; type is dir|file|
                             locked|binary
  read_file(root, relpath)   {relpath, text, size, mtime}
  write_file(root, relpath, text)
                             {relpath, backup, lint, size, mtime}
  is_locked_relpath(relpath) hard-exclusion predicate (also lint)
  is_lintable_relpath(relpath)
  iter_lintable(root)        relpaths lint_tree should visit
  org_id_for_relpath(relpath), is_archived_relpath(root, relpath)
Depends on: core.atomic, core.errors; services.lint lazily (the
  post-save re-lint) so lint can import the exclusions from here
  without an import cycle. Never imports an interface.
Invariants:
  - Confinement: absolute paths, `..` escapes, and symlink escapes
    are rejected with coded AledgerError, never followed.
  - Locked files (`.web-token`, `users.yaml`, `*.token`,
    `*secret*`, `*.key`, `*.pem`, `id_rsa*`) appear in the tree as
    type `locked` and are never readable or writable here.
  - Binary files are never editable. Per-file cap MAX_FILE_BYTES
    (2 MiB) on both read and write.
  - Writes are backup-then-atomic (core.atomic). Saving a still-
    broken file is ALLOWED: this is a repair tool, so the lint
    result is returned for the caller to surface/acknowledge,
    never used to block the save.
  - Archived-org read-only is the caller's ACL call; helpers below
    only report it, write_file does not enforce it.
"""
from __future__ import annotations

import fnmatch
import os
from pathlib import Path, PurePosixPath

from ..core.atomic import atomic_write, backup_file
from ..core.errors import AledgerError

__all__ = ["MAX_FILE_BYTES", "file_tree", "read_file", "write_file",
           "is_locked_relpath", "is_lintable_relpath",
           "iter_lintable", "org_id_for_relpath",
           "is_archived_relpath", "resolve_relpath"]

MAX_FILE_BYTES = 2 * 1024 * 1024  # 2 MiB read/write cap per file

_LOCKED_NAMES = {".web-token", "users.yaml"}
_LOCKED_GLOBS = ("*.token", "*secret*", "*.key", "*.pem", "id_rsa*")
# Extensions lint knows how to check (services.lint dispatches on
# the same set; .md is editable but deliberately never linted).
LINTABLE_SUFFIXES = {".journal", ".ledger", ".j", ".rules",
                     ".yaml", ".yml", ".csv", ".json", ".toml"}
_TEXT_SUFFIXES = LINTABLE_SUFFIXES | {
    ".md", ".txt", ".text", ".conf", ".cfg", ".ini", ".log",
    ".gitignore", ".sh"}
_BINARY_SUFFIXES = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".ico",
    ".pdf", ".zip", ".gz", ".bz2", ".xz", ".7z", ".tar", ".db",
    ".sqlite", ".sqlite3", ".pyc", ".so", ".o", ".bin", ".exe",
    ".woff", ".woff2", ".ttf", ".otf", ".mp3", ".mp4", ".mov"}
# Directories shown in the tree but never walked by lint_tree:
# VCS internals, generated cache/logs, deleted-org trash.
_LINT_SKIP_DIRS = {".git", "__pycache__", "cache", "logs", "trash"}


def is_locked_relpath(relpath: str) -> bool:
    """True for hard-excluded secret-bearing files, by basename."""
    name = PurePosixPath(str(relpath)).name.lower()
    return name in _LOCKED_NAMES or any(
        fnmatch.fnmatch(name, glob) for glob in _LOCKED_GLOBS)


def is_lintable_relpath(relpath: str) -> bool:
    """True when lint has checks for this file type and it is not
    locked, a backup, or under a lint-skipped directory."""
    rel = PurePosixPath(str(relpath))
    if is_locked_relpath(relpath) or ".bak" in rel.name:
        return False
    if any(part in _LINT_SKIP_DIRS for part in rel.parts[:-1]):
        return False
    return rel.suffix.lower() in LINTABLE_SUFFIXES


def _root(root) -> Path:
    return Path(root).expanduser().resolve()


def resolve_relpath(root, relpath: str) -> Path:
    """Absolute path for relpath, confined under root.

    Rejects absolute paths, NUL, `..` escapes, and any symlink
    chain resolving outside root. The target need not exist
    (new-file writes), but its resolved location must be inside.
    """
    base = _root(root)
    raw = str(relpath or "")
    if not raw or "\x00" in raw or PurePosixPath(raw).is_absolute() \
            or Path(raw).is_absolute():
        raise AledgerError("bad-path", "path must be relative to "
                           "the data root")
    target = (base / raw).resolve()
    if target != base and base not in target.parents:
        raise AledgerError("bad-path", "path escapes the data root")
    return target


def _rel(base: Path, path: Path) -> str:
    return path.relative_to(base).as_posix()


def _looks_binary(path: Path) -> bool:
    suffix = path.suffix.lower()
    if suffix in _BINARY_SUFFIXES:
        return True
    if suffix in _TEXT_SUFFIXES or path.name in (".gitignore",):
        return False
    try:
        with path.open("rb") as fh:
            chunk = fh.read(8192)
    except OSError:
        return False
    if b"\x00" in chunk:
        return True
    try:
        chunk.decode("utf-8")
    except UnicodeDecodeError:
        return True
    return False


def _node(base: Path, path: Path) -> dict:
    try:
        st = path.stat()
        size, mtime = st.st_size, st.st_mtime
    except OSError:
        size, mtime = 0, 0.0
    relpath = "" if path == base else _rel(base, path)
    node = {"name": path.name or str(path), "relpath": relpath,
            "size": size, "mtime": mtime, "children": []}
    # A symlink resolving outside the root is shown locked and
    # never followed; a symlinked dir is never recursed (loops).
    if path.is_symlink():
        target = path.resolve()
        if base not in target.parents and target != base:
            node["type"] = "locked"
            return node
        if path.is_dir():
            node["type"] = "locked"
            return node
    if path.is_dir():
        node["type"] = "dir"
        if path.name == ".git" and path != base:
            return node  # shown, never expanded
        try:
            entries = sorted(path.iterdir(),
                             key=lambda p: (not p.is_dir(),
                                            p.name.lower()))
        except OSError:
            entries = []
        node["children"] = [_node(base, entry) for entry in entries]
        return node
    if is_locked_relpath(relpath):
        node["type"] = "locked"
    elif _looks_binary(path):
        node["type"] = "binary"
    else:
        node["type"] = "file"
    return node


def file_tree(root) -> dict:
    """Nested tree of the data root. Locked/binary entries are
    listed (so the user sees they exist) but carry no content."""
    base = _root(root)
    if not base.is_dir():
        raise AledgerError("not-found", "data root does not exist")
    return _node(base, base)


def _checked_file(root, relpath: str, *, for_write: bool) -> Path:
    if is_locked_relpath(relpath):
        raise AledgerError("locked-file",
                           "file is locked and cannot be opened "
                           "in the editor")
    if for_write:
        # Check before resolving: atomic_write would replace a
        # symlinked file itself, and a symlinked directory would
        # silently redirect the write. Refuse both.
        probe = _root(root)
        for part in PurePosixPath(str(relpath)).parts:
            probe = probe / part
            if probe.is_symlink():
                raise AledgerError(
                    "locked-file",
                    "refusing to write through a symlink")
    return resolve_relpath(root, relpath)


def read_file(root, relpath: str) -> dict:
    """Read one confined text file. Coded errors: locked-file,
    bad-path, not-found, binary-file, file-too-large."""
    base = _root(root)
    path = _checked_file(base, relpath, for_write=False)
    if path.is_dir() or not path.is_file():
        raise AledgerError("not-found", "file does not exist")
    if path.stat().st_size > MAX_FILE_BYTES:
        raise AledgerError("file-too-large",
                           f"file exceeds the {MAX_FILE_BYTES} "
                           "byte editor cap")
    if _looks_binary(path):
        raise AledgerError("binary-file",
                           "binary files are not editable")
    try:
        text = path.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        raise AledgerError("binary-file",
                           "file is not valid UTF-8 text") from None
    st = path.stat()
    return {"relpath": _rel(base, path), "text": text,
            "size": st.st_size, "mtime": st.st_mtime}


def write_file(root, relpath: str, text: str) -> dict:
    """Atomically write one confined text file, then re-lint it.

    Existing file: timestamped `.bak` backup first, mode kept.
    New file: parent directory must already exist inside root.
    A still-broken file saves fine; `lint` carries the findings.
    """
    base = _root(root)
    path = _checked_file(base, relpath, for_write=True)
    if path.is_dir():
        raise AledgerError("bad-path", "path is a directory")
    if not path.parent.is_dir():
        raise AledgerError("not-found",
                           "parent directory does not exist")
    data = str(text).encode("utf-8")
    if len(data) > MAX_FILE_BYTES:
        raise AledgerError("file-too-large",
                           f"content exceeds the {MAX_FILE_BYTES} "
                           "byte editor cap")
    if path.is_file() and _looks_binary(path):
        raise AledgerError("binary-file",
                           "refusing to overwrite a binary file")
    backup = backup_file(path)  # None when creating a new file
    mode = (path.stat().st_mode & 0o777) if path.is_file() else 0o600
    atomic_write(path, str(text), mode=mode)
    from .lint import lint_text  # lazy: lint imports exclusions here
    rel = _rel(base, path)
    st = path.stat()
    return {"relpath": rel,
            "backup": _rel(base, backup) if backup else None,
            "lint": lint_text(rel, str(text)),
            "size": st.st_size, "mtime": st.st_mtime}


def iter_lintable(root) -> list[str]:
    """Sorted relpaths lint_tree visits by default: lintable type,
    not locked/binary/backup, outside cache/logs/trash/.git."""
    base = _root(root)
    out: list[str] = []
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = sorted(
            d for d in dirnames
            if d not in _LINT_SKIP_DIRS
            and not Path(dirpath, d).is_symlink())
        for name in sorted(filenames):
            path = Path(dirpath, name)
            rel = _rel(base, path)
            if path.is_symlink() and base not in path.resolve().parents:
                continue
            if is_lintable_relpath(rel) and not _looks_binary(path):
                out.append(rel)
    return sorted(out)


def org_id_for_relpath(relpath: str) -> str | None:
    """Organization id for organizations/<id>/... paths, else None."""
    parts = PurePosixPath(str(relpath)).parts
    if len(parts) >= 2 and parts[0] == "organizations":
        return parts[1]
    return None


def is_archived_relpath(root, relpath: str) -> bool:
    """True when relpath sits in an archived organization. The
    caller (web/TUI ACL) decides read-only from this; the file
    service itself stays ACL-free."""
    org_id = org_id_for_relpath(relpath)
    if org_id is None:
        return False
    from ..org import is_archived  # lazy: org is a sibling domain
    return is_archived(org_id, _root(root))
