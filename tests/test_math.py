"""Tests for hl.hl_math — Decimal-native statistical helpers."""
from __future__ import annotations

from decimal import Decimal

import pytest

from hl.hl_math import decimal_mean, decimal_median, decimal_stdev


# ── decimal_mean ──────────────────────────────────────────────────────


class TestDecimalMean:
    def test_empty(self):
        assert decimal_mean([]) == Decimal("0")

    def test_single(self):
        assert decimal_mean([Decimal("42.50")]) == Decimal("42.50")

    def test_basic(self):
        vals = [Decimal("10"), Decimal("20"), Decimal("30")]
        assert decimal_mean(vals) == Decimal("20")

    def test_cents(self):
        vals = [Decimal("1.01"), Decimal("2.02"), Decimal("3.03")]
        result = decimal_mean(vals)
        assert result == Decimal("2.02")

    def test_negative(self):
        vals = [Decimal("-10"), Decimal("10")]
        assert decimal_mean(vals) == Decimal("0")


# ── decimal_median ────────────────────────────────────────────────────


class TestDecimalMedian:
    def test_empty(self):
        assert decimal_median([]) == Decimal("0")

    def test_single(self):
        assert decimal_median([Decimal("5")]) == Decimal("5")

    def test_odd(self):
        vals = [Decimal("3"), Decimal("1"), Decimal("2")]
        assert decimal_median(vals) == Decimal("2")

    def test_even(self):
        vals = [Decimal("1"), Decimal("2"), Decimal("3"), Decimal("4")]
        assert decimal_median(vals) == Decimal("2.5")

    def test_unsorted_input(self):
        vals = [Decimal("100"), Decimal("1"), Decimal("50")]
        assert decimal_median(vals) == Decimal("50")

    def test_duplicates(self):
        vals = [Decimal("5"), Decimal("5"), Decimal("5")]
        assert decimal_median(vals) == Decimal("5")


# ── decimal_stdev ─────────────────────────────────────────────────────


class TestDecimalStdev:
    def test_empty(self):
        assert decimal_stdev([]) == Decimal("0")

    def test_single(self):
        assert decimal_stdev([Decimal("42")]) == Decimal("0")

    def test_identical(self):
        vals = [Decimal("10"), Decimal("10"), Decimal("10")]
        assert decimal_stdev(vals) == Decimal("0")

    def test_basic(self):
        vals = [Decimal("2"), Decimal("4"), Decimal("4"),
                Decimal("4"), Decimal("5"), Decimal("5"),
                Decimal("7"), Decimal("9")]
        result = decimal_stdev(vals)
        assert Decimal("2.13") < result < Decimal("2.15")

    def test_two_values(self):
        vals = [Decimal("0"), Decimal("10")]
        result = decimal_stdev(vals)
        # sample stdev of [0, 10] = 10 / sqrt(2) ≈ 7.071
        assert Decimal("7.07") < result < Decimal("7.08")

    def test_matches_float_statistics(self):
        """Verify rough agreement with stdlib statistics.stdev."""
        from statistics import stdev
        raw = [10.5, 20.3, 30.1, 15.7, 25.9]
        vals = [Decimal(str(v)) for v in raw]
        float_result = stdev(raw)
        dec_result = decimal_stdev(vals)
        assert abs(float(dec_result) - float_result) < 0.001


# ── CLI ───────────────────────────────────────────────────────────────


class TestCLI:
    def test_no_args(self):
        from hl.hl_math import main
        assert main([]) == 1

    def test_with_values(self, capsys):
        from hl.hl_math import main
        assert main(["10", "20", "30"]) == 0
        out = capsys.readouterr().out
        assert "mean:" in out
        assert "median:" in out
        assert "stdev:" in out
