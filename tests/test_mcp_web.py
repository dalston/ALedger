"""Tests for hl_mcp_web – MCP tools for web interface control."""

from __future__ import annotations

import json

import pytest

from hl.hl_mcp_web import TOOLS, execute, drain_commands, _command_queue


class TestMcpWeb:
    """Unit tests for web MCP tools and command queue."""

    def setup_method(self):
        _command_queue.clear()

    def test_tools_list_not_empty(self):
        assert len(TOOLS) >= 7

    def test_all_tools_have_web_prefix(self):
        for t in TOOLS:
            assert t["function"]["name"].startswith("web_")

    def test_all_tools_have_description(self):
        for t in TOOLS:
            assert t["function"].get("description")

    def test_switch_view_valid(self):
        result = execute("web_switch_view", {"view": "budget"})
        cmds = drain_commands()
        assert len(cmds) == 1
        assert cmds[0]["action"] == "switchView"
        assert cmds[0]["view"] == "budget"

    def test_switch_view_invalid(self):
        result = execute("web_switch_view", {"view": "invalid"})
        assert "Error" in result
        assert len(drain_commands()) == 0

    def test_set_filter_category(self):
        execute("web_set_filter", {"category": "expenses:food"})
        cmds = drain_commands()
        assert len(cmds) == 1
        assert cmds[0]["action"] == "setFilter"
        assert cmds[0]["category"] == "expenses:food"

    def test_set_filter_search(self):
        execute("web_set_filter", {"search": "walmart"})
        cmds = drain_commands()
        assert cmds[0]["search"] == "walmart"

    def test_set_filter_dates(self):
        execute("web_set_filter", {"date_begin": "2024-01-01", "date_end": "2024-01-31"})
        cmds = drain_commands()
        assert cmds[0]["date_begin"] == "2024-01-01"
        assert cmds[0]["date_end"] == "2024-01-31"

    def test_get_state(self):
        result = execute("web_get_state", {})
        parsed = json.loads(result)
        assert "note" in parsed or isinstance(parsed, dict)

    def test_show_transactions(self):
        execute("web_show_transactions", {"category": "expenses:food", "sort": "amount"})
        cmds = drain_commands()
        assert cmds[0]["action"] == "showTransactions"
        assert cmds[0]["category"] == "expenses:food"
        assert cmds[0]["sort"] == "amount"

    def test_show_chart_transactions(self):
        execute("web_show_chart_transactions", {"category": "expenses:food"})
        cmds = drain_commands()
        assert cmds[0]["action"] == "showChartTxns"
        assert cmds[0]["category"] == "expenses:food"

    def test_add_dashboard_widget(self):
        execute("web_add_dashboard_widget", {"type": "monthly-chart", "title": "Test"})
        cmds = drain_commands()
        assert cmds[0]["action"] == "addWidget"
        assert cmds[0]["widget_type"] == "monthly-chart"

    def test_toast(self):
        execute("web_toast", {"message": "Hello", "duration": 3000})
        cmds = drain_commands()
        assert cmds[0]["action"] == "toast"
        assert cmds[0]["message"] == "Hello"
        assert cmds[0]["duration"] == 3000

    def test_toast_default_duration(self):
        execute("web_toast", {"message": "Hi"})
        cmds = drain_commands()
        assert cmds[0]["duration"] == 2000

    def test_drain_clears_queue(self):
        execute("web_toast", {"message": "test"})
        assert len(drain_commands()) == 1
        assert len(drain_commands()) == 0

    def test_multiple_commands_queued(self):
        execute("web_toast", {"message": "a"})
        execute("web_toast", {"message": "b"})
        execute("web_switch_view", {"view": "budget"})
        cmds = drain_commands()
        assert len(cmds) == 3

    def test_unknown_tool(self):
        result = execute("web_unknown", {})
        assert "Error" in result

    def test_execute_returns_json_string(self):
        result = execute("web_switch_view", {"view": "dashboards"})
        parsed = json.loads(result)
        assert "Queued" in parsed.get("status", "") or "action" in str(parsed)
