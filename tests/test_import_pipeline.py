"""Tests for hl.hl_import_pipeline -- pipeline orchestrator."""
from __future__ import annotations

import csv
import os
import textwrap
from collections import OrderedDict
from decimal import Decimal
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from hl.hl_import_pipeline import (
    PipelineConfig,
    _print_dry_run,
    _stage_archive,
    _stage_bootstrap_rules,
    _stage_classify,
    _stage_learn,
    _stage_manifest,
    _stage_preprocess,
    _stage_review,
    _stage_write,
    resume_pipeline,
    run_parallel_pipelines,
    run_pipeline,
)
from hl.hl_pipeline import (
    Confidence,
    ImportRun,
    ReviewStatus,
    TransactionRecord,
)


# ── Helpers ───────────────────────────────────────────────────────────


def _make_run(tmp_path, *, n_txns=0, approved=False):
    """Create an ImportRun with optional pre-built transactions."""
    csv_path = tmp_path / "test.csv"
    csv_path.write_text("date,amount,description\n01/15/2026,42.50,Test Store\n")
    rules_path = tmp_path / "test.rules"
    rules_path.write_text(
        textwrap.dedent("""\
            skip 1
            fields date, amount, description
            date-format %m/%d/%Y
            account1 assets:bank:checking
            currency $
        """)
    )
    journal_path = tmp_path / "test.journal"
    journal_path.write_text("")

    run = ImportRun(
        run_id="test-001",
        institution="test-bank",
        account_id="x1234",
        csv_path=str(csv_path),
        rules_path=str(rules_path),
        journal_path=str(journal_path),
        ledger_account="assets:bank:checking",
    )

    for i in range(n_txns):
        status = ReviewStatus.APPROVED if approved else ReviewStatus.PENDING
        txn = TransactionRecord(
            row_number=i + 1,
            date="2026-01-15",
            raw_description=f"Store #{i}",
            description=f"Store #{i}",
            amount=Decimal("42.50"),
            raw=OrderedDict([("date", "01/15/2026"), ("amount", "42.50"), ("description", f"Store #{i}")]),
            source_account="assets:bank:checking",
            account="expenses:food:grocery",
            confidence=Confidence.RULE_EXACT,
            confidence_score=1.0,
            review_status=status,
        )
        run.transactions.append(txn)

    return run


def _make_config(tmp_path, **overrides):
    """Create a PipelineConfig with paths in tmp_path."""
    csv_path = tmp_path / "test.csv"
    if not csv_path.exists():
        csv_path.write_text("date,amount,description\n01/15/2026,42.50,Test Store\n")

    rules_path = tmp_path / "test.rules"
    if not rules_path.exists():
        rules_path.write_text(
            textwrap.dedent("""\
                skip 1
                fields date, amount, description
                date-format %m/%d/%Y
                account1 assets:bank:checking
                currency $
            """)
        )

    journal_path = tmp_path / "test.journal"
    if not journal_path.exists():
        journal_path.write_text("")

    defaults = dict(
        csv_path=str(csv_path),
        rules_path=str(rules_path),
        journal_path=str(journal_path),
        ledger_account="assets:bank:checking",
        institution="test-bank",
        account_id="x1234",
        archive_dir=str(tmp_path / "imported"),
    )
    defaults.update(overrides)
    return PipelineConfig(**defaults)


def _txn(row=1, desc="Test Store", amount="42.50", status=ReviewStatus.APPROVED,
         account="expenses:food:grocery", correction=None):
    """Shorthand for a TransactionRecord."""
    return TransactionRecord(
        row_number=row, date="2026-01-15", raw_description=desc,
        description=desc, amount=Decimal(amount),
        raw=OrderedDict(), source_account="assets:bank:checking",
        account=account, confidence=Confidence.RULE_EXACT,
        confidence_score=1.0, review_status=status,
        user_correction=correction or "",
    )


def _empty_run():
    """Minimal run for tests that don't need real files."""
    return ImportRun(
        run_id="t1", institution="bank", account_id="x1",
        csv_path="/tmp/x.csv", rules_path=None,
        journal_path="/tmp/j.journal", ledger_account="assets:bank:checking",
    )


# ── PipelineConfig ────────────────────────────────────────────────────


