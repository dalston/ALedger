"""Tests for hl_import_writer — journal writing and audit manifest."""
from __future__ import annotations

from collections import OrderedDict
from decimal import Decimal
from pathlib import Path

import pytest

from hl.hl_import_writer import (
    _format_amount,
    _posting_line,
    backup_journal,
    format_journal_entry,
    validate_journal,
    write_manifest,
    write_to_journal,
)
from hl.hl_pipeline import (
    Confidence,
    ImportRun,
    ReviewStatus,
    TransactionRecord,
)


# ── Helpers ─────────────────────────────────────────────────────────────

def _txn(
    row: int = 1,
    date: str = '2026-03-05',
    raw_desc: str = 'Debit Card - Sig Walmart.com BENTONVILLE AR',
    desc: str = 'Walmart',
    amount: str = '-90.41',
    account: str = 'expenses:food:grocery',
    source: str = 'assets:bank:prosperity:YMaximum-x0697',
    confidence: Confidence = Confidence.RULE_EXACT,
    score: float = 0.95,
    review: ReviewStatus = ReviewStatus.APPROVED,
    correction: str = '',
    matched_rule: str = 'walmart',
) -> TransactionRecord:
    return TransactionRecord(
        row_number=row,
        date=date,
        raw_description=raw_desc,
        description=desc,
        amount=Decimal(amount),
        raw=OrderedDict(),
        account=account,
        source_account=source,
        confidence=confidence,
        confidence_score=score,
        review_status=review,
        user_correction=correction,
        matched_rule=matched_rule,
    )


def _run(
    txns: list[TransactionRecord] | None = None,
    journal_path: Path | None = None,
) -> ImportRun:
    return ImportRun(
        run_id='test-run-001',
        institution='prosperity',
        account_id='x0697',
        csv_path=Path('import/export_20260305.csv'),
        rules_path=Path('rules/prosperity-checking-x0697.rules'),
        journal_path=journal_path or Path('data/2026.journal'),
        ledger_account='assets:bank:prosperity:YMaximum-x0697',
        transactions=txns or [],
    )


# ── format_journal_entry ───────────────────────────────────────────────

class TestFormatJournalEntry:
    def test_basic_entry(self):
        txn = _txn()
        entry = format_journal_entry(txn)
        lines = entry.split('\n')
        assert lines[0] == '2026-03-05 Debit Card - Sig Walmart.com BENTONVILLE AR'
        assert 'assets:bank:prosperity:YMaximum-x0697' in lines[1]
        assert '$-90.41' in lines[1]
        assert 'expenses:food:grocery' in lines[2]
        assert '$90.41' in lines[2]

    def test_uses_final_account_with_correction(self):
        txn = _txn(correction='expenses:food:dining')
        entry = format_journal_entry(txn)
        assert 'expenses:food:dining' in entry
        assert 'expenses:food:grocery' not in entry

    def test_positive_amount(self):
        txn = _txn(amount='100.00')
        entry = format_journal_entry(txn)
        assert '$100.00' in entry
        assert '$-100.00' in entry

    def test_zero_amount(self):
        txn = _txn(amount='0.00')
        entry = format_journal_entry(txn)
        assert '$0.00' in entry

    def test_large_amount(self):
        txn = _txn(amount='-1234567.89')
        entry = format_journal_entry(txn)
        assert '$-1234567.89' in entry

    def test_falls_back_to_description(self):
        txn = _txn(raw_desc='', desc='Walmart Grocery')
        entry = format_journal_entry(txn)
        assert 'Walmart Grocery' in entry.split('\n')[0]

    def test_multiline_description_collapsed(self):
        txn = _txn(raw_desc='Processing...\n Microsoft          St. Louis      USUS (Pending)')
        entry = format_journal_entry(txn)
        lines = entry.split('\n')
        assert len(lines) == 3
        assert lines[0] == '2026-03-05 Processing... Microsoft St. Louis USUS (Pending)'

    def test_tabs_and_carriage_returns_collapsed(self):
        txn = _txn(raw_desc='Some\tTabbed\r\nDescription')
        entry = format_journal_entry(txn)
        assert entry.split('\n')[0] == '2026-03-05 Some Tabbed Description'

    def test_multiple_spaces_collapsed(self):
        txn = _txn(raw_desc='Debit   Card  -   Walmart')
        entry = format_journal_entry(txn)
        assert entry.split('\n')[0] == '2026-03-05 Debit Card - Walmart'

    def test_falls_back_source_account(self):
        txn = _txn(source='')
        entry = format_journal_entry(txn)
        assert 'assets:unknown' in entry

    def test_falls_back_dest_account(self):
        txn = _txn(account='', correction='')
        entry = format_journal_entry(txn)
        assert 'expenses:uncategorized' in entry

    def test_three_lines(self):
        txn = _txn()
        lines = format_journal_entry(txn).split('\n')
        assert len(lines) == 3

    def test_amounts_balance(self):
        txn = _txn(amount='-50.25')
        entry = format_journal_entry(txn)
        assert '$-50.25' in entry
        assert '$50.25' in entry


