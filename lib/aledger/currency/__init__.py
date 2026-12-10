"""rates — display-only currency conversion. Journal is never rewritten.

Purpose: convert a Money to another commodity for DISPLAY.
Inputs: Money, target commodity, a rate provider.
Outputs: Money in target commodity (new object; input untouched).
Rate providers (plugins/rates.py contract):
  - StaticRates: fixed table in config (default; USD/ILS/BTC sample rates
    are examples only — replace with real rates in $ALEDGER_DATA).
  - A provider is a callable (from_commodity, to_commodity) -> Decimal.
Invariants:
  - Conversion is display-only. Postings keep their original commodity.
  - Same-commodity conversion returns the input unchanged.
  - Unknown rate raises ValueError (never silently use 1.0).
"""
from __future__ import annotations

from decimal import Decimal
from typing import Callable

from ..core.money import Money

__all__ = ["RateProvider", "StaticRates", "convert"]

RateProvider = Callable[[str, str], Decimal]

# Example rates only — NOT live rates. Replace in config.
EXAMPLE_RATES: dict[tuple[str, str], Decimal] = {
    ("USD", "ILS"): Decimal("3.65"),
    ("ILS", "USD"): Decimal("0.2740"),
    ("USD", "BTC"): Decimal("0.000010"),
    ("BTC", "USD"): Decimal("100000"),
    ("USD", "EUR"): Decimal("0.92"),
    ("EUR", "USD"): Decimal("1.09"),
}


class StaticRates:
    """Fixed table. Keys are (FROM, TO) upper-case commodity codes."""
    def __init__(self, rates: dict[tuple[str, str], Decimal] | None = None):
        self.rates = {(a.upper(), b.upper()): Decimal(v)
                      for (a, b), v in (rates or EXAMPLE_RATES).items()}

    def __call__(self, from_commodity: str, to_commodity: str) -> Decimal:
        if from_commodity.upper() == to_commodity.upper():
            return Decimal(1)
        rate = self.rates.get((from_commodity.upper(),
                               to_commodity.upper()))
        if rate is None:
            raise ValueError(
                f"no rate {from_commodity}->{to_commodity}; "
                f"configure currency.rates in aledger.yaml")
        return rate


def convert(money: Money, target: str,
            provider: RateProvider | None = None) -> Money:
    """Return money expressed in `target`. Input is not modified."""
    provider = provider or StaticRates()
    rate = provider(money.commodity, target)
    return Money(money.amount * rate, target)