class TestPipelineConfig:
    def test_defaults(self):
        cfg = PipelineConfig()
        assert cfg.threshold == 0.85
        assert cfg.use_llm is True
        assert cfg.learn_rules is True
        assert cfg.review_only is False
        assert cfg.auto_approve is False
        assert cfg.dry_run is False
        assert cfg.archive_dir == "imported"

    def test_override(self):
        cfg = PipelineConfig(threshold=0.5, use_llm=False, dry_run=True)
        assert cfg.threshold == 0.5
        assert cfg.use_llm is False
        assert cfg.dry_run is True


# ── run_pipeline ──────────────────────────────────────────────────────


class TestRunPipeline:
    def test_missing_csv(self, tmp_path):
        cfg = _make_config(tmp_path, csv_path=str(tmp_path / "nonexistent.csv"))
        assert run_pipeline(cfg) == 1

    def test_missing_rules_no_bootstrap_info(self, tmp_path):
        """Missing rules + insufficient config for bootstrap → error."""
        cfg = _make_config(
            tmp_path,
            rules_path=str(tmp_path / "nonexistent.rules"),
            institution="",
            ledger_account="",
        )
        assert run_pipeline(cfg) == 1

    @patch("hl.hl_import_pipeline._stage_bootstrap_rules")
    def test_missing_rules_triggers_bootstrap(self, m_boot, tmp_path):
        """Missing rules + full config → auto-bootstrap attempt."""
        m_boot.side_effect = ValueError("bootstrap test")
        cfg = _make_config(
            tmp_path,
            rules_path=str(tmp_path / "nonexistent.rules"),
        )
        assert run_pipeline(cfg) == 1
        m_boot.assert_called_once()

    @patch("hl.hl_import_pipeline._stage_archive")
    @patch("hl.hl_import_pipeline._stage_manifest", return_value="")
    @patch("hl.hl_import_pipeline._stage_learn", return_value=[])
    @patch("hl.hl_import_pipeline._stage_write", return_value=1)
    @patch("hl.hl_import_pipeline._stage_review", return_value=False)
    @patch("hl.hl_import_pipeline._stage_classify")
    @patch("hl.hl_import_pipeline._stage_preprocess")
    def test_full_pipeline_success(
        self, m_pre, m_cls, m_rev, m_write, m_learn, m_man, m_arch, tmp_path, capsys
    ):
        m_arch.return_value = str(tmp_path / "imported" / "test.csv")
        cfg = _make_config(tmp_path, auto_approve=True)
        result = run_pipeline(cfg)
        assert result == 0
        m_pre.assert_called_once()
        m_cls.assert_called_once()
        m_rev.assert_called_once()
        m_write.assert_called_once()
        m_learn.assert_called_once()

    @patch("hl.hl_import_pipeline._stage_classify")
    @patch("hl.hl_import_pipeline._stage_preprocess")
    def test_preprocess_failure(self, m_pre, m_cls, tmp_path):
        m_pre.side_effect = ValueError("bad CSV")
        cfg = _make_config(tmp_path)
        assert run_pipeline(cfg) == 1
        m_cls.assert_not_called()

    @patch("hl.hl_import_pipeline._stage_review", return_value=False)
    @patch("hl.hl_import_pipeline._stage_classify")
    @patch("hl.hl_import_pipeline._stage_preprocess")
    def test_classify_failure(self, m_pre, m_cls, m_rev, tmp_path):
        m_cls.side_effect = OSError("rules broken")
        cfg = _make_config(tmp_path)
        assert run_pipeline(cfg) == 1
        m_rev.assert_not_called()

    @patch("hl.hl_import_pipeline._stage_review", return_value=False)
    @patch("hl.hl_import_pipeline._stage_classify")
    @patch("hl.hl_import_pipeline._stage_preprocess")
    def test_review_only_stops(self, m_pre, m_cls, m_rev, tmp_path):
        cfg = _make_config(tmp_path, review_only=True)
        result = run_pipeline(cfg)
        assert result == 0
        m_rev.assert_called_once()

    @patch("hl.hl_import_pipeline._print_dry_run")
    @patch("hl.hl_import_pipeline._stage_review", return_value=False)
    @patch("hl.hl_import_pipeline._stage_classify")
    @patch("hl.hl_import_pipeline._stage_preprocess")
    def test_dry_run_no_write(self, m_pre, m_cls, m_rev, m_dry, tmp_path):
        cfg = _make_config(tmp_path, dry_run=True)
        result = run_pipeline(cfg)
        assert result == 0
        m_dry.assert_called_once()

    @patch("hl.hl_import_pipeline._stage_archive")
    @patch("hl.hl_import_pipeline._stage_manifest", return_value="")
    @patch("hl.hl_import_pipeline._stage_learn", return_value=[])
    @patch("hl.hl_import_pipeline._stage_write", return_value=-1)
    @patch("hl.hl_import_pipeline._stage_review", return_value=False)
    @patch("hl.hl_import_pipeline._stage_classify")
    @patch("hl.hl_import_pipeline._stage_preprocess")
    def test_write_failure(self, m_pre, m_cls, m_rev, m_write, m_learn, m_man, m_arch, tmp_path):
        cfg = _make_config(tmp_path)
        assert run_pipeline(cfg) == 1
        m_learn.assert_not_called()

    @patch("hl.hl_import_pipeline._stage_archive")
    @patch("hl.hl_import_pipeline._stage_manifest", return_value="")
    @patch("hl.hl_import_pipeline._stage_learn", return_value=[])
    @patch("hl.hl_import_pipeline._stage_write", return_value=3)
    @patch("hl.hl_import_pipeline._stage_review", return_value=False)
    @patch("hl.hl_import_pipeline._stage_classify")
    @patch("hl.hl_import_pipeline._stage_preprocess")
    def test_no_learn_skips_learn(
        self, m_pre, m_cls, m_rev, m_write, m_learn, m_man, m_arch, tmp_path, capsys
    ):
        m_arch.return_value = ""
        cfg = _make_config(tmp_path, learn_rules=False)
        result = run_pipeline(cfg)
        assert result == 0
        m_learn.assert_not_called()

    @patch("hl.hl_import_pipeline._stage_review", return_value=False)
    @patch("hl.hl_import_pipeline._stage_classify")
    @patch("hl.hl_import_pipeline._stage_preprocess")
    def test_save_state(self, m_pre, m_cls, m_rev, tmp_path):
        state_path = str(tmp_path / "state.csv")
        cfg = _make_config(tmp_path, review_only=True, save_state=state_path)

        def add_txns(run, **kwargs):
            run.transactions.append(_txn())

        m_pre.side_effect = add_txns
        result = run_pipeline(cfg)
        assert result == 0
        assert os.path.isfile(state_path)


