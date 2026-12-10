"""Tests for hl_import_review — review routing for the staged import pipeline."""
from __future__ import annotations

import io
import sys
from collections import OrderedDict
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import pytest

from hl.hl_import_review import (
    auto_route,
    interactive_review,
    review_summary,
    _format_amount,
    _truncate,
    _print_table,
    _interactive_review_pipe,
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
    date: str = '2026-03-01',
    desc: str = 'TEST MERCHANT',
    amount: str = '-50.00',
    account: str = 'expenses:food:grocery',
    confidence: Confidence = Confidence.RULE_EXACT,
    score: float = 0.95,
    review: ReviewStatus = ReviewStatus.PENDING,
) -> TransactionRecord:
    return TransactionRecord(
        row_number=row,
        date=date,
        raw_description=desc,
        description=desc,
        amount=Decimal(amount),
        raw=OrderedDict(),
        account=account,
        confidence=confidence,
        confidence_score=score,
        review_status=review,
    )


def _run(txns: list[TransactionRecord] | None = None) -> ImportRun:
    return ImportRun(
        run_id='test-run',
        institution='test-bank',
        account_id='x1234',
        csv_path=Path('test.csv'),
        rules_path=Path('test.rules'),
        journal_path=Path('test.journal'),
        ledger_account='assets:bank:test',
        transactions=txns or [],
    )


# ── auto_route tests ───────────────────────────────────────────────────

class TestAutoRoute:
    def test_approve_above_threshold(self):
        run = _run([_txn(score=0.90)])
        auto_route(run, threshold=0.85)
        assert run.transactions[0].review_status == ReviewStatus.APPROVED

    def test_pending_below_threshold(self):
        run = _run([_txn(score=0.60)])
        auto_route(run, threshold=0.85)
        assert run.transactions[0].review_status == ReviewStatus.PENDING

    def test_approve_at_exact_threshold(self):
        run = _run([_txn(score=0.85)])
        auto_route(run, threshold=0.85)
        assert run.transactions[0].review_status == ReviewStatus.APPROVED

    def test_skip_preserved(self):
        run = _run([_txn(score=0.99, review=ReviewStatus.SKIPPED)])
        auto_route(run, threshold=0.85)
        assert run.transactions[0].review_status == ReviewStatus.SKIPPED

    def test_mixed_transactions(self):
        txns = [
            _txn(row=1, score=0.95),
            _txn(row=2, score=0.50, confidence=Confidence.LLM_LOW),
            _txn(row=3, score=0.99, review=ReviewStatus.SKIPPED),
            _txn(row=4, score=0.85),
        ]
        run = _run(txns)
        auto_route(run, threshold=0.85)
        assert run.transactions[0].review_status == ReviewStatus.APPROVED
        assert run.transactions[1].review_status == ReviewStatus.PENDING
        assert run.transactions[2].review_status == ReviewStatus.SKIPPED
        assert run.transactions[3].review_status == ReviewStatus.APPROVED

    def test_empty_run(self):
        run = _run([])
        auto_route(run)
        assert run.transactions == []

    def test_custom_threshold(self):
        run = _run([_txn(score=0.80)])
        auto_route(run, threshold=0.90)
        assert run.transactions[0].review_status == ReviewStatus.PENDING

    def test_zero_threshold_approves_all(self):
        txns = [_txn(row=1, score=0.0), _txn(row=2, score=0.01)]
        run = _run(txns)
        auto_route(run, threshold=0.0)
        assert all(t.review_status == ReviewStatus.APPROVED for t in run.transactions)

    def test_stage_added(self):
        run = _run([_txn()])
        auto_route(run)
        assert 'review' in run.stages_completed

    def test_stage_idempotent(self):
        run = _run([_txn()])
        run.stages_completed.append('review')
        auto_route(run)
        assert run.stages_completed.count('review') == 1

    def test_unmatched_stays_pending(self):
        run = _run([_txn(score=0.0, confidence=Confidence.UNMATCHED)])
        auto_route(run, threshold=0.85)
        assert run.transactions[0].review_status == ReviewStatus.PENDING

    def test_llm_low_below_threshold(self):
        run = _run([_txn(score=0.60, confidence=Confidence.LLM_LOW)])
        auto_route(run, threshold=0.85)
        assert run.transactions[0].review_status == ReviewStatus.PENDING

    def test_llm_high_above_threshold(self):
        run = _run([_txn(score=0.92, confidence=Confidence.LLM_HIGH)])
        auto_route(run, threshold=0.85)
        assert run.transactions[0].review_status == ReviewStatus.APPROVED

    def test_history_above_threshold(self):
        run = _run([_txn(score=0.88, confidence=Confidence.HISTORY)])
        auto_route(run, threshold=0.85)
        assert run.transactions[0].review_status == ReviewStatus.APPROVED


