"""csv_import.import_undo — undo exactly one confirmed import.
New manifests carry per-file appended/replacement blocks
(services.import_apply.undo_plan: all-or-nothing, backup,
atomic, re-parse); legacy manifests carry appended blocks
only. Undo also restores an archived source file."""
from __future__ import annotations

import json
import re
from pathlib import Path

from ..core.atomic import atomic_write, backup_file
from ..services.import_apply import undo_plan
from ..services.import_conflicts import ConflictError
from .generic import CsvImportError

__all__ = ["undo_import"]
_IMPORT_ID_RE = re.compile(r"^imp-[0-9a-f]{16}$")


def undo_import(org_root, journal_path, import_id: str) -> dict:
    """Remove/restore exactly one confirmed import."""
    if not _IMPORT_ID_RE.match(import_id or ""):
        raise CsvImportError("import-bad-id", "invalid import id")
    org_root, journal_path = Path(org_root), Path(journal_path)
    path = org_root / "config" / "imports" / f"{import_id}.json"
    if not path.is_file():
        raise CsvImportError("import-not-found",
                             "no such import to undo")
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if manifest.get("undone"):
        raise CsvImportError("import-already-undone",
                             "this import was already undone")
    files = manifest.get("files")
    if files is None:  # legacy: appended blocks in main journal
        files = [{"path": journal_path.name,
                  "appended": manifest.get("blocks") or [],
                  "replacements": []}]
    if not any(f.get("appended") or f.get("replacements")
               for f in files):
        raise CsvImportError("import-nothing-to-undo",
                             "that import added no transactions")
    try:
        result = undo_plan(journal_path, files)
    except ConflictError as exc:
        raise CsvImportError(exc.code, str(exc)) from exc
    manifest["undone"] = True
    atomic_write(path, json.dumps(manifest, indent=2))
    restored = None
    if manifest.get("archived_to"):
        from ..services.import_files import restore_import_file
        restored = restore_import_file(
            org_root, manifest["archived_to"])
    return {"import_id": import_id, "removed": result["removed"],
            "restored": result["restored"],
            "restored_file": restored}
