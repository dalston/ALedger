"""Tests for #13 web dashboard features: budget view, export, charts."""
from __future__ import annotations

import csv
import io
import subprocess
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest

from hl.hl_models import Posting, Transaction
from hl.hl_stats import compute_stats
from hl.hl_web_api import WebDataProvider


# ── Helpers ─────────────────────────────────────────────────────────


def _make_provider(transactions=None):
    with patch("hl.hl_web_api.resolve_journal", return_value="/fake/main.journal"), \
         patch("hl.hl_web_api.collect_all_transactions", return_value=transactions or []), \
         patch("hl.hl_web_api.collect_accounts", return_value=["expenses:food", "assets:bank"]):
        return WebDataProvider(journal_path="/fake/main.journal")


def _txn(date, desc, account, amount):
    return Transaction(
        date=date,
        description=desc,
        status="",
        code="",
        postings=[
            Posting(account="assets:bank", amount=f"$-{amount.lstrip('$')}", raw=""),
            Posting(account=account, amount=amount, raw=""),
        ],
        line_number=1,
        file_path="data/2026.journal",
    )


SAMPLE_BUDGET_CSV = (
    '"Account","2026-01","budget","2026-02","budget"\n'
    '"<unbudgeted>","$-4,783.85","","$0",""\n'
    '"expenses","$9,958.16","$24,076.27","$5,000.00","$12,000.00"\n'
    '"expenses:allowance:ashley","$50.00","$50.00","$50.00","$50.00"\n'
    '"expenses:food:grocery","$800.00","$1,000.00","$750.00","$1,000.00"\n'
)


# ── _parse_dollar ───────────────────────────────────────────────────


class TestParseDollar:
    def test_normal_amount(self):
        assert WebDataProvider._parse_dollar("$1,234.56") == Decimal("1234.56")

    def test_zero_string(self):
        assert WebDataProvider._parse_dollar("0") == Decimal("0")

    def test_empty_string(self):
        assert WebDataProvider._parse_dollar("") == Decimal("0")

    def test_negative_amount(self):
        assert WebDataProvider._parse_dollar("$-500.00") == Decimal("-500.00")

    def test_no_dollar_sign(self):
        assert WebDataProvider._parse_dollar("42.50") == Decimal("42.50")

    def test_large_amount(self):
        assert WebDataProvider._parse_dollar("$12,345,678.99") == Decimal("12345678.99")

    def test_negative_with_commas(self):
        assert WebDataProvider._parse_dollar("$-4,783.85") == Decimal("-4783.85")


# ── get_budget ──────────────────────────────────────────────────────


