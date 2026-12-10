"""Tests for hl_budget — budget rollover, creation, and status."""
from __future__ import annotations

import os
import textwrap
from decimal import Decimal
from unittest.mock import patch, MagicMock

import pytest

from hl.hl_budget import (
    BudgetError,
    BudgetEntry,
    BudgetSummary,
    parse_budget_file,
    create_monthly_budget,
    rollover_budget,
    update_main_journal_include,
    budget_status,
    _format_status,
    _previous_month,
    _next_month,
    _budget_path,
    _find_latest_budget,
    main,
    BUDGET_PATTERN,
)


# ── Fixtures ──────────────────────────────────────────────────────────


SAMPLE_BUDGET = textwrap.dedent("""\
;; March 2026 Budget

~ monthly  giving
    (expenses:giving:church)                  $850
    (expenses:giving:campus_crusade)          $200

~ monthly  food
    (expenses:food:grocery)                   $400
    (expenses:food:dining)                    $150
""")


@pytest.fixture()
def budget_dir(tmp_path):
    """Create a budget directory with a sample budget file."""
    bd = tmp_path / "budget"
    bd.mkdir()
    bf = bd / "budget-2026-03.journal"
    bf.write_text(SAMPLE_BUDGET)
    return bd


@pytest.fixture()
def journal_tree(tmp_path):
    """Create a realistic journal file tree with budget."""
    mj = tmp_path / "main.journal"
    mj.write_text(textwrap.dedent("""\
        include budget/budget-2026-03.journal
        include data/2026.journal
    """))
    bd = tmp_path / "budget"
    bd.mkdir()
    (bd / "budget-2026-03.journal").write_text(SAMPLE_BUDGET)
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "2026.journal").write_text(textwrap.dedent("""\
        2026-03-01 Grocery Store
            assets:bank:checking         $-50.00
            expenses:food:grocery         $50.00
    """))
    return tmp_path


# ── parse_budget_file ─────────────────────────────────────────────────


class TestParseBudgetFile:
    def test_parse_entries(self, budget_dir):
        entries = parse_budget_file(str(budget_dir / "budget-2026-03.journal"))
        assert len(entries) == 4
        assert entries[0] == BudgetEntry(
            account="expenses:giving:church",
            amount=Decimal("850"),
            section="giving",
        )
        assert entries[1].account == "expenses:giving:campus_crusade"
        assert entries[1].amount == Decimal("200")
        assert entries[2].section == "food"
        assert entries[3].amount == Decimal("150")

    def test_missing_file_raises(self, tmp_path):
        with pytest.raises(BudgetError, match="not found"):
            parse_budget_file(str(tmp_path / "nonexistent.journal"))

    def test_empty_file(self, tmp_path):
        f = tmp_path / "empty.journal"
        f.write_text("")
        entries = parse_budget_file(str(f))
        assert entries == []

    def test_comments_only(self, tmp_path):
        f = tmp_path / "comments.journal"
        f.write_text(";; just a comment\n;; another comment\n")
        entries = parse_budget_file(str(f))
        assert entries == []

    def test_unparseable_amount_skipped(self, tmp_path):
        f = tmp_path / "bad.journal"
        f.write_text(
            "~ monthly  test\n"
            "    (expenses:food:grocery)     $1.2.3\n"
            "    (expenses:food:dining)      $100\n"
        )
        entries = parse_budget_file(str(f))
        assert len(entries) == 1
        assert entries[0].amount == Decimal("100")

    def test_negative_amount(self, tmp_path):
        f = tmp_path / "neg.journal"
        f.write_text(textwrap.dedent("""\
            ~ monthly  refund
                (expenses:food:grocery)     $-50
        """))
        entries = parse_budget_file(str(f))
        assert len(entries) == 1
        assert entries[0].amount == Decimal("-50")

    def test_comma_in_amount(self, tmp_path):
        f = tmp_path / "comma.journal"
        f.write_text(textwrap.dedent("""\
            ~ monthly  big
                (expenses:housing:mortgage)  $1,500.00
        """))
        entries = parse_budget_file(str(f))
        assert len(entries) == 1
        assert entries[0].amount == Decimal("1500.00")


