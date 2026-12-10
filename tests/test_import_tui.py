"""Tests for hl.hl_import_tui -- classify TUI bridge for import pipeline."""
from __future__ import annotations

import argparse
from collections import OrderedDict
from decimal import Decimal
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from hl.hl_import_tui import (
    ImportTransactionAdapter,
    _apply_changes,
    _build_args,
    launch_classify_tui,
)
from hl.hl_pipeline import (
    Confidence,
    ImportRun,
    ReviewStatus,
    TransactionRecord,
)


# ── Helpers ───────────────────────────────────────────────────────────


def _make_txn(
    row=1,
    desc='WALMART SUPERCENTER',
    amount='90.41',
    account='expenses:food:grocery',
    confidence=Confidence.RULE_EXACT,
    date='2026-01-15',
) -> TransactionRecord:
    return TransactionRecord(
        row_number=row,
        date=date,
        raw_description=desc,
        description=desc,
        amount=Decimal(amount),
        raw=OrderedDict([
            ('Date', date),
            ('Amount', f'-{amount}'),
            ('Description', desc),
        ]),
        account=account,
        source_account='assets:bank:checking',
        confidence=confidence,
        confidence_score=1.0,
        category_source='rule',
        review_status=ReviewStatus.PENDING,
    )


def _make_run(tmp_path, txns=None) -> ImportRun:
    rules = tmp_path / 'test.rules'
    rules.write_text('skip 1\n')
    journal = tmp_path / 'test.journal'
    journal.write_text('')
    csv_path = tmp_path / 'test.csv'
    csv_path.write_text('')
    return ImportRun(
        run_id='test-001',
        institution='test-bank',
        account_id='x1234',
        csv_path=csv_path,
        rules_path=rules,
        journal_path=journal,
        ledger_account='assets:bank:checking',
        transactions=txns or [],
    )


# ── ImportTransactionAdapter ─────────────────────────────────────────


class TestImportTransactionAdapter:
    def test_description(self):
        txn = _make_txn(desc='BIG STORE #42')
        adapter = ImportTransactionAdapter(txn)
        assert adapter.description == 'BIG STORE #42'

    def test_description_falls_back_to_raw(self):
        txn = _make_txn(desc='')
        txn.raw_description = 'RAW DESC'
        txn.description = ''
        adapter = ImportTransactionAdapter(txn)
        assert adapter.description == 'RAW DESC'

    def test_category_returns_rule_category(self):
        txn = _make_txn(account='expenses:food:dining')
        adapter = ImportTransactionAdapter(txn)
        assert adapter.category == 'expenses:food:dining'

    def test_category_empty_when_no_account(self):
        txn = _make_txn(account='')
        adapter = ImportTransactionAdapter(txn)
        assert adapter.category == ''

    def test_category_setter_updates_rule_category(self):
        txn = _make_txn(account='expenses:food:grocery')
        adapter = ImportTransactionAdapter(txn)
        adapter.rule_category = 'expenses:food:dining'
        assert adapter.category == 'expenses:food:dining'

    def test_csv_category_takes_precedence(self):
        txn = _make_txn(account='expenses:food:grocery')
        adapter = ImportTransactionAdapter(txn)
        adapter.csv_category = 'expenses:housing:mortgage'
        assert adapter.category == 'expenses:housing:mortgage'

    def test_raw_passthrough(self):
        txn = _make_txn()
        adapter = ImportTransactionAdapter(txn)
        assert adapter.raw is txn.raw
        assert 'Date' in adapter.raw

    def test_row_number(self):
        txn = _make_txn(row=42)
        adapter = ImportTransactionAdapter(txn)
        assert adapter.row_number == 42

    def test_category_source(self):
        txn = _make_txn()
        adapter = ImportTransactionAdapter(txn)
        assert adapter.category_source == 'rule'

    def test_match_text(self):
        txn = _make_txn(desc='WALMART SUPERCENTER')
        adapter = ImportTransactionAdapter(txn)
        assert adapter.match_text == 'WALMART SUPERCENTER'

    def test_is_new_defaults_false(self):
        txn = _make_txn()
        adapter = ImportTransactionAdapter(txn)
        assert adapter.is_new is False


