"""money — Decimal money. No float anywhere in ALedger.

Purpose: parse/format amounts, hold multi-currency values.
Inputs: str/Decimal/int + commodity code (USD, ILS, BTC, ...).
Outputs: Money (Decimal amount, commodity).
Invariants:
  - amount is always Decimal, quantised to the commodity's exponent.
  - Display conversion never mutates the stored Money (see currency/rates.py).
  - Default commodity is USD.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

__all__ = ["Money", "parse_money", "format_balances",
           "plain_amount", "DEFAULT_COMMODITY", "EXPONENTS"]

DEFAULT_COMMODITY = "USD"
# Decimal places per commodity (BTC 8, most fiat 2, JPY 0).
EXPONENTS = {"BTC": 8, "JPY": 0, "KRW": 0}


def _quant(amount: Decimal, commodity: str) -> Decimal:
    exp = EXPONENTS.get(commodity.upper(), 2)
    return amount.quantize(Decimal(1).scaleb(-exp))


@dataclass(frozen=True)
class Money:
    """Immutable amount + commodity. Use Decimal, never float."""
    amount: Decimal
    commodity: str = DEFAULT_COMMODITY

    def __post_init__(self) -> None:
        object.__setattr__(self, "commodity", self.commodity.upper())
        object.__setattr__(self, "amount",
                           _quant(self.amount, self.commodity))

    def __add__(self, other: "Money") -> "Money":
        if other.commodity != self.commodity:
            raise ValueError("cannot add different commodities; convert first")
        return Money(self.amount + other.amount, self.commodity)

    def __neg__(self) -> "Money":
        return Money(-self.amount, self.commodity)

    def __mul__(self, factor: int | Decimal) -> "Money":
        if not isinstance(factor, (int, Decimal)):
            return NotImplemented
        return Money(self.amount * Decimal(factor), self.commodity)

    __rmul__ = __mul__

    def __str__(self) -> str:
        sym = {"USD": "$", "ILS": "₪", "EUR": "€", "GBP": "£"}.get(
            self.commodity, f"{self.commodity} ")
        return f"{sym}{self.amount:,.2f}" if self.commodity != "BTC" \
            else f"BTC {self.amount:.8f}"


def parse_money(text: str, commodity: str = DEFAULT_COMMODITY) -> Money:
    """Parse '1,234.56', '$-90.41', '-123.45' -> Money. Raises ValueError."""
    if text is None:
        raise ValueError("empty amount")
    cleaned = str(text).strip().replace("$", "").replace("₪", "") \
        .replace(",", "").replace(" ", "")
    # Strip a leading commodity code, e.g. 'ILS 100' / 'BTC 0.01'.
    for code in ("ILS", "BTC", "USD", "EUR", "GBP"):
        if cleaned.upper().startswith(code):
            cleaned = cleaned[len(code):]
            commodity = code
            break
    try:
        return Money(Decimal(cleaned), commodity)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"invalid amount {text!r}") from exc


def format_balances(balances: dict[str, Decimal]) -> str:
    """'USD $1,234.56 · ILS ₪100.00' — one part per commodity,
    never summed across commodities. Display format (Money style)."""
    return " · ".join(str(Money(amount, commodity))
                      for commodity, amount in sorted(balances.items()))


def plain_amount(amount: Decimal | None) -> str:
    """Machine format: plain Decimal string, '' for None.
    Use for JSON/CSV/API amounts; use Money/format_balances for
    human display. Naming the two styles is the policy."""
    return "" if amount is None else str(amount)
