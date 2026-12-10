"""Bridge between the import pipeline and the classify curses TUI.

Wraps TransactionRecord objects so they look like CsvTransaction, then
launches ClassifyUI for interactive category review.  After the TUI exits,
category edits are written back to the pipeline's TransactionRecord objects.
"""
from __future__ import annotations

import argparse
import curses
import logging

from hl.hl_pipeline import ImportRun, ReviewStatus, TransactionRecord

__all__ = ['ImportTransactionAdapter', 'launch_classify_tui']

logger = logging.getLogger(__name__)


# ── Adapter ───────────────────────────────────────────────────────────


class ImportTransactionAdapter:
    """Make a TransactionRecord look like CsvTransaction for ClassifyUI.

    ClassifyUI wraps each transaction in a CsvTransactionAdapter which
    reads ``.raw``, ``.description``, ``.category``, ``.rule_category``,
    ``.row_number``, and ``.category_source`` from the underlying object.
    This adapter provides exactly that interface.
    """

    def __init__(self, txn: TransactionRecord) -> None:
        self._txn = txn
        self.raw = txn.raw
        self.description = txn.description or txn.raw_description
        self.payee = ''
        self.notes = ''
        self.row_number = txn.row_number
        self.category_source = txn.category_source
        self.is_new = False
        self.csv_category = ''
        self.llm_category = ''
        self.rule_category = txn.account or ''

    @property
    def category(self) -> str:
        return (
            self.csv_category or self.rule_category or self.llm_category or ''
        )

    @property
    def match_text(self) -> str:
        parts = [self.description, self.payee, self.notes]
        return ' '.join(p for p in parts if p)


# ── TUI Launcher ─────────────────────────────────────────────────────


def _build_args(run: ImportRun, config) -> argparse.Namespace:
    """Build minimal args namespace expected by ClassifyUI."""
    return argparse.Namespace(
        csv_file=str(run.csv_path) if run.csv_path else '',
        api_url=getattr(config, 'llm_api_url', 'http://localhost:11434'),
        model=getattr(config, 'llm_model', ''),
        timeout=getattr(config, 'llm_timeout', 120),
        batch_size=getattr(config, 'llm_batch_size', 15),
        verbose=getattr(config, 'verbose', False),
    )


def _apply_changes(
    adapters: list[ImportTransactionAdapter],
    transactions: list[TransactionRecord],
) -> int:
    """Write TUI edits back to TransactionRecord objects.

    Returns count of transactions whose category was changed.
    """
    changed = 0
    for adapter, txn in zip(adapters, transactions):
        new_cat = adapter.rule_category
        original = txn.account or ''
        if new_cat and new_cat != original:
            txn.user_correction = new_cat
            txn.review_status = ReviewStatus.CORRECTED
            changed += 1
        else:
            txn.review_status = ReviewStatus.APPROVED
    return changed


def launch_classify_tui(
    run: ImportRun,
    config,
    accounts: list[str],
    rules: list,
) -> bool:
    """Launch the classify curses TUI for import review.

    Parameters
    ----------
    run : ImportRun
        The pipeline run whose transactions need review.
    config : PipelineConfig
        Pipeline configuration (used for LLM settings).
    accounts : list[str]
        Known account names for auto-completion.
    rules : list
        Parsed categorization rules.

    Returns
    -------
    bool
        True if the user quit without importing (declined the import).
        False if the TUI exited normally (transactions reviewed).
    """
    from hl.hl_classify_ui import ClassifyUI

    if not run.transactions:
        logger.info("No transactions to review")
        return False

    adapters = [ImportTransactionAdapter(t) for t in run.transactions]

    first_raw = run.transactions[0].raw
    csv_headers = list(first_raw.keys()) if first_raw else []

    args = _build_args(run, config)

    default_account = 'expenses:uncategorized'
    source_account = run.ledger_account or ''

    ui = ClassifyUI(
        transactions=adapters,
        csv_headers=csv_headers,
        known_accounts=accounts,
        rules=rules,
        rules_path=str(run.rules_path) if run.rules_path else None,
        default_account=default_account,
        source_account=source_account,
        args=args,
    )

    from hl.hl_classify_ui import _QuitException

    user_quit = False
    try:
        curses.wrapper(ui.run)
    except _QuitException:
        user_quit = True

    if user_quit and not getattr(ui, '_imported', False):
        logger.info("User quit TUI without importing — leaving transactions unchanged")
        return True

    changed = _apply_changes(adapters, run.transactions)
    logger.info(
        "TUI review complete: %d/%d categories changed",
        changed,
        len(run.transactions),
    )
    return False
