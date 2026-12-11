"""reports: compute/render/tax/cli over synthetic tmp data."""
import csv
import io
import json
from datetime import date
from decimal import Decimal

import pytest

from aledger.budget import parse_budget
from aledger.journal import parse_journal
from aledger.reports.cli import main
from aledger.reports.compute import (budget_monthly_totals, burndown,
                                     build_report, monthly_summaries)
from aledger.reports.render import (render_burndown, render_report,
                                    render_svg_chart,
                                    render_terminal_chart)
from aledger.reports.tax import render_tax, tax_totals

JOURNAL = """2026-01-01 Opening
    assets:bank:checking  $1000.00
    equity:opening-balances  $-1000.00

2026-01-05 Salary
    assets:bank:checking  $3000.00
    income:salary  $-3000.00

2026-01-06 Grocery
    assets:bank:checking  $-200.00
    expenses:food:grocery  $200.00

2026-01-07 Dining ILS
    assets:cash:ils  ₪-180.00
    expenses:food:dining  ₪180.00

2026-02-05 Salary
    assets:bank:checking  $3000.00
    income:salary  $-3000.00

2026-02-06 Grocery
    assets:bank:checking  $-300.00
    expenses:food:grocery  $300.00
"""

BUDGET = """~ monthly
    (expenses:food:grocery)  $400.00
    (income:salary)  $-3000.00
"""


@pytest.fixture()
def org(tmp_path, monkeypatch):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    journal_dir = tmp_path / "organizations" / "demo" / "journal"
    journal_dir.mkdir(parents=True)
    (journal_dir / "main.journal").write_text(JOURNAL)
    (journal_dir / "budget-monthly.journal").write_text(BUDGET)
    return tmp_path


def _jan_report():
    return build_report(parse_journal(JOURNAL),
                        date(2026, 1, 1), date(2026, 1, 31),
                        "2026-01")


def test_report_month_by_account_per_commodity():
    report = _jan_report()
    rows = {(r.section, r.account, r.commodity): r.amount
            for r in report["rows"]}
    assert rows[("income", "income:salary", "USD")] == \
        Decimal("3000.00")  # natural magnitude, positive
    assert rows[("expense", "expenses:food:grocery", "USD")] == \
        Decimal("200.00")
    assert rows[("expense", "expenses:food:dining", "ILS")] == \
        Decimal("180.00")
    totals = {(t["section"], t["commodity"]): t["amount"]
              for t in report["totals"]}
    # Never summed across commodities.
    assert totals[("expense", "USD")] == Decimal("200.00")
    assert totals[("expense", "ILS")] == Decimal("180.00")
    balances = {(b.account, b.commodity): b.amount
                for b in report["balances"]}
    assert balances[("assets:bank:checking", "USD")] == \
        Decimal("3800.00")
    assert balances[("assets:cash:ils", "ILS")] == Decimal("-180.00")


def test_report_year_rows_keyed_by_month():
    report = build_report(parse_journal(JOURNAL),
                          date(2026, 1, 1), date(2026, 12, 31),
                          "2026", monthly=True)
    periods = {r.period for r in report["rows"]}
    assert periods == {"2026-01", "2026-02"}
    totals = {(t["section"], t["commodity"]): t["amount"]
              for t in report["totals"]}
    assert totals[("income", "USD")] == Decimal("6000.00")
    assert totals[("expense", "USD")] == Decimal("500.00")


def test_inferred_posting_resolved():
    # Constructed directly: journal.parse_journal currently rejects
    # amount-less postings in check_balanced, but compute resolves
    # a single inferred posting when one reaches it.
    from aledger.core.money import Money
    from aledger.journal import Posting, Transaction
    txns = [Transaction(date(2026, 1, 6), "Grocery", [
        Posting("expenses:food:grocery", Money(Decimal("50.00"))),
        Posting("assets:bank:checking")])]
    report = build_report(txns, date(2026, 1, 1),
                          date(2026, 1, 31), "2026-01")
    balances = {b.account: b.amount for b in report["balances"]}
    assert balances["assets:bank:checking"] == Decimal("-50.00")


def test_monthly_summaries_zero_fill_and_net():
    summaries = monthly_summaries(parse_journal(JOURNAL), 3,
                                  end_month="2026-03",
                                  commodity="USD")
    assert [s.month for s in summaries] == \
        ["2026-01", "2026-02", "2026-03"]
    assert summaries[0].net == Decimal("2800.00")
    assert summaries[2].income == summaries[2].expenses == 0


def test_burndown_cumulative_pace_remaining():
    budget = budget_monthly_totals(parse_budget(BUDGET))
    assert budget == {"USD": Decimal("400.00")}  # income ignored
    rows = burndown(parse_journal(JOURNAL), "2026-01", budget)
    usd = {r.day.day: r for r in rows if r.commodity == "USD"}
    assert usd[6].spent == Decimal("200.00")
    assert usd[6].cumulative == Decimal("200.00")
    assert usd[31].cumulative == Decimal("200.00")
    assert usd[31].pace == Decimal("400.00")
    assert usd[31].remaining == Decimal("200.00")
    ils = [r for r in rows if r.commodity == "ILS"]
    assert ils and all(r.budget is None for r in ils)