# ── _build_args ──────────────────────────────────────────────────────


class TestBuildArgs:
    def test_includes_csv_file(self, tmp_path):
        run = _make_run(tmp_path, [_make_txn()])
        config = MagicMock(
            llm_api_url='http://localhost:11434',
            llm_model='llama3',
            llm_timeout=60,
            llm_batch_size=10,
            verbose=True,
        )
        args = _build_args(run, config)
        assert args.csv_file == str(run.csv_path)
        assert args.model == 'llama3'
        assert args.timeout == 60
        assert args.batch_size == 10
        assert args.verbose is True

    def test_no_file_attribute(self, tmp_path):
        """args should not have 'file' attr — prevents TUI's own import."""
        run = _make_run(tmp_path)
        config = MagicMock()
        args = _build_args(run, config)
        assert not hasattr(args, 'file')


# ── _apply_changes ───────────────────────────────────────────────────


class TestApplyChanges:
    def test_no_change_marks_approved(self):
        txn = _make_txn(account='expenses:food:grocery')
        adapter = ImportTransactionAdapter(txn)
        changed = _apply_changes([adapter], [txn])
        assert changed == 0
        assert txn.review_status == ReviewStatus.APPROVED
        assert txn.user_correction == ''

    def test_category_change_marks_corrected(self):
        txn = _make_txn(account='expenses:food:grocery')
        adapter = ImportTransactionAdapter(txn)
        adapter.rule_category = 'expenses:food:dining'
        changed = _apply_changes([adapter], [txn])
        assert changed == 1
        assert txn.review_status == ReviewStatus.CORRECTED
        assert txn.user_correction == 'expenses:food:dining'

    def test_mixed_changes(self):
        txns = [
            _make_txn(row=1, account='expenses:food:grocery'),
            _make_txn(row=2, account='expenses:food:dining'),
            _make_txn(row=3, account='expenses:uncategorized'),
        ]
        adapters = [ImportTransactionAdapter(t) for t in txns]
        adapters[2].rule_category = 'expenses:shopping:online'
        changed = _apply_changes(adapters, txns)
        assert changed == 1
        assert txns[0].review_status == ReviewStatus.APPROVED
        assert txns[1].review_status == ReviewStatus.APPROVED
        assert txns[2].review_status == ReviewStatus.CORRECTED
        assert txns[2].user_correction == 'expenses:shopping:online'

    def test_empty_original_with_new_category(self):
        txn = _make_txn(account='')
        adapter = ImportTransactionAdapter(txn)
        adapter.rule_category = 'expenses:food:grocery'
        changed = _apply_changes([adapter], [txn])
        assert changed == 1
        assert txn.user_correction == 'expenses:food:grocery'


# ── launch_classify_tui ──────────────────────────────────────────────


