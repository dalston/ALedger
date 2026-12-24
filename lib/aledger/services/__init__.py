"""services — shared back-end libraries for CLI/TUI/Web/API.

Purpose: one canonical implementation per domain concern; every
  interface is a thin adapter over these modules.
Public API (lazy, import submodules directly in new code):
  journal_store  load/backup/validate/counter-account/blocks
  accounts       rename/merge/tree/balances
  filtering      account/search/uncategorized predicates + compose
  filtered_views dashboard/budget/calendar filtered computations
  classify       uncategorized queue/apply/learned rule
  recategorize   bulk plan/apply/hash-only history
  import_files   org import/ listing/reading/archive/restore
  files          confined editor file access (tree/read/write)
  lint           shared lint engine + quickfix (editor/CLI)
  txn_flow       destination/from sign rule for one transaction
  txn_chart      chart aggregation over a filtered txn set
  filtered_totals filter-scoped account/title totals
  bulk_edit      bulk edit selected txns (never amount/description)
  import_conflicts exact/conflict/clean duplicate matcher + chooser
                   renderings/diffs/merge (import_conflict_values)
  import_apply   include-aware journal load, append/replace plan,
                   backup/atomic/re-parse write, one-undo manifest
  import_resolution classifications+resolutions -> plan/summary
  import_chooser terminal 1-4 conflict chooser (CLI/OFX)
  description    bank description normalisation (identity form)
Depends on: core, journal, rules, categorize, entry (tags only).
Depended on by: cli, tui, web, mcp. Never imports an interface.
Invariants: module target 120-250 lines, hard cap 300; Decimal
  money; per-commodity; backup -> atomic -> re-parse on writes.
"""
from __future__ import annotations

__all__ = ["journal_store", "accounts", "filtering",
           "filtered_views", "classify", "recategorize",
           "import_files", "files", "lint", "txn_flow",
           "txn_chart", "filtered_totals", "bulk_edit",
           "import_conflicts", "import_conflict_values",
           "import_apply", "import_resolution",
           "import_chooser", "description"]


def __getattr__(name: str):
    """Lazy submodule access: `services.accounts` without importing
    the whole layer (keeps context + startup small, avoids cycles)."""
    if name in __all__:
        from importlib import import_module
        return import_module(f".{name}", __name__)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