# ── _format_amount ─────────────────────────────────────────────────────

class TestFormatAmount:
    def test_negative(self):
        assert _format_amount(Decimal('-90.41')) == '$-90.41'

    def test_positive(self):
        assert _format_amount(Decimal('90.41')) == '$90.41'

    def test_zero(self):
        assert _format_amount(Decimal('0')) == '$0.00'

    def test_rounds(self):
        assert _format_amount(Decimal('1.999')) == '$2.00'


# ── _posting_line ──────────────────────────────────────────────────────

class TestPostingLine:
    def test_short_account(self):
        line = _posting_line('expenses:food', Decimal('50.00'))
        assert line.startswith('    expenses:food')
        assert '$50.00' in line

    def test_long_account(self):
        acct = 'expenses:very:long:account:name:that:exceeds:column:width'
        line = _posting_line(acct, Decimal('1.00'))
        assert acct in line
        assert '$1.00' in line


# ── write_to_journal ───────────────────────────────────────────────────

class TestWriteToJournal:
    def test_append_to_empty_journal(self, tmp_path):
        journal = tmp_path / 'test.journal'
        journal.write_text('')
        txn = _txn()
        run = _run([txn], journal_path=journal)
        count = write_to_journal(run, backup=False)
        assert count == 1
        content = journal.read_text()
        assert 'Walmart' in content
        assert '$-90.41' in content

    def test_append_to_existing_journal(self, tmp_path):
        journal = tmp_path / 'test.journal'
        journal.write_text('2026-01-01 Opening Balance\n    assets:bank  $1000\n    equity:start\n')
        txn = _txn()
        run = _run([txn], journal_path=journal)
        count = write_to_journal(run, backup=False)
        assert count == 1
        content = journal.read_text()
        assert 'Opening Balance' in content
        assert 'Walmart' in content

    def test_skips_pending(self, tmp_path):
        journal = tmp_path / 'test.journal'
        journal.write_text('')
        txn = _txn(review=ReviewStatus.PENDING)
        run = _run([txn], journal_path=journal)
        count = write_to_journal(run, backup=False)
        assert count == 0

    def test_skips_skipped(self, tmp_path):
        journal = tmp_path / 'test.journal'
        journal.write_text('')
        txn = _txn(review=ReviewStatus.SKIPPED)
        run = _run([txn], journal_path=journal)
        count = write_to_journal(run, backup=False)
        assert count == 0

    def test_writes_corrected(self, tmp_path):
        journal = tmp_path / 'test.journal'
        journal.write_text('')
        txn = _txn(review=ReviewStatus.CORRECTED, correction='expenses:food:dining')
        run = _run([txn], journal_path=journal)
        count = write_to_journal(run, backup=False)
        assert count == 1
        assert 'expenses:food:dining' in journal.read_text()

    def test_multiple_transactions(self, tmp_path):
        journal = tmp_path / 'test.journal'
        journal.write_text('')
        txns = [_txn(row=1, date='2026-03-01'), _txn(row=2, date='2026-03-02')]
        run = _run(txns, journal_path=journal)
        count = write_to_journal(run, backup=False)
        assert count == 2

    def test_dry_run_does_not_modify(self, tmp_path, capsys):
        journal = tmp_path / 'test.journal'
        journal.write_text('original\n')
        txn = _txn()
        run = _run([txn], journal_path=journal)
        count = write_to_journal(run, dry_run=True)
        assert count == 1
        assert journal.read_text() == 'original\n'
        out = capsys.readouterr().out
        assert 'Walmart' in out

    def test_adds_import_stage(self, tmp_path):
        journal = tmp_path / 'test.journal'
        journal.write_text('')
        run = _run([_txn()], journal_path=journal)
        write_to_journal(run, backup=False)
        assert 'import' in run.stages_completed

    def test_stage_idempotent(self, tmp_path):
        journal = tmp_path / 'test.journal'
        journal.write_text('')
        run = _run([_txn()], journal_path=journal)
        run.stages_completed.append('import')
        write_to_journal(run, backup=False)
        assert run.stages_completed.count('import') == 1

    def test_sets_completed_at(self, tmp_path):
        journal = tmp_path / 'test.journal'
        journal.write_text('')
        run = _run([_txn()], journal_path=journal)
        write_to_journal(run, backup=False)
        assert run.completed_at

    def test_creates_journal_if_missing(self, tmp_path):
        journal = tmp_path / 'test.journal'
        run = _run([_txn()], journal_path=journal)
        count = write_to_journal(run, backup=False)
        assert count == 1
        assert journal.exists()

    def test_empty_entries_returns_zero(self, tmp_path):
        journal = tmp_path / 'test.journal'
        journal.write_text('')
        run = _run([], journal_path=journal)
        assert write_to_journal(run, backup=False) == 0


