"""Filtered Accounts totals, Transactions title total, scroll."""
from decimal import Decimal
from pathlib import Path

from aledger.journal import parse_journal
from aledger.services.filtered_totals import (
    account_totals, destination_total, format_total)

REPO = Path(__file__).resolve().parents[1]
STATIC = REPO / "lib/aledger/web/static"

JOURNAL = """
2026-01-05 WALMART
    expenses:food:grocery  $50.00
    assets:bank:checking  $-50.00

2026-01-06 PAYROLL
    assets:bank:checking  $1000.00
    income:salary  $-1000.00

2026-01-07 JERUSALEM MARKET
    expenses:food  ₪70.00
    assets:cash  ₪-70.00
"""


def test_account_totals_rollup_sign_commodity():
    txns = parse_journal(JOURNAL)
    totals = account_totals(txns)
    assert totals["expenses"]["USD"] == Decimal("50.00")
    assert totals["expenses:food"]["ILS"] == Decimal("70.00")
    assert totals["assets:bank:checking"]["USD"] == \
        Decimal("950.00")
    assert totals["income:salary"]["USD"] == \
        Decimal("-1000.00")
    # never summed across commodities
    assert set(totals["expenses"]) == {"USD", "ILS"}


def test_destination_total_is_amount_column_sum():
    txns = parse_journal(JOURNAL)
    total = destination_total(txns)
    assert total == {"USD": Decimal("1050.00"),
                     "ILS": Decimal("70.00")}
    assert format_total({}) == "$0.00"
    assert "$1,050.00" in format_total(total)


def test_title_total_and_sidebar_markup():
    views = (REPO / "lib/aledger/web/views_extra.py").read_text()
    assert 'class="txn-title-total"' in views
    assert "txn_title_total" in views
    shell = (REPO / "lib/aledger/web/shell_panels.py").read_text()
    assert "acct-all-total" in shell and '" dim"' in shell
    data = (REPO / "lib/aledger/web/parity_data.py").read_text()
    # account selection excluded from sidebar totals scope
    assert "apply_totals(" in data and "base_txns" in data


def test_dynamic_search_refreshes_sidebar_totals():
    js = (STATIC / "search.js").read_text()
    assert 'querySelectorAll(".acct-row[data-account]")' in js
    assert 'classList.toggle("dim"' in js


def test_scroll_chains_to_central_panel():
    css = (STATIC / "components.css").read_text()
    wrap = css.split(".table-wrap{")[1].split("}")[0]
    # root-cause regression: contain trapped the wheel
    assert "overscroll-behavior:auto" in wrap
    assert "overscroll-behavior:contain" not in wrap
    cal = (STATIC / "calendar.css").read_text()
    assert ".cal-col-txns" in cal
    assert "overscroll-behavior:auto" in cal.split(
        ".cal-col-txns")[1].split("}")[0]
    chart = (STATIC / "txn-chart.css").read_text()
    assert chart.count("overscroll-behavior:auto") >= 2
    # genuine internal scrollers stay contained
    journal = (STATIC / "journal.css").read_text()
    assert journal.count("overscroll-behavior:contain") >= 2
    layout = (STATIC / "layout.css").read_text()
    # sidebar/detail/#content are the panel scrollers
    assert layout.count("overscroll-behavior:contain") >= 3
    # no wheel traps anywhere in static JS
    for js in STATIC.glob("*.js"):
        text = js.read_text()
        assert '"wheel"' not in text and "'wheel'" not in text, js