class TestGetBudget:
    def test_parses_budget_csv(self):
        provider = _make_provider()
        mock_result = MagicMock(
            returncode=0, stdout=SAMPLE_BUDGET_CSV, stderr="",
        )
        with patch("subprocess.run", return_value=mock_result):
            result = provider.get_budget(months=2)

        assert result["ok"] is True
        assert result["months"] == ["2026-01", "2026-02"]
        assert len(result["accounts"]) == 3

        grocery = next(a for a in result["accounts"] if a["name"] == "expenses:food:grocery")
        assert grocery["actuals"]["2026-01"] == "800.00"
        assert grocery["budgets"]["2026-01"] == "1000.00"
        assert grocery["unbudgeted"] is False

    def test_unbudgeted_flag(self):
        provider = _make_provider()
        mock_result = MagicMock(
            returncode=0, stdout=SAMPLE_BUDGET_CSV, stderr="",
        )
        with patch("subprocess.run", return_value=mock_result):
            result = provider.get_budget(months=2)

        unbudgeted = next(a for a in result["accounts"] if a["name"] == "<unbudgeted>")
        assert unbudgeted["unbudgeted"] is True

    def test_totals_row_extracted(self):
        provider = _make_provider()
        mock_result = MagicMock(
            returncode=0, stdout=SAMPLE_BUDGET_CSV, stderr="",
        )
        with patch("subprocess.run", return_value=mock_result):
            result = provider.get_budget(months=2)

        totals = result["totals"]
        assert totals["name"] == "expenses"
        assert totals["actuals"]["2026-01"] == "9958.16"
        assert totals["budgets"]["2026-02"] == "12000.00"
        assert "expenses" not in [a["name"] for a in result["accounts"]]

    def test_empty_output(self):
        provider = _make_provider()
        mock_result = MagicMock(returncode=0, stdout="", stderr="")
        with patch("subprocess.run", return_value=mock_result):
            result = provider.get_budget(months=1)

        assert result["ok"] is True
        assert result["months"] == []
        assert result["accounts"] == []

    def test_hledger_error(self):
        provider = _make_provider()
        mock_result = MagicMock(
            returncode=1, stdout="", stderr="hledger: parse error",
        )
        with patch("subprocess.run", return_value=mock_result):
            result = provider.get_budget()

        assert result["ok"] is False
        assert "parse error" in result["error"]

    def test_no_journal_loaded(self):
        provider = _make_provider()
        provider._journal_path = ""
        result = provider.get_budget()
        assert result["ok"] is False
        assert "No journal" in result["error"]

    def test_subprocess_timeout(self):
        provider = _make_provider()
        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired(cmd="hledger", timeout=30)):
            result = provider.get_budget()
        assert result["ok"] is False
        assert "timed out" in result["error"].lower() or "timeout" in result["error"].lower()

    def test_os_error(self):
        provider = _make_provider()
        with patch("subprocess.run", side_effect=OSError("No such file")):
            result = provider.get_budget()
        assert result["ok"] is False
        assert "No such file" in result["error"]


# ── get_export ──────────────────────────────────────────────────────


class TestGetExport:
    def test_csv_export(self):
        txns = [
            _txn("2026-01-15", "Walmart", "expenses:food:grocery", "$50.00"),
            _txn("2026-02-01", "Target", "expenses:shopping:general", "$30.00"),
        ]
        provider = _make_provider(txns)
        result = provider.get_export(fmt="csv")

        assert result["ok"] is True
        assert result["format"] == "csv"
        assert result["content_type"] == "text/csv"

        reader = csv.reader(io.StringIO(result["data"]))
        header = next(reader)
        assert header == ["date", "description", "account", "amount"]

        rows = list(reader)
        assert len(rows) == 2
        assert rows[0][0] == "2026-01-15"
        assert rows[0][1] == "Walmart"

    def test_csv_export_empty(self):
        provider = _make_provider([])
        result = provider.get_export(fmt="csv")
        assert result["ok"] is True
        reader = csv.reader(io.StringIO(result["data"]))
        header = next(reader)
        assert header == ["date", "description", "account", "amount"]
        rows = list(reader)
        assert len(rows) == 0

    def test_journal_export(self):
        provider = _make_provider()
        mock_result = MagicMock(
            returncode=0,
            stdout="2026-01-15 Walmart\n    assets:bank  $-50.00\n    expenses:food  $50.00\n",
            stderr="",
        )
        with patch("subprocess.run", return_value=mock_result):
            result = provider.get_export(fmt="journal")

        assert result["ok"] is True
        assert result["format"] == "journal"
        assert result["content_type"] == "text/plain"
        assert "Walmart" in result["data"]

    def test_journal_export_error(self):
        provider = _make_provider()
        mock_result = MagicMock(
            returncode=1, stdout="", stderr="hledger: file not found",
        )
        with patch("subprocess.run", return_value=mock_result):
            result = provider.get_export(fmt="journal")

        assert result["ok"] is False
        assert "file not found" in result["error"]


# ── compute_stats top categories ────────────────────────────────────


