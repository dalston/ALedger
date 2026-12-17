"""test_quickwins — forecast report, budget rollover, recategorize.

Headless, synthetic data only, tmp $ALEDGER_DATA per test. The three
commands are exercised through their own main(argv) entry points
(coordinator wires them into cli.py separately).
"""
from __future__ import annotations

import hashlib
import io
import json
import sys

from aledger.budget_cmd import main as budget_main
from aledger.cli_helpers import bold as _bold
from aledger.forecast_cmd import main as forecast_main
from aledger.journal import parse_file
from aledger.recategorize_cmd import main as recategorize_main

ORG = ["--organization", "org-1"]

JOURNAL = """2026-01-05 Grocery
    assets:bank:checking  $-500.00
    expenses:food:grocery  $500.00

2026-01-06 COFFEE HOUSE
    assets:bank:checking  $-10.00
    expenses:food:coffee  $10.00

2026-02-05 Grocery
    assets:bank:checking  $-600.00
    expenses:food:grocery  $600.00

2026-02-06 COFFEE HOUSE
    assets:bank:checking  $-10.00
    expenses:food:coffee  $10.00

2026-02-10 Train
    assets:cash:ils  ₪-90.00
    expenses:travel  ₪90.00

2026-03-05 Grocery
    assets:bank:checking  $-700.00
    expenses:food:grocery  $700.00

2026-03-10 Train
    assets:cash:ils  ₪-60.00
    expenses:travel  ₪60.00

2026-03-11 WALMART SUPERCENTER #4521
    assets:bank:checking  $-120.00
    expenses:uncategorized  $120.00

2026-03-12 MYSTERY SHOP
    assets:bank:checking  $-10.00
    expenses:uncategorized  $10.00

2026-03-13 ACME PHARMACY
    assets:bank:checking  $-30.00
    expenses:uncategorized  $30.00

2026-03-14 COFFEE HOUSE #99
    assets:bank:checking  $-12.00
    expenses:uncategorized  $12.00

2026-03-15 NETFLIX
    assets:bank:checking  $-15.00
    expenses:shopping:online  $15.00

2026-03-16 ACME PHARMACY
    assets:bank:checking  $-40.00
    expenses:shopping:online  $40.00
"""

RULES = """fields date,description,amount
date-format %m/%d/%Y

if ACME
 account2 expenses:health

account2 expenses:uncategorized
"""

BUDGET = """~ monthly
    expenses:food:grocery  $800.00
    expenses:housing:mortgage  $2000.00
    assets:bank:checking  $-2800.00
"""


def _seed(tmp_path, monkeypatch):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    org = tmp_path / "organizations" / "org-1"
    for sub in ("journal", "rules", "config"):
        (org / sub).mkdir(parents=True)
    (org / "journal" / "main.journal").write_text(JOURNAL)
    (org / "journal" / "budget-monthly.journal").write_text(BUDGET)
    (org / "rules" / "main.rules").write_text(RULES)
    return org


# --- forecast ---------------------------------------------------------

def test_forecast_human_table(tmp_path, monkeypatch, capsys):
    _seed(tmp_path, monkeypatch)
    assert forecast_main(["--months", "3", "--today", "2026-04-15"]
                         + ORG) == 0
    out = capsys.readouterr().out
    assert "expenses:food:grocery" in out and "600.00" in out
    assert "\033[" not in out  # no colour when not a TTY


def test_forecast_json_per_commodity(tmp_path, monkeypatch, capsys):
    _seed(tmp_path, monkeypatch)
    assert forecast_main(["--months", "3", "--today", "2026-04-15",
                          "--json"] + ORG) == 0
    data = json.loads(capsys.readouterr().out)
    rows = {(r["account"], r["commodity"]): r for r in data["rows"]}
    grocery = rows[("expenses:food:grocery", "USD")]
    assert grocery["amount"] == "600.00"  # Decimal string, (5+6+7)/3
    assert grocery["months_present"] == 3
    travel = rows[("expenses:travel", "ILS")]
    assert travel["amount"] == "75.00"  # (90+60)/2 present months
    assert travel["months_present"] == 2
    # Totals per commodity only, never summed across commodities.
    assert data["totals_by_commodity"]["ILS"] == "75.00"
    assert set(data["totals_by_commodity"]) == {"USD", "ILS"}


def test_forecast_bad_months_and_missing_journal(tmp_path, monkeypatch):
    _seed(tmp_path, monkeypatch)
    assert forecast_main(["--months", "0"] + ORG) != 0
    assert forecast_main(["--organization", "nope"]) != 0


def test_colour_only_tty_and_no_color(monkeypatch):
    class FakeTTY(io.StringIO):
        def isatty(self):
            return True
    monkeypatch.setattr(sys, "stdout", FakeTTY())
    monkeypatch.delenv("NO_COLOR", raising=False)
    assert "\033[1m" in _bold("x")
    monkeypatch.setenv("NO_COLOR", "1")
    assert _bold("x") == "x"


# --- budget rollover ----------------------------------------------------

def test_rollover_creates_new_month_and_show_prefers_it(
        tmp_path, monkeypatch, capsys):
    org = _seed(tmp_path, monkeypatch)
    assert budget_main(["rollover", "--from", "2026-03",
                        "--to", "2026-04", "--json"] + ORG) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["entries"] == 3 and data["overwritten"] is False
    target = org / "journal" / "budget-2026-04.journal"
    assert "expenses:food:grocery" in target.read_text()
    assert "$800.00" in target.read_text()
    # Change the recurring budget; show for 2026-04 must still use
    # the rolled-over month file, not budget-monthly.journal.
    (org / "journal" / "budget-monthly.journal").write_text(
        BUDGET.replace("$800.00", "$111.00")
              .replace("$-2800.00", "$-2111.00"))
    assert budget_main(["show", "--month", "2026-04"] + ORG) == 0
    out = capsys.readouterr().out
    assert "800.00" in out and "111.00" not in out