# ── _previous_month / _next_month ────────────────────────────────────


class TestMonthNavigation:
    def test_previous_month_normal(self):
        assert _previous_month(2026, 6) == (2026, 5)

    def test_previous_month_january(self):
        assert _previous_month(2026, 1) == (2025, 12)

    def test_next_month_normal(self):
        assert _next_month(2026, 6) == (2026, 7)

    def test_next_month_december(self):
        assert _next_month(2026, 12) == (2027, 1)


# ── _budget_path / _find_latest_budget ───────────────────────────────


class TestBudgetPaths:
    def test_budget_path_format(self):
        assert _budget_path(2026, 3) == os.path.join("budget", "budget-2026-03.journal")

    def test_budget_path_single_digit_month(self):
        assert _budget_path(2026, 1) == os.path.join("budget", "budget-2026-01.journal")

    def test_find_latest_budget(self, budget_dir):
        (budget_dir / "budget-2026-01.journal").write_text("~ monthly\n")
        (budget_dir / "budget-2026-02.journal").write_text("~ monthly\n")
        latest = _find_latest_budget(str(budget_dir))
        assert latest is not None
        assert "budget-2026-03.journal" in latest

    def test_find_latest_no_dir(self, tmp_path):
        assert _find_latest_budget(str(tmp_path / "nope")) is None

    def test_find_latest_empty_dir(self, tmp_path):
        d = tmp_path / "empty"
        d.mkdir()
        assert _find_latest_budget(str(d)) is None


# ── create_monthly_budget ────────────────────────────────────────────