# ── resume_pipeline ───────────────────────────────────────────────────


class TestResumePipeline:
    def test_missing_state_csv(self, tmp_path):
        cfg = _make_config(tmp_path)
        assert resume_pipeline(str(tmp_path / "missing.csv"), cfg) == 1

    @patch("hl.hl_import_pipeline._stage_archive")
    @patch("hl.hl_import_pipeline._stage_manifest", return_value="")
    @patch("hl.hl_import_pipeline._stage_learn", return_value=[])
    @patch("hl.hl_import_pipeline._stage_write", return_value=2)
    def test_resume_with_state(self, m_write, m_learn, m_man, m_arch, tmp_path, capsys):
        m_arch.return_value = ""
        run = _make_run(tmp_path, n_txns=2, approved=True)
        state_path = tmp_path / "state.csv"
        run.to_state_csv(str(state_path))

        cfg = _make_config(tmp_path, auto_approve=True)
        result = resume_pipeline(str(state_path), cfg)
        assert result == 0
        m_write.assert_called_once()

    @patch("hl.hl_import_pipeline._print_dry_run")
    def test_resume_dry_run(self, m_dry, tmp_path):
        run = _make_run(tmp_path, n_txns=2, approved=True)
        state_path = tmp_path / "state.csv"
        run.to_state_csv(str(state_path))

        cfg = _make_config(tmp_path, dry_run=True)
        result = resume_pipeline(str(state_path), cfg)
        assert result == 0
        m_dry.assert_called_once()

    def test_resume_review_only(self, tmp_path):
        run = _make_run(tmp_path, n_txns=2, approved=True)
        state_path = tmp_path / "state.csv"
        run.to_state_csv(str(state_path))

        cfg = _make_config(tmp_path, review_only=True)
        result = resume_pipeline(str(state_path), cfg)
        assert result == 0


