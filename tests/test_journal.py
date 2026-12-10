"""Tests for hl.hl_journal -- journal parsing, include resolution, accounts."""

from __future__ import annotations

import textwrap
from unittest import mock

import pytest

from hl.hl_journal import (
    _HEADER_RE,
    _POSTING_RE,
    _POSTING_NO_AMOUNT_RE,
    collect_accounts,
    find_all_journal_files,
    hledger_accounts,
    parse_journal,
    recategorize_transaction,
)
from hl.hl_models import Posting, Transaction


# ── Sample data ───────────────────────────────────────────────────────

SIMPLE_JOURNAL = textwrap.dedent("""\
    2026-01-10 Walmart
        expenses:food:grocery  $90.41
        assets:bank:checking  -$90.41

    2026-01-12 * Shell Gas Station
        expenses:transportation:fuel  $45.00
        assets:bank:checking  -$45.00

    2026-01-15 ! (1234) Target ; tag:value
        expenses:shopping:general  $33.99
        assets:bank:checking  -$33.99
""")

RECAT_JOURNAL = textwrap.dedent("""\
    2026-03-01 Test Merchant
        assets:bank:checking            -$50.00
        expenses:uncategorized           $50.00
""")


# ── _HEADER_RE ────────────────────────────────────────────────────────


class TestHeaderRegex:
    def test_simple(self):
        m = _HEADER_RE.match("2026-01-10 Walmart")
        assert m is not None
        assert m.group(1) == "2026-01-10"
        assert m.group(4).strip() == "Walmart"

    def test_cleared(self):
        m = _HEADER_RE.match("2026-01-12 * Shell Gas Station")
        assert m is not None
        assert m.group(2) == "*"
        assert m.group(4).strip() == "Shell Gas Station"

    def test_pending(self):
        m = _HEADER_RE.match("2026-01-15 ! Target")
        assert m is not None
        assert m.group(2) == "!"

    def test_code(self):
        m = _HEADER_RE.match("2026-01-15 ! (1234) Target")
        assert m is not None
        assert m.group(3) == "1234"
        assert m.group(4).strip() == "Target"

    def test_comment(self):
        m = _HEADER_RE.match("2026-01-15 Target ; tag:value")
        assert m is not None
        assert m.group(5) == "tag:value"

    def test_full(self):
        m = _HEADER_RE.match("2026-01-15 ! (1234) Target ; tag:value")
        assert m is not None
        assert m.group(1) == "2026-01-15"
        assert m.group(2) == "!"
        assert m.group(3) == "1234"
        assert m.group(4).strip() == "Target"
        assert m.group(5) == "tag:value"

    def test_no_match_posting(self):
        assert _HEADER_RE.match("    expenses:food  $50.00") is None

    def test_no_match_blank(self):
        assert _HEADER_RE.match("") is None

    def test_secondary_date(self):
        m = _HEADER_RE.match("2026-01-15=2026-01-16 Payee")
        assert m is not None
        assert m.group(1) == "2026-01-15"
        assert m.group(4).strip() == "Payee"


# ── _POSTING_RE ───────────────────────────────────────────────────────


class TestPostingRegex:
    def test_standard(self):
        m = _POSTING_RE.match("    expenses:food:grocery  $90.41")
        assert m is not None
        assert m.group(1).strip() == "expenses:food:grocery"
        assert m.group(2).strip() == "$90.41"

    def test_negative(self):
        # _POSTING_RE requires currency symbol before optional minus
        m = _POSTING_RE.match("    assets:bank:checking  $-90.41")
        assert m is not None
        assert m.group(2).strip() == "$-90.41"

    def test_negative_no_currency(self):
        m = _POSTING_RE.match("    assets:bank:checking  -90.41")
        assert m is not None
        assert m.group(2).strip() == "-90.41"

    def test_tab_separator(self):
        m = _POSTING_RE.match("    expenses:food\t$50.00")
        assert m is not None

    def test_no_match_header(self):
        assert _POSTING_RE.match("2026-01-10 Walmart") is None

    def test_no_amount(self):
        m = _POSTING_NO_AMOUNT_RE.match("    assets:bank:checking")
        assert m is not None
        assert m.group(1).strip() == "assets:bank:checking"


# ── parse_journal ─────────────────────────────────────────────────────


