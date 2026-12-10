"""Tests for hl_pipeline — shared data model for the staged import system."""
from __future__ import annotations

from collections import OrderedDict
from decimal import Decimal
from pathlib import Path

import pytest

from hl.hl_pipeline import (
    Confidence,
    ImportRun,
    ReviewStatus,
    TransactionRecord,
)


# ── Helpers ────────────────────────────────────────────────────────────

def _make_txn(
    row_number: int = 1,
    date: str = '2026-03-01',
    raw_description: str = 'WALMART SUPERCENTER',
    description: str = 'Walmart Supercenter',
    amount: Decimal = Decimal('-42.99'),
    account: str = 'expenses:food:grocery',
    confidence: Confidence = Confidence.RULE_EXACT,
    review_status: ReviewStatus = ReviewStatus.PENDING,
    **kwargs,
) -> TransactionRecord:
    return TransactionRecord(
        row_number=row_number,
        date=date,
        raw_description=raw_description,
        description=description,
        amount=amount,
        raw=OrderedDict([('col1', 'val1'), ('col2', 'val2')]),
        account=account,
        confidence=confidence,
        review_status=review_status,
        **kwargs,
    )


def _make_run(**kwargs) -> ImportRun:
    defaults = dict(
        run_id='20260301-120000',
        institution='prosperity',
        account_id='YMaximum-x0697',
        csv_path=Path('/tmp/test.csv'),
        rules_path=Path('/tmp/rules.rules'),
        journal_path=Path('/tmp/data/2026.journal'),
        ledger_account='assets:bank:prosperity:YMaximum-x0697',
    )
    defaults.update(kwargs)
    return ImportRun(**defaults)


# ── Confidence Enum ────────────────────────────────────────────────────

class TestConfidence:
    def test_values(self):
        assert Confidence.RULE_EXACT.value == 'rule_exact'
        assert Confidence.RULE_FUZZY.value == 'rule_fuzzy'
        assert Confidence.LLM_HIGH.value == 'llm_high'
        assert Confidence.LLM_LOW.value == 'llm_low'
        assert Confidence.MANUAL.value == 'manual'
        assert Confidence.UNMATCHED.value == 'unmatched'
        assert Confidence.HISTORY.value == 'history'

    def test_count(self):
        assert len(Confidence) == 9

    def test_round_trip(self):
        for c in Confidence:
            assert Confidence(c.value) is c


# ── ReviewStatus Enum ──────────────────────────────────────────────────

class TestReviewStatus:
    def test_values(self):
        assert ReviewStatus.PENDING.value == 'pending'
        assert ReviewStatus.APPROVED.value == 'approved'
        assert ReviewStatus.CORRECTED.value == 'corrected'
        assert ReviewStatus.SKIPPED.value == 'skipped'

    def test_count(self):
        assert len(ReviewStatus) == 4


# ── TransactionRecord ─────────────────────────────────────────────────

class TestTransactionRecord:
    def test_creation_defaults(self):
        t = _make_txn()
        assert t.row_number == 1
        assert t.amount == Decimal('-42.99')
        assert t.account == 'expenses:food:grocery'
        assert t.confidence == Confidence.RULE_EXACT
        assert t.confidence_score == 0.0
        assert t.review_status == ReviewStatus.PENDING
        assert t.user_correction == ''
        assert t.review_note == ''
        assert t.llm_alternatives == []
        assert t.matched_rule == ''

    def test_final_account_uses_account(self):
        t = _make_txn(account='expenses:food:grocery')
        assert t.final_account == 'expenses:food:grocery'

    def test_final_account_uses_correction(self):
        t = _make_txn(
            account='expenses:food:grocery',
            user_correction='expenses:food:dining',
        )
        assert t.final_account == 'expenses:food:dining'

    def test_needs_review_unmatched(self):
        t = _make_txn(confidence=Confidence.UNMATCHED, account='expenses:uncategorized')
        assert t.needs_review is True

    def test_needs_review_llm_low(self):
        t = _make_txn(confidence=Confidence.LLM_LOW, account='expenses:food:grocery')
        assert t.needs_review is True

    def test_needs_review_no_account(self):
        t = _make_txn(confidence=Confidence.RULE_EXACT, account='')
        assert t.needs_review is True

    def test_no_review_rule_exact(self):
        t = _make_txn(confidence=Confidence.RULE_EXACT, account='expenses:food:grocery')
        assert t.needs_review is False

    def test_no_review_history(self):
        t = _make_txn(confidence=Confidence.HISTORY, account='expenses:food:grocery')
        assert t.needs_review is False

    def test_no_review_llm_high(self):
        t = _make_txn(confidence=Confidence.LLM_HIGH, account='expenses:food:grocery')
        assert t.needs_review is False

    def test_raw_is_ordered_dict(self):
        t = _make_txn()
        assert isinstance(t.raw, OrderedDict)
        assert list(t.raw.keys()) == ['col1', 'col2']

    def test_amount_is_decimal(self):
        t = _make_txn(amount=Decimal('123.45'))
        assert isinstance(t.amount, Decimal)
        assert t.amount == Decimal('123.45')

    def test_state_row_round_trip(self):
        t = _make_txn(
            source_account='assets:bank:prosperity:YMaximum-x0697',
            confidence_score=0.95,
            matched_rule='walmart',
            review_note='looks correct',
        )
        row = t._to_state_row()
        t2 = TransactionRecord._from_state_row(row)
        assert t2.row_number == t.row_number
        assert t2.date == t.date
        assert t2.raw_description == t.raw_description
        assert t2.description == t.description
        assert t2.amount == t.amount
        assert t2.account == t.account
        assert t2.source_account == t.source_account
        assert t2.confidence == t.confidence
        assert t2.confidence_score == pytest.approx(t.confidence_score)
        assert t2.matched_rule == t.matched_rule
        assert t2.review_status == t.review_status
        assert t2.user_correction == t.user_correction
        assert t2.review_note == t.review_note