# ── Stage helpers ─────────────────────────────────────────────────────


class TestStagePreprocess:
    def test_creates_transactions(self, tmp_path):
        csv_path = tmp_path / "export.csv"
        csv_path.write_text("date,amount,description\n01/15/2026,42.50,Test Store\n01/16/2026,-10.00,Coffee Shop\n")

        run = ImportRun(
            run_id="t1", institution="bank", account_id="x1",
            csv_path=str(csv_path), rules_path=None,
            journal_path=str(tmp_path / "empty.journal"),
            ledger_account="assets:bank:checking",
        )

        from hl.hl_preprocess import CsvRow

        mock_rows = [
            CsvRow(line_number=2, date="01/15/2026", description="Test Store",
                   check_number="", amount="42.50", balance="1000.00", order="D",
                   raw={"date": "01/15/2026", "amount": "42.50", "description": "Test Store"}),
            CsvRow(line_number=3, date="01/16/2026", description="Coffee Shop",
                   check_number="", amount="-10.00", balance="990.00", order="D",
                   raw={"date": "01/16/2026", "amount": "-10.00", "description": "Coffee Shop"}),
        ]

        with patch("hl.hl_preprocess.parse_csv", return_value=mock_rows) as m_parse, \
             patch("hl.hl_preprocess.detect_intra_duplicates"), \
             patch("hl.hl_preprocess.detect_journal_overlaps"):
            _stage_preprocess(run)

        assert len(run.transactions) == 2
        assert run.transactions[0].raw_description == "Test Store"
        assert run.transactions[0].amount == Decimal("42.50")
        assert run.transactions[1].raw_description == "Coffee Shop"
        assert "preprocess" in run.stages_completed

    def test_skips_flagged_rows(self, tmp_path):
        run = ImportRun(
            run_id="t2", institution="bank", account_id="x1",
            csv_path=str(tmp_path / "x.csv"), rules_path=None,
            journal_path=str(tmp_path / "j.journal"),
            ledger_account="assets:bank:checking",
        )
        (tmp_path / "x.csv").write_text("date,amount,description\n")

        from hl.hl_preprocess import CsvRow

        mock_rows = [
            CsvRow(line_number=2, date="01/15/2026", description="Test",
                   check_number="", amount="42.50", balance="1000.00", order="D",
                   raw={}, flagged="duplicate"),
        ]

        with patch("hl.hl_preprocess.parse_csv", return_value=mock_rows), \
             patch("hl.hl_preprocess.detect_intra_duplicates"), \
             patch("hl.hl_preprocess.detect_journal_overlaps"):
            _stage_preprocess(run)

        assert len(run.transactions) == 0

    def test_idempotent_stage_tracking(self, tmp_path):
        run = ImportRun(
            run_id="t3", institution="bank", account_id="x1",
            csv_path=str(tmp_path / "x.csv"), rules_path=None,
            journal_path=str(tmp_path / "j.journal"),
            ledger_account="assets:bank:checking",
            stages_completed=["preprocess"],
        )
        (tmp_path / "x.csv").write_text("date,amount,description\n")

        with patch("hl.hl_preprocess.parse_csv", return_value=[]), \
             patch("hl.hl_preprocess.detect_intra_duplicates"), \
             patch("hl.hl_preprocess.detect_journal_overlaps"):
            _stage_preprocess(run)

        assert run.stages_completed.count("preprocess") == 1


class TestStageClassify:
    def test_calls_classify(self, tmp_path):
        run = _make_run(tmp_path, n_txns=2)

        with patch("hl.hl_classify.classify_transactions") as m_cls, \
             patch("hl.hl_rules_parser.parse_rules_file") as m_parse:
            m_parse.return_value = MagicMock()
            _stage_classify(run, llm_enabled=False)

        m_cls.assert_called_once()
        args, kwargs = m_cls.call_args
        assert args[0] is run
        assert kwargs["llm_enabled"] is False


