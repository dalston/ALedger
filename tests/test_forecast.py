"""Tests for hl_forecast -- forecast generation from journal history."""
from __future__ import annotations

import os
import textwrap

import pytest

from hl.hl_forecast import (
    RecurringAccount,
    analyze_recurring,
    classify_account,
    compute_forecast_amount,
    detect_incomplete_months,
    generate_forecast,
    generate_sinking_fund,
    write_forecast_file,
    main,
)
from decimal import Decimal

ZERO = Decimal("0")


# ── Helpers ──────────────────────────────────────────────────────────


def _make_recurring(
    account: str,
    avg: str,
    months: int = 10,
    total: int = 14,
    postings: int = 15,
    freq: float = 1.5,
    classification: str = "recurring-stable",
    forecast: str | None = None,
    monthly_amounts: list[Decimal] | None = None,
    recent_avg: str = "0",
    median_val: str = "0",
    std_dev: str = "0",
    section: str = "",
    first_date: str = "",
) -> RecurringAccount:
    return RecurringAccount(
        account=account,
        monthly_avg=Decimal(avg),
        months_active=months,
        total_months=total,
        total_postings=postings,
        frequency=freq,
        classification=classification,
        monthly_amounts=monthly_amounts or [],
        recent_avg=Decimal(recent_avg),
        median=Decimal(median_val),
        std_dev=Decimal(std_dev),
        forecast_amount=Decimal(forecast or avg),
        section=section or "",
        first_date=first_date,
    )


# ── Unit tests for classify_account ──────────────────────────────────


class TestClassifyAccount:
    def test_fixed_low_variance_high_regularity(self):
        amounts = [Decimal("100")] * 10
        result = classify_account(amounts, 0.9)
        assert result == "fixed"

    def test_recurring_stable_moderate_variance(self):
        amounts = [
            Decimal("90"), Decimal("110"), Decimal("95"),
            Decimal("105"), Decimal("100"), Decimal("98"),
        ]
        result = classify_account(amounts, 0.7)
        assert result == "recurring-stable"

    def test_recurring_volatile_high_variance(self):
        amounts = [
            Decimal("50"), Decimal("300"), Decimal("100"),
            Decimal("500"), Decimal("75"), Decimal("200"),
        ]
        result = classify_account(amounts, 0.5)
        assert result == "recurring-volatile"

    def test_irregular_low_regularity(self):
        amounts = [
            Decimal("200"), ZERO, ZERO, Decimal("150"),
            ZERO, ZERO, ZERO, Decimal("300"), ZERO, ZERO,
        ]
        result = classify_account(amounts, 0.3)
        assert result == "irregular"

    def test_one_off_few_months(self):
        amounts = [Decimal("50"), Decimal("60")]
        result = classify_account(amounts, 0.15)
        assert result == "one-off"

    def test_one_off_empty(self):
        result = classify_account([], 0.0)
        assert result == "one-off"

    def test_all_zeros(self):
        amounts = [ZERO, ZERO, ZERO]
        result = classify_account(amounts, 0.0)
        assert result == "one-off"

    def test_recent_stability_promotes_to_fixed(self):
        amounts = [
            Decimal("6000"), Decimal("9000"), Decimal("3000"),
            Decimal("2481"), Decimal("2481"), Decimal("2481"),
            Decimal("2481"), Decimal("2481"), Decimal("2481"),
            Decimal("2481"), Decimal("2481"), Decimal("2481"),
            Decimal("2481"),
        ]
        recent = [Decimal("2481")] * 5
        result = classify_account(amounts, 0.9, recent_amounts=recent)
        assert result == "fixed"

    def test_recent_stability_no_promotion_if_unstable(self):
        amounts = [
            Decimal("100"), Decimal("300"), Decimal("500"),
            Decimal("200"), Decimal("400"), Decimal("600"),
        ]
        recent = [Decimal("200"), Decimal("400"), Decimal("600")]
        result = classify_account(amounts, 0.5, recent_amounts=recent)
        assert result != "fixed"


