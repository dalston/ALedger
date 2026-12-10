"""Tests for hl_import_archive — CSV archiving and summary."""
from __future__ import annotations

import os
from collections import OrderedDict
from decimal import Decimal

import pytest

from hl.hl_import_archive import archive_csv, archive_summary
from hl.hl_pipeline import (
    Confidence,
    ImportRun,
    ReviewStatus,
    TransactionRecord,
)


# ── Fixtures ──────────────────────────────────────────────────────────


def _make_txn(
    status: ReviewStatus = ReviewStatus.APPROVED,
    correction: str = "",
    row: int = 1,
) -> TransactionRecord:
    return TransactionRecord(
        row_number=row,
        date="2026-03-01",
        raw_description="Test Merchant",
        description="Test Merchant",
        amount=Decimal("-50.00"),
        raw=OrderedDict(),
        account="expenses:food:grocery",
        source_account="assets:bank:prosperity:YMaximum-x0697",
        confidence=Confidence.RULE_EXACT,
        confidence_score=0.95,
        review_status=status,
        user_correction=correction,
    )


def _make_run(tmp_path, txns=None) -> ImportRun:
    csv_path = tmp_path / "export_20260228.csv"
    csv_path.write_text("date,description,amount\n2026-03-01,Test,50.00\n")
    return ImportRun(
        run_id="test-run",
        institution="test",
        account_id="x0697",
        csv_path=str(csv_path),
        rules_path=str(tmp_path / "rules.rules"),
        journal_path=str(tmp_path / "test.journal"),
        ledger_account="assets:bank:prosperity:YMaximum-x0697",
        transactions=txns or [],
    )


# ── TestArchiveCsv ───────────────────────────────────────────────────


class TestArchiveCsv:
    def test_moves_csv(self, tmp_path):
        run = _make_run(tmp_path)
        archive_dir = tmp_path / "imported"
        dest = archive_csv(run, str(archive_dir))
        assert os.path.exists(dest)
        assert not os.path.exists(run.csv_path)
        assert "imported" in dest
        assert "-imported-" in dest

    def test_timestamp_in_name(self, tmp_path):
        run = _make_run(tmp_path)
        archive_dir = tmp_path / "imported"
        dest = archive_csv(run, str(archive_dir))
        assert "export_20260228-imported-" in dest
        assert dest.endswith(".csv")

    def test_creates_archive_dir(self, tmp_path):
        run = _make_run(tmp_path)
        archive_dir = tmp_path / "deep" / "nested" / "imported"
        dest = archive_csv(run, str(archive_dir))
        assert os.path.exists(dest)

    def test_dry_run_no_move(self, tmp_path):
        run = _make_run(tmp_path)
        original = run.csv_path
        archive_dir = tmp_path / "imported"
        dest = archive_csv(run, str(archive_dir), dry_run=True)
        assert os.path.exists(original)
        assert not os.path.exists(dest)

    def test_missing_csv_raises(self, tmp_path):
        run = _make_run(tmp_path)
        os.unlink(run.csv_path)
        with pytest.raises(FileNotFoundError):
            archive_csv(run, str(tmp_path / "imported"))

    def test_stage_tracking(self, tmp_path):
        run = _make_run(tmp_path)
        archive_csv(run, str(tmp_path / "imported"))
        assert "archive" in run.stages_completed

    def test_stage_idempotent(self, tmp_path):
        run = _make_run(tmp_path)
        run.stages_completed.append("archive")
        archive_csv(run, str(tmp_path / "imported"))
        assert run.stages_completed.count("archive") == 1

    def test_completed_at_set(self, tmp_path):
        run = _make_run(tmp_path)
        assert not run.completed_at
        archive_csv(run, str(tmp_path / "imported"))
        assert run.completed_at

    def test_completed_at_preserved(self, tmp_path):
        run = _make_run(tmp_path)
        run.completed_at = "2026-03-10T00:00:00+00:00"
        archive_csv(run, str(tmp_path / "imported"))
        assert run.completed_at == "2026-03-10T00:00:00+00:00"

    def test_save_state_csv(self, tmp_path):
        run = _make_run(tmp_path)
        state_csv = tmp_path / "state.csv"
        state_csv.write_text("row_number,date\n1,2026-03-01\n")
        archive_dir = tmp_path / "imported"
        archive_csv(
            run, str(archive_dir),
            save_state=True, state_csv_path=str(state_csv),
        )
        state_files = list(archive_dir.glob("*state*"))
        assert len(state_files) == 1

    def test_save_state_missing_file_ignored(self, tmp_path):
        run = _make_run(tmp_path)
        archive_dir = tmp_path / "imported"
        archive_csv(
            run, str(archive_dir),
            save_state=True, state_csv_path="/nonexistent/state.csv",
        )
        assert "archive" in run.stages_completed

    def test_save_state_dry_run(self, tmp_path):
        run = _make_run(tmp_path)
        state_csv = tmp_path / "state.csv"
        state_csv.write_text("row_number,date\n1,2026-03-01\n")
        archive_dir = tmp_path / "imported"
        archive_csv(
            run, str(archive_dir),
            save_state=True, state_csv_path=str(state_csv),
            dry_run=True,
        )
        assert os.path.exists(str(state_csv))