def _make_unmatched_run(tmp_path, n_txns=3):
    """Create a run with UNMATCHED transactions that trigger review."""
    run = _make_run(tmp_path, n_txns=0)
    for i in range(n_txns):
        run.transactions.append(TransactionRecord(
            row_number=i + 1, date="2026-01-15",
            raw_description=f"Unknown Store #{i}",
            description=f"Unknown Store #{i}",
            amount=Decimal("42.50"),
            raw=OrderedDict(),
            source_account="assets:bank:checking",
            account="expenses:uncategorized",
            confidence=Confidence.UNMATCHED,
            confidence_score=0.0,
            review_status=ReviewStatus.PENDING,
        ))
    return run


class TestStageReview:
    def test_auto_approve(self, tmp_path):
        run = _make_unmatched_run(tmp_path, n_txns=3)
        config = _make_config(tmp_path, auto_approve=True)

        with patch("hl.hl_import_review.auto_route") as m_route, \
             patch("hl.hl_import_review.review_summary", return_value="ok"):
            _stage_review(run, config)

        m_route.assert_called_once()
        assert all(t.review_status == ReviewStatus.APPROVED for t in run.transactions)

    def test_no_auto_approve_calls_tui(self, tmp_path):
        run = _make_unmatched_run(tmp_path, n_txns=2)
        config = _make_config(tmp_path, auto_approve=False)

        with patch("hl.hl_import_review.auto_route") as m_route, \
             patch("hl.hl_import_review.review_summary", return_value="ok"), \
             patch("hl.hl_import_tui.launch_classify_tui") as m_tui, \
             patch("hl.hl_rules_parser.parse_rules_file") as m_rules:
            m_rules.return_value = MagicMock(rules=[MagicMock(account="expenses:food:grocery")])
            _stage_review(run, config)

        m_tui.assert_called_once()

    def test_tui_fallback_to_interactive(self, tmp_path):
        run = _make_unmatched_run(tmp_path, n_txns=2)
        config = _make_config(tmp_path, auto_approve=False)

        with patch("hl.hl_import_review.auto_route"), \
             patch("hl.hl_import_review.review_summary", return_value="ok"), \
             patch("hl.hl_import_tui.launch_classify_tui", side_effect=ImportError("no curses")), \
             patch("hl.hl_import_review.interactive_review") as m_inter, \
             patch("hl.hl_rules_parser.parse_rules_file") as m_rules:
            m_rules.return_value = MagicMock(rules=[MagicMock(account="expenses:food:grocery")])
            _stage_review(run, config)

        m_inter.assert_called_once()

    def test_interactive_import_error_handled(self, tmp_path):
        run = _make_unmatched_run(tmp_path, n_txns=1)
        config = _make_config(tmp_path, auto_approve=False)

        with patch("hl.hl_import_review.auto_route"), \
             patch("hl.hl_import_review.review_summary", return_value="ok"), \
             patch("hl.hl_import_tui.launch_classify_tui", side_effect=ImportError("no TUI")), \
             patch("hl.hl_import_review.interactive_review", side_effect=ImportError("no curses")), \
             patch("hl.hl_rules_parser.parse_rules_file") as m_rules:
            m_rules.return_value = MagicMock(rules=[])
            _stage_review(run, config)


class TestStageWrite:
    def test_returns_count(self, tmp_path):
        run = _make_run(tmp_path, n_txns=3, approved=True)

        with patch("hl.hl_import_writer.write_to_journal", return_value=3):
            count = _stage_write(run)

        assert count == 3

    def test_returns_neg1_on_error(self, tmp_path):
        run = _make_run(tmp_path, n_txns=1, approved=True)

        with patch("hl.hl_import_writer.write_to_journal", side_effect=OSError("disk full")):
            count = _stage_write(run)

        assert count == -1


class TestStageLearn:
    def test_returns_learned(self, tmp_path):
        run = _make_run(tmp_path, n_txns=1, approved=True)

        with patch("hl.hl_import_learn.learn_from_corrections", return_value=["pattern -> acct"]):
            learned = _stage_learn(run)

        assert learned == ["pattern -> acct"]

    def test_error_returns_empty(self, tmp_path):
        run = _make_run(tmp_path, n_txns=1, approved=True)

        with patch("hl.hl_import_learn.learn_from_corrections", side_effect=OSError("fail")):
            learned = _stage_learn(run)

        assert learned == []