class TestTopCategories:
    def test_top_includes_sorted_list(self):
        txns = [
            _txn("2026-01-01", "A", "expenses:food", "$100.00"),
            _txn("2026-01-02", "B", "expenses:food", "$50.00"),
            _txn("2026-01-03", "C", "expenses:gas", "$30.00"),
            _txn("2026-01-04", "D", "expenses:clothes", "$10.00"),
        ]
        stats = compute_stats(txns)
        top = stats["categories"]["top"]
        assert len(top) == 3
        assert top[0][0] == "expenses:food"
        assert top[0][1] == Decimal("150.00")
        assert top[1][0] == "expenses:gas"

    def test_top_limited_to_15(self):
        txns = []
        for i in range(20):
            txns.append(_txn(f"2026-01-{i+1:02d}", f"T{i}", f"expenses:cat{i:02d}", f"${i+1}.00"))
        stats = compute_stats(txns)
        top = stats["categories"]["top"]
        assert len(top) == 15

    def test_unique_count(self):
        txns = [
            _txn("2026-01-01", "A", "expenses:food", "$100.00"),
            _txn("2026-01-02", "B", "expenses:gas", "$30.00"),
        ]
        stats = compute_stats(txns)
        assert stats["categories"]["unique_count"] == 2

    def test_serialized_in_api(self):
        txns = [
            _txn("2026-01-01", "A", "expenses:food", "$100.00"),
            _txn("2026-01-02", "B", "expenses:gas", "$30.00"),
        ]
        provider = _make_provider(txns)
        result = provider.get_stats()
        top = result["categories"]["top"]
        assert len(top) == 2
        assert isinstance(top[0][1], str)
        assert top[0] == ["expenses:food", "100.00"]


# ── HTML template includes dashboards ─────────────────────────────


