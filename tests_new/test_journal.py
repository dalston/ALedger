import pytest

from aledger.core.atomic import atomic_write
from aledger.journal import (JournalError, check_balanced, parse_journal,
                             render_transaction, Transaction, Posting)
from aledger.core.money import Money
from decimal import Decimal
from datetime import date

SAMPLE = """2026-01-02 Walmart
    assets:bank:prosperity:checking  $-90.41
    expenses:food:grocery  $90.41

2026-01-15 Salary
    assets:bank:prosperity:checking  $14583.33
    income:salary  $-14583.33
"""


def test_parse_balanced():
    txns = parse_journal(SAMPLE)
    assert len(txns) == 2
    assert txns[0].description == "Walmart"
    assert txns[0].date == date(2026, 1, 2)
    assert txns[0].postings[1].account == "expenses:food:grocery"


def test_parse_unbalanced_raises():
    with pytest.raises(JournalError):
        parse_journal("2026-01-02 Bad\n    assets:bank  $1.00\n    expenses:x  $2.00\n")


def test_parse_garbage_raises():
    with pytest.raises(JournalError):
        parse_journal("this is not a journal\n")


def test_render_round_trip():
    txns = parse_journal(SAMPLE)
    rendered = render_transaction(txns[0])
    reparsed = parse_journal(rendered)
    assert len(reparsed) == 1
    assert reparsed[0].description == "Walmart"
    assert reparsed[0].postings[1].money.amount == Decimal("90.41")


def test_atomic_write_round_trip(tmp_path):
    path = tmp_path / "sub" / "j.journal"
    atomic_write(path, SAMPLE)
    assert path.read_text() == SAMPLE
    assert oct(path.stat().st_mode & 0o777) == "0o600"
