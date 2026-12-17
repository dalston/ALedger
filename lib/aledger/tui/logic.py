"""tui.logic — compatibility shim; logic lives in services.

Purpose: old import path for TUI screens/tests. New code imports
  aledger.services.journal_store / .accounts / core.money directly.
Depends on: services, core.money. Depended on by: tui screens.
"""
from __future__ import annotations

from ..core.money import format_balances  # noqa: F401
from ..services.accounts import (TreeNode, build_tree,  # noqa: F401
                                 flatten_tree, merge_accounts,
                                 rename_account)
from ..services.journal_store import (  # noqa: F401
    BARE_POST_RE, POST_RE, backup_journal, counter_account,
    load_journal, load_rules, txn_block_bounds, validate_account)

__all__ = ["TreeNode", "load_journal", "build_tree",
           "flatten_tree", "format_balances", "validate_account",
           "rename_account", "merge_accounts", "load_rules",
           "backup_journal", "counter_account", "txn_block_bounds",
           "POST_RE", "BARE_POST_RE"]