# ── backup_journal ─────────────────────────────────────────────────────

class TestBackupJournal:
    def test_creates_backup(self, tmp_path):
        journal = tmp_path / 'test.journal'
        journal.write_text('original content')
        bak = backup_journal(journal)
        assert bak.exists()
        assert bak.read_text() == 'original content'
        assert '.bak' in bak.suffix

    def test_backup_before_write(self, tmp_path):
        journal = tmp_path / 'test.journal'
        journal.write_text('before\n')
        run = _run([_txn()], journal_path=journal)
        write_to_journal(run, backup=True, validate=False)
        baks = list(tmp_path.glob('*.bak'))
        assert len(baks) == 1
        assert baks[0].read_text() == 'before\n'


# ── write_manifest ─────────────────────────────────────────────────────

class TestWriteManifest:
    def test_creates_manifest(self, tmp_path):
        txns = [
            _txn(row=1, score=0.95, confidence=Confidence.RULE_EXACT,
                 review=ReviewStatus.APPROVED),
            _txn(row=2, score=0.60, confidence=Confidence.LLM_LOW,
                 review=ReviewStatus.CORRECTED, correction='expenses:food:dining'),
            _txn(row=3, score=0.99, confidence=Confidence.RULE_EXACT,
                 review=ReviewStatus.SKIPPED),
        ]
        run = _run(txns)
        run.completed_at = '2026-03-05T12:00:00Z'
        run.stages_completed = ['preprocess', 'classify', 'review', 'import']
        path = write_manifest(run, manifest_dir=tmp_path)
        assert path.exists()
        content = path.read_text()
        assert 'run_id: test-run-001' in content
        assert 'institution: prosperity' in content

    def test_manifest_has_summary(self, tmp_path):
        txns = [
            _txn(row=1, review=ReviewStatus.APPROVED),
            _txn(row=2, review=ReviewStatus.CORRECTED, correction='x'),
            _txn(row=3, review=ReviewStatus.SKIPPED),
        ]
        run = _run(txns)
        path = write_manifest(run, manifest_dir=tmp_path)
        content = path.read_text()
        assert 'total_transactions: 3' in content
        assert 'imported: 2' in content
        assert 'skipped: 1' in content
        assert 'manually_reviewed: 1' in content

    def test_manifest_has_classification_breakdown(self, tmp_path):
        txns = [
            _txn(row=1, confidence=Confidence.RULE_EXACT),
            _txn(row=2, confidence=Confidence.LLM_HIGH),
            _txn(row=3, confidence=Confidence.HISTORY),
        ]
        run = _run(txns)
        path = write_manifest(run, manifest_dir=tmp_path)
        content = path.read_text()
        assert 'rule_exact: 1' in content
        assert 'llm_high: 1' in content
        assert 'history: 1' in content

    def test_manifest_has_transactions(self, tmp_path):
        txn = _txn(matched_rule='walmart')
        run = _run([txn])
        path = write_manifest(run, manifest_dir=tmp_path)
        content = path.read_text()
        assert 'transactions:' in content
        assert 'confidence_score: 0.95' in content
        assert 'matched_rule: walmart' in content

    def test_manifest_includes_warnings(self, tmp_path):
        run = _run([_txn()])
        run.warnings = ['Duplicate row 5']
        path = write_manifest(run, manifest_dir=tmp_path)
        assert 'Duplicate row 5' in path.read_text()

    def test_manifest_includes_errors(self, tmp_path):
        run = _run([_txn()])
        run.errors = ['Parse error on line 10']
        path = write_manifest(run, manifest_dir=tmp_path)
        assert 'Parse error on line 10' in path.read_text()

    def test_sets_manifest_path_on_run(self, tmp_path):
        run = _run([_txn()])
        path = write_manifest(run, manifest_dir=tmp_path)
        assert run.manifest_path == path

    def test_manifest_dir_created(self, tmp_path):
        subdir = tmp_path / 'deep' / 'nested'
        run = _run([_txn()])
        path = write_manifest(run, manifest_dir=subdir)
        assert path.exists()
        assert subdir.exists()

    def test_manifest_has_stages(self, tmp_path):
        run = _run([_txn()])
        run.stages_completed = ['preprocess', 'classify', 'review']
        path = write_manifest(run, manifest_dir=tmp_path)
        content = path.read_text()
        assert '- preprocess' in content
        assert '- classify' in content
        assert '- review' in content

    def test_user_correction_in_manifest(self, tmp_path):
        txn = _txn(review=ReviewStatus.CORRECTED, correction='expenses:food:dining')
        run = _run([txn])
        path = write_manifest(run, manifest_dir=tmp_path)
        assert 'user_correction: expenses:food:dining' in path.read_text()

    def test_empty_transactions(self, tmp_path):
        run = _run([])
        path = write_manifest(run, manifest_dir=tmp_path)
        content = path.read_text()
        assert 'total_transactions: 0' in content


