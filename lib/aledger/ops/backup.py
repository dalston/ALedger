"""ops.backup — `aledger backup [--out FILE]`, `restore FILE --yes`.

Archive: tar.gz of $ALEDGER_DATA + `.aledger-backup-manifest.json`
{format, created_at, excluded, files: {relpath: {sha256, size}}}.
Decision (documented): `config/.web-token` — and any file named
`.web-token` at any depth — is EXCLUDED from backups. A backup is
meant to be copied off-box; the web token is a live credential and
must not ride along. Restore preserves the token currently on disk
(so restoring never locks the web UI out, and never resurrects an
old token). Also excluded: top-level `backups/` (default --out
dir; avoids recursive growth), symlinks (never followed), and the
--out file itself when it lives inside the data root.

Restore invariants:
  - Every member is validated before anything is written: no
    absolute paths, no `..`, no backslashes/drive letters, regular
    files/dirs only (no symlink/hardlink/device/fifo), no dupes.
  - Manifest hashes are verified against member bytes before
    writing; member set must equal the manifest set exactly.
  - Current data is backed up first (sibling of the data root,
    `<name>-pre-restore-<ts>.tar.gz`), then extraction goes to a
    staging dir and is swapped into place (rename old aside,
    rename staging in, delete old; roll back on failure).
  - Extracted files 0600, dirs 0700; tar modes ignored.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from ..core.errors import AledgerError
from ..core.paths import data_root

__all__ = ["create_backup", "restore_backup", "verify_backup",
           "MANIFEST_NAME", "EXCLUDED_NOTE"]  # noqa: E501

MANIFEST_NAME = ".aledger-backup-manifest.json"
EXCLUDED_NOTE = ("config/.web-token excluded from backup for "
                 "safety (live credential); restore preserves "
                 "the token currently on disk")
_CHUNK = 1024 * 1024


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")


def _hash_file(path: Path) -> tuple[str, int]:
    digest, size = hashlib.sha256(), 0
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(_CHUNK), b""):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def _collect(root: Path, out: Path) -> tuple[list[Path], int, int]:
    """(files to archive, token files excluded, symlinks skipped)."""
    files, tokens, links = [], 0, 0
    out_resolved = out.resolve()
    for dirpath, dirnames, filenames in os.walk(root):
        base = Path(dirpath)
        kept = []
        for name in sorted(dirnames):
            sub = base / name
            if sub.is_symlink():
                links += 1
            elif base == root and name == "backups":
                continue
            else:
                kept.append(name)
        dirnames[:] = kept
        for name in sorted(filenames):
            path = base / name
            if path.is_symlink():
                links += 1
            elif name == ".web-token":
                tokens += 1
            elif base == root and name == MANIFEST_NAME:
                continue  # reserved manifest name
            elif path.resolve() == out_resolved:
                continue
            else:
                files.append(path)
    return files, tokens, links


def create_backup(out: str | Path | None = None,
                  root: Path | None = None) -> dict:
    root = root or data_root()
    if not root.is_dir():
        raise AledgerError("not-found", f"no data dir at {root}",
                           hint="run `aledger init` first")
    dest = Path(out).expanduser() if out else (
        root / "backups" / f"aledger-backup-{_stamp()}.tar.gz")
    dest.parent.mkdir(parents=True, exist_ok=True)
    files, tokens, links = _collect(root, dest)
    manifest = {
        "format": 1,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "excluded": ["**/.web-token", "backups/", "symlinks"],
        "files": {},
    }
    fd, tmp = tempfile.mkstemp(dir=str(dest.parent),
                               prefix=".aledger-backup-")
    os.close(fd)
    try:
        with tarfile.open(tmp, "w:gz") as tar:
            for path in files:
                rel = path.relative_to(root).as_posix()
                sha, size = _hash_file(path)
                manifest["files"][rel] = {"sha256": sha,
                                          "size": size}
                info = tarfile.TarInfo(rel)
                info.size, info.mode = size, 0o600
                info.mtime = int(path.stat().st_mtime)
                with path.open("rb") as fh:
                    tar.addfile(info, fh)
            blob = json.dumps(manifest, indent=2,
                              sort_keys=True).encode()
            info = tarfile.TarInfo(MANIFEST_NAME)
            info.size, info.mode = len(blob), 0o600
            tar.addfile(info, io.BytesIO(blob))
        os.chmod(tmp, 0o600)
        os.replace(tmp, dest)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return {"path": str(dest), "files": len(files),
            "bytes": dest.stat().st_size,
            "excluded_token_files": tokens,
            "skipped_symlinks": links, "note": EXCLUDED_NOTE}


def _safe_relpath(name: str) -> str:
    """Validate a tar member name; return normalized relpath."""
    if (not name or "\\" in name or "\0" in name
            or name.startswith("/") or re.match(r"^[A-Za-z]:", name)):
        raise AledgerError("bad-input",
                           f"unsafe path in archive: {name!r}")
    parts = PurePosixPath(name).parts
    if any(p in ("..", "") for p in parts) or not parts:
        raise AledgerError("bad-input",
                           f"unsafe path in archive: {name!r}")
    return PurePosixPath(*[p for p in parts if p != "."]).as_posix()


def _read_archive(archive: Path) -> dict:
    """Validate structure + manifest hashes. Writes nothing."""
    if not archive.is_file():
        raise AledgerError("not-found", f"no backup at {archive}")
    try:
        tar = tarfile.open(archive, "r:gz")
    except (tarfile.TarError, OSError) as exc:
        raise AledgerError("bad-input",
                           f"not a readable .tar.gz backup: {exc}")
    with tar:
        members: dict[str, tarfile.TarInfo] = {}
        for member in tar.getmembers():
            rel = _safe_relpath(member.name.rstrip("/"))
            if rel in members:
                raise AledgerError("bad-input",
                                   f"duplicate member {rel!r}")
            if member.isdir():
                continue
            if not member.isfile():
                raise AledgerError(
                    "bad-input",
                    f"refusing non-regular member {rel!r} "
                    "(symlink/hardlink/device)")
            members[rel] = member
        if MANIFEST_NAME not in members:
            raise AledgerError(
                "bad-input", "archive has no aledger manifest",
                hint="restore only `aledger backup` archives")
        raw = tar.extractfile(members.pop(MANIFEST_NAME))
        try:
            manifest = json.loads(raw.read().decode("utf-8"))
            expected = manifest["files"]
            if manifest["format"] != 1 \
                    or not isinstance(expected, dict):
                raise ValueError("bad format")
            for rel in expected:
                if _safe_relpath(rel) != rel:
                    raise ValueError("bad manifest path")
        except (ValueError, KeyError, TypeError,
                UnicodeDecodeError) as exc:
            raise AledgerError("bad-input",
                               f"corrupt backup manifest: {exc}")
        if set(expected) != set(members):
            raise AledgerError(
                "bad-input",
                "archive members do not match the manifest "
                f"({len(members)} members, "
                f"{len(expected)} in manifest)")
        for rel, member in members.items():
            want = expected[rel]
            if member.size != want.get("size"):
                raise AledgerError(
                    "bad-input", f"size mismatch for {rel!r}")
            digest = hashlib.sha256()
            fh = tar.extractfile(member)
            for chunk in iter(lambda: fh.read(_CHUNK), b""):
                digest.update(chunk)
            if digest.hexdigest() != want.get("sha256"):
                raise AledgerError(
                    "bad-input",
                    f"hash mismatch for {rel!r}; archive is "
                    "corrupt or tampered, nothing restored")
    return {"files": len(members), "manifest": manifest}


def verify_backup(archive: str | Path) -> dict:
    result = _read_archive(Path(archive).expanduser())
    return {"path": str(archive), "files": result["files"],
            "created_at": result["manifest"].get("created_at", "")}


def restore_backup(archive: str | Path,
                   root: Path | None = None) -> dict:
    """Verify, back up current data, swap restored tree into place.
    Caller (CLI) owns the --yes confirmation."""
    archive = Path(archive).expanduser()
    root = root or data_root()
    if root == Path("/") or len(root.parts) < 2:
        raise AledgerError("usage", f"refusing restore over {root}")
    checked = _read_archive(archive)  # all validation up front
    root.parent.mkdir(parents=True, exist_ok=True)
    pre_backup = ""
    token_bytes = None
    if root.is_dir():
        token = root / "config" / ".web-token"
        if token.is_file() and not token.is_symlink():
            token_bytes = token.read_bytes()
        if any(root.iterdir()):
            pre = (root.parent
                   / f"{root.name}-pre-restore-{_stamp()}.tar.gz")
            pre_backup = create_backup(pre, root=root)["path"]
    staging = Path(tempfile.mkdtemp(
        dir=str(root.parent), prefix=".aledger-restore-"))
    try:
        os.chmod(staging, 0o700)
        with tarfile.open(archive, "r:gz") as tar:
            for member in tar.getmembers():
                if member.name == MANIFEST_NAME:
                    continue
                if member.isdir():
                    rel = _safe_relpath(member.name.rstrip("/"))
                    staging.joinpath(
                        *PurePosixPath(rel).parts).mkdir(
                            parents=True, exist_ok=True)
                    continue
                rel = _safe_relpath(member.name)
                dest = staging.joinpath(*PurePosixPath(rel).parts)
                dest.parent.mkdir(parents=True, exist_ok=True)
                with tar.extractfile(member) as src, \
                        dest.open("wb") as fh:
                    shutil.copyfileobj(src, fh)
                os.chmod(dest, 0o600)
        for dirpath, _dirs, _files in os.walk(staging):
            os.chmod(dirpath, 0o700)
        if token_bytes is not None:
            token = staging / "config" / ".web-token"
            token.parent.mkdir(parents=True, exist_ok=True)
            token.write_bytes(token_bytes)
            os.chmod(token, 0o600)
        aside = None
        if root.exists():
            aside = Path(tempfile.mkdtemp(
                dir=str(root.parent), prefix=".aledger-old-"))
            aside.rmdir()
            os.rename(root, aside)
        try:
            os.rename(staging, root)
        except BaseException:
            if aside is not None and not root.exists():
                os.rename(aside, root)  # roll back
            raise
        staging = None
        if aside is not None:
            shutil.rmtree(aside)
    finally:
        if staging is not None and staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
    return {"path": str(archive), "restored_to": str(root),
            "files": checked["files"],
            "pre_restore_backup": pre_backup,
            "token_preserved": token_bytes is not None,
            "note": EXCLUDED_NOTE}