# ── Unit tests for detect_incomplete_months ──────────────────────────


class TestDetectIncompleteMonths:
    def test_latest_month_partial(self):
        rows = [
            {"date": "2026-01-15", "amount": "$1000", "account": "e:f"},
            {"date": "2026-01-20", "amount": "$500", "account": "e:f"},
            {"date": "2026-02-05", "amount": "$100", "account": "e:f"},
        ]
        months = {"2026-01", "2026-02"}
        result = detect_incomplete_months(rows, months)
        assert "2026-02" in result

    def test_complete_month_not_flagged(self):
        rows = [
            {"date": "2026-01-28", "amount": "$1000", "account": "e:f"},
        ]
        months = {"2026-01"}
        result = detect_incomplete_months(rows, months)
        assert "2026-01" not in result

    def test_low_total_flagged(self):
        rows = []
        for m in range(1, 13):
            date = f"2025-{m:02d}-15"
            amt = "$1000" if m != 7 else "$10"
            rows.append(
                {"date": date, "amount": amt, "account": "e:f"},
            )
        months = {f"2025-{m:02d}" for m in range(1, 13)}
        result = detect_incomplete_months(rows, months)
        assert "2025-07" in result

    def test_empty_input(self):
        assert detect_incomplete_months([], set()) == set()


# ── Unit tests for compute_forecast_amount ───────────────────────────


class TestComputeForecastAmount:
    def test_fixed_uses_mode(self):
        amounts = [Decimal("100")] * 8 + [Decimal("105")]
        result = compute_forecast_amount(
            "fixed", amounts, amounts[-3:],
        )
        assert result == Decimal("100")

    def test_stable_blends_recent(self):
        historical = [Decimal("100")] * 10
        recent = [Decimal("120")] * 5
        result = compute_forecast_amount(
            "recurring-stable", historical, recent,
        )
        assert result == Decimal("112.00")

    def test_volatile_uses_median(self):
        amounts = [
            Decimal("50"), Decimal("100"),
            Decimal("500"), Decimal("80"),
            Decimal("90"),
        ]
        result = compute_forecast_amount(
            "recurring-volatile", amounts, amounts[-3:],
        )
        assert result == Decimal("90.00")

    def test_irregular_amortizes(self):
        amounts = [
            Decimal("200"), ZERO, ZERO, ZERO,
            ZERO, ZERO, ZERO, ZERO,
            ZERO, ZERO, ZERO, Decimal("100"),
        ]
        result = compute_forecast_amount(
            "irregular", amounts, [],
        )
        assert result == Decimal("25.00")

    def test_one_off_returns_zero(self):
        result = compute_forecast_amount(
            "one-off", [Decimal("100")], [],
        )
        assert result == ZERO

    def test_income_stable_uses_median(self):
        amounts = [
            Decimal("-15344"), Decimal("-10229"), Decimal("-10364"),
            Decimal("-10229"), Decimal("-10642"), Decimal("-11725"),
            Decimal("-12672"), Decimal("-15745"), Decimal("-10497"),
            Decimal("-10497"), Decimal("-10497"), Decimal("-12343"),
            Decimal("-15848"),
        ]
        recent = amounts[-5:]
        result = compute_forecast_amount(
            "recurring-stable", amounts, recent,
            account="income:salary",
        )
        assert result == Decimal("-10642.00")

    def test_non_income_stable_uses_blend(self):
        historical = [Decimal("100")] * 10
        recent = [Decimal("120")] * 5
        result = compute_forecast_amount(
            "recurring-stable", historical, recent,
            account="expenses:food:grocery",
        )
        assert result == Decimal("112.00")


# ── Unit tests for generate_sinking_fund ─────────────────────────────