class TestLaunchClassifyTui:
    def test_empty_transactions_skips(self, tmp_path):
        run = _make_run(tmp_path, [])
        config = MagicMock()
        with patch('hl.hl_import_tui.curses') as m_curses:
            launch_classify_tui(run, config, [], [])
        m_curses.wrapper.assert_not_called()

    def test_launches_classify_ui(self, tmp_path):
        txns = [_make_txn(row=1), _make_txn(row=2)]
        run = _make_run(tmp_path, txns)
        config = MagicMock(
            llm_api_url='http://localhost:11434',
            llm_model='',
            llm_timeout=120,
            llm_batch_size=15,
            verbose=False,
        )
        accounts = ['expenses:food:grocery', 'expenses:food:dining']
        rules = []

        with patch('hl.hl_classify_ui.ClassifyUI') as MockUI, \
             patch('hl.hl_import_tui.curses') as m_curses:
            mock_ui = MagicMock()
            MockUI.return_value = mock_ui
            launch_classify_tui(run, config, accounts, rules)

        MockUI.assert_called_once()
        call_kwargs = MockUI.call_args
        assert len(call_kwargs.kwargs['transactions']) == 2
        assert call_kwargs.kwargs['csv_headers'] == ['Date', 'Amount', 'Description']
        assert call_kwargs.kwargs['known_accounts'] == accounts
        assert call_kwargs.kwargs['rules'] == rules
        assert call_kwargs.kwargs['source_account'] == 'assets:bank:checking'
        m_curses.wrapper.assert_called_once_with(mock_ui.run)

    def test_applies_changes_after_tui(self, tmp_path):
        txn = _make_txn(account='expenses:uncategorized')
        run = _make_run(tmp_path, [txn])
        config = MagicMock(
            llm_api_url='http://localhost:11434',
            llm_model='',
            llm_timeout=120,
            llm_batch_size=15,
            verbose=False,
        )

        def simulate_edit(run_method):
            """Simulate user editing the first transaction in the TUI."""
            pass

        with patch('hl.hl_classify_ui.ClassifyUI') as MockUI, \
             patch('hl.hl_import_tui.curses') as m_curses:
            mock_ui = MagicMock()
            MockUI.return_value = mock_ui

            def capture_and_edit(run_method):
                adapters = MockUI.call_args.kwargs['transactions']
                adapters[0].rule_category = 'expenses:food:grocery'

            m_curses.wrapper.side_effect = capture_and_edit
            launch_classify_tui(run, config, [], [])

        assert txn.user_correction == 'expenses:food:grocery'
        assert txn.review_status == ReviewStatus.CORRECTED

    def test_csv_headers_from_raw(self, tmp_path):
        txn = _make_txn()
        run = _make_run(tmp_path, [txn])
        config = MagicMock(
            llm_api_url='http://localhost:11434',
            llm_model='',
            llm_timeout=120,
            llm_batch_size=15,
            verbose=False,
        )

        with patch('hl.hl_classify_ui.ClassifyUI') as MockUI, \
             patch('hl.hl_import_tui.curses'):
            MockUI.return_value = MagicMock()
            launch_classify_tui(run, config, [], [])

        headers = MockUI.call_args.kwargs['csv_headers']
        assert headers == ['Date', 'Amount', 'Description']

    def test_empty_raw_gives_empty_headers(self, tmp_path):
        txn = _make_txn()
        txn.raw = OrderedDict()
        run = _make_run(tmp_path, [txn])
        config = MagicMock(
            llm_api_url='http://localhost:11434',
            llm_model='',
            llm_timeout=120,
            llm_batch_size=15,
            verbose=False,
        )

        with patch('hl.hl_classify_ui.ClassifyUI') as MockUI, \
             patch('hl.hl_import_tui.curses'):
            MockUI.return_value = MagicMock()
            launch_classify_tui(run, config, [], [])

        headers = MockUI.call_args.kwargs['csv_headers']
        assert headers == []

    def test_quit_exception_applies_changes(self, tmp_path):
        """_QuitException from TUI should not crash — changes are still applied."""
        from hl.hl_classify_ui import _QuitException

        txn = _make_txn(account='expenses:uncategorized')
        run = _make_run(tmp_path, [txn])
        config = MagicMock(
            llm_api_url='http://localhost:11434',
            llm_model='',
            llm_timeout=120,
            llm_batch_size=15,
            verbose=False,
        )

        with patch('hl.hl_classify_ui.ClassifyUI') as MockUI, \
             patch('hl.hl_import_tui.curses') as m_curses:
            mock_ui = MagicMock()
            MockUI.return_value = mock_ui

            def raise_quit(run_method):
                adapters = MockUI.call_args.kwargs['transactions']
                adapters[0].rule_category = 'expenses:food:grocery'
                raise _QuitException()

            m_curses.wrapper.side_effect = raise_quit
            launch_classify_tui(run, config, [], [])

        assert txn.user_correction == 'expenses:food:grocery'
        assert txn.review_status == ReviewStatus.CORRECTED