class TestWebTemplateDashboards:
    @pytest.fixture
    def html(self):
        from hl.hl_web_templates import get_index_html
        return get_index_html()

    def test_dashboards_view_div_present(self, html):
        assert 'id="dashboard-view"' in html

    def test_widget_renders_monthly_chart(self, html):
        assert "renderMonthlyChart(" in html

    def test_widget_renders_category_bars(self, html):
        assert "renderCategoryBars(" in html

    def test_load_dashboards_function(self, html):
        assert "async function loadDashboards()" in html

    def test_render_monthly_chart_function(self, html):
        assert "function renderMonthlyChart(" in html

    def test_render_category_bars_function(self, html):
        assert "function renderCategoryBars(" in html

    def test_chart_txns_tab(self, html):
        assert 'id="btn-detail-chart-txns"' in html

    def test_chart_txns_content_div(self, html):
        assert 'id="chart-txns-content"' in html

    def test_load_chart_transactions_function(self, html):
        assert "async function loadChartTransactions()" in html

    def test_budget_view_div(self, html):
        assert 'id="budget-view"' in html

    def test_load_budget_function(self, html):
        assert "async function loadBudget()" in html

    def test_export_data_function(self, html):
        assert "function exportData(" in html

    def test_dashboards_nav_button(self, html):
        assert 'data-view="dashboards"' in html

    def test_budget_nav_button(self, html):
        assert 'data-view="budget"' in html

    def test_help_overlay_dashboards_entry(self, html):
        assert "Dashboards view" in html

    def test_help_overlay_has_five_views(self, html):
        assert "<kbd>4</kbd>" in html
        assert "<kbd>5</kbd>" in html
        assert "<kbd>6</kbd>" not in html

    def test_footer_has_five_kbd(self, html):
        assert "<kbd>1</kbd><kbd>2</kbd><kbd>3</kbd><kbd>4</kbd><kbd>5</kbd>" in html

    def test_cat_bar_css(self, html):
        assert ".cat-bar-row" in html
        assert ".cat-bar-fill" in html

    def test_widget_types_registry(self, html):
        assert "WIDGET_TYPES" in html

    def test_default_dashboards(self, html):
        assert "DEFAULT_DASHBOARDS" in html

    def test_load_dashboard_config(self, html):
        assert "loadDashboardConfig" in html

    def test_render_dashboard_page(self, html):
        assert "renderDashboardPage" in html

    def test_render_widget_content(self, html):
        assert "renderWidgetContent" in html

    def test_dashboard_editing_toggle(self, html):
        assert "toggleDashboardEditing" in html

    def test_show_chart_txns_function(self, html):
        assert "function showChartTxns(" in html

    def test_monthly_chart_bars_clickable(self, html):
        assert "showChartTxns({date_begin:" in html

    def test_balance_chart_dots_clickable(self, html):
        assert 'onclick="showChartTxns(' in html

    def test_category_bars_use_show_chart_txns(self, html):
        assert "showChartTxns({category:" in html

    def test_agent_tab_button(self, html):
        assert 'data-detail-tab="agent"' in html

    def test_agent_content_div(self, html):
        assert 'id="agent-content"' in html

    def test_agent_messages_div(self, html):
        assert 'id="agent-messages"' in html

    def test_send_agent_message_function(self, html):
        assert "async function sendAgentMessage()" in html

    def test_render_agent_messages_function(self, html):
        assert "function renderAgentMessages()" in html

    def test_agent_input_area(self, html):
        assert 'id="agent-input"' in html

    def test_execute_agent_command_function(self, html):
        assert "function executeAgentCommand(" in html

    def test_agent_command_switch_view(self, html):
        assert "case 'switchView':" in html

    def test_agent_command_set_filter(self, html):
        assert "case 'setFilter':" in html

    def test_agent_command_show_transactions(self, html):
        assert "case 'showTransactions':" in html

    def test_agent_command_toast(self, html):
        assert "case 'toast':" in html

    def test_agent_commands_in_response(self, html):
        assert "resp.commands" in html

    # ── Dashboard init fix ──────────────────────────────────

    def test_init_calls_switch_view(self, html):
        assert "switchView(S.view)" in html

    def test_init_calls_load_local_settings(self, html):
        assert "loadLocalSettings();" in html

    def test_init_calls_init_date_inputs(self, html):
        assert "initDateInputs();" in html

    def test_init_calls_apply_time_period(self, html):
        assert "applyTimePeriod();" in html

    # ── Settings panel: date format & default period ────────

    def test_date_format_select(self, html):
        assert 'id="cfg-date-format"' in html

    def test_default_period_select(self, html):
        assert 'id="cfg-default-period"' in html

    def test_settings_select_class(self, html):
        assert "settings-select" in html

    # ── Date inputs in time period bar ──────────────────────

    def test_date_begin_input(self, html):
        assert 'id="tp-date-begin"' in html

    def test_date_end_input(self, html):
        assert 'id="tp-date-end"' in html

    def test_calendar_begin_input(self, html):
        assert 'id="tp-cal-begin"' in html

    def test_calendar_end_input(self, html):
        assert 'id="tp-cal-end"' in html

    def test_tp_date_group_class(self, html):
        assert "tp-date-group" in html

    # ── JS functions for dates & settings ───────────────────

    def test_format_date_for_display(self, html):
        assert "function formatDateForDisplay(" in html

    def test_parse_date_input(self, html):
        assert "function parseDateInput(" in html

    def test_load_local_settings_fn(self, html):
        assert "function loadLocalSettings()" in html

    def test_save_local_settings_fn(self, html):
        assert "function saveLocalSettings()" in html

    def test_parse_fuzzy_date_fn(self, html):
        assert "function parseFuzzyDate(" in html

    def test_handle_date_input_fn(self, html):
        assert "function handleDateInput(" in html

    def test_apply_custom_dates_fn(self, html):
        assert "function applyCustomDates()" in html

    def test_init_date_inputs_fn(self, html):
        assert "function initDateInputs()" in html

    def test_custom_period_in_get_range(self, html):
        assert "'custom'" in html

    def test_state_date_format(self, html):
        assert "S.dateFormat" in html
