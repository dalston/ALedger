"""Tests for hl.hl_mcp_chart — bar and progress chart rendering."""
from __future__ import annotations

import json
import pytest
from decimal import Decimal

from hl.hl_mcp_chart import render_bar_chart, render_progress_chart, execute


# ── render_bar_chart ──────────────────────────────────────


class TestRenderBarChart:
    def test_empty_data(self):
        assert render_bar_chart('Title', []) == '(no data to chart)'

    def test_single_item(self):
        result = render_bar_chart('Sales', [('Widgets', 100)])
        assert 'Sales' in result
        assert 'Widgets' in result
        assert '$100' in result

    def test_multiple_items_sorted(self):
        data = [('A', 50), ('B', 200), ('C', 100)]
        result = render_bar_chart('Test', data, sort=True)
        lines = result.split('\n')
        data_lines = [l for l in lines if '|' in l]
        assert len(data_lines) == 3
        assert data_lines[0].strip().startswith('B')

    def test_sort_false_preserves_order(self):
        data = [('First', 10), ('Second', 200)]
        result = render_bar_chart('T', data, sort=False)
        lines = [l for l in result.split('\n') if '|' in l]
        assert lines[0].strip().startswith('First')

    def test_custom_symbol(self):
        result = render_bar_chart('T', [('X', 100)], symbol='#')
        assert '#' in result

    def test_all_zero_values(self):
        result = render_bar_chart('T', [('A', 0), ('B', 0)])
        assert '$0.00' in result

    def test_negative_values(self):
        result = render_bar_chart('T', [('Loss', -50)])
        assert 'Loss' in result

    def test_title_appears_in_output(self):
        result = render_bar_chart('My Title', [('X', 1)])
        assert 'My Title' in result


# ── render_progress_chart ─────────────────────────────────


class TestRenderProgressChart:
    def test_empty_data(self):
        assert render_progress_chart('Budget', []) == '(no data to chart)'

    def test_single_item_under_budget(self):
        result = render_progress_chart('B', [('Food', 50, 100)])
        assert 'Food' in result
        assert '50%' in result
        assert '!' not in result.split('\n')[-1]

    def test_over_budget_marker(self):
        result = render_progress_chart('B', [('Food', 150, 100)])
        food_line = [l for l in result.split('\n') if 'Food' in l][0]
        assert '150%' in food_line
        assert '!' in food_line

    def test_exactly_on_budget(self):
        result = render_progress_chart('B', [('Rent', 1000, 1000)])
        rent_line = [l for l in result.split('\n') if 'Rent' in l][0]
        assert '100%' in rent_line
        assert '!' not in rent_line

    def test_zero_budget(self):
        result = render_progress_chart('B', [('X', 50, 0)])
        assert '0%' in result

    def test_title_in_output(self):
        result = render_progress_chart('Monthly', [('A', 1, 2)])
        assert 'Monthly' in result


# ── execute ───────────────────────────────────────────────


class TestExecute:
    def test_chart_bar_basic(self):
        args = {'title': 'Test', 'data': json.dumps([['A', 10], ['B', 20]])}
        result = execute('chart_bar', args)
        assert 'Test' in result
        assert 'A' in result
        assert 'B' in result

    def test_chart_bar_list_data(self):
        args = {'title': 'T', 'data': [['X', 5]]}
        result = execute('chart_bar', args)
        assert 'X' in result

    def test_chart_bar_invalid_json(self):
        args = {'title': 'T', 'data': 'not json'}
        result = execute('chart_bar', args)
        assert 'Error' in result

    def test_chart_bar_bad_item_format(self):
        args = {'title': 'T', 'data': json.dumps([['only_one']])}
        result = execute('chart_bar', args)
        assert 'Error' in result

    def test_chart_progress_basic(self):
        args = {'title': 'Budget', 'data': json.dumps([['Food', 50, 100]])}
        result = execute('chart_progress', args)
        assert 'Food' in result
        assert 'Budget' in result

    def test_chart_progress_list_data(self):
        args = {'title': 'B', 'data': [['A', 10, 20]]}
        result = execute('chart_progress', args)
        assert 'A' in result

    def test_chart_progress_invalid_json(self):
        args = {'title': 'B', 'data': '{bad'}
        result = execute('chart_progress', args)
        assert 'Error' in result

    def test_chart_progress_bad_item_format(self):
        args = {'title': 'B', 'data': json.dumps([['only', 'two']])}
        result = execute('chart_progress', args)
        assert 'Error' in result

    def test_unknown_tool(self):
        result = execute('chart_nonexistent', {})
        assert 'Unknown' in result