# ── ImportRun ──────────────────────────────────────────────────────────

class TestImportRun:
    def test_creation_defaults(self):
        run = _make_run()
        assert run.run_id == '20260301-120000'
        assert run.institution == 'prosperity'
        assert run.transactions == []
        assert run.warnings == []
        assert run.errors == []
        assert run.stages_completed == []
        assert run.started_at == ''
        assert run.completed_at == ''
        assert run.manifest_path is None

    def test_auto_approved_empty(self):
        run = _make_run()
        assert run.auto_approved == []

    def test_needs_review_empty(self):
        run = _make_run()
        assert run.needs_review == []

    def test_auto_approved_filters(self):
        run = _make_run(transactions=[
            _make_txn(row_number=1, confidence=Confidence.RULE_EXACT,
                      review_status=ReviewStatus.APPROVED),
            _make_txn(row_number=2, confidence=Confidence.RULE_FUZZY,
                      review_status=ReviewStatus.APPROVED),
            _make_txn(row_number=3, confidence=Confidence.LLM_HIGH,
                      review_status=ReviewStatus.APPROVED),
            _make_txn(row_number=4, confidence=Confidence.HISTORY,
                      review_status=ReviewStatus.APPROVED),
            _make_txn(row_number=5, confidence=Confidence.LLM_LOW,
                      review_status=ReviewStatus.APPROVED),
            _make_txn(row_number=6, confidence=Confidence.MANUAL,
                      review_status=ReviewStatus.APPROVED),
            _make_txn(row_number=7, confidence=Confidence.RULE_EXACT,
                      review_status=ReviewStatus.PENDING),
        ])
        auto = run.auto_approved
        assert len(auto) == 4
        assert {t.row_number for t in auto} == {1, 2, 3, 4}

    def test_needs_review_filters(self):
        run = _make_run(transactions=[
            _make_txn(row_number=1, confidence=Confidence.RULE_EXACT,
                      account='expenses:food:grocery'),
            _make_txn(row_number=2, confidence=Confidence.LLM_LOW,
                      account='expenses:food:grocery'),
            _make_txn(row_number=3, confidence=Confidence.UNMATCHED,
                      account='expenses:uncategorized'),
            _make_txn(row_number=4, confidence=Confidence.RULE_EXACT,
                      account=''),
        ])
        needs = run.needs_review
        assert len(needs) == 3
        assert {t.row_number for t in needs} == {2, 3, 4}


# ── State CSV Round-Trip ──────────────────────────────────────────────