class TestGenerateSinkingFund:
    def test_generates_lines(self):
        items = [
            _make_recurring(
                "expenses:gifts", "36.00",
                classification="irregular",
                forecast="36.00",
                first_date="2025-03-10",
            ),
        ]
        lines = generate_sinking_fund(items)
        assert any(
            "~ every month  sinking funds" in l
            for l in lines
        )
        assert any("(expenses:gifts)" in l for l in lines)
        assert any("annual ~$432" in l for l in lines)

    def test_empty_returns_empty(self):
        assert generate_sinking_fund([]) == []


# ── Unit tests for generate_forecast ─────────────────────────────────


class TestGenerateForecast:
    def test_basic_output_structure(self):
        accounts = [
            _make_recurring(
                "income:salary", "-5000.00",
                section="income",
            ),
            _make_recurring(
                "expenses:food:grocery", "800.00",
                section="food",
            ),
            _make_recurring(
                "expenses:utilities:electric", "150.00",
                section="utilities",
            ),
        ]
        content = generate_forecast(accounts)

        assert "Forecast" in content
        assert "~ every month  income" in content
        assert "~ every month  food" in content
        assert "(income:salary)" in content
        assert "(expenses:food:grocery)" in content
        assert "(expenses:utilities:electric)" in content

    def test_income_before_expenses(self):
        accounts = [
            _make_recurring(
                "expenses:food:grocery", "800.00",
                section="food",
            ),
            _make_recurring(
                "income:salary", "-5000.00",
                section="income",
            ),
        ]
        content = generate_forecast(accounts)
        income_pos = content.index("~ every month  income")
        food_pos = content.index("~ every month  food")
        assert income_pos < food_pos

    def test_uses_virtual_postings(self):
        accounts = [
            _make_recurring(
                "expenses:food:grocery", "800.00",
                section="food",
            ),
        ]
        content = generate_forecast(accounts)
        assert "(expenses:food:grocery)" in content

    def test_empty_input(self):
        content = generate_forecast([])
        assert "TOTAL EXPENSES" in content

    def test_transfers_group(self):
        accounts = [
            _make_recurring(
                "transfers:internal", "-500.00",
                section="transfers",
            ),
            _make_recurring(
                "expenses:food:grocery", "800.00",
                section="food",
            ),
        ]
        content = generate_forecast(accounts)
        assert "~ every month  transfers" in content
        assert "TRANSFERS" in content

    def test_v1_format(self):
        accounts = [
            _make_recurring(
                "income:salary", "-5000.00",
            ),
            _make_recurring(
                "expenses:food:grocery", "800.00",
            ),
        ]
        content = generate_forecast(
            accounts, format_version="v1",
        )
        assert "~ every month  income" in content
        assert "~ every month  expenses" in content
        assert "NET MONTHLY TOTAL" in content

    def test_v2_summary_section(self):
        accounts = [
            _make_recurring(
                "income:salary", "-5000.00",
                section="income", forecast="-5000.00",
            ),
            _make_recurring(
                "expenses:food:grocery", "800.00",
                section="food", forecast="800.00",
            ),
        ]
        content = generate_forecast(accounts)
        assert "FORECAST SUMMARY" in content
        assert "Net monthly cash flow" in content

    def test_budget_deltas_shown(self):
        accounts = [
            _make_recurring(
                "expenses:food:grocery", "800.00",
                section="food", forecast="800.00",
            ),
        ]
        budget = {"expenses:food:grocery": Decimal("600")}
        content = generate_forecast(
            accounts, budget=budget,
        )
        assert "budget $600" in content

    def test_classification_in_comments(self):
        accounts = [
            _make_recurring(
                "expenses:food:grocery", "800.00",
                section="food",
                classification="recurring-stable",
                first_date="2025-01-02",
            ),
        ]
        content = generate_forecast(accounts)
        assert "since 2025-01-02" in content
        assert "recurring-stable" in content

    def test_sinking_fund_section(self):
        accounts = [
            _make_recurring(
                "expenses:gifts", "36.00",
                classification="irregular",
                forecast="36.00",
                section="sinking funds",
                first_date="2025-03-10",
            ),
        ]
        content = generate_forecast(accounts)
        assert "SINKING FUNDS" in content


# ── Unit tests for RecurringAccount ──────────────────────────────────


