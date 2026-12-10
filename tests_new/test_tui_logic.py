"""test_tui_logic — TTY-free TUI logic: tree, rename/merge, queue,
calendar. Headless only; no curses, no network. Example data is
synthetic (data-example/, 164 txns)."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from aledger.cli import main as cli_main
from aledger.core.errors import AledgerError
from aledger.journal import parse_file
from aledger.tui import logic, queue
from aledger.tui.calendar import day_totals, day_transactions, month_grid

ORG = "organization-1"


@pytest.fixture()
def org(tmp_path, monkeypatch):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    assert cli_main(["init", "--example"]) == 0
    return tmp_path


def _journal_path(tmp_path) -> Path:
    return tmp_path / "organizations" / ORG / "journal" / "main.journal"


def test_tree_balances_per_commodity(org):
    _, _, txns = logic.load_journal(ORG)
    assert len(txns) == 164
    root = logic.build_tree(txns)
    checking = root.children["assets"].children["bank"] \
        .children["checking"]
    assert checking.balances == {"USD": Decimal("16831.50")}
    ils = root.children["assets"].children["cash"].children["ils"]
    assert ils.balances == {"ILS": Decimal("570")}
    btc = root.children["assets"].children["crypto"].children["btc"]
    # BTC holdings plus the USD cost of costed BTC postings (@ cost
    # is the effective value for balancing — two commodities, kept
    # separate, never summed).
    assert btc.balances == {"BTC": Decimal("0.02000000"),
                            "USD": Decimal("700.00")}
    names = [n.name for n, _ in logic.flatten_tree(root)]
    assert "expenses:food:grocery" in names
    assert "income:salary" in names


def test_format_balances_never_sums_commodities():
    assert logic.format_balances(
        {"USD": Decimal("10"), "ILS": Decimal("20")}) == "₪20.00 · $10.00"


def test_rename_rewrites_journal_and_rules(org, tmp_path):
    path = _journal_path(tmp_path)
    before = path.read_text()
    assert "P 2026-01-01 ILS $0.27" in before  # directives must survive
    result = logic.rename_account(
        ORG, "expenses:food:grocery", "expenses:food:groceries")
    assert result["postings"] == 18
    assert result["rules_changed"] == 1
    assert Path(result["backup"]).is_file()
    after = path.read_text()
    assert "expenses:food:grocery " not in after
    assert "expenses:food:groceries" in after
    assert "P 2026-01-01 ILS $0.27" in after
    assert len(parse_file(path)) == 164  # re-parse: still balanced
    rules = (tmp_path / "organizations" / ORG
             / "rules" / "prosperity.rules").read_text()
    assert "expenses:food:groceries" in rules


def test_rename_missing_and_invalid(org):
    with pytest.raises(AledgerError) as exc:
        logic.rename_account(ORG, "expenses:nope", "expenses:other")
    assert "not-found" in str(exc.value.code) or "not in journal" in str(exc.value)
    with pytest.raises(AledgerError):
        logic.rename_account(ORG, "expenses:food:grocery", "bad name!!")


def test_merge_moves_postings(org, tmp_path):
    result = logic.merge_accounts(
        ORG, "expenses:auto:fuel:car", "expenses:auto:fuel:van")
    assert result["postings"] == 12
    _, _, txns = logic.load_journal(ORG)
    assert not any(p.account == "expenses:auto:fuel:car"
                   for t in txns for p in t.postings)
    assert len(parse_file(_journal_path(tmp_path))) == 164


def _append_uncategorized(tmp_path):
    path = _journal_path(tmp_path)
    with path.open("a", encoding="utf-8") as fh:
        fh.write("\n2026-06-15 WALMART SUPERCENTER #4521\n"
                 "    assets:bank:checking  $-120.00\n"
                 "    expenses:uncategorized  $120.00\n"
                 "\n2026-06-16 ZEBRA MART 99\n"
                 "    assets:bank:checking  $-45.00\n"
                 "    expenses:uncategorized  $45.00\n")


def test_classify_queue_suggestions(org, tmp_path):
    _append_uncategorized(tmp_path)
    txns, items = queue.classify_queue(ORG)
    assert len(txns) == 166
    assert len(items) == 2
    walmart, zebra = items
    assert walmart.suggestion.account == "expenses:food:grocery"
    assert walmart.suggestion.source == "rules"
    assert walmart.suggestion.confidence == 1.0
    # No specific rule matches ZEBRA MART, so the suggestion is the
    # rules file's bare default (expenses:household), still source
    # 'rules' — the queue item itself is uncategorized.
    assert zebra.suggestion.account == "expenses:household"
    assert zebra.suggestion.source == "rules"


def test_apply_classification_and_learn(org, tmp_path):
    _append_uncategorized(tmp_path)
    _, items = queue.classify_queue(ORG)
    zebra = items[1]
    result = queue.apply_classification(
        ORG, zebra.index, "expenses:shopping:online", learn=True)
    assert Path(result["backup"]).is_file()
    assert result["rule_saved"] is True
    learned = tmp_path / "organizations" / ORG / "rules" / "learned.rules"
    assert "expenses:shopping:online" in learned.read_text()
    assert "ZEBRA MART" in learned.read_text()
    _, items = queue.classify_queue(ORG)
    assert len(items) == 1  # zebra gone; walmart remains
    assert len(parse_file(_journal_path(tmp_path))) == 166


def test_learn_skips_duplicate_rule(org, tmp_path):
    _append_uncategorized(tmp_path)
    _, items = queue.classify_queue(ORG)
    walmart = items[0]
    result = queue.apply_classification(
        ORG, walmart.index, "expenses:food:grocery", learn=True)
    assert result["rule_saved"] is False  # prosperity.rules already covers it
    learned = tmp_path / "organizations" / ORG / "rules" / "learned.rules"
    assert not learned.is_file()


def test_calendar_totals_and_grid(org):
    _, _, txns = logic.load_journal(ORG)
    totals = day_totals(txns, 2026, 3)
    assert len(totals) == 23  # days with expenses in March
    count, day_tot = totals[date(2026, 3, 1)]
    assert count == 1
    assert day_tot == {"USD": Decimal("3735.63")}
    grid = month_grid(2026, 3)
    assert len(grid) in (5, 6)
    assert sum(1 for week in grid for d in week if d) == 31
    assert len(day_transactions(txns, date(2026, 1, 1))) == 2
    assert day_transactions(txns, date(2026, 3, 2)) == []
