"""hl_math — Decimal-native statistical helpers.

Avoids the ``Decimal → float → statistics → Decimal(str(...))``
round-trip by computing directly on Decimal values.

Usage as library::

    from hl.hl_math import decimal_mean, decimal_stdev, decimal_median
"""
from __future__ import annotations

import sys
from decimal import Decimal, ROUND_HALF_UP

__all__ = ["decimal_mean", "decimal_stdev", "decimal_median"]

ZERO = Decimal("0")
ONE_CENT = Decimal("0.01")


# ── Public API ────────────────────────────────────────────────────────


def decimal_mean(values: list[Decimal]) -> Decimal:
    """Arithmetic mean of *values*, returned as Decimal."""
    if not values:
        return ZERO
    total = sum(values, ZERO)
    return total / len(values)


def decimal_median(values: list[Decimal]) -> Decimal:
    """Median of *values*, returned as Decimal.

    For even-length lists, returns the mean of the two middle values.
    """
    if not values:
        return ZERO
    s = sorted(values)
    n = len(s)
    mid = n // 2
    if n % 2 == 1:
        return s[mid]
    return (s[mid - 1] + s[mid]) / 2


def decimal_stdev(values: list[Decimal]) -> Decimal:
    """Sample standard deviation of *values*, returned as Decimal.

    Requires at least 2 values; returns ZERO for fewer.
    """
    n = len(values)
    if n < 2:
        return ZERO
    mean = decimal_mean(values)
    ss = sum((v - mean) ** 2 for v in values)
    variance = ss / (n - 1)
    return variance.sqrt()


# ── CLI ───────────────────────────────────────────────────────────────


def main(argv: list[str] | None = None) -> int:
    """Quick self-test when run directly."""
    import argparse
    import textwrap

    parser = argparse.ArgumentParser(
        prog="hl_math",
        description="Decimal-native statistical helpers.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            examples:
              python -m hl.hl_math 10.5 20.3 30.1
        """),
    )
    parser.add_argument("values", nargs="*", type=Decimal,
                        help="Decimal values to compute stats on")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)

    if not args.values:
        print("Usage: hl_math <value> [value ...]", file=sys.stderr)
        return 1

    vals = args.values
    print(f"  mean:   {decimal_mean(vals)}")
    print(f"  median: {decimal_median(vals)}")
    print(f"  stdev:  {decimal_stdev(vals)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
