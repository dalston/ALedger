"""entry.undo — per-organization undo stack for manual entries.

Stack file: organizations/<id>/config/entry-undo.json (mode 0600,
atomic writes, capped at MAX_DEPTH). Each record holds the inverse
of one entry operation. Restoring a deleted/edited transaction
needs its original journal text, so records may contain journal
lines — this is user data under $ALEDGER_DATA like the journal
itself: never log it, never include it in errors or API responses.
Undo itself is not pushed (no redo); undoing walks the stack back.
"""
from __future__ import annotations

import json
from pathlib import Path

from ..core.atomic import atomic_write
from ..core.errors import AledgerError
from ..core.paths import organization_root

__all__ = ["undo_path", "push_undo", "peek_undo", "drop_undo",
           "MAX_DEPTH"]

MAX_DEPTH = 50
_OPS = ("delete_at", "insert_at", "replace_at", "replace_many")


def undo_path(organization: str) -> Path:
    return organization_root(organization) / "config" / "entry-undo.json"


def _load(organization: str) -> list[dict]:
    path = undo_path(organization)
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise AledgerError(
            "internal",
            "entry undo file is unreadable; journal left unchanged",
            hint="inspect organizations/<id>/config/entry-undo.json"
        ) from None
    stack = data.get("stack") if isinstance(data, dict) else None
    if not isinstance(stack, list) or not all(
            isinstance(r, dict) and r.get("op") in _OPS for r in stack):
        raise AledgerError(
            "internal",
            "entry undo file is malformed; journal left unchanged",
            hint="inspect organizations/<id>/config/entry-undo.json")
    return stack


def _save(organization: str, stack: list[dict]) -> None:
    atomic_write(undo_path(organization),
                 json.dumps({"version": 1, "stack": stack}) + "\n",
                 mode=0o600)


def push_undo(organization: str, record: dict) -> None:
    stack = _load(organization)
    stack.append(record)
    _save(organization, stack[-MAX_DEPTH:])


def peek_undo(organization: str) -> dict | None:
    """Most recent inverse record, or None when the stack is empty.
    The record is only dropped (drop_undo) after it applies cleanly,
    so a failed undo can be retried after fixing the journal."""
    stack = _load(organization)
    return stack[-1] if stack else None


def drop_undo(organization: str) -> None:
    stack = _load(organization)
    if stack:
        _save(organization, stack[:-1])
