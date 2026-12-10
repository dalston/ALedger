"""Tests for hl.hl_journal.split_transaction."""
from __future__ import annotations

import textwrap

import pytest

from hl.hl_journal import split_transaction
from hl.hl_models import Posting, Transaction


def _make_journal(tmp_path, content: str) -> str:
    """Write *content* to a journal file and return the path."""
    p = tmp_path / "test.journal"
    p.write_text(textwrap.dedent(content))
    return str(p)


def _make_txn(file_path: str, *, line_number: int = 1, end_line: int = 3,
              description: str = "Walmart", date: str = "2026-01-15",
              postings: list | None = None) -> Transaction:
    if postings is None:
        postings = [
            Posting(account="assets:bank:prosperity:YMaximum-x0697",
                    amount="$-100.00",
                    raw="    assets:bank:prosperity:YMaximum-x0697  $-100.00"),
            Posting(account="expenses:uncategorized",
                    amount="$100.00",
                    raw="    expenses:uncategorized                 $100.00"),
        ]
    return Transaction(
        date=date,
        description=description,
        status="",
        code="",
        postings=postings,
        line_number=line_number,
        end_line=end_line,
        raw_lines=[],
        file_path=file_path,
    )


class TestSplitTransactionSuccess:
    """Successful two-way and three-way splits."""

    def test_two_way_split(self, tmp_path):
        content = """\
        2026-01-15 Walmart
            assets:bank:prosperity:YMaximum-x0697  $-100.00
            expenses:uncategorized                 $100.00
        """
        fp = _make_journal(tmp_path, content)
        txn = _make_txn(fp)
        result = split_transaction(txn, [
            ("expenses:food:grocery", "$60.00"),
            ("expenses:household:postage", "$40.00"),
        ])
        assert result is True
        text = (tmp_path / "test.journal").read_text()
        assert "expenses:food:grocery" in text
        assert "expenses:household:postage" in text
        assert "$60.00" in text
        assert "$40.00" in text
        assert "expenses:uncategorized" not in text

    def test_three_way_split(self, tmp_path):
        content = """\
        2026-01-15 Target
            assets:bank:prosperity:YMaximum-x0697  $-90.00
            expenses:uncategorized                 $90.00
        """
        fp = _make_journal(tmp_path, content)
        txn = _make_txn(fp, description="Target")
        txn.postings = [
            Posting(account="assets:bank:prosperity:YMaximum-x0697",
                    amount="$-90.00",
                    raw="    assets:bank:prosperity:YMaximum-x0697  $-90.00"),
            Posting(account="expenses:uncategorized",
                    amount="$90.00",
                    raw="    expenses:uncategorized                 $90.00"),
        ]
        result = split_transaction(txn, [
            ("expenses:food:grocery", "$30.00"),
            ("expenses:children:clothing", "$25.00"),
            ("expenses:household:postage", "$35.00"),
        ])
        assert result is True
        text = (tmp_path / "test.journal").read_text()
        assert "expenses:food:grocery" in text
        assert "expenses:children:clothing" in text
        assert "expenses:household:postage" in text

    def test_postings_updated_in_place(self, tmp_path):
        content = """\
        2026-01-15 Walmart
            assets:bank:prosperity:YMaximum-x0697  $-100.00
            expenses:uncategorized                 $100.00
        """
        fp = _make_journal(tmp_path, content)
        txn = _make_txn(fp)
        split_transaction(txn, [
            ("expenses:food:grocery", "$60.00"),
            ("expenses:household:postage", "$40.00"),
        ])
        accounts = [p.account for p in txn.postings]
        assert "expenses:food:grocery" in accounts
        assert "expenses:household:postage" in accounts
        assert "expenses:uncategorized" not in accounts
        assert len(txn.postings) == 3

    def test_preserves_other_transactions(self, tmp_path):
        content = """\
        2026-01-10 Before
            assets:bank:prosperity:YMaximum-x0697  $-20.00
            expenses:food:dining                   $20.00

        2026-01-15 Walmart
            assets:bank:prosperity:YMaximum-x0697  $-100.00
            expenses:uncategorized                 $100.00

        2026-01-20 After
            assets:bank:prosperity:YMaximum-x0697  $-15.00
            expenses:food:coffee                   $15.00
        """
        fp = _make_journal(tmp_path, content)
        txn = _make_txn(fp, line_number=6, end_line=8)
        result = split_transaction(txn, [
            ("expenses:food:grocery", "$60.00"),
            ("expenses:household:postage", "$40.00"),
        ])
        assert result is True
        text = (tmp_path / "test.journal").read_text()
        assert "2026-01-10 Before" in text
        assert "expenses:food:dining" in text
        assert "2026-01-20 After" in text
        assert "expenses:food:coffee" in text