class TestRecurringAccount:
    def test_regularity(self):
        ra = _make_recurring(
            "expenses:food", "100.00",
            months=7, total=14,
        )
        assert ra.regularity == pytest.approx(0.5)

    def test_regularity_zero_months(self):
        ra = _make_recurring(
            "expenses:food", "100.00",
            months=0, total=0,
        )
        assert ra.regularity == 0.0


# ── Integration: write_forecast_file ─────────────────────────────────


class TestWriteForecastFile:
    def test_writes_file(self, tmp_path):
        path = str(tmp_path / "test-forecast.journal")
        content = (
            ";; test forecast\n"
            "~ every month\n"
            "    (expenses:test)  $100\n"
        )
        write_forecast_file(path, content)
        assert os.path.isfile(path)
        with open(path) as f:
            assert f.read() == content

    def test_dry_run_does_not_write(self, tmp_path):
        path = str(tmp_path / "test-forecast.journal")
        write_forecast_file(path, "content", dry_run=True)
        assert not os.path.isfile(path)


# ── CLI tests ────────────────────────────────────────────────────────


class TestCLI:
    def test_help_returns_zero(self):
        with pytest.raises(SystemExit) as exc_info:
            main(["--help"])
        assert exc_info.value.code == 0

    def test_missing_journal(self, tmp_path):
        fake = str(tmp_path / "nonexistent.journal")
        rc = main(["-f", fake])
        assert rc == 1

    def test_generate_to_file(self, tmp_path, project_root):
        journal = os.path.join(project_root, "data", "2026.journal")
        if not os.path.isfile(journal):
            pytest.skip("data/2026.journal not found")
        output = str(tmp_path / "forecast.journal")
        rc = main(["-f", journal, "-o", output])
        assert rc == 0
        assert os.path.isfile(output)
        with open(output) as f:
            content = f.read()
        assert "~ every month" in content
        assert "(expenses:" in content

    def test_generate_to_stdout(
        self, tmp_path, project_root, capsys,
    ):
        journal = os.path.join(project_root, "data", "2026.journal")
        if not os.path.isfile(journal):
            pytest.skip("data/2026.journal not found")
        rc = main(["-f", journal])
        assert rc == 0
        captured = capsys.readouterr()
        assert "~ every month" in captured.out

    def test_dry_run(self, tmp_path, project_root):
        journal = os.path.join(project_root, "data", "2026.journal")
        if not os.path.isfile(journal):
            pytest.skip("data/2026.journal not found")
        output = str(tmp_path / "forecast.journal")
        rc = main([
            "-f", journal, "-o", output, "--dry-run",
        ])
        assert rc == 0
        assert not os.path.isfile(output)

    def test_v1_format_flag(self, tmp_path, project_root):
        journal = os.path.join(project_root, "data", "2026.journal")
        if not os.path.isfile(journal):
            pytest.skip("data/2026.journal not found")
        output = str(tmp_path / "forecast.journal")
        rc = main([
            "-f", journal, "-o", output, "--format", "v1",
        ])
        assert rc == 0

    def test_budget_flag(self, tmp_path, project_root):
        journal = os.path.join(project_root, "data", "2026.journal")
        if not os.path.isfile(journal):
            pytest.skip("data/2026.journal not found")
        budget = os.path.join(
            project_root, "budget", "budget-2026-03.journal",
        )
        if not os.path.isfile(budget):
            pytest.skip("budget file not found")
        output = str(tmp_path / "forecast.journal")
        rc = main([
            "-f", journal, "-o", output,
            "--budget", budget,
        ])
        assert rc == 0

    def test_recent_months_flag(self, tmp_path, project_root):
        journal = os.path.join(project_root, "data", "2026.journal")
        if not os.path.isfile(journal):
            pytest.skip("data/2026.journal not found")
        output = str(tmp_path / "forecast.journal")
        rc = main([
            "-f", journal, "-o", output,
            "--recent-months", "3",
        ])
        assert rc == 0
