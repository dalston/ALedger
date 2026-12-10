"""Tests for fuzzy dates + budget generation (slice: budget + fuzzy).

Fixed today: 2026-12-10. Data: synthetic data-example journal only.
"""
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from aledger.budget import (budget_from_actuals, parse_budget,
                            recommend_period, show_budget)
from aledger.budget_cmd import main as budget_main
from aledger.core.fuzzy_dates import (ACCEPTED_FORMS, parse_fuzzy_date,
                                      parse_fuzzy_range)
from aledger.journal import parse_file

TODAY = date(2026, 12, 10)
EXAMPLE = Path(__file__).resolve().parent.parent / "data-example"


# --- fuzzy dates: every accepted form -------------------------------

@pytest.mark.parametrize("text,expected", [
    ("2026-01-15", date(2026, 1, 15)),
    ("2026-01", date(2026, 1, 1)),
    ("jan", date(2026, 1, 1)),
    ("JAN", date(2026, 1, 1)),
    ("January", date(2026, 1, 1)),
    ("jan 2026", date(2026, 1, 1)),
    ("Jan 2025", date(2025, 1, 1)),
    ("dec 2026", date(2026, 12, 1)),
    ("last month", date(2026, 11, 1)),
    ("this month", date(2026, 12, 1)),
    ("this year", date(2026, 1, 1)),
    ("last year", date(2025, 1, 1)),
    ("ytd", date(2026, 1, 1)),
    ("last 3 months", date(2026, 9, 1)),
    ("last 6 months", date(2026, 6, 1)),
    ("last 1 month", date(2026, 11, 1)),
    ("today", TODAY),
    ("yesterday", date(2026, 12, 9)),
])
def test_parse_fuzzy_date_forms(text, expected):
    assert parse_fuzzy_date(text, today=TODAY) == expected


def test_parse_fuzzy_date_rejects_garbage():
    with pytest.raises(ValueError) as exc:
        parse_fuzzy_date("banana", today=TODAY)
    assert "2026-01-15" in str(exc.value)  # accepted forms are listed
    assert "last 6 months" in str(exc.value)
    assert ACCEPTED_FORMS.split(",")[0] in str(exc.value)


def test_parse_fuzzy_range_months():
    assert parse_fuzzy_range("2026-01", "2026-06", today=TODAY) == (
        date(2026, 1, 1), date(2026, 6, 30))


def test_parse_fuzzy_range_last_6_months_to_today():
    assert parse_fuzzy_range("last 6 months", "today", today=TODAY) == (
        date(2026, 6, 1), TODAY)


def test_parse_fuzzy_range_this_year_to_today():
    assert parse_fuzzy_range("this year", "today", today=TODAY) == (
        date(2026, 1, 1), TODAY)


def test_parse_fuzzy_range_last_month():
    assert parse_fuzzy_range("last month", "last month", today=TODAY) == (
        date(2026, 11, 1), date(2026, 11, 30))


def test_parse_fuzzy_range_reversed_raises():
    with pytest.raises(ValueError):
        parse_fuzzy_range("2026-06", "2026-01", today=TODAY)


# --- recommend_period ------------------------------------------------

@pytest.mark.parametrize("span_days,expected", [
    (30, "weekly"), (200, "monthly"), (400, "quarterly"), (800, "yearly"),
])
def test_recommend_period(span_days, expected, capsys):
    start = date(2026, 1, 1)
    period, reason = recommend_period(start, start + timedelta(days=span_days))
    assert period == expected
    assert reason  # a reason string is returned ...
    assert expected in capsys.readouterr().out  # ... and printed


def test_recommend_period_weekly_reason_names_the_problem():
    _, reason = recommend_period(date(2026, 1, 1), date(2026, 1, 31))
    assert "monthly would hide variation" in reason


# --- budget_from_actuals on the example journal ----------------------

def _example_txns():
    return parse_file(EXAMPLE / "2026.journal")


def test_budget_from_actuals_balanced_monthly():
    txns = _example_txns()
    text = budget_from_actuals(txns, date(2026, 1, 1), date(2026, 6, 30),
                               period="monthly")
    assert text.startswith(";")
    assert "~ monthly" in text
    lines = parse_budget(text)
    assert lines, "no budget lines generated"
    total = sum((l.budgeted.amount for l in lines), Decimal(0))
    assert total == Decimal("0.00")  # the rule balances exactly
    accounts = {l.account for l in lines}
    assert "expenses:food:grocery" in accounts
    assert "income:salary" in accounts
    salary = [l for l in lines if l.account == "income:salary"][0]
    assert salary.budgeted.amount < 0  # income stays negative


