"""csv_import — bank CSV profiles. Prosperity is canonical.

Purpose: parse a bank CSV into normalised rows for the import pipeline.
Inputs: CSV text/path, profile name.
Outputs: list[BankRow] (date, description, check_number, amount,
  balance, order, category) — amount is Decimal, never float.
Invariants:
  - Prosperity fields: date,description,check_number,amount,balance,
    order,category ; date %m/%d/%Y.
  - Unknown columns are ignored; missing required columns raise.
  - Amount sign is preserved exactly as the bank wrote it.
"""
from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from ..core.money import Money

__all__ = ["BankRow", "PROSPERITY_FIELDS", "parse_csv", "parse_prosperity"]

PROSPERITY_FIELDS = ("date", "description", "check_number", "amount",
                     "balance", "order", "category")
PROSPERITY_DATE_FMT = "%m/%d/%Y"


@dataclass(frozen=True)
class BankRow:
    date: date
    description: str
    check_number: str
    amount: Money
    balance: Money | None
    order: str
    category: str


def _money(text: str) -> Money:
    cleaned = (text or "").strip().replace("$", "").replace(",", "")
    return Money(Decimal(cleaned or "0"))


def parse_csv(text: str, date_fmt: str = PROSPERITY_DATE_FMT,
              required: tuple[str, ...] = PROSPERITY_FIELDS) -> list[BankRow]:
    """Parse CSV text with a header row. Raises ValueError on bad input."""
    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames is None:
        raise ValueError("CSV has no header row")
    missing = [f for f in required if f not in reader.fieldnames]
    if missing:
        raise ValueError(f"missing CSV columns: {missing}")
    rows: list[BankRow] = []
    for lineno, raw in enumerate(reader, 2):
        try:
            d = datetime.strptime(
                (raw["date"] or "").strip(), date_fmt).date()
        except ValueError as exc:
            raise ValueError(f"line {lineno}: bad date {raw.get('date')!r}") \
                from exc
        balance = _money(raw["balance"]) if (raw.get("balance") or "").strip() \
            else None
        rows.append(BankRow(
            date=d,
            description=(raw.get("description") or "").strip(),
            check_number=(raw.get("check_number") or "").strip(),
            amount=_money(raw.get("amount") or "0"),
            balance=balance,
            order=(raw.get("order") or "").strip(),
            category=(raw.get("category") or "").strip()))
    return rows


def parse_prosperity(path: str | Path) -> list[BankRow]:
    """Parse a Prosperity Bank CSV file."""
    return parse_csv(Path(path).read_text(encoding="utf-8-sig"))
