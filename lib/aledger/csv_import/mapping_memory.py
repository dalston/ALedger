"""csv_import.mapping_memory — remembered column mappings.

Persisted under the org config dir only; a corrupt memory file
is a miss, never an error. Split from generic.py for size.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from ..core.atomic import atomic_write
from .generic import FIELDS, _norm, sanitize_filename

__all__ = ["mapping_signature", "load_remembered_mapping",
           "remember_mapping"]

def mapping_signature(headers, filename=None) -> str:
    """Headers + filename stem (numbers stripped, so next
    month's 'chase-2026-02.csv' matches this month's)."""
    stem = re.sub(r"\d+", "", Path(
        sanitize_filename(filename)).stem.lower()).strip("-_ ")
    basis = "|".join(_norm(h) for h in headers) + "#" + stem
    return hashlib.sha256(basis.encode()).hexdigest()[:24]


def _memory_path(config_dir: Path) -> Path:
    return Path(config_dir) / "import-mappings.json"


def load_remembered_mapping(config_dir, headers, filename=None):
    """Remembered {mapping, date_format} or None (a corrupt
    memory file is a miss, never an error)."""
    try:
        data = json.loads(_memory_path(Path(config_dir))
                          .read_text(encoding="utf-8"))
        entry = data[mapping_signature(headers, filename)]
        mapping = {k: v for k, v in entry["mapping"].items()
                   if k in FIELDS}
        return {"mapping": mapping, "date_format":
                entry.get("date_format")}
    except Exception:
        return None


def remember_mapping(config_dir, headers, filename, mapping,
                     date_format):
    """Persist a confirmed mapping under the org config dir only."""
    path = _memory_path(Path(config_dir))
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        data = {}
    if not isinstance(data, dict):
        data = {}
    data[mapping_signature(headers, filename)] = {
        "mapping": {k: mapping.get(k) for k in FIELDS},
        "date_format": date_format, "headers": list(headers),
        "filename": sanitize_filename(filename)}
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path, json.dumps(data, indent=2, sort_keys=True))