# ── review_summary tests ──────────────────────────────────────────────

class TestReviewSummary:
    def test_all_approved(self):
        txns = [_txn(row=i, review=ReviewStatus.APPROVED) for i in range(3)]
        run = _run(txns)
        result = review_summary(run)
        assert '3 auto-approved' in result
        assert '(3 total)' in result

    def test_mixed_statuses(self):
        txns = [
            _txn(row=1, review=ReviewStatus.APPROVED),
            _txn(row=2, review=ReviewStatus.APPROVED),
            _txn(row=3, review=ReviewStatus.PENDING),
            _txn(row=4, review=ReviewStatus.SKIPPED),
        ]
        run = _run(txns)
        result = review_summary(run)
        assert '2 auto-approved' in result
        assert '1 need review' in result
        assert '1 skipped' in result
        assert '(4 total)' in result

    def test_empty_run(self):
        run = _run([])
        result = review_summary(run)
        assert '0 transactions' in result
        assert '(0 total)' in result

    def test_all_pending(self):
        txns = [_txn(row=i, review=ReviewStatus.PENDING) for i in range(5)]
        run = _run(txns)
        result = review_summary(run)
        assert '5 need review' in result
        assert '(5 total)' in result

    def test_includes_corrected(self):
        txns = [
            _txn(row=1, review=ReviewStatus.CORRECTED),
            _txn(row=2, review=ReviewStatus.APPROVED),
        ]
        run = _run(txns)
        result = review_summary(run)
        assert '1 corrected' in result
        assert '1 auto-approved' in result
        assert '(2 total)' in result

    def test_only_skipped(self):
        txns = [_txn(row=i, review=ReviewStatus.SKIPPED) for i in range(2)]
        run = _run(txns)
        result = review_summary(run)
        assert '2 skipped' in result
        assert '(2 total)' in result


# ── Formatting helpers ────────────────────────────────────────────────

class TestFormatHelpers:
    def test_format_amount_positive(self):
        assert _format_amount(Decimal('123.45')) == '$123.45'

    def test_format_amount_negative(self):
        assert _format_amount(Decimal('-50.00')) == '$-50.00'

    def test_format_amount_large(self):
        assert _format_amount(Decimal('1234567.89')) == '$1,234,567.89'

    def test_truncate_short(self):
        assert _truncate('hello', 10) == 'hello'

    def test_truncate_exact(self):
        assert _truncate('hello', 5) == 'hello'

    def test_truncate_long(self):
        assert _truncate('hello world', 8) == 'hello...'

    def test_print_table_output(self, capsys):
        txns = [_txn(row=1), _txn(row=2, confidence=Confidence.LLM_LOW)]
        _print_table(txns, approved_count=10)
        out = capsys.readouterr().out
        assert '2 transactions need attention' in out
        assert '10 auto-approved' in out
        assert 'TEST MERCHANT' in out


# ── interactive_review tests ─────────────────────────────────────────

class TestInteractiveReviewPipe:
    def test_approve_with_y(self):
        txn = _txn(review=ReviewStatus.PENDING)
        run = _run([txn])
        with patch('sys.stdin', io.StringIO('y\n')):
            with patch('sys.stdin.isatty', return_value=False):
                _interactive_review_pipe(
                    [t for t in run.transactions
                     if t.review_status == ReviewStatus.PENDING],
                    ['expenses:food:grocery'],
                )
        assert run.transactions[0].review_status == ReviewStatus.APPROVED

    def test_skip_with_n(self):
        txn = _txn(review=ReviewStatus.PENDING)
        run = _run([txn])
        with patch('sys.stdin', io.StringIO('n\n')):
            _interactive_review_pipe(
                [t for t in run.transactions
                 if t.review_status == ReviewStatus.PENDING],
                ['expenses:food:grocery'],
            )
        assert run.transactions[0].review_status == ReviewStatus.SKIPPED

    def test_recategorize_exact(self):
        txn = _txn(review=ReviewStatus.PENDING, account='expenses:uncategorized')
        run = _run([txn])
        with patch('sys.stdin', io.StringIO('expenses:food:dining\n')):
            _interactive_review_pipe(
                [t for t in run.transactions
                 if t.review_status == ReviewStatus.PENDING],
                ['expenses:food:dining', 'expenses:food:grocery'],
            )
        assert run.transactions[0].review_status == ReviewStatus.CORRECTED
        assert run.transactions[0].user_correction == 'expenses:food:dining'

    def test_recategorize_partial_match(self):
        txn = _txn(review=ReviewStatus.PENDING, account='expenses:uncategorized')
        run = _run([txn])
        with patch('sys.stdin', io.StringIO('dining\n')):
            _interactive_review_pipe(
                [t for t in run.transactions
                 if t.review_status == ReviewStatus.PENDING],
                ['expenses:food:dining', 'expenses:food:grocery'],
            )
        assert run.transactions[0].review_status == ReviewStatus.CORRECTED
        assert run.transactions[0].user_correction == 'expenses:food:dining'

    def test_eof_stops(self):
        txns = [_txn(row=1, review=ReviewStatus.PENDING),
                _txn(row=2, review=ReviewStatus.PENDING)]
        run = _run(txns)
        with patch('sys.stdin', io.StringIO('')):
            _interactive_review_pipe(
                [t for t in run.transactions
                 if t.review_status == ReviewStatus.PENDING],
                [],
            )
        assert run.transactions[0].review_status == ReviewStatus.PENDING
        assert run.transactions[1].review_status == ReviewStatus.PENDING

    def test_multiple_transactions(self):
        txns = [_txn(row=1, review=ReviewStatus.PENDING),
                _txn(row=2, review=ReviewStatus.PENDING)]
        run = _run(txns)
        with patch('sys.stdin', io.StringIO('y\nn\n')):
            _interactive_review_pipe(
                [t for t in run.transactions
                 if t.review_status == ReviewStatus.PENDING],
                [],
            )
        assert run.transactions[0].review_status == ReviewStatus.APPROVED
        assert run.transactions[1].review_status == ReviewStatus.SKIPPED

    def test_ambiguous_account_skips(self):
        txn = _txn(review=ReviewStatus.PENDING)
        run = _run([txn])
        with patch('sys.stdin', io.StringIO('food\n')):
            _interactive_review_pipe(
                [t for t in run.transactions
                 if t.review_status == ReviewStatus.PENDING],
                ['expenses:food:dining', 'expenses:food:grocery'],
            )
        assert run.transactions[0].review_status == ReviewStatus.SKIPPED