class TestStateCsv:
    def test_round_trip(self, tmp_path):
        txns = [
            _make_txn(
                row_number=1,
                date='2026-01-15',
                raw_description='Debit Card - KROGER #1234',
                description='Kroger',
                amount=Decimal('-55.32'),
                account='expenses:food:grocery',
                source_account='assets:bank:prosperity:YMaximum-x0697',
                confidence=Confidence.RULE_EXACT,
                confidence_score=1.0,
                matched_rule='kroger',
                review_status=ReviewStatus.APPROVED,
            ),
            _make_txn(
                row_number=2,
                date='2026-01-16',
                raw_description='Debit Card - UNKNOWN MERCHANT',
                description='Unknown Merchant',
                amount=Decimal('-12.00'),
                account='expenses:uncategorized',
                confidence=Confidence.UNMATCHED,
                confidence_score=0.0,
                review_status=ReviewStatus.CORRECTED,
                user_correction='expenses:food:dining',
                review_note='was a restaurant',
            ),
        ]
        run = _make_run(transactions=txns)
        csv_path = tmp_path / 'state.csv'
        run.to_state_csv(csv_path)

        assert csv_path.exists()
        text = csv_path.read_text()
        lines = text.strip().split('\n')
        assert len(lines) == 3  # header + 2 rows

        run2 = ImportRun.from_state_csv(
            csv_path,
            run_id=run.run_id,
            institution=run.institution,
            account_id=run.account_id,
            csv_path=run.csv_path,
            rules_path=run.rules_path,
            journal_path=run.journal_path,
            ledger_account=run.ledger_account,
        )
        assert len(run2.transactions) == 2

        t1 = run2.transactions[0]
        assert t1.row_number == 1
        assert t1.date == '2026-01-15'
        assert t1.raw_description == 'Debit Card - KROGER #1234'
        assert t1.amount == Decimal('-55.32')
        assert t1.account == 'expenses:food:grocery'
        assert t1.confidence == Confidence.RULE_EXACT
        assert t1.confidence_score == pytest.approx(1.0)
        assert t1.review_status == ReviewStatus.APPROVED

        t2 = run2.transactions[1]
        assert t2.user_correction == 'expenses:food:dining'
        assert t2.review_note == 'was a restaurant'
        assert t2.review_status == ReviewStatus.CORRECTED
        assert t2.final_account == 'expenses:food:dining'

    def test_empty_transactions(self, tmp_path):
        run = _make_run()
        csv_path = tmp_path / 'empty.csv'
        run.to_state_csv(csv_path)

        text = csv_path.read_text()
        lines = text.strip().split('\n')
        assert len(lines) == 1  # header only

        run2 = ImportRun.from_state_csv(csv_path)
        assert run2.transactions == []

    def test_special_characters_in_description(self, tmp_path):
        txn = _make_txn(
            raw_description='PAYMENT - "JOHN\'S PIZZA" #1234, $5.00 off',
            description='John\'s Pizza',
        )
        run = _make_run(transactions=[txn])
        csv_path = tmp_path / 'special.csv'
        run.to_state_csv(csv_path)

        run2 = ImportRun.from_state_csv(csv_path)
        assert run2.transactions[0].raw_description == txn.raw_description
        assert run2.transactions[0].description == txn.description

    def test_creates_parent_directories(self, tmp_path):
        csv_path = tmp_path / 'sub' / 'dir' / 'state.csv'
        run = _make_run()
        run.to_state_csv(csv_path)
        assert csv_path.exists()


# ── Manifest ───────────────────────────────────────────────────────────

class TestManifest:
    def test_writes_manifest(self, tmp_path):
        run = _make_run(
            started_at='2026-03-01T12:00:00Z',
            completed_at='2026-03-01T12:01:30Z',
            stages_completed=['acquisition', 'preprocessing', 'classification'],
            warnings=['Duplicate row detected at line 5'],
            transactions=[
                _make_txn(
                    row_number=1,
                    confidence=Confidence.RULE_EXACT,
                    review_status=ReviewStatus.APPROVED,
                    account='expenses:food:grocery',
                ),
                _make_txn(
                    row_number=2,
                    confidence=Confidence.UNMATCHED,
                    review_status=ReviewStatus.CORRECTED,
                    account='expenses:uncategorized',
                    user_correction='expenses:food:dining',
                    review_note='was a restaurant',
                ),
            ],
        )
        manifest_path = tmp_path / 'manifest.yaml'
        run.to_manifest(manifest_path)

        assert manifest_path.exists()
        text = manifest_path.read_text()
        assert 'run_id: 20260301-120000' in text
        assert 'institution: prosperity' in text
        assert 'total_transactions: 2' in text
        assert 'auto_approved: 1' in text
        assert 'needs_review: 1' in text
        assert 'acquisition' in text
        assert 'preprocessing' in text
        assert 'classification' in text
        assert 'Duplicate row detected' in text
        assert 'expenses:food:dining' in text
        assert 'was a restaurant' in text

    def test_manifest_empty_run(self, tmp_path):
        run = _make_run()
        manifest_path = tmp_path / 'empty.yaml'
        run.to_manifest(manifest_path)

        text = manifest_path.read_text()
        assert 'total_transactions: 0' in text
        assert 'auto_approved: 0' in text
        assert 'needs_review: 0' in text

    def test_manifest_creates_parent_dirs(self, tmp_path):
        manifest_path = tmp_path / 'deep' / 'nested' / 'manifest.yaml'
        run = _make_run()
        run.to_manifest(manifest_path)
        assert manifest_path.exists()

    def test_manifest_final_account_respects_correction(self, tmp_path):
        run = _make_run(transactions=[
            _make_txn(
                account='expenses:uncategorized',
                user_correction='expenses:food:grocery',
                review_status=ReviewStatus.CORRECTED,
                confidence=Confidence.UNMATCHED,
            ),
        ])
        manifest_path = tmp_path / 'manifest.yaml'
        run.to_manifest(manifest_path)
        text = manifest_path.read_text()
        assert 'account: expenses:food:grocery' in text
