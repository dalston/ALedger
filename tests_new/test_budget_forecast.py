from datetime import date
from decimal import Decimal

from aledger.budget import parse_budget, compare
from aledger.core.config import load_config
from aledger.core.money import Money
from aledger.forecast import forecast_monthly
from aledger.journal import parse_journal

BUDGET = """~ monthly
    (expenses:food:grocery)  $800.00
    (expenses:housing:mortgage)  $2000.00
"""

TXNS = """2026-01-05 Grocery
    assets:bank  $-500.00
    expenses:food:grocery  $500.00

2026-02-05 Grocery
    assets:bank  $-600.00
    expenses:food:grocery  $600.00

2026-03-05 Grocery
    assets:bank  $-700.00
    expenses:food:grocery  $700.00
"""


def test_parse_budget():
    lines = parse_budget(BUDGET)
    assert len(lines) == 2
    assert lines[0].account == "expenses:food:grocery"
    assert lines[0].budgeted.amount == Decimal("800.00")


def test_compare_budget_vs_actual():
    txns = parse_journal(TXNS)
    lines = compare(parse_budget(BUDGET), txns,
                    date(2026, 1, 1), date(2026, 1, 31))
    grocery = [l for l in lines if l.account == "expenses:food:grocery"][0]
    assert grocery.actual.amount == Decimal("500.00")
    assert grocery.diff.amount == Decimal("-300.00")  # under budget


def test_forecast_mean_of_last_3_months():
    txns = parse_journal(TXNS)
    out = forecast_monthly(txns, months=3, today=date(2026, 4, 15))
    # (500+600+700)/3 = 600
    assert out["expenses:food:grocery"].amount == Decimal("600.00")


def test_config_defaults():
    cfg = load_config()
    assert cfg["currency"]["default"] == "USD"
    assert cfg["ollama"]["model"] == "qwen4:latest"
    assert cfg["ollama"]["fallback_model"] == "qwen2.5:3b"
    assert cfg["web"]["host"] == "127.0.0.1"
    assert cfg["web"]["token_required"] is True
