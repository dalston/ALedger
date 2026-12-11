"""mcp.sandbox — confine every MCP file path to $ALEDGER_DATA.

Purpose: the single gate between LLM-supplied paths and the disk.
Inputs: a user/LLM path string + optional root override (tests).
Outputs: a resolved absolute Path guaranteed inside the root.
Invariants (each pinned by tests_new/test_mcp.py attack cases):
  - Absolute paths outside the root are rejected; relative paths are
    joined onto the root, never onto the process CWD.
  - Any ``..`` component is rejected outright, even one that would
    land back inside (no cleverness to audit).
  - Symlinks are rejected at every component below the root, and the
    fully-resolved (realpath) target must still be inside the root —
    so a symlink planted inside the data dir cannot escape it.
  - Hidden/secret-looking components (``.web-token``, ``*.pem``,
    ``*secret*`` …) are denied even inside the root: the web token
    lives under $ALEDGER_DATA/config/ and must never reach an LLM.
  - Reads/appends open with O_NOFOLLOW and require a regular file,
    closing the check-then-open symlink race for the final component.
Residual risk: a local attacker who can already write $ALEDGER_DATA
can race directory components; stdio MCP is local-trust (SECURITY.md).
"""
from __future__ import annotations

import fnmatch
import os
import stat
from pathlib import Path

from ..core.paths import data_root

__all__ = ["SandboxError", "sandbox_root", "resolve_in_data",
           "read_sandboxed", "append_sandboxed",
           "MAX_READ_BYTES", "MAX_WRITE_BYTES"]

MAX_READ_BYTES = 1_000_000
MAX_WRITE_BYTES = 256_000

_DENIED_NAMES = (".*", "*.pem", "*.key", "*.token", "*secret*",
                 "*credential*", "*password*", "id_rsa*", "id_ed25519*")


class SandboxError(ValueError):
    """Path refused. ``code`` is stable; message echoes no user input."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def sandbox_root(root: Path | None = None) -> Path:
    """Resolved $ALEDGER_DATA (or override). The confinement boundary."""
    base = Path(root).expanduser() if root is not None else data_root()
    return base.resolve()


def _denied_component(part: str) -> bool:
    low = part.lower()
    return any(fnmatch.fnmatch(low, pat) for pat in _DENIED_NAMES)


def resolve_in_data(user_path: str, root: Path | None = None) -> Path:
    """Resolve ``user_path`` inside the sandbox or raise SandboxError."""
    if not isinstance(user_path, str) or not user_path.strip():
        raise SandboxError("invalid_path", "path must be a non-empty string")
    if "\x00" in user_path or user_path.startswith("~"):
        raise SandboxError("invalid_path", "path contains forbidden syntax")
    raw = Path(user_path)
    if ".." in raw.parts:
        raise SandboxError("path_outside_sandbox",
                           "parent-directory components are not allowed")
    base = sandbox_root(root)
    candidate = raw if raw.is_absolute() else base / raw
    # realpath: follows every existing symlink component.
    resolved = candidate.resolve(strict=False)
    if resolved != base and base not in resolved.parents:
        raise SandboxError("path_outside_sandbox",
                           "path resolves outside the data directory")
    # Lexical walk below the root: refuse any symlink component (even
    # one pointing back inside — simpler invariant, no exceptions) and
    # any hidden/secret-looking component.
    try:
        rel = candidate.relative_to(base)
    except ValueError:
        rel = resolved.relative_to(base)
    cur = base
    for part in rel.parts:
        if part in ("", "."):
            continue
        if _denied_component(part):
            raise SandboxError("path_denied",
                               "hidden or secret files are not accessible")
        cur = cur / part
        if cur.is_symlink():
            raise SandboxError("path_outside_sandbox",
                               "symlink components are not allowed")
    return resolved


def _open_checked(path: Path, root: Path | None, flags: int) -> int:
    """Re-validate a resolved path, then open it without following a
    final-component symlink. Defence in depth behind resolve_in_data."""
    base = sandbox_root(root)
    if path != base and base not in path.parents:
        raise SandboxError("path_outside_sandbox",
                           "path resolves outside the data directory")
    if path.is_symlink():
        raise SandboxError("path_outside_sandbox",
                           "symlink components are not allowed")
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    return os.open(path, flags | nofollow, 0o600)


def read_sandboxed(path: Path, root: Path | None = None,
                   max_bytes: int = MAX_READ_BYTES) -> bytes:
    """Read a regular file inside the sandbox, size-capped."""
    fd = _open_checked(path, root, os.O_RDONLY)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise SandboxError("not_a_file", "path is not a regular file")
        if info.st_size > max_bytes:
            raise SandboxError("file_too_large",
                               f"file exceeds {max_bytes} bytes")
        chunks, remaining = [], max_bytes + 1
        while remaining > 0:
            chunk = os.read(fd, min(65536, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        data = b"".join(chunks)
        if len(data) > max_bytes:
            raise SandboxError("file_too_large",
                               f"file exceeds {max_bytes} bytes")
        return data
    finally:
        os.close(fd)


def append_sandboxed(path: Path, data: bytes,
                     root: Path | None = None) -> None:
    """Append bytes (creating parents/file 0600) inside the sandbox."""
    if len(data) > MAX_WRITE_BYTES:
        raise SandboxError("file_too_large",
                           f"content exceeds {MAX_WRITE_BYTES} bytes")
    path.parent.mkdir(parents=True, exist_ok=True)
    # Parent may have been created after resolution; re-check it did
    # not appear as a symlink escaping the root.
    resolve_in_data(str(path), root)
    fd = _open_checked(path, root, os.O_WRONLY | os.O_CREAT | os.O_APPEND)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise SandboxError("not_a_file", "path is not a regular file")
        view = memoryview(data)
        while view:
            view = view[os.write(fd, view):]
        os.fsync(fd)
    finally:
        os.close(fd)
