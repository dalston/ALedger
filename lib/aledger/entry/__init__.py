"""entry — manual transaction add/edit/delete/undo + tags.

Logic in entry.logic (text-level journal rewrites, backup + atomic
write + re-parse, undo stack in organizations/<id>/config/
entry-undo.json); CLI in entry.cli (`aledger entry ...`); web routes
in web.entry_routes (POST/PATCH/DELETE /api/entry...).
Entries are addressed by 1-based index in journal order.
Tags are hledger header comment tags: `; tag:foo`.
"""
from __future__ import annotations

from .logic import (DEFAULT_FROM_ACCOUNT, add_transaction,
                    delete_transaction, edit_transaction, entry_dict,
                    history_state, list_entries, redo_last,
                    tag_transaction, undo_last, untag_transaction)

__all__ = ["DEFAULT_FROM_ACCOUNT", "add_transaction",
           "delete_transaction", "edit_transaction", "entry_dict",
           "list_entries", "tag_transaction", "undo_last",
           "redo_last", "history_state",
           "untag_transaction"]