def test_rollover_refuses_overwrite_without_yes(
        tmp_path, monkeypatch, capsys):
    org = _seed(tmp_path, monkeypatch)
    args = ["rollover", "--from", "2026-03", "--to", "2026-04"] + ORG
    assert budget_main(args) == 0
    capsys.readouterr()
    target = org / "journal" / "budget-2026-04.journal"
    target.write_text(target.read_text().replace("$800.00", "$900.00"))
    assert budget_main(args) != 0  # exists, no --yes
    assert "$900.00" in target.read_text()  # untouched
    assert budget_main(args + ["--dry-run", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["overwritten"] is True
    assert "$900.00" in target.read_text()  # dry-run wrote nothing
    assert budget_main(args + ["--yes"]) == 0
    assert "$800.00" in target.read_text()
    backups = list((org / "journal").glob("budget-2026-04.journal.bak-*"))
    assert len(backups) == 1 and "$900.00" in backups[0].read_text()


def test_rollover_from_month_file_and_bad_input(
        tmp_path, monkeypatch, capsys):
    org = _seed(tmp_path, monkeypatch)
    # Chain: 2026-04 file becomes the source for 2026-05.
    assert budget_main(["rollover", "--from", "2026-03",
                        "--to", "2026-04"] + ORG) == 0
    capsys.readouterr()
    assert budget_main(["rollover", "--from", "2026-04",
                        "--to", "2026-05", "--json"] + ORG) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["source"].endswith("budget-2026-04.journal")
    assert budget_main(["rollover", "--from", "2026-13",
                        "--to", "2026-05"] + ORG) != 0
    assert budget_main(["rollover", "--from", "2026-05",
                        "--to", "2026-05"] + ORG) != 0
    (org / "journal" / "budget-monthly.journal").unlink()
    assert budget_main(["rollover", "--from", "2025-01",
                        "--to", "2025-02"] + ORG) != 0


# --- recategorize -------------------------------------------------------

def test_recategorize_dry_run_by_default(tmp_path, monkeypatch, capsys):
    org = _seed(tmp_path, monkeypatch)
    journal = org / "journal" / "main.journal"
    assert recategorize_main(["--json"] + ORG) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["dry_run"] is True and data["changed"] == 3
    assert data["by_source"] == {"keyword": 1, "learned": 1,
                                 "rules": 1}
    assert journal.read_text() == JOURNAL  # nothing written
    assert not (org / "config" / "corrections.jsonl").exists()
    # No descriptions or amounts anywhere in the report.
    blob = json.dumps(data)
    assert "WALMART" not in blob and "120" not in blob


def test_recategorize_yes_applies_and_tracks_corrections(
        tmp_path, monkeypatch, capsys):
    org = _seed(tmp_path, monkeypatch)
    assert recategorize_main(["--yes"] + ORG) == 0
    out = capsys.readouterr().out
    assert "WALMART" not in out and "backup:" in out
    journal = org / "journal" / "main.journal"
    txns = parse_file(journal)  # re-parses balanced
    accounts = [p.account for t in txns for p in t.postings]
    assert "expenses:food:grocery" in accounts
    assert "expenses:health" in accounts
    assert accounts.count("expenses:uncategorized") == 1  # MYSTERY
    assert list((org / "journal").glob("main.journal.bak-*"))
    history = (org / "config" / "corrections.jsonl").read_text()
    assert "WALMART" not in history and "120" not in history
    records = [json.loads(line) for line in history.splitlines()]
    assert len(records) == 3
    for record in records:
        assert set(record) == {"ts", "date", "old_account",
                               "new_account", "source", "confidence",
                               "description_sha256"}
        assert record["old_account"] == "expenses:uncategorized"
        assert len(record["description_sha256"]) == 64
    digest = hashlib.sha256(
        b"WALMART SUPERCENTER #4521").hexdigest()
    assert digest in {r["description_sha256"] for r in records}
    # Idempotent: a second run changes nothing.
    assert recategorize_main(["--yes", "--json"] + ORG) == 0
    assert json.loads(capsys.readouterr().out)["changed"] == 0
    assert len((org / "config" / "corrections.jsonl")
               .read_text().splitlines()) == 3


def test_recategorize_all_needs_rules_or_learned(
        tmp_path, monkeypatch, capsys):
    _seed(tmp_path, monkeypatch)
    assert recategorize_main(["--all", "--json"] + ORG) == 0
    data = json.loads(capsys.readouterr().out)
    # 3 uncategorized fixes + ACME shopping->health (rules). NETFLIX
    # stays: a keyword guess never overwrites a real category.
    assert data["changed"] == 4
    moves = {(c["old_account"], c["new_account"])
             for c in data["changes"]}
    assert ("expenses:shopping:online", "expenses:health") in moves
    assert not any(new == "expenses:subscriptions:streaming"
                   for _old, new in moves)


def test_recategorize_learn_and_conflict(tmp_path, monkeypatch, capsys):
    org = _seed(tmp_path, monkeypatch)
    assert recategorize_main(["--dry-run", "--yes"] + ORG) != 0
    assert recategorize_main(["--yes", "--learn", "--json"] + ORG) == 0
    data = json.loads(capsys.readouterr().out)
    # WALMART + COFFEE HOUSE learned; ACME already has a rule.
    assert data["learned_rules_saved"] == 2
    learned = (org / "rules" / "learned.rules").read_text()
    assert "account2 expenses:food:grocery" in learned
    assert "account2 expenses:food:coffee" in learned
