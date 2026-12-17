"""services.import_files — org import/ folder listing + reading.

Shared back-end for the web Import "Imports" tab (and any future
CLI/TUI picker): list CSVs already in <org>/import/, read one
for the same preview/confirm pipeline as an upload, archive it
to <org>/imported/ after a successful confirm, restore it on
undo. Safety: basename only, no traversal, symlinks never
followed (listed files are real files directly in import/),
5 MB cap, counts-only results. No financial data is logged;
this module logs nothing at all.
"""
from __future__ import annotations

import re
import shutil
from datetime import datetime, timezone
from pathlib import Path

from ..csv_import.generic import MAX_CSV_BYTES, CsvImportError

__all__ = ["list_import_files", "read_import_file",
           "archive_import_file", "restore_import_file",
           "ImportFileError"]

_SUFFIXES = {".csv", ".txt"}
_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ -]*$")


class ImportFileError(CsvImportError):
    """Coded import-folder failure (stable code, no file data)."""


def _import_dir(org_root: Path) -> Path:
    return Path(org_root) / "import"


def _safe_path(org_root: Path, name) -> Path:
    """<org>/import/<basename> or raise. Rejects traversal,
    separators, dotfiles, odd suffixes, and symlinks (the file
    itself and an import/ that resolves outside the org)."""
    if not isinstance(name, str) or not name \
            or name != Path(name).name or ".." in name \
            or "/" in name or "\\" in name \
            or not _NAME_RE.match(name) \
            or Path(name).suffix.lower() not in _SUFFIXES:
        raise ImportFileError(
            "import-bad-filename", "invalid import file name")
    base = _import_dir(org_root)
    if base.is_symlink():
        raise ImportFileError(
            "import-bad-filename", "invalid import file name")
    path = base / name
    if path.is_symlink() or not path.is_file():
        raise ImportFileError(
            "import-file-not-found",
            "no such file in the import folder")
    if path.resolve().parent != base.resolve():
        raise ImportFileError(
            "import-bad-filename", "invalid import file name")
    return path


def list_import_files(org_root) -> list[dict]:
    """Files in <org>/import/, newest first: name, size bytes,
    modified (ISO, UTC), too_large flag. Symlinks, dotfiles,
    subdirectories, and non-CSV/TXT files are not listed."""
    base = _import_dir(Path(org_root))
    if not base.is_dir() or base.is_symlink():
        return []
    out = []
    for path in base.iterdir():
        if path.is_symlink() or not path.is_file() \
                or path.name.startswith(".") \
                or path.suffix.lower() not in _SUFFIXES \
                or not _NAME_RE.match(path.name):
            continue
        stat = path.stat()
        out.append({
            "name": path.name, "size": stat.st_size,
            "modified": datetime.fromtimestamp(
                stat.st_mtime, timezone.utc).isoformat(),
            "too_large": stat.st_size > MAX_CSV_BYTES})
    out.sort(key=lambda f: (f["modified"], f["name"]),
             reverse=True)
    return out


def read_import_file(org_root, name) -> tuple[str, str]:
    """(name, CSV text) for one import/ file. Same 5 MB cap and
    UTF-8 handling as an upload; oversize is a coded error."""
    path = _safe_path(Path(org_root), name)
    if path.stat().st_size > MAX_CSV_BYTES:
        raise ImportFileError(
            "csv-too-large", "CSV exceeds the 5 MB import limit")
    try:
        return path.name, path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        raise ImportFileError(
            "csv-bad-encoding", "CSV must be UTF-8 text") from None


def _move_unique(src: Path, dest_dir: Path) -> Path:
    dest_dir.mkdir(parents=True, exist_ok=True)
    target = dest_dir / src.name
    n = 1
    while target.exists() or target.is_symlink():
        target = dest_dir / f"{src.stem}-{n}{src.suffix}"
        n += 1
    shutil.move(str(src), str(target))
    return target


def archive_import_file(org_root, name) -> str:
    """Move import/<name> to imported/ (the existing folder-
    import fate; name clashes get -1, -2, ...). Returns the
    archived basename."""
    org_root = Path(org_root)
    path = _safe_path(org_root, name)
    return _move_unique(path, org_root / "imported").name


def restore_import_file(org_root, archived_name) -> str | None:
    """Undo companion: move imported/<name> back to import/.
    Returns restored basename, or None if it is already gone
    (undo of the transactions must not fail over the file)."""
    org_root = Path(org_root)
    if not isinstance(archived_name, str) \
            or archived_name != Path(archived_name).name:
        return None
    src = org_root / "imported" / archived_name
    if src.is_symlink() or not src.is_file():
        return None
    return _move_unique(src, _import_dir(org_root)).name
