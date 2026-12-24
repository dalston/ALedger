"""entry.store — journal load/commit plumbing for entry operations.

One write path for every mutation: pre-parse the new text, back up
the journal (main.journal.bak-YYYYMMDD-HHMMSS-ffffff), atomic_write,
re-parse the file (restoring the backup on failure), then push the
inverse record onto the undo stack. Archived organizations reject
writes here so no caller can forget the check.
"""
from __future__ import annotations

import hashlib
import shutil
from datetime import datetime
from pathlib import Path

from ..core.atomic import atomic_write, backup_file


def _backup(path: Path) -> Path:
    backup = backup_file(path, microseconds=True)
    assert backup is not None
    return backup
from ..core.errors import AledgerError
from ..journal import JournalError, parse_file, parse_journal
from ..org import is_archived
from ..services.journal_store import load_journal
from ..services.txn_flow import flow_dict
from .journal_text import block_bounds, comment_tags
from .undo import push_undo

__all__ = ["load", "commit", "join_lines", "block_hash",
           "check_index", "entry_dict"]


def block_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load(organization: str, write: bool = False):
    """(path, text, txns, bounds); bounds must align with txns."""
    if write and is_archived(organization):
        raise AledgerError(
            "archived",
            f"organization {organization!r} is archived; "
            "entry writes are blocked")
    path, text, txns = load_journal(organization)
    bounds = block_bounds(text)
    if len(bounds) != len(txns):
        raise AledgerError("internal",
                           "journal blocks do not align with "
                           "transactions; refusing to edit")
    return path, text, txns, bounds


def check_index(index, count: int) -> int:
    if isinstance(index, bool) or not isinstance(index, int) \
            or not 1 <= index <= count:
        raise AledgerError(
            "not-found",
            f"no entry {index!r} (journal has {count} entries; "
            "indexes are 1-based, see `entry list`)")
    return index


def entry_dict(index: int, txn) -> dict:
    return {"index": index, "date": txn.date.isoformat(),
            "description": txn.description,
            "status": txn.status, "comment": txn.comment,
            "tags": comment_tags(txn.comment),
            "note": getattr(txn, "note", "") or "",
            # Destination/from view (services.txn_flow sign rule);
            # note edit's account/from_account are the counter/other
            # posting pair, which is the reverse for income/refunds.
            "flow": flow_dict(txn),
            "postings": [{"account": p.account,
                          "amount": str(p.money.amount)
                          if p.money else None,
                          "commodity": p.money.commodity
                          if p.money else None}
                         for p in txn.postings]}


def join_lines(lines: list[str], original: str) -> str:
    text = "\n".join(lines)
    if original.endswith("\n") and not text.endswith("\n"):
        text += "\n"
    return text


def commit(organization: str, path: Path, new_text: str,
           undo_record: dict | None) -> str:
    """Pre-parse, backup, atomic write, re-parse; push inverse.
    Returns the backup path."""
    try:
        parse_journal(new_text)
    except JournalError as exc:
        raise AledgerError("bad-journal", str(exc)) from None
    backup = _backup(path)
    atomic_write(path, new_text)
    try:
        parse_file(path)
    except Exception:
        shutil.copy2(backup, path)  # restore; never leave a bad journal
        raise AledgerError("internal",
                           "rewrite failed re-parse; backup restored"
                           ) from None
    if undo_record is not None:
        push_undo(organization, undo_record)
    return str(backup)