class TestParseJournal:
    def test_count(self, tmp_path):
        jf = tmp_path / "test.journal"
        jf.write_text(SIMPLE_JOURNAL)
        txns = parse_journal(str(jf))
        assert len(txns) == 3

    def test_fields(self, tmp_path):
        jf = tmp_path / "test.journal"
        jf.write_text(SIMPLE_JOURNAL)
        txns = parse_journal(str(jf))
        assert txns[0].date == "2026-01-10"
        assert txns[0].description == "Walmart"
        assert len(txns[0].postings) == 2
        assert txns[0].postings[0].account == "expenses:food:grocery"
        assert txns[0].postings[0].amount == "$90.41"

    def test_status(self, tmp_path):
        jf = tmp_path / "test.journal"
        jf.write_text(SIMPLE_JOURNAL)
        txns = parse_journal(str(jf))
        assert txns[1].status == "*"
        assert txns[2].status == "!"

    def test_code_and_comment(self, tmp_path):
        jf = tmp_path / "test.journal"
        jf.write_text(SIMPLE_JOURNAL)
        txns = parse_journal(str(jf))
        assert txns[2].code == "1234"
        assert txns[2].comment == "tag:value"

    def test_tags_parsed(self, tmp_path):
        jf = tmp_path / "test.journal"
        jf.write_text(SIMPLE_JOURNAL)
        txns = parse_journal(str(jf))
        assert txns[2].tags.get("tag") == "value"

    def test_empty_file(self, tmp_path):
        jf = tmp_path / "empty.journal"
        jf.write_text("")
        assert parse_journal(str(jf)) == []

    def test_missing_file(self, tmp_path):
        result = parse_journal(str(tmp_path / "nonexistent.journal"))
        assert result == []

    def test_line_numbers(self, tmp_path):
        jf = tmp_path / "test.journal"
        jf.write_text(SIMPLE_JOURNAL)
        txns = parse_journal(str(jf))
        assert txns[0].line_number == 1
        assert txns[1].line_number == 5
        assert txns[2].line_number == 9

    def test_end_line(self, tmp_path):
        jf = tmp_path / "test.journal"
        jf.write_text(SIMPLE_JOURNAL)
        txns = parse_journal(str(jf))
        assert txns[0].end_line is not None
        assert txns[0].end_line >= txns[0].line_number

    def test_conftest_sample(self, sample_journal):
        txns = parse_journal(str(sample_journal))
        assert len(txns) == 7

    def test_posting_without_amount(self, tmp_path):
        jf = tmp_path / "test.journal"
        jf.write_text(textwrap.dedent("""\
            2026-01-10 Test
                expenses:food:grocery  $50.00
                assets:bank:checking
        """))
        txns = parse_journal(str(jf))
        assert len(txns) == 1
        assert len(txns[0].postings) == 2
        assert txns[0].postings[1].amount == ""


# ── collect_accounts ──────────────────────────────────────────────────


class TestCollectAccounts:
    def test_includes_parent_paths(self, tmp_path):
        jf = tmp_path / "test.journal"
        jf.write_text(SIMPLE_JOURNAL)
        txns = parse_journal(str(jf))
        accts = collect_accounts(txns)
        assert "expenses" in accts
        assert "expenses:food" in accts
        assert "expenses:food:grocery" in accts
        assert "assets" in accts
        assert "assets:bank" in accts

    def test_sorted(self, tmp_path):
        jf = tmp_path / "test.journal"
        jf.write_text(SIMPLE_JOURNAL)
        txns = parse_journal(str(jf))
        accts = collect_accounts(txns)
        assert accts == sorted(accts)

    def test_unique(self, tmp_path):
        jf = tmp_path / "test.journal"
        jf.write_text(SIMPLE_JOURNAL)
        txns = parse_journal(str(jf))
        accts = collect_accounts(txns)
        assert len(accts) == len(set(accts))

    def test_empty(self):
        assert collect_accounts([]) == []


# ── find_all_journal_files ────────────────────────────────────────────


