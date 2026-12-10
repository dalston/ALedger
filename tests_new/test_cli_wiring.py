"""test_cli_wiring — top-level `aledger` dispatch integration.

Covers the coordinator wiring: init/status/quickstart/import
(--write/--learn-rules)/budget/rules/doctor/check, all against a
tmp $ALEDGER_DATA with synthetic data-example/ only. No network,
no TTY (stdin is not a TTY under pytest, so no interactive prompts).
"""
from __future__ import annotations

import shutil
from pathlib import Path

from aledger.cli import main as cli_main
from aledger.journal import parse_file

REPO = Path(__file__).resolve().parents[1]
EXAMPLE_CSV = REPO / "data-example" / "prosperity-2026-01.csv"


def test_init_status_check_via_cli(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    assert cli_main(["check"]) == 1
    err = capsys.readouterr().err
    assert "aledger init --example" in err
    assert cli_main(["init", "--example"]) == 0
    assert cli_main(["check"]) == 0
    out = capsys.readouterr().out
    assert "164 transactions" in out
    assert cli_main(["status"]) == 0


def test_doctor_via_cli(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    assert cli_main(["doctor"]) == 0
    out = capsys.readouterr().out
    assert "rules" in out
    assert "hledger" in out
    assert "ollama" in out


def test_quickstart_and_import_write_via_cli(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    csv = tmp_path / "prosperity-2026-01.csv"
    shutil.copy(EXAMPLE_CSV, csv)
    assert cli_main(["quickstart", str(csv), "--yes"]) == 0
    # Preview only: journal still empty.
    assert parse_file(tmp_path / "organizations" / "organization-1"
                      / "journal" / "main.journal") == []
    assert cli_main(["import", str(csv), "--write"]) == 0
    assert len(parse_file(tmp_path / "organizations" / "organization-1"
                         / "journal" / "main.journal")) == 25
    assert not csv.exists()  # archived to imported/
    assert list((tmp_path / "organizations" / "organization-1"
                 / "imported").glob("*.csv"))


def test_import_preview_and_learn_rules_via_cli(tmp_path, monkeypatch,
                                                capsys):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    assert cli_main(["init", "--example"]) == 0
    csv = tmp_path / "feb.csv"
    shutil.copy(REPO / "data-example" / "prosperity-2026-02.csv", csv)
    # Preview: nothing written.
    assert cli_main(["import", str(csv)]) == 0
    assert len(parse_file(tmp_path / "organizations" / "organization-1"
                         / "journal" / "main.journal")) == 164
    # --learn-rules on the Feb file alone learns nothing new: only 3
    # rows are not duplicates, so no merchant is seen 2+ times.
    assert cli_main(["import", str(csv), "--write"]) == 0
    learned = (tmp_path / "organizations" / "organization-1" / "rules"
               / "learned.rules")
    assert not learned.is_file()
    # On a fresh organization the Jan file has repeated merchants, so
    # --learn-rules writes learned.rules.
    assert cli_main(["init", "--empty", "--organization", "organization-2"]) == 0
    jan = tmp_path / "jan.csv"
    shutil.copy(EXAMPLE_CSV, jan)
    assert cli_main(["import", str(jan), "--organization", "organization-2",
                     "--write", "--learn-rules"]) == 0
    learned2 = (tmp_path / "organizations" / "organization-2" / "rules"
                / "learned.rules")
    assert learned2.is_file()
    assert "if " in learned2.read_text()
    out = capsys.readouterr().out
    assert "learned rules written" in out


def test_budget_and_rules_via_cli(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    assert cli_main(["init", "--example"]) == 0
    assert cli_main(["budget", "init", "--from", "2026-01",
                     "--to", "2026-06", "--period", "auto"]) == 0
    out = capsys.readouterr().out
    assert "~ monthly" in out
    assert cli_main(["budget", "show", "--month", "2026-06"]) == 0
    out = capsys.readouterr().out
    assert "Budget vs actual" in out
    assert "grocery" in out
    assert cli_main(["rules", "list"]) == 0
    out = capsys.readouterr().out
    assert "prosperity.rules" in out
    assert cli_main(["rules", "generate", "--from-journal"]) == 0
    out = capsys.readouterr().out
    assert "if " in out
