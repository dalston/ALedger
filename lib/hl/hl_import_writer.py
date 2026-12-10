"""Journal writer and audit manifest for the staged import pipeline.

Converts approved/corrected ``TransactionRecord`` objects into hledger
journal entries and appends them atomically.  Produces a YAML audit
manifest recording every classification decision for traceability.
"""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import tempfile
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from hl.hl_pipeline import (
    Confidence,
    ImportRun,
    ReviewStatus,
    TransactionRecord,
)

__all__ = [
    'format_journal_entry',
    'validate_journal',
    'write_to_journal',
    'backup_journal',
    'write_manifest',
]

logger = logging.getLogger(__name__)

_AMOUNT_COL = 50


# ── Journal formatting ──────────────────────────────────────────────────

def format_journal_entry(txn: TransactionRecord) -> str:
    """Format a single transaction as an hledger journal entry.

    Produces the standard double-entry format::

        2026-03-05 Debit Card - Sig Walmart.com BENTONVILLE AR
            assets:bank:checking                          $-90.41
            expenses:food:grocery                        $90.41
    """
    desc = txn.raw_description or txn.description
    desc = ' '.join(desc.split())
    lines: list[str] = [f'{txn.date} {desc}']

    source = txn.source_account or 'assets:unknown'
    dest = txn.final_account or 'expenses:uncategorized'
    amount = txn.amount

    source_line = _posting_line(source, amount)
    dest_amount = -amount
    if amount + dest_amount != Decimal('0'):
        raise ValueError(
            f'Unbalanced entry: {source} {amount} + {dest} {dest_amount} != 0'
        )
    dest_line = _posting_line(dest, dest_amount)

    lines.append(source_line)
    lines.append(dest_line)
    return '\n'.join(lines)


def _posting_line(account: str, amount: Decimal) -> str:
    """Build a single posting line with aligned dollar amount."""
    prefix = f'    {account}'
    formatted = _format_amount(amount)
    if len(prefix) < _AMOUNT_COL:
        padding = ' ' * (_AMOUNT_COL - len(prefix))
    else:
        padding = '  '
    return f'{prefix}{padding}{formatted}'


def _format_amount(amount: Decimal) -> str:
    """Format a Decimal as ``$X.XX`` with exactly 2 decimal places."""
    if amount < 0:
        return f'$-{abs(amount):.2f}'
    return f'${amount:.2f}'


# ── Journal validation ─────────────────────────────────────────────────

def validate_journal(journal_path: str | Path) -> tuple[bool, str]:
    """Run ``hledger print`` to verify journal integrity.

    Returns ``(True, '')`` if the journal is valid, or
    ``(False, error_message)`` if hledger reports problems.
    """
    try:
        result = subprocess.run(
            ['hledger', 'print', '-f', str(journal_path)],
            capture_output=True, text=True, timeout=30,
        )
    except FileNotFoundError:
        return False, 'hledger not found on PATH'
    except subprocess.TimeoutExpired:
        return False, 'hledger print timed out after 30s'
    if result.returncode != 0:
        return False, result.stderr.strip()
    return True, ''


# ── Atomic journal write ────────────────────────────────────────────────

def backup_journal(journal_path: Path) -> Path:
    """Create a timestamped backup of the journal file.

    Returns the path to the backup file.
    """
    journal_path = Path(journal_path)
    ts = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    backup = journal_path.with_suffix(f'.{ts}.bak')
    shutil.copy2(journal_path, backup)
    logger.info('Backup created: %s', backup)
    return backup


def write_to_journal(
    run: ImportRun,
    *,
    backup: bool = True,
    validate: bool = True,
    dry_run: bool = False,
) -> int:
    """Append approved/corrected transactions to the journal file.

    Uses an atomic tempfile-and-rename strategy: reads the existing
    journal, appends new entries, writes to a temporary file, then
    renames over the original.

    Returns the count of transactions written.

    When *validate* is True (the default), runs ``hledger print``
    after writing to verify journal integrity.  If validation fails
    and a backup exists, the journal is restored automatically.

    Appends ``'import'`` to ``run.stages_completed`` (idempotent).
    """
    entries: list[str] = []
    for txn in run.transactions:
        if txn.review_status in (ReviewStatus.APPROVED, ReviewStatus.CORRECTED):
            entries.append(format_journal_entry(txn))

    if not entries:
        logger.info('No transactions to write.')
        return 0

    journal_path = Path(run.journal_path)

    if dry_run:
        for entry in entries:
            print(entry)
            print()
        return len(entries)

    if backup and journal_path.exists():
        backup_journal(journal_path)

    existing = ''
    if journal_path.exists():
        existing = journal_path.read_text()

    new_content = existing
    if new_content and not new_content.endswith('\n'):
        new_content += '\n'

    for entry in entries:
        new_content += '\n' + entry + '\n'

    target_dir = str(journal_path.parent)
    fd = tempfile.NamedTemporaryFile(
        mode='w', dir=target_dir, delete=False, suffix='.tmp',
    )
    try:
        fd.write(new_content)
        fd.close()
        os.rename(fd.name, str(journal_path))
    except BaseException:
        fd.close()
        try:
            os.unlink(fd.name)
        except OSError:
            logger.debug("Failed to remove temp file %s", fd.name, exc_info=True)
        raise

    logger.info('Wrote %d entries to %s', len(entries), journal_path)

    if validate:
        valid, err = validate_journal(journal_path)
        if not valid:
            logger.error('Post-write validation failed: %s', err)
            backup_files = sorted(
                journal_path.parent.glob(f'{journal_path.stem}.*.bak'),
                reverse=True,
            )
            if backup_files:
                shutil.copy2(backup_files[0], journal_path)
                logger.info('Restored journal from %s', backup_files[0])
            raise RuntimeError(
                f'Journal validation failed after write, restored from backup: {err}'
            )

    if 'import' not in run.stages_completed:
        run.stages_completed.append('import')

    run.completed_at = datetime.now(timezone.utc).isoformat()
    return len(entries)


