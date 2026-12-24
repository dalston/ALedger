"""entry.history — undo/redo over the entry inverse records.

Undo applies the newest inverse record and pushes ITS inverse
onto the redo stack, so undo/redo walk the same journal states
back and forth. Any new edit (entry.store.commit ->
undo.push_undo) clears redo. Stacks persist server-side in
organizations/<id>/config/entry-undo.json (0600, capped), so
they survive browser reloads/view switches; the web layer also
mirrors labels/depths in sessionStorage for instant buttons.
Records carry journal text: never log/return them — only the
human label + depths leave this module (history_state).
"""
from __future__ import annotations

from ..core.errors import AledgerError
from .store import block_hash as _hash, commit as _commit, \
    join_lines as _join, load as _load
from .undo import drop_redo, drop_undo, peek_redo, peek_undo, \
    push_redo, push_undo_keep_redo, stacks

__all__ = ["undo_last", "redo_last", "history_state",
           "record_label"]

_LABELS = {"add": "add transaction", "edit": "edit transaction",
           "delete": "delete transaction", "tag": "tag transaction",
           "untag": "untag transaction",
           "bulk-edit": "bulk edit", "assign": "account assignment",
           "ai-assign": "AI account assignment",
           "note": "transaction note"}


def record_label(record: dict | None) -> str:
    """Human action name for a record ('AI assign to X' when the
    writer stored an explicit label; else from `undone`)."""
    if not record:
        return ""
    if record.get("label"):
        return str(record["label"])[:120]
    return _LABELS.get(record.get("undone", "add"),
                       str(record.get("undone", "edit")))


def history_state(organization: str) -> dict:
    """{can_undo, can_redo, undo_label, redo_label, depths}."""
    undo, redo = stacks(organization)
    return {"can_undo": bool(undo), "can_redo": bool(redo),
            "undo_label": record_label(undo[-1] if undo else None),
            "redo_label": record_label(redo[-1] if redo else None),
            "undo_depth": len(undo), "redo_depth": len(redo)}


def _find_block(lines, bounds, index, block_hash) -> int:
    """Block position (0-based) matching block_hash: prefer the
    recorded index, else a unique match anywhere. Raises when
    the journal changed too much to undo safely."""
    def digest(pos):
        s, e = bounds[pos]
        return _hash("\n".join(lines[s:e]))
    if isinstance(index, int) and 1 <= index <= len(bounds) \
            and digest(index - 1) == block_hash:
        return index - 1
    matches = [i for i in range(len(bounds)) if digest(i) == block_hash]
    if len(matches) == 1:
        return matches[0]
    raise AledgerError(
        "bad-input",
        "journal changed since that entry operation; "
        "undo is no longer safe (nothing changed)")


def _apply(text, lines, bounds, record):
    """(new_text, inverse_record, index) for one record. The
    inverse is captured from the CURRENT journal before the
    record applies, which is what makes redo exact."""
    op, index = record["op"], record.get("index")
    label = {"undone": record.get("undone", "add")}
    if record.get("label"):
        label["label"] = record["label"]
    if op == "delete_at" and isinstance(record.get("orig_len"), int) \
            and len(text) >= record["orig_len"] \
            and _hash(text[:record["orig_len"]]) == \
            record.get("orig_hash"):
        pos = _find_block(lines, bounds, index,
                          record["block_hash"])
        start, end = bounds[pos]
        inverse = {"op": "insert_at", "index": pos + 1,
                   "text": "\n".join(lines[start:end]),
                   "blank_after": False, **label}
        return text[:record["orig_len"]], inverse, index
    if op == "delete_at":
        pos = _find_block(lines, bounds, index,
                          record["block_hash"])
        start, end = bounds[pos]
        blank = end < len(lines) and not lines[end].strip()
        inverse = {"op": "insert_at", "index": pos + 1,
                   "text": "\n".join(lines[start:end]),
                   "blank_after": blank, **label}
        del lines[start:end + (1 if blank else 0)]
        return _join(lines, text), inverse, index
    if op == "insert_at":
        block_lines = record["text"].splitlines()
        inverse = {"op": "delete_at", "index": index,
                   "block_hash": _hash(record["text"]), **label}
        if isinstance(index, int) and 1 <= index <= len(bounds):
            at = bounds[index - 1][0]
            lines[at:at] = block_lines + \
                ([""] if record.get("blank_after") else [])
        else:  # was the last entry: append
            if lines and lines[-1].strip():
                lines.append("")
            lines += block_lines
        return _join(lines, text), inverse, index
    if op == "replace_at":
        pos = _find_block(lines, bounds, index, record["new_hash"])
        start, end = bounds[pos]
        inverse = {"op": "replace_at", "index": pos + 1,
                   "text": "\n".join(lines[start:end]),
                   "new_hash": _hash(record["text"]), **label}
        lines[start:end] = record["text"].splitlines()
        return _join(lines, text), inverse, index
    if op == "replace_many":
        items = record.get("items") or []
        resolved = [(_find_block(lines, bounds, i.get("index"),
                                  i.get("new_hash")), i)
                    for i in items]
        inverse_items = []
        for pos, item in resolved:
            start, end = bounds[pos]
            inverse_items.append({
                "index": pos + 1,
                "text": "\n".join(lines[start:end]),
                "new_hash": _hash(item["text"])})
        for pos, item in resolved:
            start, end = bounds[pos]
            lines[start:end] = item["text"].splitlines()
        inverse = {"op": "replace_many", "items": inverse_items,
                   **label}
        return _join(lines, text), inverse, \
            (items[0]["index"] if items else None)
    raise AledgerError("internal", "unknown undo record")


def _step(organization: str, direction: str) -> dict:
    path, text, _txns, bounds = _load(organization, write=True)
    record = peek_undo(organization) if direction == "undo" \
        else peek_redo(organization)
    if record is None:
        raise AledgerError(
            "not-found",
            f"nothing to {direction} for this organization")
    new_text, inverse, index = _apply(
        text, text.splitlines(), bounds, record)
    backup = _commit(organization, path, new_text, None)
    if direction == "undo":
        drop_undo(organization)
        push_redo(organization, inverse)
    else:
        drop_redo(organization)
        push_undo_keep_redo(organization, inverse)
    return {"undone": record.get("undone", "add"),
            "label": record_label(record), "index": index,
            "backup": backup, "changed": True,
            "history": history_state(organization)}


def undo_last(organization: str) -> dict:
    """Undo newest edit; its inverse lands on the redo stack."""
    return _step(organization, "undo")


def redo_last(organization: str) -> dict:
    """Redo newest undone edit; inverse returns to undo stack."""
    return _step(organization, "redo")