class TestStageArchive:
    def test_calls_archive_csv(self, tmp_path):
        run = _make_run(tmp_path, n_txns=1, approved=True)
        config = _make_config(tmp_path)

        with patch("hl.hl_import_archive.archive_csv", return_value="/tmp/archived.csv") as m_arch:
            path = _stage_archive(run, config)

        assert path == "/tmp/archived.csv"
        m_arch.assert_called_once_with(
            run, config.archive_dir,
            save_state=False, state_csv_path=None, dry_run=False,
        )


class TestStageManifest:
    def test_returns_path(self, tmp_path):
        run = _make_run(tmp_path, n_txns=1, approved=True)

        with patch("hl.hl_import_writer.write_manifest", return_value=Path("/tmp/manifest.yaml")):
            path = _stage_manifest(run)

        assert str(path) == "/tmp/manifest.yaml"

    def test_error_returns_empty(self, tmp_path):
        run = _make_run(tmp_path, n_txns=1, approved=True)

        with patch("hl.hl_import_writer.write_manifest", side_effect=OSError("fail")):
            path = _stage_manifest(run)

        assert path == ""


# ── Dry-run output ────────────────────────────────────────────────────


class TestPrintDryRun:
    def test_no_approved(self, capsys):
        run = _empty_run()
        _print_dry_run(run)
        out = capsys.readouterr().out
        assert "No transactions" in out

    def test_shows_approved(self, capsys):
        run = _empty_run()
        run.transactions.append(_txn())
        _print_dry_run(run)
        out = capsys.readouterr().out
        assert "1 transaction(s) would be imported" in out

    def test_shows_corrected(self, capsys):
        run = _empty_run()
        run.transactions.append(_txn(
            status=ReviewStatus.CORRECTED,
            correction="expenses:shopping:general",
        ))
        _print_dry_run(run)
        out = capsys.readouterr().out
        assert "1 transaction(s) would be imported" in out

    def test_truncates_at_10(self, capsys):
        run = _empty_run()
        for i in range(15):
            run.transactions.append(_txn(row=i + 1, desc=f"Store #{i}"))
        _print_dry_run(run)
        out = capsys.readouterr().out
        assert "15 transaction(s) would be imported" in out
        assert "and 5 more" in out

    def test_skipped_not_counted(self, capsys):
        run = _empty_run()
        run.transactions.append(_txn(row=1, desc="Skipped", status=ReviewStatus.SKIPPED))
        run.transactions.append(_txn(row=2, desc="Approved"))
        _print_dry_run(run)
        out = capsys.readouterr().out
        assert "1 transaction(s) would be imported" in out


# ── Integration ───────────────────────────────────────────────────────


class TestIntegration:
    @patch("hl.hl_import_pipeline._stage_manifest", return_value="")
    @patch("hl.hl_import_pipeline._stage_archive", return_value="")
    @patch("hl.hl_import_pipeline._stage_learn", return_value=[])
    @patch("hl.hl_import_pipeline._stage_write", return_value=1)
    def test_end_to_end_auto_approve(self, m_write, m_learn, m_arch, m_man, tmp_path, capsys):
        csv_path = tmp_path / "export.csv"
        csv_path.write_text("date,amount,description\n01/15/2026,42.50,Test Store\n")

        rules_path = tmp_path / "test.rules"
        rules_path.write_text(textwrap.dedent("""\
            skip 1
            fields date, amount, description
            date-format %m/%d/%Y
            account1 assets:bank:checking
            currency $

            if Test Store
              account2 expenses:food:grocery
        """))

        journal_path = tmp_path / "test.journal"
        journal_path.write_text("")

        cfg = PipelineConfig(
            csv_path=str(csv_path),
            rules_path=str(rules_path),
            journal_path=str(journal_path),
            ledger_account="assets:bank:checking",
            institution="test-bank",
            account_id="x1234",
            archive_dir=str(tmp_path / "imported"),
            auto_approve=True,
            use_llm=False,
        )

        result = run_pipeline(cfg)
        assert result == 0
        m_write.assert_called_once()