# ── Audit manifest ──────────────────────────────────────────────────────

def _count_by(txns: list[TransactionRecord],
              attr: str, value: object) -> int:
    return sum(1 for t in txns if getattr(t, attr) == value)


def write_manifest(
    run: ImportRun,
    manifest_dir: Path | str = 'cache/import-state',
) -> Path:
    """Write a YAML audit manifest recording all classification decisions.

    The manifest is the primary audit artifact: it records exactly how
    every transaction was categorized and whether the user intervened.

    Returns the path to the written manifest file.
    """
    manifest_dir = Path(manifest_dir)
    manifest_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = manifest_dir / f'manifest-{run.run_id}.yaml'

    txns = run.transactions
    imported = [t for t in txns
                if t.review_status in (ReviewStatus.APPROVED,
                                       ReviewStatus.CORRECTED)]
    skipped = [t for t in txns if t.review_status == ReviewStatus.SKIPPED]
    corrected = [t for t in txns if t.review_status == ReviewStatus.CORRECTED]

    lines: list[str] = []
    lines.append('# Import Audit Manifest')
    lines.append(f'run_id: {run.run_id}')
    lines.append(f'timestamp: {run.completed_at or datetime.now(timezone.utc).isoformat()}')
    lines.append(f'institution: {run.institution}')
    lines.append(f'account: {run.account_id}')
    lines.append(f'csv_file: {run.csv_path}')
    lines.append(f'journal_file: {run.journal_path}')
    if run.rules_path:
        lines.append(f'rules_file: {run.rules_path}')
    lines.append(f'ledger_account: {run.ledger_account}')

    lines.append('')
    lines.append('summary:')
    lines.append(f'  total_transactions: {len(txns)}')
    lines.append(f'  imported: {len(imported)}')
    lines.append(f'  skipped: {len(skipped)}')
    lines.append(f'  auto_approved: {len(run.auto_approved)}')
    lines.append(f'  manually_reviewed: {len(corrected)}')

    lines.append('')
    lines.append('classification_breakdown:')
    for conf in Confidence:
        count = _count_by(txns, 'confidence', conf)
        if count:
            lines.append(f'  {conf.value}: {count}')

    lines.append('')
    lines.append('stages_completed:')
    for stage in run.stages_completed:
        lines.append(f'  - {stage}')

    if run.warnings:
        lines.append('')
        lines.append('warnings:')
        for w in run.warnings:
            lines.append(f'  - {_yaml_quote(w)}')

    if run.errors:
        lines.append('')
        lines.append('errors:')
        for e in run.errors:
            lines.append(f'  - {_yaml_quote(e)}')

    lines.append('')
    lines.append('transactions:')
    for txn in txns:
        lines.append(f'  - date: {txn.date}')
        lines.append(f'    description: {_yaml_quote(txn.raw_description)}')
        lines.append(f'    amount: {txn.amount}')
        lines.append(f'    account: {txn.final_account}')
        lines.append(f'    confidence: {txn.confidence.value}')
        lines.append(f'    confidence_score: {round(txn.confidence_score, 2)}')
        lines.append(f'    matched_rule: {_yaml_quote(txn.matched_rule)}')
        lines.append(f'    review_status: {txn.review_status.value}')
        if txn.user_correction:
            lines.append(f'    user_correction: {txn.user_correction}')
        if txn.review_note:
            lines.append(f'    review_note: {_yaml_quote(txn.review_note)}')

    lines.append('')
    manifest_path.write_text('\n'.join(lines))
    run.manifest_path = manifest_path
    logger.info('Manifest written: %s', manifest_path)
    return manifest_path


def _yaml_quote(s: str) -> str:
    """Quote a string for safe YAML embedding."""
    if not s:
        return '""'
    if any(c in s for c in ':#{}[]|>&*!%@`'):
        return '"' + s.replace('\\', '\\\\').replace('"', '\\"') + '"'
    return s
