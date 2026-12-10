"""Tests for lib/hl/hl_chart.py

This module imports matplotlib, numpy, and pandas at module level.
These are NOT installed in this environment, so we skip the entire module.
"""

import pytest

try:
    from hl import hl_chart as chart
except (ImportError, ModuleNotFoundError):
    pytest.skip('matplotlib/numpy/pandas not installed', allow_module_level=True)


class TestParseDate:
    def test_iso_format(self):
        result = chart.parse_date('2026-01-15')
        assert result is not None
        assert result.year == 2026

    def test_mmddyyyy(self):
        result = chart.parse_date('01/15/2026')
        assert result is not None

    def test_empty_string(self):
        assert chart.parse_date('') is None

    def test_invalid(self):
        assert chart.parse_date('not-a-date') is None
