"""Tests for hl_import -- rules selection and CLI flag handling."""

from __future__ import annotations

import os
import textwrap
from unittest import mock

import pytest
import yaml

from hl.hl_import import (
    _build_parser,
    _load_yaml_config,
    _run_pipeline_cli,
    _select_rules_interactive,
    _uses_pipeline,
    do_import,
    get_rules_file,
    list_banks,
    load_config,
    main,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def rules_dir(tmp_path):
    """Create a rules/ directory with several .rules files."""
    d = tmp_path / "rules"
    d.mkdir()
    (d / "amazon.rules").write_text("skip 1\n")
    (d / "prosperity.rules").write_text("skip 1\n")
    (d / "prosperity2.rules").write_text("skip 1\n")
    (d / "prosperity.rules.template").write_text("# template\n")
    return str(tmp_path)


@pytest.fixture
def csv_file(tmp_path):
    """Create a minimal CSV file for import testing."""
    f = tmp_path / "export.csv"
    f.write_text("Date,Description,Amount\n01/15/2026,Test,-$10.00\n")
    return str(f)


@pytest.fixture
def config(tmp_path):
    """Return a minimal config dict."""
    return {
        "DOWNLOADS_DIR": str(tmp_path),
        "LEDGER_FILE": str(tmp_path / "test.journal"),
    }


# ---------------------------------------------------------------------------
# _build_parser -- --rules flag
# ---------------------------------------------------------------------------

class TestBuildParser:
    def test_rules_flag_accepted(self):
        p = _build_parser()
        args = p.parse_args(["-r", "rules/bank.rules"])
        assert args.rules == "rules/bank.rules"

    def test_rules_long_flag(self):
        p = _build_parser()
        args = p.parse_args(["--rules", "/tmp/my.rules"])
        assert args.rules == "/tmp/my.rules"

    def test_rules_default_none(self):
        p = _build_parser()
        args = p.parse_args([])
        assert args.rules is None

    def test_rules_with_other_flags(self):
        p = _build_parser()
        args = p.parse_args(["-r", "bank.rules", "-d", "-f", "data.csv"])
        assert args.rules == "bank.rules"
        assert args.dry_run is True
        assert args.file == "data.csv"


# ---------------------------------------------------------------------------
# list_banks
# ---------------------------------------------------------------------------

class TestListBanks:
    def test_lists_rules_files(self, rules_dir):
        banks = list_banks(rules_dir)
        assert "amazon" in banks
        assert "prosperity" in banks
        assert "prosperity2" in banks

    def test_excludes_template(self, rules_dir):
        banks = list_banks(rules_dir)
        assert "prosperity.rules" not in banks
        for b in banks:
            assert "template" not in b

    def test_sorted(self, rules_dir):
        banks = list_banks(rules_dir)
        assert banks == sorted(banks)

    def test_empty_dir(self, tmp_path):
        d = tmp_path / "rules"
        d.mkdir()
        assert list_banks(str(tmp_path)) == []

    def test_no_dir(self, tmp_path):
        assert list_banks(str(tmp_path)) == []


# ---------------------------------------------------------------------------
# _select_rules_interactive
# ---------------------------------------------------------------------------

class TestSelectRulesInteractive:
    def test_returns_path_on_valid_selection(self, rules_dir):
        with mock.patch("sys.stdin") as mock_stdin, \
             mock.patch("builtins.input", return_value="1"):
            mock_stdin.isatty.return_value = True
            result = _select_rules_interactive(rules_dir)
        assert result is not None
        assert result.endswith(".rules")
        assert os.path.isfile(result)

    def test_returns_correct_index(self, rules_dir):
        banks = list_banks(rules_dir)
        with mock.patch("sys.stdin") as mock_stdin, \
             mock.patch("builtins.input", return_value="2"):
            mock_stdin.isatty.return_value = True
            result = _select_rules_interactive(rules_dir)
        assert result is not None
        assert banks[1] in os.path.basename(result)

    def test_returns_none_on_not_tty(self, rules_dir):
        with mock.patch("sys.stdin") as mock_stdin:
            mock_stdin.isatty.return_value = False
            result = _select_rules_interactive(rules_dir)
        assert result is None

    def test_returns_none_on_quit(self, rules_dir):
        with mock.patch("sys.stdin") as mock_stdin, \
             mock.patch("builtins.input", return_value="q"):
            mock_stdin.isatty.return_value = True
            result = _select_rules_interactive(rules_dir)
        assert result is None

    def test_returns_none_on_empty_input(self, rules_dir):
        with mock.patch("sys.stdin") as mock_stdin, \
             mock.patch("builtins.input", return_value=""):
            mock_stdin.isatty.return_value = True
            result = _select_rules_interactive(rules_dir)
        assert result is None

    def test_returns_none_on_invalid_text(self, rules_dir):
        with mock.patch("sys.stdin") as mock_stdin, \
             mock.patch("builtins.input", return_value="abc"):
            mock_stdin.isatty.return_value = True
            result = _select_rules_interactive(rules_dir)
        assert result is None

    def test_returns_none_on_out_of_range(self, rules_dir):
        with mock.patch("sys.stdin") as mock_stdin, \
             mock.patch("builtins.input", return_value="99"):
            mock_stdin.isatty.return_value = True
            result = _select_rules_interactive(rules_dir)
        assert result is None

    def test_returns_none_on_zero(self, rules_dir):
        with mock.patch("sys.stdin") as mock_stdin, \
             mock.patch("builtins.input", return_value="0"):
            mock_stdin.isatty.return_value = True
            result = _select_rules_interactive(rules_dir)
        assert result is None

    def test_returns_none_on_eof(self, rules_dir):
        with mock.patch("sys.stdin") as mock_stdin, \
             mock.patch("builtins.input", side_effect=EOFError):
            mock_stdin.isatty.return_value = True
            result = _select_rules_interactive(rules_dir)
        assert result is None

    def test_returns_none_on_keyboard_interrupt(self, rules_dir):
        with mock.patch("sys.stdin") as mock_stdin, \
             mock.patch("builtins.input", side_effect=KeyboardInterrupt):
            mock_stdin.isatty.return_value = True
            result = _select_rules_interactive(rules_dir)
        assert result is None

    def test_returns_none_when_no_banks(self, tmp_path):
        d = tmp_path / "rules"
        d.mkdir()
        with mock.patch("sys.stdin") as mock_stdin:
            mock_stdin.isatty.return_value = True
            result = _select_rules_interactive(str(tmp_path))
        assert result is None

    def test_prints_numbered_menu(self, rules_dir, capsys):
        with mock.patch("sys.stdin") as mock_stdin, \
             mock.patch("builtins.input", return_value="1"):
            mock_stdin.isatty.return_value = True
            _select_rules_interactive(rules_dir)
        output = capsys.readouterr().out
        assert "1)" in output
        assert "2)" in output
        assert ".rules" in output


# ---------------------------------------------------------------------------
# do_import -- rules_file parameter
# ---------------------------------------------------------------------------

class TestDoImportRulesFile:
    def test_uses_provided_rules_file(self, csv_file, config, rules_dir):
        rules_path = os.path.join(rules_dir, "rules", "amazon.rules")
        with mock.patch("hl.hl_import._find_project_root", return_value=rules_dir), \
             mock.patch("subprocess.run") as mock_run:
            mock_run.return_value = mock.Mock(returncode=0)
            with mock.patch("builtins.input", return_value="n"):
                do_import(csv_file, config, rules_file=rules_path, dry_run=True)
            call_args = mock_run.call_args[0][0]
            assert "--rules-file" in call_args
            idx = call_args.index("--rules-file")
            assert call_args[idx + 1] == rules_path

    def test_skips_auto_detect_when_rules_provided(self, csv_file, config, rules_dir):
        rules_path = os.path.join(rules_dir, "rules", "amazon.rules")
        with mock.patch("hl.hl_import._find_project_root", return_value=rules_dir), \
             mock.patch("hl.hl_import.get_rules_file") as mock_get, \
             mock.patch("subprocess.run") as mock_run:
            mock_run.return_value = mock.Mock(returncode=0)
            do_import(csv_file, config, rules_file=rules_path, dry_run=True)
            mock_get.assert_not_called()

    def test_falls_back_to_auto_detect(self, csv_file, config, rules_dir):
        rules_path = os.path.join(rules_dir, "rules", "prosperity.rules")
        with mock.patch("hl.hl_import._find_project_root", return_value=rules_dir), \
             mock.patch("hl.hl_import.get_rules_file", return_value=rules_path) as mock_get, \
             mock.patch("subprocess.run") as mock_run:
            mock_run.return_value = mock.Mock(returncode=0)
            do_import(csv_file, config, dry_run=True)
            mock_get.assert_called_once()

    def test_interactive_selection_when_no_match(self, csv_file, config, rules_dir):
        rules_path = os.path.join(rules_dir, "rules", "amazon.rules")
        with mock.patch("hl.hl_import._find_project_root", return_value=rules_dir), \
             mock.patch("hl.hl_import.get_rules_file", return_value=None), \
             mock.patch("hl.hl_import._select_rules_interactive", return_value=rules_path) as mock_sel, \
             mock.patch("subprocess.run") as mock_run:
            mock_run.return_value = mock.Mock(returncode=0)
            do_import(csv_file, config, dry_run=True)
            mock_sel.assert_called_once_with(rules_dir)

    def test_returns_1_when_no_rules_selected(self, csv_file, config, rules_dir):
        with mock.patch("hl.hl_import._find_project_root", return_value=rules_dir), \
             mock.patch("hl.hl_import.get_rules_file", return_value=None), \
             mock.patch("hl.hl_import._select_rules_interactive", return_value=None):
            ret = do_import(csv_file, config)
        assert ret == 1


# ---------------------------------------------------------------------------
# main -- --rules integration
# ---------------------------------------------------------------------------

class TestMainRules:
    def test_rules_file_not_found(self, tmp_path):
        csv_f = tmp_path / "data.csv"
        csv_f.write_text("a,b\n1,2\n")
        cfg_content = yaml.dump({
            "downloads_dir": str(tmp_path),
            "ledger_file": str(tmp_path / "test.journal"),
        })
        cfg_f = tmp_path / "import.yaml"
        cfg_f.write_text(cfg_content)
        ret = main(["-f", str(csv_f), "-r", "/nonexistent/fake.rules", "--config", str(cfg_f)])
        assert ret == 1

    def test_rules_passed_to_pipeline(self, tmp_path):
        csv_f = tmp_path / "data.csv"
        csv_f.write_text("a,b\n1,2\n")
        rules_f = tmp_path / "bank.rules"
        rules_f.write_text("skip 1\n")
        cfg_content = yaml.dump({
            "downloads_dir": str(tmp_path),
            "ledger_file": str(tmp_path / "test.journal"),
        })
        cfg_f = tmp_path / "import.yaml"
        cfg_f.write_text(cfg_content)
        with mock.patch("hl.hl_import._run_pipeline_cli", return_value=0) as mock_pipe:
            main(["--no-tui", "-f", str(csv_f), "-r", str(rules_f), "--config", str(cfg_f)])
        mock_pipe.assert_not_called()

    def test_no_rules_flag_legacy(self, tmp_path):
        csv_f = tmp_path / "data.csv"
        csv_f.write_text("a,b\n1,2\n")
        cfg_content = yaml.dump({
            "downloads_dir": str(tmp_path),
            "ledger_file": str(tmp_path / "test.journal"),
        })
        cfg_f = tmp_path / "import.yaml"
        cfg_f.write_text(cfg_content)
        with mock.patch("hl.hl_import.do_import", return_value=0) as mock_do:
            main(["--no-tui", "-f", str(csv_f), "--config", str(cfg_f)])
            _, kwargs = mock_do.call_args
            assert kwargs["rules_file"] is None


# ---------------------------------------------------------------------------
# YAML config loading
# ---------------------------------------------------------------------------


class TestLoadYamlConfig:
    def _write_yaml(self, tmp_path, data: dict) -> str:
        cfg_file = tmp_path / "import.yaml"
        cfg_file.write_text(yaml.dump(data, default_flow_style=False))
        return str(cfg_file)

    def test_basic_yaml_keys(self, tmp_path):
        path = self._write_yaml(tmp_path, {
            "downloads_dir": "import",
            "ledger_file": "main.journal",
        })
        cfg = _load_yaml_config(path)
        assert cfg["DOWNLOADS_DIR"] == "import"
        assert cfg["LEDGER_FILE"] == "main.journal"

    def test_csv_patterns_list(self, tmp_path):
        path = self._write_yaml(tmp_path, {
            "csv_patterns": ["export_*.csv", "trans_*.csv"],
        })
        cfg = _load_yaml_config(path)
        assert cfg["CSV_PATTERNS"] == "export_*.csv trans_*.csv"

    def test_bank_mappings_dict(self, tmp_path):
        path = self._write_yaml(tmp_path, {
            "bank_mappings": {"export_": "prosperity", "trans_": "chase"},
        })
        cfg = _load_yaml_config(path)
        assert "export_:prosperity" in cfg["BANK_MAPPINGS"]
        assert "trans_:chase" in cfg["BANK_MAPPINGS"]

    def test_archive_dir(self, tmp_path):
        path = self._write_yaml(tmp_path, {"archive_dir": "imported"})
        cfg = _load_yaml_config(path)
        assert cfg["ARCHIVE_DIR"] == "imported"

    def test_download_section(self, tmp_path):
        path = self._write_yaml(tmp_path, {
            "download": {
                "bank_url": "https://bank.com",
                "bank_username": "user1",
                "bank_date_format": "%Y-%m-%d",
            }
        })
        cfg = _load_yaml_config(path)
        assert cfg["BANK_URL"] == "https://bank.com"
        assert cfg["BANK_USERNAME"] == "user1"
        assert cfg["BANK_DATE_FORMAT"] == "%Y-%m-%d"

    def test_load_config_dispatches_to_yaml(self, tmp_path):
        path = self._write_yaml(tmp_path, {
            "downloads_dir": "dl",
            "ledger_file": "main.journal",
        })
        cfg = load_config(path)
        assert cfg["DOWNLOADS_DIR"] == "dl"

    def test_main_with_yaml_config(self, tmp_path):
        csv_f = tmp_path / "data.csv"
        csv_f.write_text("a,b\n1,2\n")
        path = self._write_yaml(tmp_path, {
            "downloads_dir": str(tmp_path),
            "ledger_file": str(tmp_path / "test.journal"),
        })
        with mock.patch("hl.hl_import.do_import", return_value=0) as mock_do:
            main(["--no-tui", "-f", str(csv_f), "--config", path])
            assert mock_do.called


# ---------------------------------------------------------------------------
# --list wiring (new import config)
# ---------------------------------------------------------------------------


class TestListWiring:
    """Test that --list uses the new import config when available."""

    def _write_institution_yaml(self, tmp_path):
        etc_dir = tmp_path / "etc"
        etc_dir.mkdir(exist_ok=True)
        rules_dir = tmp_path / "rules"
        rules_dir.mkdir(exist_ok=True)
        (rules_dir / "testbank.rules").write_text("# rules\n")

        cfg_data = {
            "downloads_dir": "import",
            "ledger_file": "main.journal",
            "institutions": {
                "testbank": {
                    "name": "Test Bank",
                    "export_method": "manual",
                    "rules_file": "testbank",
                    "accounts": [
                        {
                            "id": "acct-001",
                            "name": "Checking",
                            "type": "checking",
                            "ledger_account": "assets:bank:testbank:acct-001",
                            "csv_patterns": ["test_*.csv"],
                        }
                    ],
                }
            },
        }
        cfg_file = etc_dir / "import.yaml"
        cfg_file.write_text(yaml.dump(cfg_data, default_flow_style=False))
        return str(cfg_file)

    def test_list_uses_new_config(self, tmp_path, capsys):
        path = self._write_institution_yaml(tmp_path)
        rc = main(["--list", "--config", path])
        assert rc == 0
        out = capsys.readouterr().out
        assert "testbank" in out
        assert "Test Bank" in out

    def test_list_falls_back_on_error(self, tmp_path, capsys):
        rules_dir = tmp_path / "rules"
        rules_dir.mkdir()
        (rules_dir / "mybank.rules").write_text("# rules\n")
        with mock.patch("hl.hl_import.list_banks",
                         return_value=["mybank"]) as mock_lb:
            rc = main(["--list", "--config", "/nonexistent/path.yaml"])
        assert rc == 0
        out = capsys.readouterr().out
        assert "mybank" in out
        mock_lb.assert_called_once()

    def test_list_fallback_no_banks(self, tmp_path, capsys):
        with mock.patch("hl.hl_import.list_banks", return_value=[]):
            rc = main(["--list", "--config", "/nonexistent/path.yaml"])
        assert rc == 0
        out = capsys.readouterr().out
        assert "No bank profiles" in out


# ---------------------------------------------------------------------------
# preprocess_csv tests
# ---------------------------------------------------------------------------

_CSV_HEADER = "Date,Description,Check_Number,Amount,Balance,Order\n"


def _make_csv(tmp_path, rows):
    """Write a bank-style CSV with the given row strings."""
    f = tmp_path / "test.csv"
    f.write_text(_CSV_HEADER + "".join(rows))
    return f


def _make_journal(tmp_path, entries):
    """Write a minimal journal file."""
    f = tmp_path / "test.journal"
    f.write_text("\n".join(entries) + "\n")
    return f


def _make_run(tmp_path, csv_path):
    from pathlib import Path
    from hl.hl_pipeline import ImportRun
    return ImportRun(
        run_id="test-run",
        institution="testbank",
        account_id="x1234",
        csv_path=Path(csv_path),
        rules_path=None,
        journal_path=Path(tmp_path / "main.journal"),
        ledger_account="assets:bank:test:checking",
    )


class TestPreprocessCsv:

    def test_basic_parsing(self, tmp_path):
        from decimal import Decimal
        from hl.hl_import import preprocess_csv
        from hl.hl_pipeline import ReviewStatus

        csv_path = _make_csv(tmp_path, [
            '01/15/2026,Walmart BENTONVILLE AR,,"-$42.50","$1000.00",1\n',
            '01/16/2026,Payroll Direct Deposit,,"$2500.00","$3500.00",2\n',
        ])
        run = _make_run(tmp_path, csv_path)
        warnings = preprocess_csv(run)

        assert warnings == []
        assert len(run.transactions) == 2
        assert 'preprocess' in run.stages_completed

        txn0 = run.transactions[0]
        assert txn0.date == "2026-01-15"
        assert txn0.raw_description == "Walmart BENTONVILLE AR"
        assert txn0.description == "Walmart BENTONVILLE AR"
        assert txn0.amount == Decimal("-42.50")
        assert txn0.source_account == "assets:bank:test:checking"
        assert txn0.review_status == ReviewStatus.PENDING
        assert txn0.review_note == ""

        txn1 = run.transactions[1]
        assert txn1.date == "2026-01-16"
        assert txn1.amount == Decimal("2500.00")

    def test_intra_duplicate_sets_review_note(self, tmp_path):
        from hl.hl_import import preprocess_csv
        from hl.hl_pipeline import ReviewStatus

        csv_path = _make_csv(tmp_path, [
            '01/15/2026,Same Store,,"$10.00","$100.00",1\n',
            '01/15/2026,Same Store,,"$10.00","$90.00",2\n',
        ])
        run = _make_run(tmp_path, csv_path)
        warnings = preprocess_csv(run)

        assert any("intra-CSV" in w for w in warnings)
        dup_txn = run.transactions[1]
        assert "intra-csv-duplicate" in dup_txn.review_note
        assert dup_txn.review_status == ReviewStatus.PENDING

    def test_journal_overlap_sets_skipped(self, tmp_path):
        from hl.hl_import import preprocess_csv
        from hl.hl_pipeline import ReviewStatus

        csv_path = _make_csv(tmp_path, [
            '01/15/2026,Walmart BENTONVILLE AR,,"$42.50","$100.00",1\n',
            '01/16/2026,New Transaction,,"$20.00","$80.00",2\n',
        ])
        journal_path = _make_journal(tmp_path, [
            "2026-01-15 Walmart BENTONVILLE AR",
            "    assets:bank:test:checking         $-42.50",
            "    expenses:food:grocery              $42.50",
            "",
        ])
        run = _make_run(tmp_path, csv_path)
        warnings = preprocess_csv(
            run, journal_path=str(journal_path), overlap_threshold=0.85,
        )

        assert any("overlapping" in w for w in warnings)
        overlap_txn = run.transactions[0]
        assert overlap_txn.review_status == ReviewStatus.SKIPPED
        assert "journal-overlap" in overlap_txn.review_note

        new_txn = run.transactions[1]
        assert new_txn.review_status == ReviewStatus.PENDING
        assert new_txn.review_note == ""

    def test_amounts_are_decimal(self, tmp_path):
        from decimal import Decimal
        from hl.hl_import import preprocess_csv

        csv_path = _make_csv(tmp_path, [
            '01/15/2026,Test,,"$1234.56","$5000.00",1\n',
        ])
        run = _make_run(tmp_path, csv_path)
        preprocess_csv(run)

        assert isinstance(run.transactions[0].amount, Decimal)
        assert run.transactions[0].amount == Decimal("1234.56")

    def test_empty_csv(self, tmp_path):
        from hl.hl_import import preprocess_csv

        csv_path = _make_csv(tmp_path, [])
        run = _make_run(tmp_path, csv_path)
        warnings = preprocess_csv(run)

        assert any("empty" in w for w in warnings)
        assert run.transactions == []
        assert 'preprocess' in run.stages_completed

    def test_stages_completed_appended(self, tmp_path):
        from hl.hl_import import preprocess_csv

        csv_path = _make_csv(tmp_path, [
            '01/15/2026,Test,,"$10.00","$100.00",1\n',
        ])
        run = _make_run(tmp_path, csv_path)
        run.stages_completed.append('acquire')
        preprocess_csv(run)

        assert run.stages_completed == ['acquire', 'preprocess']

    def test_raw_is_ordered_dict(self, tmp_path):
        from collections import OrderedDict
        from hl.hl_import import preprocess_csv

        csv_path = _make_csv(tmp_path, [
            '01/15/2026,Test,,"$10.00","$100.00",1\n',
        ])
        run = _make_run(tmp_path, csv_path)
        preprocess_csv(run)

        assert isinstance(run.transactions[0].raw, OrderedDict)

    def test_missing_csv_raises_oserror(self, tmp_path):
        from pathlib import Path
        from hl.hl_import import preprocess_csv

        run = _make_run(tmp_path, tmp_path / "nonexistent.csv")
        with pytest.raises(OSError, match="Failed to read CSV"):
            preprocess_csv(run)

    def test_dates_are_iso_format(self, tmp_path):
        from hl.hl_import import preprocess_csv

        csv_path = _make_csv(tmp_path, [
            '03/25/2026,Store,,"$5.00","$100.00",1\n',
        ])
        run = _make_run(tmp_path, csv_path)
        preprocess_csv(run)

        assert run.transactions[0].date == "2026-03-25"

    def test_row_numbers_from_csv(self, tmp_path):
        from hl.hl_import import preprocess_csv

        csv_path = _make_csv(tmp_path, [
            '01/01/2026,First,,"$1.00","$100.00",1\n',
            '01/02/2026,Second,,"$2.00","$99.00",2\n',
            '01/03/2026,Third,,"$3.00","$96.00",3\n',
        ])
        run = _make_run(tmp_path, csv_path)
        preprocess_csv(run)

        assert run.transactions[0].row_number == 2
        assert run.transactions[1].row_number == 3
        assert run.transactions[2].row_number == 4


# ---------------------------------------------------------------------------
# Pipeline CLI wiring tests
# ---------------------------------------------------------------------------

class TestUsesPipeline:
    """Test _uses_pipeline() flag detection."""

    def test_no_flags(self):
        p = _build_parser()
        args = p.parse_args([])
        assert _uses_pipeline(args)

    def test_no_tui_flag(self):
        p = _build_parser()
        args = p.parse_args(["--no-tui"])
        assert not _uses_pipeline(args)

    def test_resume_flag(self):
        p = _build_parser()
        args = p.parse_args(["--resume", "state.csv"])
        assert _uses_pipeline(args)

    def test_yes_flag(self):
        p = _build_parser()
        args = p.parse_args(["--yes"])
        assert _uses_pipeline(args)

    def test_no_llm_flag(self):
        p = _build_parser()
        args = p.parse_args(["--no-llm"])
        assert _uses_pipeline(args)

    def test_bank_flag(self):
        p = _build_parser()
        args = p.parse_args(["--bank", "prosperity"])
        assert _uses_pipeline(args)

    def test_save_state_flag(self):
        p = _build_parser()
        args = p.parse_args(["--save-state", "/tmp/s.csv"])
        assert _uses_pipeline(args)

    def test_legacy_flags_only(self):
        p = _build_parser()
        args = p.parse_args(["-f", "test.csv", "--dry-run", "-v"])
        assert _uses_pipeline(args)

    def test_no_tui_skips_pipeline(self):
        p = _build_parser()
        args = p.parse_args(["--no-tui", "-f", "test.csv"])
        assert not _uses_pipeline(args)


class TestBuildParserPipelineFlags:
    """Verify new pipeline flags are registered correctly."""

    def test_threshold_default(self):
        p = _build_parser()
        args = p.parse_args([])
        assert args.threshold == 0.85

    def test_threshold_override(self):
        p = _build_parser()
        args = p.parse_args(["--threshold", "0.95"])
        assert args.threshold == 0.95

    def test_no_learn_default(self):
        p = _build_parser()
        args = p.parse_args([])
        assert not args.no_learn

    def test_bank_flag_stored(self):
        p = _build_parser()
        args = p.parse_args(["--bank", "testbank"])
        assert args.bank == "testbank"


class TestMainPipelineDispatch:
    """Verify main() dispatches to pipeline when flags are set."""

    def test_auto_dispatches_to_pipeline(self, tmp_path):
        with mock.patch("hl.hl_import._run_pipeline_cli", return_value=0) as m:
            rc = main(["--auto", "-f", str(tmp_path / "t.csv")])
        assert rc == 0
        m.assert_called_once()

    def test_resume_dispatches_to_pipeline(self, tmp_path):
        with mock.patch("hl.hl_import._run_pipeline_cli", return_value=0) as m:
            rc = main(["--resume", str(tmp_path / "state.csv")])
        assert rc == 0
        m.assert_called_once()

    def test_no_tui_dispatches_legacy(self, tmp_path):
        cfg_path = tmp_path / "etc"
        cfg_path.mkdir()
        dl_dir = tmp_path / "import"
        dl_dir.mkdir()
        csv_file = dl_dir / "export_test.csv"
        csv_file.write_text("Date,Description,Check,Amount,Balance,Order\n")
        yaml_cfg = {
            "downloads_dir": str(dl_dir),
            "ledger_file": "main.journal",
        }
        (cfg_path / "import.yaml").write_text(yaml.dump(yaml_cfg))

        with mock.patch("hl.hl_import._run_pipeline_cli") as m_pipe, \
             mock.patch("hl.hl_import.do_import", return_value=0) as m_legacy:
            rc = main(["--no-tui", "--config", str(cfg_path / "import.yaml"),
                        "-f", str(csv_file), "--dry-run"])
        assert rc == 0
        m_pipe.assert_not_called()
        m_legacy.assert_called_once()


class TestRunPipelineCli:
    """Test _run_pipeline_cli() builds PipelineConfig correctly."""

    def _make_config_dir(self, tmp_path):
        etc = tmp_path / "etc"
        etc.mkdir()
        rules_dir = tmp_path / "rules"
        rules_dir.mkdir()
        (rules_dir / "testbank.rules").write_text("skip 1\n")
        dl = tmp_path / "import"
        dl.mkdir()
        csv = dl / "export_test.csv"
        csv.write_text("Date,Description,Check,Amount,Balance,Order\n")

        cfg = {
            "downloads_dir": str(dl),
            "ledger_file": "main.journal",
            "archive_dir": "imported",
            "state_dir": "cache/import-state",
            "pipeline": {
                "auto_approve_threshold": 0.85,
                "llm_enabled": True,
                "auto_learn": True,
            },
            "institutions": {
                "testbank": {
                    "name": "Test Bank",
                    "rules_file": "testbank",
                    "accounts": [{
                        "id": "acct-001",
                        "ledger_account": "assets:bank:test:acct-001",
                        "csv_patterns": ["export_*.csv"],
                    }],
                },
            },
        }
        (etc / "import.yaml").write_text(yaml.dump(cfg))
        return etc / "import.yaml", csv

    def test_auto_builds_config(self, tmp_path):
        cfg_path, csv_file = self._make_config_dir(tmp_path)
        p = _build_parser()
        args = p.parse_args([
            "--auto", "-f", str(csv_file),
            "--config", str(cfg_path), "--dry-run",
        ])
        args.verbose = False

        with mock.patch("hl.hl_import_pipeline.run_pipeline", return_value=0) as m:
            rc = _run_pipeline_cli(args)

        assert rc == 0
        pcfg = m.call_args[0][0]
        assert pcfg.csv_path == str(csv_file)
        assert "testbank.rules" in pcfg.rules_path
        assert pcfg.ledger_account == "assets:bank:test:acct-001"
        assert pcfg.institution == "testbank"
        assert pcfg.account_id == "acct-001"
        assert pcfg.auto_approve is True
        assert pcfg.dry_run is True

    def test_no_tui_pipeline(self, tmp_path):
        cfg_path, csv_file = self._make_config_dir(tmp_path)
        p = _build_parser()
        args = p.parse_args([
            "-f", str(csv_file),
            "--config", str(cfg_path),
        ])
        args.verbose = False

        with mock.patch("hl.hl_import_pipeline.run_pipeline", return_value=0) as m:
            rc = _run_pipeline_cli(args)

        assert rc == 0
        pcfg = m.call_args[0][0]
        assert pcfg.review_only is False
        assert pcfg.auto_approve is False

    def test_no_llm_flag(self, tmp_path):
        cfg_path, csv_file = self._make_config_dir(tmp_path)
        p = _build_parser()
        args = p.parse_args([
            "--auto", "--no-llm", "-f", str(csv_file),
            "--config", str(cfg_path),
        ])
        args.verbose = False

        with mock.patch("hl.hl_import_pipeline.run_pipeline", return_value=0) as m:
            rc = _run_pipeline_cli(args)

        pcfg = m.call_args[0][0]
        assert pcfg.use_llm is False

    def test_resume_calls_resume_pipeline(self, tmp_path):
        state_csv = str(tmp_path / "state.csv")
        p = _build_parser()
        args = p.parse_args(["--resume", state_csv, "--yes", "--dry-run"])
        args.verbose = False

        with mock.patch("hl.hl_import_pipeline.resume_pipeline", return_value=0) as m:
            rc = _run_pipeline_cli(args)

        assert rc == 0
        m.assert_called_once()
        assert m.call_args[0][0] == state_csv
        pcfg = m.call_args[0][1]
        assert pcfg.auto_approve is True
        assert pcfg.dry_run is True

    def test_bank_flag_resolves(self, tmp_path):
        cfg_path, csv_file = self._make_config_dir(tmp_path)
        p = _build_parser()
        args = p.parse_args([
            "--auto", "--bank", "testbank",
            "-f", str(csv_file), "--config", str(cfg_path),
        ])
        args.verbose = False

        with mock.patch("hl.hl_import_pipeline.run_pipeline", return_value=0) as m:
            rc = _run_pipeline_cli(args)

        pcfg = m.call_args[0][0]
        assert pcfg.institution == "testbank"

    def test_bad_config_returns_1(self, tmp_path):
        p = _build_parser()
        args = p.parse_args([
            "--auto", "--config", str(tmp_path / "nope.yaml"),
        ])
        args.verbose = False

        rc = _run_pipeline_cli(args)
        assert rc == 1

    def test_no_csv_found_returns_1(self, tmp_path):
        etc = tmp_path / "etc"
        etc.mkdir()
        empty_dl = tmp_path / "import"
        empty_dl.mkdir()
        cfg = {
            "downloads_dir": str(empty_dl),
            "ledger_file": "main.journal",
            "institutions": {
                "bank": {
                    "accounts": [{"id": "x", "csv_patterns": ["nope_*.csv"]}],
                },
            },
        }
        (etc / "import.yaml").write_text(yaml.dump(cfg))

        p = _build_parser()
        args = p.parse_args(["--auto", "--config", str(etc / "import.yaml")])
        args.verbose = False

        rc = _run_pipeline_cli(args)
        assert rc == 1

    def test_threshold_override_from_cli(self, tmp_path):
        cfg_path, csv_file = self._make_config_dir(tmp_path)
        p = _build_parser()
        args = p.parse_args([
            "--auto", "--threshold", "0.95",
            "-f", str(csv_file), "--config", str(cfg_path),
        ])
        args.verbose = False

        with mock.patch("hl.hl_import_pipeline.run_pipeline", return_value=0) as m:
            _run_pipeline_cli(args)

        pcfg = m.call_args[0][0]
        assert pcfg.threshold == 0.95
