"""org.migrate — move a legacy households/ layout to organizations/.

Only with explicit confirmation (the CLI asks on a TTY, --yes when
not); status/doctor only offer it, never move silently.
"""
from __future__ import annotations

import shutil
from pathlib import Path

from ..core.paths import (data_root, is_valid_organization_id,
                          organization_root, organizations_root)
from .core import _now, _utc_from_ts, load_metadata, save_metadata

__all__ = ["legacy_layout_exists", "migrate_legacy"]

MIGRATED_NOTE = "Migrated from households/{old} on {when}."

def legacy_layout_exists(root: Path | None = None) -> bool:
    """True when a pre-rename $ALEDGER_DATA/households/ dir has orgs."""
    base = (root or data_root()) / "households"
    return base.is_dir() and any(p.is_dir() for p in base.iterdir())


def migrate_legacy(root: Path | None = None, yes: bool = False,
                   force: bool = False) -> dict:
    """Move each households/<id>/ dir to organizations/<id>/, write
    metadata + a MIGRATED note. Requires yes=True (the CLI confirms
    on a TTY first); never moves silently. Returns a result dict."""
    base = root or data_root()
    legacy = base / "households"
    if not legacy_layout_exists(base):
        return {"ok": False, "error": "no legacy households/ layout found"}
    if not yes:
        return {"ok": False, "needs_confirmation": True,
                "error": "refusing to move without confirmation; "
                         "re-run with --yes"}
    existing = {d.name for d in organizations_root(base).iterdir()
                if d.is_dir()} if organizations_root(base).is_dir() else set()
    if existing and not force:
        return {"ok": False,
                "error": "organizations/ already exists with orgs "
                         f"({', '.join(sorted(existing))}); re-run with "
                         "--force to move only non-colliding ids"}
    moved, skipped = [], []
    when = _now()
    for d in sorted(legacy.iterdir(), key=lambda p: p.name):
        if not d.is_dir():
            continue
        if d.name in existing:
            skipped.append(d.name)
            continue
        if not is_valid_organization_id(d.name):
            skipped.append(d.name)
            continue
        created = _utc_from_ts(d.stat().st_mtime)
        shutil.move(str(d), str(organization_root(d.name, base)))
        meta = load_metadata(d.name, base)
        meta["id"] = d.name
        if not meta.get("created_at"):
            meta["created_at"] = created
        note = MIGRATED_NOTE.format(old=d.name, when=when)
        meta["notes"] = ((meta.get("notes") or "") + "\n" + note).strip()
        save_metadata(d.name, meta, base)
        (organization_root(d.name, base) / "MIGRATED").write_text(
            note + "\n", encoding="utf-8")
        moved.append(d.name)
    if legacy.is_dir() and not any(p.is_dir() for p in legacy.iterdir()):
        legacy.rmdir()
    return {"ok": True, "moved": moved, "skipped": skipped}