# ── TestArchiveSummary ────────────────────────────────────────────────


class TestArchiveSummary:
    def test_basic_summary(self):
        txns = [_make_txn(ReviewStatus.APPROVED) for _ in range(5)]
        run = ImportRun(
            run_id="test", institution="test", account_id="x",
            csv_path="/tmp/t.csv", rules_path="/tmp/r.rules",
            journal_path="/tmp/j.journal",
            ledger_account="assets:bank:test",
            transactions=txns,
        )
        s = archive_summary(run, "imported/test.csv")
        assert "5 transactions imported" in s
        assert "5 auto" in s
        assert "0 reviewed" in s

    def test_mixed_summary(self):
        txns = [
            _make_txn(ReviewStatus.APPROVED),
            _make_txn(ReviewStatus.APPROVED),
            _make_txn(ReviewStatus.CORRECTED, correction="expenses:food:dining"),
            _make_txn(ReviewStatus.SKIPPED),
        ]
        run = ImportRun(
            run_id="test", institution="test", account_id="x",
            csv_path="/tmp/t.csv", rules_path="/tmp/r.rules",
            journal_path="/tmp/j.journal",
            ledger_account="assets:bank:test",
            transactions=txns,
        )
        s = archive_summary(run, "imported/test.csv")
        assert "3 transactions imported" in s
        assert "2 auto" in s
        assert "1 reviewed" in s
        assert "1 skipped" in s

    def test_manifest_path_included(self):
        run = ImportRun(
            run_id="test", institution="test", account_id="x",
            csv_path="/tmp/t.csv", rules_path="/tmp/r.rules",
            journal_path="/tmp/j.journal",
            ledger_account="assets:bank:test",
            transactions=[],
            manifest_path="cache/import-state/manifest.yaml",
        )
        s = archive_summary(run, "imported/test.csv")
        assert "cache/import-state/manifest.yaml" in s

    def test_rules_learned(self):
        run = ImportRun(
            run_id="test", institution="test", account_id="x",
            csv_path="/tmp/t.csv", rules_path="/tmp/r.rules",
            journal_path="/tmp/j.journal",
            ledger_account="assets:bank:test",
            transactions=[],
        )
        s = archive_summary(run, "imported/test.csv", rules_learned=3)
        assert "3 new rule(s) learned" in s

    def test_no_rules_learned(self):
        run = ImportRun(
            run_id="test", institution="test", account_id="x",
            csv_path="/tmp/t.csv", rules_path="/tmp/r.rules",
            journal_path="/tmp/j.journal",
            ledger_account="assets:bank:test",
            transactions=[],
        )
        s = archive_summary(run, "imported/test.csv")
        assert "rule" not in s

    def test_empty_transactions(self):
        run = ImportRun(
            run_id="test", institution="test", account_id="x",
            csv_path="/tmp/t.csv", rules_path="/tmp/r.rules",
            journal_path="/tmp/j.journal",
            ledger_account="assets:bank:test",
            transactions=[],
        )
        s = archive_summary(run, "imported/test.csv")
        assert "0 transactions imported" in s

    def test_archive_path_in_summary(self):
        run = ImportRun(
            run_id="test", institution="test", account_id="x",
            csv_path="/tmp/t.csv", rules_path="/tmp/r.rules",
            journal_path="/tmp/j.journal",
            ledger_account="assets:bank:test",
            transactions=[],
        )
        s = archive_summary(run, "imported/export-imported-20260311.csv")
        assert "imported/export-imported-20260311.csv" in s

    def test_all_corrected(self):
        txns = [
            _make_txn(ReviewStatus.CORRECTED, correction="expenses:a"),
            _make_txn(ReviewStatus.CORRECTED, correction="expenses:b"),
        ]
        run = ImportRun(
            run_id="test", institution="test", account_id="x",
            csv_path="/tmp/t.csv", rules_path="/tmp/r.rules",
            journal_path="/tmp/j.journal",
            ledger_account="assets:bank:test",
            transactions=txns,
        )
        s = archive_summary(run, "imported/test.csv")
        assert "2 transactions imported" in s
        assert "0 auto" in s
        assert "2 reviewed" in s