class TestInteractiveReviewEntry:
    def test_no_pending_prints_message(self, capsys):
        run = _run([_txn(review=ReviewStatus.APPROVED)])
        interactive_review(run, [])
        assert 'No transactions need review' in capsys.readouterr().out

    def test_dispatches_to_pipe_mode(self):
        txn = _txn(review=ReviewStatus.PENDING)
        run = _run([txn])
        stdin = io.StringIO('y\n')
        stdin.isatty = lambda: False
        with patch('sys.stdin', stdin):
            interactive_review(run, [])
        assert run.transactions[0].review_status == ReviewStatus.APPROVED

    def test_tty_accept_all(self, capsys):
        txns = [_txn(row=1, review=ReviewStatus.PENDING),
                _txn(row=2, review=ReviewStatus.PENDING)]
        run = _run(txns)
        stdin = io.StringIO('A\n')
        stdin.isatty = lambda: True
        with patch('sys.stdin', stdin):
            with patch('builtins.input', side_effect=['A']):
                interactive_review(run, [])
        assert all(t.review_status == ReviewStatus.APPROVED
                   for t in run.transactions)


# ── State persistence roundtrip ──────────────────────────────────────

class TestStateRoundtrip:
    def test_route_save_resume(self, tmp_path):
        txns = [
            _txn(row=1, score=0.95),
            _txn(row=2, score=0.50, confidence=Confidence.LLM_LOW),
            _txn(row=3, score=0.99, review=ReviewStatus.SKIPPED),
        ]
        run = _run(txns)
        auto_route(run, threshold=0.85)

        state_path = tmp_path / 'state.csv'
        run.to_state_csv(state_path)

        resumed = ImportRun.from_state_csv(state_path)
        assert len(resumed.transactions) == 3
        assert resumed.transactions[0].review_status == ReviewStatus.APPROVED
        assert resumed.transactions[1].review_status == ReviewStatus.PENDING
        assert resumed.transactions[2].review_status == ReviewStatus.SKIPPED

    def test_corrected_survives_roundtrip(self, tmp_path):
        txn = _txn(review=ReviewStatus.CORRECTED)
        txn.user_correction = 'expenses:food:dining'
        run = _run([txn])

        state_path = tmp_path / 'state.csv'
        run.to_state_csv(state_path)

        resumed = ImportRun.from_state_csv(state_path)
        assert resumed.transactions[0].review_status == ReviewStatus.CORRECTED
        assert resumed.transactions[0].user_correction == 'expenses:food:dining'
        assert resumed.transactions[0].final_account == 'expenses:food:dining'


# ── CLI tests ────────────────────────────────────────────────────────

class TestCLI:
    def test_missing_file(self):
        from hl.hl_import_review import main
        result = main(['--state-csv', '/nonexistent/state.csv'])
        assert result == 1

    def test_valid_state_dry_run(self, tmp_path):
        from hl.hl_import_review import main
        txns = [_txn(row=1, score=0.95)]
        run = _run(txns)
        state_path = tmp_path / 'state.csv'
        run.to_state_csv(state_path)

        result = main(['--state-csv', str(state_path), '--dry-run'])
        assert result == 0