class TestSplitTransactionValidation:
    """Rejected inputs."""

    def test_amounts_not_summing(self, tmp_path):
        content = """\
        2026-01-15 Walmart
            assets:bank:prosperity:YMaximum-x0697  $-100.00
            expenses:uncategorized                 $100.00
        """
        fp = _make_journal(tmp_path, content)
        txn = _make_txn(fp)
        result = split_transaction(txn, [
            ("expenses:food:grocery", "$60.00"),
            ("expenses:household:postage", "$30.00"),
        ])
        assert result is False

    def test_fewer_than_two_splits(self, tmp_path):
        content = """\
        2026-01-15 Walmart
            assets:bank:prosperity:YMaximum-x0697  $-100.00
            expenses:uncategorized                 $100.00
        """
        fp = _make_journal(tmp_path, content)
        txn = _make_txn(fp)
        result = split_transaction(txn, [
            ("expenses:food:grocery", "$100.00"),
        ])
        assert result is False

    def test_empty_splits(self, tmp_path):
        content = """\
        2026-01-15 Walmart
            assets:bank:prosperity:YMaximum-x0697  $-100.00
            expenses:uncategorized                 $100.00
        """
        fp = _make_journal(tmp_path, content)
        txn = _make_txn(fp)
        assert split_transaction(txn, []) is False

    def test_no_expense_posting(self, tmp_path):
        content = """\
        2026-01-15 Transfer
            assets:bank:prosperity:YMaximum-x0697  $-50.00
            assets:bank:other                      $50.00
        """
        fp = _make_journal(tmp_path, content)
        txn = _make_txn(fp, postings=[
            Posting(account="assets:bank:prosperity:YMaximum-x0697",
                    amount="$-50.00",
                    raw="    assets:bank:prosperity:YMaximum-x0697  $-50.00"),
            Posting(account="assets:bank:other",
                    amount="$50.00",
                    raw="    assets:bank:other                      $50.00"),
        ])
        assert split_transaction(txn, [
            ("expenses:food:grocery", "$25.00"),
            ("expenses:food:dining", "$25.00"),
        ]) is False

    def test_invalid_amount_string(self, tmp_path):
        content = """\
        2026-01-15 Walmart
            assets:bank:prosperity:YMaximum-x0697  $-100.00
            expenses:uncategorized                 $100.00
        """
        fp = _make_journal(tmp_path, content)
        txn = _make_txn(fp)
        assert split_transaction(txn, [
            ("expenses:food:grocery", "not-a-number"),
            ("expenses:food:dining", "$100.00"),
        ]) is False

    def test_file_not_modified_on_failure(self, tmp_path):
        content = """\
        2026-01-15 Walmart
            assets:bank:prosperity:YMaximum-x0697  $-100.00
            expenses:uncategorized                 $100.00
        """
        fp = _make_journal(tmp_path, content)
        original = (tmp_path / "test.journal").read_text()
        txn = _make_txn(fp)
        split_transaction(txn, [
            ("expenses:food:grocery", "$60.00"),
            ("expenses:household:postage", "$30.00"),
        ])
        assert (tmp_path / "test.journal").read_text() == original