# ── validate_journal ──────────────────────────────────────────────────

class TestValidateJournal:
    def test_valid_journal(self, tmp_path):
        journal = tmp_path / 'valid.journal'
        journal.write_text(
            '2026-01-01 Opening Balance\n'
            '    assets:bank  $1000\n'
            '    equity:start  $-1000\n'
        )
        ok, err = validate_journal(journal)
        assert ok is True
        assert err == ''

    def test_invalid_unbalanced_journal(self, tmp_path):
        journal = tmp_path / 'bad.journal'
        journal.write_text(
            '2026-01-01 Bad entry\n'
            '    assets:bank  $100\n'
            '    expenses:food  $100\n'
        )
        ok, err = validate_journal(journal)
        assert ok is False
        assert err != ''

    def test_empty_journal(self, tmp_path):
        journal = tmp_path / 'empty.journal'
        journal.write_text('')
        ok, err = validate_journal(journal)
        assert ok is True
        assert err == ''

    def test_nonexistent_journal(self, tmp_path):
        ok, err = validate_journal(tmp_path / 'missing.journal')
        assert ok is False
        assert err != ''


# ── validation integration ────────────────────────────────────────────

class TestValidationIntegration:
    def test_write_validates_after_write(self, tmp_path):
        journal = tmp_path / 'test.journal'
        run = _run([_txn()], journal_path=journal)
        count = write_to_journal(run, backup=False, validate=True)
        assert count == 1
        ok, _ = validate_journal(journal)
        assert ok is True

    def test_write_skip_validation(self, tmp_path):
        journal = tmp_path / 'test.journal'
        journal.write_text('not valid hledger\n')
        run = _run([_txn()], journal_path=journal)
        count = write_to_journal(run, backup=False, validate=False)
        assert count == 1

    def test_write_restores_backup_on_validation_failure(self, tmp_path, monkeypatch):
        journal = tmp_path / 'test.journal'
        run = _run([_txn()], journal_path=journal)
        write_to_journal(run, backup=True, validate=False)
        original = journal.read_text()

        import hl.hl_import_writer as mod
        monkeypatch.setattr(mod, 'validate_journal',
                            lambda p: (False, 'simulated failure'))
        run2 = _run([_txn(date='2026-03-06')], journal_path=journal)
        with pytest.raises(RuntimeError, match='simulated failure'):
            write_to_journal(run2, backup=True, validate=True)
        assert journal.read_text() == original

    def test_format_entry_deposit_balanced(self):
        txn = _txn(amount='100.00')
        entry = format_journal_entry(txn)
        assert '$100.00' in entry
        assert '$-100.00' in entry

    def test_format_entry_withdrawal_balanced(self):
        txn = _txn(amount='-50.25')
        entry = format_journal_entry(txn)
        assert '$-50.25' in entry
        assert '$50.25' in entry