class TestCreateMonthlyBudget:
    def test_create_from_previous(self, journal_tree, monkeypatch):
        monkeypatch.chdir(journal_tree)
        dest = create_monthly_budget(2026, 4)
        assert os.path.isfile(dest)
        content = open(dest).read()
        assert "(expenses:giving:church)" in content
        assert "April 2026" in content
        assert "March 2026" not in content

    def test_create_from_template(self, journal_tree, monkeypatch):
        monkeypatch.chdir(journal_tree)
        tpl = str(journal_tree / "budget" / "budget-2026-03.journal")
        dest = create_monthly_budget(2026, 7, template=tpl)
        content = open(dest).read()
        assert "July 2026" in content

    def test_already_exists_raises(self, journal_tree, monkeypatch):
        monkeypatch.chdir(journal_tree)
        with pytest.raises(BudgetError, match="already exists"):
            create_monthly_budget(2026, 3)

    def test_no_source_raises(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "budget").mkdir()
        with pytest.raises(BudgetError, match="No template"):
            create_monthly_budget(2026, 4)

    def test_dry_run_does_not_write(self, journal_tree, monkeypatch):
        monkeypatch.chdir(journal_tree)
        dest = create_monthly_budget(2026, 4, dry_run=True)
        assert not os.path.isfile(dest)

    def test_month_name_replacement_across_year(self, journal_tree, monkeypatch):
        monkeypatch.chdir(journal_tree)
        dest = create_monthly_budget(2027, 1, template=str(
            journal_tree / "budget" / "budget-2026-03.journal"
        ))
        content = open(dest).read()
        assert "January 2027" in content

    def test_creates_budget_dir_if_missing(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        tpl = tmp_path / "template.journal"
        tpl.write_text(SAMPLE_BUDGET)
        dest = create_monthly_budget(2026, 5, template=str(tpl))
        assert os.path.isfile(dest)


# ── rollover_budget ──────────────────────────────────────────────────


class TestRolloverBudget:
    def test_rollover_creates_next_month(self, journal_tree, monkeypatch):
        monkeypatch.chdir(journal_tree)
        dest = rollover_budget(budget_dir="budget")
        assert os.path.isfile(dest)
        assert "budget-2026-04.journal" in dest
        content = open(dest).read()
        assert "April 2026" in content

    def test_rollover_from_specific_file(self, journal_tree, monkeypatch):
        monkeypatch.chdir(journal_tree)
        src = str(journal_tree / "budget" / "budget-2026-03.journal")
        dest = rollover_budget(from_file=src)
        assert "budget-2026-04.journal" in dest

    def test_rollover_no_source_raises(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        with pytest.raises(BudgetError, match="No source"):
            rollover_budget(budget_dir=str(tmp_path / "empty"))

    def test_rollover_dry_run(self, journal_tree, monkeypatch):
        monkeypatch.chdir(journal_tree)
        dest = rollover_budget(budget_dir="budget", dry_run=True)
        assert not os.path.isfile(dest)

    def test_rollover_unparseable_name_raises(self, tmp_path):
        bad = tmp_path / "bad-name.journal"
        bad.write_text(SAMPLE_BUDGET)
        with pytest.raises(BudgetError, match="Cannot parse"):
            rollover_budget(from_file=str(bad))

    def test_rollover_december_wraps_year(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        bd = tmp_path / "budget"
        bd.mkdir()
        (bd / "budget-2026-12.journal").write_text(SAMPLE_BUDGET)
        dest = rollover_budget(budget_dir="budget")
        assert "budget-2027-01.journal" in dest


# ── update_main_journal_include ──────────────────────────────────────


class TestUpdateMainJournalInclude:
    def test_replace_old_include(self, journal_tree):
        jpath = str(journal_tree / "main.journal")
        result = update_main_journal_include(
            jpath,
            "budget/budget-2026-03.journal",
            "budget/budget-2026-04.journal",
        )
        assert result is True
        content = open(jpath).read()
        assert "include budget/budget-2026-04.journal" in content
        assert "budget-2026-03.journal" not in content

    def test_already_present_returns_false(self, journal_tree):
        jpath = str(journal_tree / "main.journal")
        result = update_main_journal_include(
            jpath,
            None,
            "budget/budget-2026-03.journal",
        )
        assert result is False

    def test_add_new_include_no_old(self, tmp_path):
        jpath = str(tmp_path / "main.journal")
        (tmp_path / "main.journal").write_text("include data/2026.journal\n")
        result = update_main_journal_include(
            jpath, None, "budget/budget-2026-04.journal",
        )
        assert result is True
        content = open(jpath).read()
        assert content.startswith("include budget/budget-2026-04.journal")

    def test_missing_journal_returns_false(self, tmp_path):
        result = update_main_journal_include(
            str(tmp_path / "nonexistent.journal"),
            None,
            "budget/budget-2026-04.journal",
        )
        assert result is False

    def test_dry_run_does_not_write(self, journal_tree):
        jpath = str(journal_tree / "main.journal")
        original = open(jpath).read()
        result = update_main_journal_include(
            jpath,
            "budget/budget-2026-03.journal",
            "budget/budget-2026-04.journal",
            dry_run=True,
        )
        assert result is True
        assert open(jpath).read() == original


# ── BudgetSummary ────────────────────────────────────────────────────


class TestBudgetSummary:
    def test_remaining(self):
        s = BudgetSummary("expenses:food", Decimal("400"), Decimal("250"))
        assert s.remaining == Decimal("150")

    def test_percent_used(self):
        s = BudgetSummary("expenses:food", Decimal("400"), Decimal("200"))
        assert s.percent_used == Decimal("50.0")

    def test_percent_used_zero_budget(self):
        s = BudgetSummary("expenses:food", Decimal("0"), Decimal("100"))
        assert s.percent_used == Decimal("0")

    def test_over_budget(self):
        s = BudgetSummary("expenses:food", Decimal("100"), Decimal("150"))
        assert s.percent_used == Decimal("150.0")
        assert s.remaining == Decimal("-50")


# ── _format_status ───────────────────────────────────────────────────


class TestFormatStatus:
    def test_empty_list(self):
        assert _format_status([]) == "No budget data."

    def test_normal_formatting(self):
        summaries = [
            BudgetSummary("expenses:food:grocery", Decimal("400"), Decimal("200")),
            BudgetSummary("expenses:food:dining", Decimal("150"), Decimal("100")),
        ]
        output = _format_status(summaries)
        assert "expenses:food:grocery" in output
        assert "expenses:food:dining" in output
        assert "TOTAL" in output
        assert "50.0%" in output

    def test_over_budget_exclamation(self):
        summaries = [
            BudgetSummary("expenses:food", Decimal("100"), Decimal("150")),
        ]
        output = _format_status(summaries)
        assert "!" in output

    def test_total_row(self):
        summaries = [
            BudgetSummary("expenses:a", Decimal("100"), Decimal("50")),
            BudgetSummary("expenses:b", Decimal("200"), Decimal("100")),
        ]
        output = _format_status(summaries)
        lines = output.strip().splitlines()
        total_line = lines[-1]
        assert "TOTAL" in total_line
        assert "300.00" in total_line


# ── budget_status ────────────────────────────────────────────────────


class TestBudgetStatus:
    def test_no_budget_file_raises(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "budget").mkdir()
        with pytest.raises(BudgetError, match="No budget file"):
            budget_status(budget_dir=str(tmp_path / "budget"))

    def test_empty_budget_raises(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        bd = tmp_path / "budget"
        bd.mkdir()
        (bd / "budget-2026-03.journal").write_text(";; empty\n")
        with pytest.raises(BudgetError, match="No budget entries"):
            budget_status(budget_dir=str(bd))

    @patch("hl.hl_budget.subprocess.run")
    def test_with_mocked_hledger(self, mock_run, journal_tree, monkeypatch):
        monkeypatch.chdir(journal_tree)
        mock_run.return_value = MagicMock(
            returncode=0,
            stdout=(
                '"account","balance"\n'
                '"expenses:food:grocery","$250.00"\n'
                '"expenses:food:dining","$80.00"\n'
            ),
        )
        summaries = budget_status(
            str(journal_tree / "main.journal"),
            budget_dir=str(journal_tree / "budget"),
        )
        assert len(summaries) == 4
        grocery = next(s for s in summaries if s.account == "expenses:food:grocery")
        assert grocery.actual == Decimal("250.00")
        dining = next(s for s in summaries if s.account == "expenses:food:dining")
        assert dining.actual == Decimal("80.00")

    @patch("hl.hl_budget.subprocess.run")
    def test_hledger_not_found(self, mock_run, journal_tree, monkeypatch):
        monkeypatch.chdir(journal_tree)
        mock_run.side_effect = FileNotFoundError("hledger")
        summaries = budget_status(
            str(journal_tree / "main.journal"),
            budget_dir=str(journal_tree / "budget"),
        )
        assert all(s.actual == Decimal("0") for s in summaries)

    @patch("hl.hl_budget.subprocess.run")
    def test_negative_actuals_flipped(self, mock_run, journal_tree, monkeypatch):
        monkeypatch.chdir(journal_tree)
        mock_run.return_value = MagicMock(
            returncode=0,
            stdout=(
                '"account","balance"\n'
                '"expenses:food:grocery","$-50.00"\n'
            ),
        )
        summaries = budget_status(
            str(journal_tree / "main.journal"),
            budget_dir=str(journal_tree / "budget"),
        )
        grocery = next(s for s in summaries if s.account == "expenses:food:grocery")
        assert grocery.actual == Decimal("50.00")


# ── CLI main ─────────────────────────────────────────────────────────


class TestCLI:
    def test_no_action_shows_help(self, capsys):
        rc = main([])
        assert rc == 0

    def test_new_creates_budget(self, journal_tree, monkeypatch, capsys):
        monkeypatch.chdir(journal_tree)
        rc = main(["new", "2026", "4"])
        assert rc == 0
        captured = capsys.readouterr()
        assert "[OK]" in captured.out
        assert os.path.isfile(journal_tree / "budget" / "budget-2026-04.journal")

    def test_new_invalid_month(self, journal_tree, monkeypatch, capsys):
        monkeypatch.chdir(journal_tree)
        rc = main(["new", "2026", "13"])
        assert rc == 1
        captured = capsys.readouterr()
        assert "month must be 1-12" in captured.err

    def test_new_dry_run(self, journal_tree, monkeypatch, capsys):
        monkeypatch.chdir(journal_tree)
        rc = main(["new", "2026", "4", "--dry-run"])
        assert rc == 0
        captured = capsys.readouterr()
        assert "[DRY RUN]" in captured.out
        assert not os.path.isfile(journal_tree / "budget" / "budget-2026-04.journal")

    def test_new_already_exists_error(self, journal_tree, monkeypatch, capsys):
        monkeypatch.chdir(journal_tree)
        rc = main(["new", "2026", "3"])
        assert rc == 1
        captured = capsys.readouterr()
        assert "already exists" in captured.err

    def test_rollover(self, journal_tree, monkeypatch, capsys):
        monkeypatch.chdir(journal_tree)
        rc = main(["rollover"])
        assert rc == 0
        captured = capsys.readouterr()
        assert "[OK]" in captured.out
        assert "Rolled over" in captured.out

    def test_rollover_dry_run(self, journal_tree, monkeypatch, capsys):
        monkeypatch.chdir(journal_tree)
        rc = main(["rollover", "--dry-run"])
        assert rc == 0
        captured = capsys.readouterr()
        assert "[DRY RUN]" in captured.out

    @patch("hl.hl_budget.subprocess.run")
    def test_status(self, mock_run, journal_tree, monkeypatch, capsys):
        monkeypatch.chdir(journal_tree)
        mock_run.return_value = MagicMock(
            returncode=0,
            stdout=(
                '"account","balance"\n'
                '"expenses:food:grocery","$200.00"\n'
            ),
        )
        rc = main([
            "status",
            "-f", str(journal_tree / "main.journal"),
            "--budget", str(journal_tree / "budget" / "budget-2026-03.journal"),
        ])
        assert rc == 0
        captured = capsys.readouterr()
        assert "expenses:" in captured.out

    @patch("hl.hl_budget.resolve_journal")
    def test_new_with_update_include(self, mock_resolve, journal_tree, monkeypatch, capsys):
        mock_resolve.return_value = str(journal_tree / "main.journal")
        monkeypatch.chdir(journal_tree)
        rc = main(["new", "2026", "4", "--update-include"])
        assert rc == 0
        content = open(journal_tree / "main.journal").read()
        assert "budget-2026-04.journal" in content

    @patch("hl.hl_budget.resolve_journal")
    def test_rollover_with_update_include(self, mock_resolve, journal_tree, monkeypatch, capsys):
        mock_resolve.return_value = str(journal_tree / "main.journal")
        monkeypatch.chdir(journal_tree)
        rc = main(["rollover", "--update-include"])
        assert rc == 0
        content = open(journal_tree / "main.journal").read()
        assert "budget-2026-04.journal" in content


# ── BUDGET_PATTERN regex ─────────────────────────────────────────────


class TestBudgetPattern:
    def test_matches_valid(self):
        m = BUDGET_PATTERN.match("budget-2026-03.journal")
        assert m is not None
        assert m.group(1) == "2026"
        assert m.group(2) == "03"

    def test_rejects_non_budget(self):
        assert BUDGET_PATTERN.match("forecast.journal") is None

    def test_rejects_bad_format(self):
        assert BUDGET_PATTERN.match("budget-2026-3.journal") is None
