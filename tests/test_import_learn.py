"""Tests for hl_import_learn — learning new rules from user corrections."""
from __future__ import annotations

import os
import textwrap
from collections import OrderedDict
from decimal import Decimal

import pytest

from hl.hl_import_learn import (
    SECTION_HEADER,
    _append_rules,
    _collect_corrections,
    _existing_pattern_set,
    _format_rule_lines,
    learn_from_corrections,
)
from hl.hl_pipeline import (
    Confidence,
    ImportRun,
    ReviewStatus,
    TransactionRecord,
)


# ── Fixtures ──────────────────────────────────────────────────────────


def _make_txn(
    desc: str,
    account: str = "expenses:food:grocery",
    status: ReviewStatus = ReviewStatus.CORRECTED,
    correction: str | None = None,
    row: int = 1,
) -> TransactionRecord:
    return TransactionRecord(
        row_number=row,
        date="2026-03-01",
        raw_description=desc,
        description=desc,
        amount=Decimal("-50.00"),
        raw=OrderedDict(),
        account=account,
        source_account="assets:bank:prosperity:YMaximum-x0697",
        confidence=Confidence.RULE_EXACT,
        confidence_score=0.95,
        review_status=status,
        user_correction=correction or "",
    )


def _make_run(*txns: TransactionRecord) -> ImportRun:
    return ImportRun(
        run_id="test-run",
        institution="test",
        account_id="x0697",
        csv_path="/tmp/test.csv",
        rules_path="/tmp/rules.rules",
        journal_path="/tmp/test.journal",
        ledger_account="assets:bank:prosperity:YMaximum-x0697",
        transactions=list(txns),
    )


def _write_rules(path: str, content: str) -> None:
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)


SAMPLE_RULES = textwrap.dedent("""\
    skip 1
    fields date,description,amount

    if Walmart
      account2 expenses:food:grocery

    if Chick-Fil-A
      account2 expenses:food:dining
""")


# ── TestCollectCorrections ────────────────────────────────────────────


class TestCollectCorrections:
    def test_empty_run(self):
        run = _make_run()
        assert _collect_corrections(run) == []

    def test_no_corrected(self):
        txn = _make_txn("Walmart", status=ReviewStatus.APPROVED)
        run = _make_run(txn)
        assert _collect_corrections(run) == []

    def test_corrected_without_user_correction(self):
        txn = _make_txn("Walmart", status=ReviewStatus.CORRECTED, correction="")
        run = _make_run(txn)
        assert _collect_corrections(run) == []

    def test_single_correction(self):
        txn = _make_txn(
            "Debit Card - Sig Chick-Fil-A #1234",
            status=ReviewStatus.CORRECTED,
            correction="expenses:food:dining",
        )
        run = _make_run(txn)
        result = _collect_corrections(run)
        assert len(result) == 1
        pattern, account = result[0]
        assert "Chick-Fil-A" in pattern
        assert account == "expenses:food:dining"

    def test_dedup_same_description(self):
        t1 = _make_txn(
            "Debit Card - Sig Walmart BENTONVILLE AR #1919",
            status=ReviewStatus.CORRECTED,
            correction="expenses:food:grocery",
            row=1,
        )
        t2 = _make_txn(
            "Debit Card - Sig Walmart BENTONVILLE AR #2020",
            status=ReviewStatus.CORRECTED,
            correction="expenses:food:grocery",
            row=2,
        )
        run = _make_run(t1, t2)
        result = _collect_corrections(run)
        assert len(result) == 1

    def test_empty_pattern_skipped(self):
        txn = _make_txn(
            "# 123",
            status=ReviewStatus.CORRECTED,
            correction="expenses:uncategorized",
        )
        run = _make_run(txn)
        result = _collect_corrections(run)
        assert result == []

    def test_multiple_different_corrections(self):
        t1 = _make_txn(
            "Debit Card - Sig Target MINNEAPOLIS MN",
            status=ReviewStatus.CORRECTED,
            correction="expenses:shopping:general",
            row=1,
        )
        t2 = _make_txn(
            "Debit Card - Sig Costco ISSAQUAH WA",
            status=ReviewStatus.CORRECTED,
            correction="expenses:food:grocery",
            row=2,
        )
        run = _make_run(t1, t2)
        result = _collect_corrections(run)
        assert len(result) == 2


# ── TestExistingPatternSet ────────────────────────────────────────────


class TestExistingPatternSet:
    def test_missing_file(self, tmp_path):
        missing = str(tmp_path / "nonexistent.rules")
        assert _existing_pattern_set(missing) == set()

    def test_parses_patterns(self, tmp_path):
        rules_file = tmp_path / "test.rules"
        _write_rules(str(rules_file), SAMPLE_RULES)
        patterns = _existing_pattern_set(str(rules_file))
        assert "walmart" in patterns
        assert "chick-fil-a" in patterns

    def test_case_insensitive(self, tmp_path):
        rules_file = tmp_path / "test.rules"
        _write_rules(str(rules_file), SAMPLE_RULES)
        patterns = _existing_pattern_set(str(rules_file))
        assert "walmart" in patterns