# ── Stage 0: Bootstrap Rules ─────────────────────────────────────────


class TestStageBootstrapRules:
    def test_generates_rules_file(self, tmp_path):
        csv_path = tmp_path / "bank.csv"
        csv_path.write_text(
            "Date,Description,Amount,Balance\n"
            "01/15/2026,Walmart,-45.00,955.00\n"
            "01/16/2026,Target,-12.50,942.50\n"
        )
        rules_path = tmp_path / "rules" / "test.rules"
        cfg = PipelineConfig(
            csv_path=str(csv_path),
            rules_path=str(rules_path),
            institution="test-bank",
            ledger_account="assets:bank:test:checking",
        )
        _stage_bootstrap_rules(cfg)
        assert rules_path.exists()
        content = rules_path.read_text()
        assert "account1 assets:bank:test:checking" in content
        assert "account2 expenses:uncategorized" in content
        assert "date-format %m/%d/%Y" in content

    def test_run_pipeline_bootstraps_when_no_rules(self, tmp_path):
        csv_path = tmp_path / "bank.csv"
        csv_path.write_text(
            "Date,Description,Amount,Balance\n"
            "01/15/2026,Walmart,-45.00,955.00\n"
        )
        rules_path = tmp_path / "auto.rules"
        journal_path = tmp_path / "test.journal"
        journal_path.write_text("")

        cfg = PipelineConfig(
            csv_path=str(csv_path),
            rules_path=str(rules_path),
            journal_path=str(journal_path),
            ledger_account="assets:bank:test:checking",
            institution="test-bank",
            account_id="x1234",
            archive_dir=str(tmp_path / "imported"),
            auto_approve=True,
            use_llm=False,
        )

        with patch("hl.hl_import_pipeline._stage_preprocess"), \
             patch("hl.hl_import_pipeline._stage_classify"), \
             patch("hl.hl_import_pipeline._stage_review", return_value=False), \
             patch("hl.hl_import_pipeline._stage_write", return_value=0), \
             patch("hl.hl_import_pipeline._stage_learn", return_value=[]), \
             patch("hl.hl_import_pipeline._stage_archive", return_value=""), \
             patch("hl.hl_import_pipeline._stage_manifest", return_value=""):
            result = run_pipeline(cfg)
        assert result == 0
        assert rules_path.exists()

    def test_run_pipeline_fails_no_rules_no_institution(self, tmp_path):
        csv_path = tmp_path / "bank.csv"
        csv_path.write_text("Date,Desc,Amt\n01/15/2026,X,-1.00\n")
        cfg = PipelineConfig(
            csv_path=str(csv_path),
            rules_path=str(tmp_path / "missing.rules"),
            institution="",
            ledger_account="",
        )
        result = run_pipeline(cfg)
        assert result == 1

    def test_run_pipeline_uses_existing_rules(self, tmp_path):
        csv_path = tmp_path / "bank.csv"
        csv_path.write_text("Date,Desc,Amt\n01/15/2026,X,-1.00\n")
        rules_path = tmp_path / "exists.rules"
        rules_path.write_text("skip 1\nfields date, description, amount\n")
        journal_path = tmp_path / "test.journal"
        journal_path.write_text("")

        cfg = PipelineConfig(
            csv_path=str(csv_path),
            rules_path=str(rules_path),
            journal_path=str(journal_path),
            ledger_account="assets:bank:test:checking",
            institution="test-bank",
            account_id="x1234",
            archive_dir=str(tmp_path / "imported"),
            auto_approve=True,
            use_llm=False,
        )

        with patch("hl.hl_import_pipeline._stage_bootstrap_rules") as m_boot, \
             patch("hl.hl_import_pipeline._stage_preprocess"), \
             patch("hl.hl_import_pipeline._stage_classify"), \
             patch("hl.hl_import_pipeline._stage_review", return_value=False), \
             patch("hl.hl_import_pipeline._stage_write", return_value=0), \
             patch("hl.hl_import_pipeline._stage_learn", return_value=[]), \
             patch("hl.hl_import_pipeline._stage_archive", return_value=""), \
             patch("hl.hl_import_pipeline._stage_manifest", return_value=""):
            result = run_pipeline(cfg)
        assert result == 0
        m_boot.assert_not_called()


