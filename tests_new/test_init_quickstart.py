"""test_init_quickstart — init / status / quickstart slice.

Fixtures: tmp_path + ALEDGER_DATA under tmp; synthetic data-example/
only; no network, no TTY (stdin stubbed where needed).
"""
from __future__ import annotations

import io
import sys
from pathlib import Path

import pytest

from aledger.budget import parse_budget
from aledger.initcmd import (detect_missing, init_household, main as
                             init_main, status)
from aledger.journal import parse_file
from aledger.quickstart import main as qs_main, quickstart
from aledger.rules import parse_rules

REPO = Path(__file__).resolve().parents[1]
EXAMPLE_CSV = REPO / "data-example" / "prosperity-2026-01.csv"
HOUSEHOLD = "household-1"


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    return tmp_path


class _TtyStdin(io.StringIO):
    def isatty(self):  # noqa: D102 - stub
        return True


def test_init_example_seeds(root):
    result = init_household(root, HOUSEHOLD, example=True)
    assert result["ok"] is True
    assert result["mode"] == "example"
    assert len(parse_file(result["journal"])) == 164
    assert (root / "households" / HOUSEHOLD / "rules"
            / "prosperity.rules").is_file()
    assert (root / "households" / HOUSEHOLD / "journal"
            / "budget-2026.journal").is_file()
    csvs = sorted((root / "households" / HOUSEHOLD / "import").glob("*.csv"))
    assert len(csvs) == 6
    assert detect_missing(root, HOUSEHOLD) == []


def test_init_example_idempotent_safe(root):
    first = init_household(root, HOUSEHOLD, example=True)
    assert first["ok"] is True
    second = init_household(root, HOUSEHOLD, example=True)
    assert second["ok"] is False
    assert second["path"] == first["journal"]
    assert "already exists" in second["error"]
    # Journal untouched by the refused second run.
    assert len(parse_file(first["journal"])) == 164
    forced = init_household(root, HOUSEHOLD, example=True, force=True)
    assert forced["ok"] is True
    assert len(parse_file(forced["journal"])) == 164


def test_init_empty_creates_valid_templates(root):
    result = init_household(root, HOUSEHOLD, empty=True)
    assert result["ok"] is True
    assert parse_file(result["journal"]) == []
    rules = parse_rules((root / "households" / HOUSEHOLD / "rules"
                         / "prosperity.rules").read_text())
    assert rules.default_account == "expenses:uncategorized"
    budget = parse_budget((root / "households" / HOUSEHOLD / "journal"
                           / "budget.journal").read_text())
    assert len(budget) == 3
    assert detect_missing(root, HOUSEHOLD) == []


def test_init_requires_mode(root):
    result = init_household(root, HOUSEHOLD)
    assert result["ok"] is False
    assert "example" in result["error"] and "empty" in result["error"]


def test_init_rejects_bad_household_id(root):
    result = init_household(root, "../escape", empty=True)
    assert result["ok"] is False
    assert not (root / "households" / "escape").exists()


def test_status_reports_missing_journal_and_hint(root, capsys):
    result = status(root, HOUSEHOLD)
    assert result["journal_exists"] is False
    assert result["transactions"] is None
    out = capsys.readouterr().out
    assert "No journal found" in out
    assert "aledger init --example" in out
    assert "aledger quickstart FILE.csv" in out


def test_status_reports_txn_count(root, capsys):
    init_household(root, HOUSEHOLD, example=True)
    result = status(root, HOUSEHOLD)
    assert result["transactions"] == 164
    assert "164 transactions" in capsys.readouterr().out


def test_quickstart_yes_creates_layout_and_previews(root, capsys):
    result = quickstart(EXAMPLE_CSV, root, HOUSEHOLD, yes=True)
    assert result["ok"] is True
    assert result["created"] is True
    assert result["rows"] == 25
    assert len(result["preview"]) == 25
    assert parse_file(result["journal"]) == []  # preview only, no write
    out = capsys.readouterr().out
    assert "preview only" in out
    assert "next steps" in out


def test_quickstart_no_yes_noninteractive_creates_nothing(root, monkeypatch):
    monkeypatch.setattr(sys, "stdin", io.StringIO())  # isatty() False
    result = quickstart(EXAMPLE_CSV, root, HOUSEHOLD, yes=False)
    assert result["ok"] is False
    assert result["created"] is False
    assert not (root / "households").exists()


def test_quickstart_prompt_yes_on_tty(root, monkeypatch):
    monkeypatch.setattr(sys, "stdin", _TtyStdin())
    monkeypatch.setattr("builtins.input", lambda prompt="": "y")
    result = quickstart(EXAMPLE_CSV, root, HOUSEHOLD, yes=False)
    assert result["ok"] is True
    assert result["created"] is True


def test_quickstart_prompt_no_on_tty_creates_nothing(root, monkeypatch):
    monkeypatch.setattr(sys, "stdin", _TtyStdin())
    monkeypatch.setattr("builtins.input", lambda prompt="": "n")
    result = quickstart(EXAMPLE_CSV, root, HOUSEHOLD, yes=False)
    assert result["ok"] is False
    assert not (root / "households").exists()


def test_quickstart_missing_csv(root):
    result = quickstart(root / "nope.csv", root, HOUSEHOLD, yes=True)
    assert result["ok"] is False
    assert not (root / "households").exists()


def test_quickstart_learn_rules_and_budget(root, capsys):
    result = quickstart(EXAMPLE_CSV, root, HOUSEHOLD, yes=True,
                        learn_rules=True)
    assert result["ok"] is True
    # --learn-rules writes the learned rules file (explicit permission).
    assert result["learned_rules"] is not None
    learned = root / "households" / HOUSEHOLD / "rules" / "learned.rules"
    assert learned.is_file()
    assert "if WALMART" in learned.read_text() or "if " in learned.read_text()
    # A starter budget is generated from the imported range.
    assert result["budget"] is not None
    assert "~ weekly" in result["budget"] or "~ monthly" in result["budget"]
    assert "TODO" not in capsys.readouterr().out


def test_init_main_cli(root):
    assert init_main(["init", "--example"]) == 0
    assert init_main(["init", "--example"]) == 1  # exists, no --force
    assert init_main(["init", "--example", "--force"]) == 0


def test_quickstart_main_cli(root):
    assert qs_main(["quickstart", str(EXAMPLE_CSV), "--yes"]) == 0
    assert qs_main(["quickstart", str(EXAMPLE_CSV)]) == 0  # journal exists