# ── TestFormatRuleLines ───────────────────────────────────────────────


class TestFormatRuleLines:
    def test_single_rule(self):
        lines = _format_rule_lines([("Costco", "expenses:food:grocery")])
        text = "\n".join(lines)
        assert SECTION_HEADER in text
        assert "if Costco" in text
        assert "  account2 expenses:food:grocery" in text

    def test_multiple_rules(self):
        novel = [
            ("Costco", "expenses:food:grocery"),
            ("Target", "expenses:shopping:general"),
        ]
        lines = _format_rule_lines(novel)
        text = "\n".join(lines)
        assert "if Costco" in text
        assert "if Target" in text
        assert text.count("account2") == 2

    def test_special_chars_escaped(self):
        novel = [("Chick-Fil-A (Drive)", "expenses:food:dining")]
        lines = _format_rule_lines(novel)
        text = "\n".join(lines)
        assert "if Chick-Fil-A \\(Drive\\)" in text

    def test_starts_with_blank_line(self):
        lines = _format_rule_lines([("Test", "expenses:test")])
        assert lines[0] == ""

    def test_ends_with_blank_line(self):
        lines = _format_rule_lines([("Test", "expenses:test")])
        assert lines[-1] == ""


# ── TestAppendRules ───────────────────────────────────────────────────


class TestAppendRules:
    def test_append_to_existing(self, tmp_path):
        rules_file = tmp_path / "test.rules"
        _write_rules(str(rules_file), SAMPLE_RULES)
        lines = ["", SECTION_HEADER, "", "if Costco", "  account2 expenses:food:grocery", ""]
        _append_rules(str(rules_file), lines)
        content = rules_file.read_text(encoding="utf-8")
        assert "if Walmart" in content
        assert "if Costco" in content
        assert SECTION_HEADER in content

    def test_append_to_new_file(self, tmp_path):
        rules_file = tmp_path / "new.rules"
        lines = ["", SECTION_HEADER, "", "if Costco", "  account2 expenses:food:grocery", ""]
        _append_rules(str(rules_file), lines)
        content = rules_file.read_text(encoding="utf-8")
        assert "if Costco" in content

    def test_atomic_write(self, tmp_path):
        rules_file = tmp_path / "test.rules"
        _write_rules(str(rules_file), SAMPLE_RULES)
        lines = ["", "if Costco", "  account2 expenses:food:grocery", ""]
        _append_rules(str(rules_file), lines)
        temps = list(tmp_path.glob(".rules-*"))
        assert temps == []


# ── TestLearnFromCorrections ─────────────────────────────────────────