class TestRunParallelPipelines:
    """Tests for run_parallel_pipelines()."""

    def test_empty_configs(self):
        assert run_parallel_pipelines([]) == {}

    def test_two_banks_both_succeed(self, tmp_path):
        csvs = []
        for name in ("bank_a", "bank_b"):
            p = tmp_path / f"{name}.csv"
            p.write_text("date,amount,description\n2026-01-01,10,Test\n")
            csvs.append(p)

        configs = [
            PipelineConfig(
                csv_path=str(csvs[0]),
                rules_path="",
                journal_path=str(tmp_path / "j.journal"),
                institution="bank-a",
                account_id="x1",
                auto_approve=True,
                dry_run=True,
            ),
            PipelineConfig(
                csv_path=str(csvs[1]),
                rules_path="",
                journal_path=str(tmp_path / "j.journal"),
                institution="bank-b",
                account_id="x2",
                auto_approve=True,
                dry_run=True,
            ),
        ]

        with patch("hl.hl_import_pipeline.run_pipeline", return_value=0) as m_run:
            results = run_parallel_pipelines(configs, max_workers=2)

        assert len(results) == 2
        assert all(v == 0 for v in results.values())
        assert m_run.call_count == 2

    def test_one_failure(self, tmp_path):
        csv_a = tmp_path / "a.csv"
        csv_a.write_text("date,amount,description\n2026-01-01,10,X\n")
        csv_b = tmp_path / "b.csv"
        csv_b.write_text("date,amount,description\n2026-01-01,10,Y\n")

        configs = [
            PipelineConfig(
                csv_path=str(csv_a), rules_path="", journal_path="j.journal",
                institution="good", account_id="x1", auto_approve=True,
            ),
            PipelineConfig(
                csv_path=str(csv_b), rules_path="", journal_path="j.journal",
                institution="bad", account_id="x2", auto_approve=True,
            ),
        ]

        def _mock_run(cfg):
            if cfg.institution == "bad":
                return 1
            return 0

        with patch("hl.hl_import_pipeline.run_pipeline", side_effect=_mock_run):
            results = run_parallel_pipelines(configs)

        assert results["good (a.csv)"] == 0
        assert results["bad (b.csv)"] == 1

    def test_exception_in_pipeline(self, tmp_path):
        csv_p = tmp_path / "err.csv"
        csv_p.write_text("date,amount,description\n2026-01-01,10,X\n")

        configs = [
            PipelineConfig(
                csv_path=str(csv_p), rules_path="", journal_path="j.journal",
                institution="boom", account_id="x1", auto_approve=True,
            ),
        ]

        with patch("hl.hl_import_pipeline.run_pipeline",
                    side_effect=RuntimeError("kaboom")):
            results = run_parallel_pipelines(configs)

        assert results["boom (err.csv)"] == 1

    def test_label_without_csv_path(self):
        configs = [
            PipelineConfig(
                csv_path="", rules_path="", journal_path="j.journal",
                institution="bank-c", account_id="x1",
                export_method="manual",
            ),
        ]

        with patch("hl.hl_import_pipeline.run_pipeline", return_value=0):
            results = run_parallel_pipelines(configs)

        assert "bank-c" in results

    def test_max_workers_default(self, tmp_path):
        configs = []
        for i in range(6):
            p = tmp_path / f"f{i}.csv"
            p.write_text("date,amount,description\n2026-01-01,10,X\n")
            configs.append(PipelineConfig(
                csv_path=str(p), rules_path="", journal_path="j.journal",
                institution=f"bank-{i}", account_id=f"x{i}",
                auto_approve=True,
            ))

        from concurrent.futures import ThreadPoolExecutor
        original_init = ThreadPoolExecutor.__init__
        captured_workers = []

        def _capture_init(self, *a, **kw):
            captured_workers.append(kw.get("max_workers"))
            original_init(self, *a, **kw)

        with patch("hl.hl_import_pipeline.run_pipeline", return_value=0), \
             patch.object(ThreadPoolExecutor, "__init__", _capture_init):
            results = run_parallel_pipelines(configs)

        assert captured_workers == [4]
        assert len(results) == 6