def test_render_report_csv_tsv_json_table():
    report = _jan_report()
    rows = list(csv.DictReader(io.StringIO(
        render_report(report, "csv"))))
    assert rows[0]["period"] == "2026-01"
    assert {r["section"] for r in rows} == \
        {"income", "expense", "balance"}  # no TOTAL double-count
    assert all(isinstance(r["amount"], str) for r in rows)
    tsv = render_report(report, "tsv")
    assert tsv.splitlines()[0] == \
        "period\tsection\taccount\tcommodity\tamount"
    doc = json.loads(render_report(report, "json"))
    assert doc["totals"][0]["amount"] == "3000.00"
    assert isinstance(doc["rows"][0]["amount"], str)
    assert "TOTAL" in render_report(report, "table")


def test_terminal_chart_unicode_ascii_color():
    summaries = monthly_summaries(parse_journal(JOURNAL), 2,
                                  commodity="USD")
    plain = render_terminal_chart(summaries)
    assert "█" in plain and "\x1b[" not in plain
    assert "2026-01" in plain and "3000.00" in plain
    ascii_chart = render_terminal_chart(summaries,
                                        unicode_bars=False)
    assert "#" in ascii_chart and "█" not in ascii_chart
    colored = render_terminal_chart(summaries, color=True)
    assert "\x1b[32m" in colored and "\x1b[31m" in colored


def test_svg_chart_standalone():
    summaries = monthly_summaries(parse_journal(JOURNAL), 2,
                                  commodity="USD")
    svg = render_svg_chart(summaries, "USD")
    assert svg.startswith('<?xml version="1.0"')
    assert '<svg xmlns="http://www.w3.org/2000/svg"' in svg
    assert "Income" in svg and "2026-02" in svg
    assert svg.rstrip().endswith("</svg>")


def test_tax_totals_and_render():
    rows = tax_totals(parse_journal(JOURNAL), 2026)
    by_account = {(r.account, r.commodity): r for r in rows}
    salary = by_account[("income:salary", "USD")]
    assert salary.total == Decimal("6000.00")
    assert salary.category == "salary" and salary.postings == 2
    grocery = by_account[("expenses:food:grocery", "USD")]
    assert grocery.category == "food"
    assert grocery.total == Decimal("500.00")
    text = render_tax(rows, 2026, "csv")
    first, rest = text.split("\n", 1)
    assert first.startswith("# aledger tax-export year=2026;")
    assert "not tax advice" in first
    parsed = list(csv.DictReader(io.StringIO(rest)))
    assert parsed and parsed[0]["kind"] == "income"
    doc = json.loads(render_tax(rows, 2026, "json"))
    assert doc["year"] == 2026 and "disclaimer" in doc
    assert {t["commodity"] for t in doc["totals"]} == {"USD", "ILS"}


def test_render_burndown_formats():
    rows = burndown(parse_journal(JOURNAL), "2026-01",
                    {"USD": Decimal("400.00")})
    assert render_burndown(rows, "csv").splitlines()[0] == \
        "date,commodity,spent,cumulative,budget,pace,remaining"
    doc = json.loads(render_burndown(rows, "json"))
    ils = [r for r in doc["rows"] if r["commodity"] == "ILS"]
    assert ils[0]["budget"] is None
    assert "cumulative" in render_burndown(rows, "table")


def test_cli_report_csv_out(org, capsys):
    out = org / "report.csv"
    rc = main(["report", "--organization", "demo",
               "--month", "2026-01", "--format", "csv",
               "--out", str(out)])
    assert rc == 0
    assert "wrote" in capsys.readouterr().err
    rows = list(csv.DictReader(io.StringIO(out.read_text())))
    assert any(r["account"] == "income:salary"
               and r["amount"] == "3000.00" for r in rows)


def test_cli_chart_terminal_and_svg(org, capsys):
    rc = main(["chart", "--organization", "demo", "--months", "2"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "█" in out and "\x1b[" not in out  # non-TTY: no colour
    svg_path = org / "chart.svg"
    rc = main(["chart", "--organization", "demo", "--months", "2",
               "--format", "svg", "--out", str(svg_path)])
    assert rc == 0
    assert svg_path.read_text().startswith("<?xml")


def test_cli_no_color_env(org, capsys, monkeypatch):
    monkeypatch.setenv("NO_COLOR", "1")
    assert main(["chart", "--organization", "demo"]) == 0
    assert "\x1b[" not in capsys.readouterr().out


def test_cli_tax_export_and_burndown(org, capsys):
    assert main(["tax-export", "--organization", "demo",
                 "--year", "2026"]) == 0
    assert capsys.readouterr().out.startswith(
        "# aledger tax-export year=2026;")
    assert main(["burndown", "--organization", "demo",
                 "--month", "2026-01", "--format", "json"]) == 0
    doc = json.loads(capsys.readouterr().out)
    jan31 = [r for r in doc["rows"]
             if r["date"] == "2026-01-31"
             and r["commodity"] == "USD"][0]
    assert jan31["budget"] == "400.00"
    assert jan31["remaining"] == "200.00"


def test_cli_errors(org, capsys):
    assert main(["report", "--organization", "demo",
                 "--month", "2026-13"]) == 2
    assert "bad-date" in capsys.readouterr().err
    assert main(["report", "--organization", "missing",
                 "--month", "2026-01"]) == 1
    assert "no-journal" in capsys.readouterr().err
    with pytest.raises(SystemExit):  # argparse: --year required
        main(["tax-export", "--organization", "demo"])