class TestFindAllJournalFiles:
    def test_single_file(self, tmp_path):
        jf = tmp_path / "main.journal"
        jf.write_text("2026-01-10 Test\n    expenses:food  $50.00\n    assets:bank  -$50.00\n")
        files = find_all_journal_files(str(jf))
        assert len(files) == 1

    def test_includes(self, tmp_path):
        sub = tmp_path / "sub.journal"
        sub.write_text("2026-01-10 Sub\n    expenses:food  $10.00\n    assets:bank  -$10.00\n")
        main = tmp_path / "main.journal"
        main.write_text(f"include {sub.name}\n")
        files = find_all_journal_files(str(main))
        assert len(files) == 2

    def test_no_circular(self, tmp_path):
        a = tmp_path / "a.journal"
        b = tmp_path / "b.journal"
        a.write_text(f"include {b.name}\n")
        b.write_text(f"include {a.name}\n")
        files = find_all_journal_files(str(a))
        assert len(files) == 2

    def test_missing_include(self, tmp_path):
        main = tmp_path / "main.journal"
        main.write_text("include nonexistent.journal\n")
        files = find_all_journal_files(str(main))
        assert len(files) == 1


# ── hledger_accounts ─────────────────────────────────────────────────


class TestHledgerAccounts:
    def test_success(self):
        fake_result = mock.Mock()
        fake_result.returncode = 0
        fake_result.stdout = "expenses:food:grocery\nassets:bank:checking\n"
        with mock.patch("hl.hl_journal.subprocess.run", return_value=fake_result):
            accts = hledger_accounts("/tmp/test.journal")
        assert "expenses:food:grocery" in accts
        assert "expenses:food" in accts
        assert "expenses" in accts
        assert "assets:bank:checking" in accts

    def test_failure(self):
        fake_result = mock.Mock()
        fake_result.returncode = 1
        with mock.patch("hl.hl_journal.subprocess.run", return_value=fake_result):
            accts = hledger_accounts("/tmp/test.journal")
        assert accts == []

    def test_hledger_missing(self):
        with mock.patch(
            "hl.hl_journal.subprocess.run",
            side_effect=FileNotFoundError("hledger not found"),
        ):
            accts = hledger_accounts("/tmp/test.journal")
        assert accts == []

    def test_sorted(self):
        fake_result = mock.Mock()
        fake_result.returncode = 0
        fake_result.stdout = "expenses:food\nassets:bank\n"
        with mock.patch("hl.hl_journal.subprocess.run", return_value=fake_result):
            accts = hledger_accounts()
        assert accts == sorted(accts)


# ── recategorize_transaction ──────────────────────────────────────────


class TestRecategorizeTransaction:
    def _make_txn(self, tmp_path):
        jf = tmp_path / "test.journal"
        jf.write_text(RECAT_JOURNAL)
        txns = parse_journal(str(jf))
        assert len(txns) == 1
        return txns[0], jf

    def test_basic(self, tmp_path):
        txn, jf = self._make_txn(tmp_path)
        with mock.patch("hl.hl_journal.hl_import_learn", create=True):
            result = recategorize_transaction(txn, "expenses:food:grocery")
        assert result is True
        new_txns = parse_journal(str(jf))
        assert new_txns[0].postings[1].account == "expenses:food:grocery"

    def test_no_expense_posting(self, tmp_path):
        txn = Transaction(
            date="2026-01-10",
            status="",
            code="",
            description="Test",
            postings=[
                Posting(account="assets:bank:a", amount="$50.00", raw="  assets:bank:a  $50.00"),
                Posting(account="assets:bank:b", amount="-$50.00", raw="  assets:bank:b  -$50.00"),
            ],
            line_number=1,
            file_path=str(tmp_path / "test.journal"),
        )
        result = recategorize_transaction(txn, "expenses:food")
        assert result is False

    def test_preserves_other_transactions(self, tmp_path):
        journal_text = textwrap.dedent("""\
            2026-03-01 Keep Me
                assets:bank:checking            -$10.00
                expenses:food:grocery            $10.00

            2026-03-02 Change Me
                assets:bank:checking            -$50.00
                expenses:uncategorized           $50.00
        """)
        jf = tmp_path / "test.journal"
        jf.write_text(journal_text)
        txns = parse_journal(str(jf))
        with mock.patch("hl.hl_journal.hl_import_learn", create=True):
            recategorize_transaction(txns[1], "expenses:shopping:online")
        new_txns = parse_journal(str(jf))
        assert len(new_txns) == 2
        assert new_txns[0].postings[1].account == "expenses:food:grocery"
        assert new_txns[1].postings[1].account == "expenses:shopping:online"