def test_budget_from_actuals_monthly_matches_actual_average():
    txns = _example_txns()
    text = budget_from_actuals(txns, date(2026, 1, 1), date(2026, 6, 30),
                               period="monthly")
    generated = {l.account: l.budgeted.amount for l in parse_budget(text)}
    # Actual monthly average per account over Jan-Jun 2026.
    totals: dict[str, Decimal] = {}
    for txn in txns:
        if not (date(2026, 1, 1) <= txn.date <= date(2026, 6, 30)):
            continue
        for p in txn.postings:
            if p.money is None or p.money.commodity != "USD":
                continue
            if p.account.startswith(("equity:", "assets:bank:checking")):
                continue
            if p.account.startswith(("expenses:", "income:")):
                totals[p.account] = totals.get(p.account, Decimal(0)) \
                    + p.money.amount
    for account, total in totals.items():
        avg = (total / 6).quantize(Decimal("0.01"))
        assert account in generated
        assert abs(generated[account] - avg) <= Decimal("0.01"), account


def test_budget_from_actuals_auto_period_picks_monthly(capsys):
    text = budget_from_actuals(_example_txns(), date(2026, 1, 1),
                               date(2026, 6, 30), period="auto")
    assert "~ monthly" in text
    assert "monthly" in capsys.readouterr().out


# --- show_budget ------------------------------------------------------

def test_show_budget_on_data_example():
    result = show_budget(EXAMPLE / "2026.journal", month="2026-06")
    assert result["month"] == "2026-06"
    assert result["budget_path"] is not None
    by_account = {l["account"]: l for l in result["lines"]}
    grocery = by_account["expenses:food:grocery"]
    assert grocery["budgeted"].amount == Decimal("1150.00")
    assert grocery["actual"].amount > 0  # June grocery spend exists
    # The example budget balances (negative income offsets expenses).
    assert result["totals"]["budgeted"].amount == Decimal("0.00")
    assert result["totals"]["actual"].amount != Decimal("0.00")


def test_show_budget_missing_journal_raises():
    with pytest.raises(FileNotFoundError):
        show_budget(EXAMPLE / "no-such.journal", month="2026-06")


# --- budget_cmd -------------------------------------------------------

def test_budget_cmd_show_missing_journal_hint(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    rc = budget_main(["show", "--organization", "nobody"])
    assert rc == 1
    captured = capsys.readouterr()
    out = captured.out + captured.err
    assert "aledger: no-journal: no journal at" in out
    assert "aledger init --example" in out
    assert "aledger quickstart FILE.csv" in out


def test_budget_cmd_init_stdout_and_write(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    jdir = tmp_path / "organizations" / "organization-1" / "journal"
    jdir.mkdir(parents=True)
    (jdir / "main.journal").write_text(
        (EXAMPLE / "2026.journal").read_text())
    rc = budget_main(["init", "--from", "2026-01", "--to", "2026-06",
                      "--period", "monthly"])
    assert rc == 0
    assert "~ monthly" in capsys.readouterr().out
    rc = budget_main(["init", "--from", "2026-01", "--to", "2026-06",
                      "--period", "monthly", "--write"])
    assert rc == 0
    written = jdir / "budget-monthly.journal"
    assert written.is_file()
    assert "~ monthly" in written.read_text()
    # Second --write backs up the existing file.
    rc = budget_main(["init", "--from", "2026-01", "--to", "2026-06",
                      "--period", "monthly", "--write"])
    assert rc == 0
    assert (jdir / "budget-monthly.journal.bak").is_file()


def test_budget_cmd_show_table(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    jdir = tmp_path / "organizations" / "organization-1" / "journal"
    jdir.mkdir(parents=True)
    (jdir / "main.journal").write_text(
        (EXAMPLE / "2026.journal").read_text())
    (jdir / "budget-monthly.journal").write_text(
        (EXAMPLE / "budget-2026.journal").read_text())
    rc = budget_main(["show", "--month", "2026-06"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "expenses:food:grocery" in out
    assert "$1,150.00" in out
    assert "TOTAL" in out
