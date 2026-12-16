"""rules.store — file operations for one org's rules/ directory.

Confines filenames to <org>/rules/<basename>.rules, lists files,
builds the editor payload (rules + categories + aggregated
journal descriptions for live match counts + conflicts), and
performs save/undo as backup -> atomic write -> re-parse
(restore on failure). HTTP/ACL live in web.rules_routes; this
module raises StoreError(code, message, extra) for the route
layer to map. No patterns/accounts are logged anywhere here.
"""
from __future__ import annotations

import re
import shutil
from collections import Counter
from datetime import datetime
from pathlib import Path

from ..core.atomic import atomic_write
from ..core.paths import journal_file, organization_root
from ..journal import parse_file
from ..org import require_writable
from . import parse_rules
from .checks import diff_rules, find_conflicts
from .document import parse_document, text_hash

__all__ = ["StoreError", "rules_dir", "safe_rules_path",
           "list_rule_files", "load_rules_file", "save_rules_file",
           "undo_rules_file"]

_FILE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*\.rules$")
_MAX_DESCRIPTIONS = 2000


class StoreError(Exception):
    def __init__(self, code, message, extra=None):
        super().__init__(message)
        self.code, self.message = code, message
        self.extra = extra or {}


def rules_dir(organization: str) -> Path:
    return organization_root(organization) / "rules"


def safe_rules_path(organization: str, name) -> Path | None:
    """<org>/rules/<basename>.rules or None. Basename only: any
    slash, dot-dot, or non-.rules name is rejected outright."""
    if not isinstance(name, str) or not _FILE_RE.match(name) \
            or ".." in name or Path(name).name != name:
        return None
    base = rules_dir(organization)
    path = base / name
    return path if path.parent == base else None


def list_rule_files(organization: str) -> list[dict]:
    base, out = rules_dir(organization), []
    for path in sorted(base.glob("*.rules")) if base.is_dir() \
            else []:
        if not _FILE_RE.match(path.name):
            continue
        try:
            count = len(parse_rules(
                path.read_text(encoding="utf-8")).rules)
            out.append({"file": path.name, "rules": count})
        except Exception:
            out.append({"file": path.name, "rules": None,
                        "error": "does not parse"})
    return out


def _journal(organization: str):
    path = journal_file(organization)
    if not path.is_file():
        return [], []
    try:
        txns = parse_file(path)
    except Exception:
        return [], []
    counts = Counter(t.description for t in txns if t.description)
    descs = [{"description": d, "count": n} for d, n in
             counts.most_common(_MAX_DESCRIPTIONS)]
    accounts = sorted({p.account for t in txns for p in t.postings})
    return descs, accounts


def _backups(path: Path) -> list[Path]:
    return sorted(path.parent.glob(path.name + ".bak-*"))


def _backup(path: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = path.with_name(f"{path.name}.bak-{stamp}")
    n = 1
    while backup.exists():
        backup = path.with_name(f"{path.name}.bak-{stamp}-{n}")
        n += 1
    shutil.copy2(path, backup)
    return backup


def _require_writable(organization: str) -> None:
    try:
        require_writable(organization)
    except ValueError:
        raise StoreError("archived", "organization is archived; "
                         "restore it first") from None


def _path_or_raise(organization: str, name) -> Path:
    path = safe_rules_path(organization, name)
    if path is None:
        raise StoreError("bad-input", "invalid rules file name")
    if not path.is_file():
        raise StoreError("not-found", "rules file not found")
    return path


def load_rules_file(organization: str, name: str) -> dict:
    """Editor payload for one file (can_write added by routes)."""
    path = _path_or_raise(organization, name)
    text = path.read_text(encoding="utf-8")
    doc = parse_document(text)  # ValueError -> unparseable
    descs, accounts = _journal(organization)
    categories = set(accounts) | {r.account for r in doc.rules}
    if doc.default_account:
        categories.add(doc.default_account)
    mine = {" ".join(r.pattern.lower().split()): r.account
            for r in doc.rules}
    cross = []
    for entry in list_rule_files(organization):
        if entry["file"] == name or entry["rules"] is None:
            continue
        try:
            other = parse_rules((rules_dir(organization)
                                 / entry["file"]).read_text(
                                     encoding="utf-8"))
        except Exception:
            continue
        categories |= {r.account for r in other.rules}
        for r in other.rules:
            key = " ".join(r.pattern.lower().split())
            if key in mine and mine[key] != r.account:
                cross.append({"pattern": r.pattern,
                              "file": entry["file"],
                              "accounts": [mine[key], r.account]})
    return {"organization": organization, "file": name,
            "files": list_rule_files(organization),
            "rules": [r.as_dict() for r in doc.rules],
            "default_account": doc.default_account,
            "header": doc.header,
            "categories": sorted(categories),
            "descriptions": descs,
            "descriptions_truncated":
                len(descs) >= _MAX_DESCRIPTIONS,
            "conflicts": find_conflicts(doc.rules),
            "cross_file_conflicts": cross,
            "hash": text_hash(text),
            "can_undo": bool(_backups(path))}


def save_rules_file(organization: str, name, submitted: list,
                    base_hash=None,
                    confirm_conflicts: bool = False) -> dict:
    """Validate + render + backup + atomic write + re-parse.
    Returns {saved, diff, conflicts}. Raises StoreError for
    stale/conflict/archived/bad ids; ValueError if the file on
    disk no longer parses."""
    path = _path_or_raise(organization, name)
    text = path.read_text(encoding="utf-8")
    if base_hash and base_hash != text_hash(text):
        raise StoreError("stale", "file changed on disk since it "
                         "was loaded; reload before saving")
    conflicts = [c for c in find_conflicts(submitted)
                 if not c.get("duplicate")]
    if conflicts and not confirm_conflicts:
        raise StoreError("conflict", "duplicate patterns map to "
                         "different categories",
                         {"conflicts": conflicts})
    _require_writable(organization)
    doc = parse_document(text)
    try:
        rendered = doc.render(submitted)
    except ValueError:
        raise StoreError("bad-input", "rule ids do not match the "
                         "loaded file; reload") from None
    reparsed = parse_rules(rendered)  # validate before writing
    if [("re:" + r.pattern if r.regex else r.pattern, r.account)
            for r in reparsed.rules] != \
            [(r.pattern, r.account) for r in submitted]:
        raise StoreError("internal", "internal_error")
    diff = diff_rules(doc.rules, submitted)
    if rendered == text:
        return {"saved": False, "diff": diff,
                "conflicts": conflicts}
    backup = _backup(path)
    atomic_write(path, rendered)
    try:
        parse_rules(path.read_text(encoding="utf-8"))
    except Exception:
        atomic_write(path, backup.read_text(encoding="utf-8"))
        raise StoreError("internal", "internal_error") from None
    return {"saved": True, "diff": diff, "conflicts": conflicts}


def undo_rules_file(organization: str, name) -> dict:
    """Restore the newest backup. Current state is backed up
    first, so undo is itself undoable."""
    path = safe_rules_path(organization, name)
    if path is None:
        raise StoreError("bad-input", "invalid rules file name")
    backups = _backups(path)
    if not backups:
        raise StoreError("not-found", "no backup to undo to")
    _require_writable(organization)
    restored = backups[-1].read_text(encoding="utf-8")
    count = len(parse_rules(restored).rules)  # never restore junk
    if path.is_file():
        _backup(path)
    atomic_write(path, restored)
    return {"undone": True, "rules": count}