class TestLearnFromCorrections:
    def test_no_corrections(self, tmp_path):
        run = _make_run()
        rules_file = tmp_path / "test.rules"
        _write_rules(str(rules_file), SAMPLE_RULES)
        result = learn_from_corrections(run, str(rules_file))
        assert result == []
        assert "learn" in run.stages_completed

    def test_single_novel_rule(self, tmp_path):
        txn = _make_txn(
            "Debit Card - Sig Costco ISSAQUAH WA #5555",
            status=ReviewStatus.CORRECTED,
            correction="expenses:food:grocery",
        )
        run = _make_run(txn)
        rules_file = tmp_path / "test.rules"
        _write_rules(str(rules_file), SAMPLE_RULES)
        result = learn_from_corrections(run, str(rules_file))
        assert len(result) == 1
        assert "expenses:food:grocery" in result[0]
        content = rules_file.read_text(encoding="utf-8")
        assert SECTION_HEADER in content
        assert "expenses:food:grocery" in content

    def test_dedup_against_existing(self, tmp_path):
        txn = _make_txn(
            "Debit Card - Sig Walmart BENTONVILLE AR #1919",
            status=ReviewStatus.CORRECTED,
            correction="expenses:food:grocery",
        )
        run = _make_run(txn)
        rules_file = tmp_path / "test.rules"
        _write_rules(str(rules_file), SAMPLE_RULES)
        result = learn_from_corrections(run, str(rules_file))
        assert result == []
        assert "learn" in run.stages_completed

    def test_multiple_novels(self, tmp_path):
        t1 = _make_txn(
            "Debit Card - Sig Costco ISSAQUAH WA",
            status=ReviewStatus.CORRECTED,
            correction="expenses:food:grocery",
            row=1,
        )
        t2 = _make_txn(
            "Debit Card - Sig Target MINNEAPOLIS MN",
            status=ReviewStatus.CORRECTED,
            correction="expenses:shopping:general",
            row=2,
        )
        run = _make_run(t1, t2)
        rules_file = tmp_path / "test.rules"
        _write_rules(str(rules_file), SAMPLE_RULES)
        result = learn_from_corrections(run, str(rules_file))
        assert len(result) == 2
        content = rules_file.read_text(encoding="utf-8")
        assert "expenses:food:grocery" in content
        assert "expenses:shopping:general" in content

    def test_dry_run_no_modification(self, tmp_path):
        txn = _make_txn(
            "Debit Card - Sig Costco ISSAQUAH WA",
            status=ReviewStatus.CORRECTED,
            correction="expenses:food:grocery",
        )
        run = _make_run(txn)
        rules_file = tmp_path / "test.rules"
        _write_rules(str(rules_file), SAMPLE_RULES)
        original = rules_file.read_text(encoding="utf-8")
        result = learn_from_corrections(run, str(rules_file), dry_run=True)
        assert len(result) == 1
        after = rules_file.read_text(encoding="utf-8")
        assert after == original

    def test_stage_tracking_idempotent(self, tmp_path):
        run = _make_run()
        run.stages_completed.append("learn")
        rules_file = tmp_path / "test.rules"
        _write_rules(str(rules_file), SAMPLE_RULES)
        learn_from_corrections(run, str(rules_file))
        assert run.stages_completed.count("learn") == 1

    def test_mixed_statuses(self, tmp_path):
        t1 = _make_txn(
            "Debit Card - Sig Costco ISSAQUAH WA",
            status=ReviewStatus.CORRECTED,
            correction="expenses:food:grocery",
            row=1,
        )
        t2 = _make_txn(
            "Debit Card - Sig Target MINNEAPOLIS MN",
            status=ReviewStatus.APPROVED,
            row=2,
        )
        t3 = _make_txn(
            "Debit Card - Sig Home Depot ATLANTA GA",
            status=ReviewStatus.SKIPPED,
            row=3,
        )
        run = _make_run(t1, t2, t3)
        rules_file = tmp_path / "test.rules"
        _write_rules(str(rules_file), SAMPLE_RULES)
        result = learn_from_corrections(run, str(rules_file))
        assert len(result) == 1

    def test_rules_file_format(self, tmp_path):
        txn = _make_txn(
            "Debit Card - Sig Costco ISSAQUAH WA",
            status=ReviewStatus.CORRECTED,
            correction="expenses:food:grocery",
        )
        run = _make_run(txn)
        rules_file = tmp_path / "test.rules"
        _write_rules(str(rules_file), SAMPLE_RULES)
        learn_from_corrections(run, str(rules_file))
        content = rules_file.read_text(encoding="utf-8")
        lines = content.split("\n")
        header_idx = None
        for i, line in enumerate(lines):
            if SECTION_HEADER in line:
                header_idx = i
                break
        assert header_idx is not None
        if_idx = None
        for i in range(header_idx, len(lines)):
            if lines[i].startswith("if "):
                if_idx = i
                break
        assert if_idx is not None
        assert lines[if_idx + 1].strip().startswith("account2 ")

    def test_missing_rules_file_created(self, tmp_path):
        txn = _make_txn(
            "Debit Card - Sig Costco ISSAQUAH WA",
            status=ReviewStatus.CORRECTED,
            correction="expenses:food:grocery",
        )
        run = _make_run(txn)
        rules_file = tmp_path / "new.rules"
        result = learn_from_corrections(run, str(rules_file))
        assert len(result) == 1
        assert rules_file.exists()

    def test_return_format(self, tmp_path):
        txn = _make_txn(
            "Debit Card - Sig Costco ISSAQUAH WA",
            status=ReviewStatus.CORRECTED,
            correction="expenses:food:grocery",
        )
        run = _make_run(txn)
        rules_file = tmp_path / "test.rules"
        _write_rules(str(rules_file), SAMPLE_RULES)
        result = learn_from_corrections(run, str(rules_file))
        assert all("->" in entry for entry in result)


# ── TestCLI ───────────────────────────────────────────────────────────


class TestCLI:
    def test_missing_state_csv(self):
        from hl.hl_import_learn import main
        ret = main(["--state-csv", "/nonexistent/state.csv", "--rules", "/tmp/r.rules"])
        assert ret == 1

    def test_valid_state_dry_run(self, tmp_path):
        from hl.hl_import_learn import main
        from hl.hl_pipeline import ImportRun

        run = _make_run()
        state_csv = tmp_path / "state.csv"
        run.to_state_csv(str(state_csv))
        rules_file = tmp_path / "test.rules"
        _write_rules(str(rules_file), SAMPLE_RULES)
        ret = main([
            "--state-csv", str(state_csv),
            "--rules", str(rules_file),
            "--dry-run",
        ])
        assert ret == 0
