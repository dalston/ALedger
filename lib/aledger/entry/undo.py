"""entry.undo — per-organization undo stack for manual entries.

Stack file: organizations/<id>/config/entry-undo.json (mode 0600,
atomic writes, capped at MAX_DEPTH). Each record holds the inverse
of one entry operation. Restoring a deleted/edited transaction
needs its original journal text, so records may contain journal
lines — this is user data under $ALEDGER_DATA like the journal
itself: never log it, never include it in errors or API responses.
Undo pushes its inverse to the redo stack (entry.history);
any new edit clears redo. File: {version:2, stack, redo};
version-1 files (stack only) still load.
"""
from __future__ import annotations

import json
from pathlib import Path

from ..core.atomic import atomic_write
from ..core.errors import AledgerError
from ..core.paths import organization_root

__all__ = ["undo_path", "push_undo", "peek_undo", "drop_undo",
           "push_redo", "peek_redo", "drop_redo",
           "push_undo_keep_redo", "stacks", "MAX_DEPTH"]

MAX_DEPTH = 50
_OPS = ("delete_at", "insert_at", "replace_at", "replace_many")


def undo_path(organization: str) -> Path:
    return organization_root(organization) / "config" / "entry-undo.json"


def _valid(stack) -> bool:
    return isinstance(stack, list) and all(
        isinstance(r, dict) and r.get("op") in _OPS for r in stack)


def stacks(organization: str) -> tuple[list[dict], list[dict]]:
    """(undo_stack, redo_stack), oldest first."""
    path = undo_path(organization)
    if not path.is_file():
        return [], []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise AledgerError(
            "internal",
            "entry undo file is unreadable; journal left unchanged",
            hint="inspect organizations/<id>/config/entry-undo.json"
        ) from None
    stack = data.get("stack") if isinstance(data, dict) else None
    redo = data.get("redo", []) if isinstance(data, dict) else None
    if not _valid(stack) or not _valid(redo):
        raise AledgerError(
            "internal",
            "entry undo file is malformed; journal left unchanged",
            hint="inspect organizations/<id>/config/entry-undo.json")
    return stack, redo


def _save(organization: str, stack: list[dict],
          redo: list[dict] | None = None) -> None:
    if redo is None:
        _, redo = stacks(organization)
    atomic_write(undo_path(organization),
                 json.dumps({"version": 2, "stack": stack[-MAX_DEPTH:],
                             "redo": redo[-MAX_DEPTH:]}) + "\n",
                 mode=0o600)


def push_undo(organization: str, record: dict) -> None:
    """New edit: push inverse, CLEAR redo (standard history)."""
    stack, _ = stacks(organization)
    _save(organization, stack + [record], redo=[])


def push_undo_keep_redo(organization: str, record: dict) -> None:
    """Redo step returning its inverse to the undo stack."""
    stack, redo = stacks(organization)
    _save(organization, stack + [record], redo=redo)


def push_redo(organization: str, record: dict) -> None:
    stack, redo = stacks(organization)
    _save(organization, stack, redo=redo + [record])


def peek_undo(organization: str) -> dict | None:
    """Most recent inverse, dropped only after it applies."""
    stack, _ = stacks(organization)
    return stack[-1] if stack else None


def peek_redo(organization: str) -> dict | None:
    _, redo = stacks(organization)
    return redo[-1] if redo else None


def drop_undo(organization: str) -> None:
    stack, redo = stacks(organization)
    if stack:
        _save(organization, stack[:-1], redo=redo)


def drop_redo(organization: str) -> None:
    stack, redo = stacks(organization)
    if redo:
        _save(organization, stack, redo=redo[:-1])
