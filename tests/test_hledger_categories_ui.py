"""Tests for hl_categories_ui (non-curses pure functions only)"""

import types
import textwrap
from collections import defaultdict
from decimal import Decimal

import pytest

from hl.hl_models import Posting, Transaction, UndoEntry, UndoManager, build_category_tree, flatten_tree
from hl.hl_journal import parse_journal, find_all_journal_files, resolve_journal, collect_accounts, recategorize_transaction
from hl.hl_curses_ui import (truncate_start, AccountCompleter, LineEditor,
    NEW_CATEGORY_SENTINEL, AI_CATEGORY_SENTINEL, AI_THINKING_SENTINEL,
    MODE_COMMAND_PALETTE, MODE_CONFIRM, MODE_HELP, MODE_UNDO_HISTORY,
    VIEW_STARTUP, VIEW_TRANSACTIONS, VIEW_TREE, VIEW_TREE_TRANSACTIONS, VIEW_AI,
    MODE_NORMAL, MODE_SEARCH, MODE_CATEGORY)
from hl.hl_filter import parse_date, filter_transactions, parse_search_query, description_to_search_query, _build_fuzzy_pattern, _is_regex
from hl.hl_categories_ui import CategoriesUI

ui = types.SimpleNamespace(
    Posting=Posting, Transaction=Transaction, UndoEntry=UndoEntry, UndoManager=UndoManager,
    build_category_tree=build_category_tree, flatten_tree=flatten_tree,
    parse_journal=parse_journal, find_all_journal_files=find_all_journal_files,
    resolve_journal=resolve_journal, collect_accounts=collect_accounts,
    recategorize_transaction=recategorize_transaction,
    truncate_start=truncate_start, AccountCompleter=AccountCompleter, LineEditor=LineEditor,
    NEW_CATEGORY_SENTINEL=NEW_CATEGORY_SENTINEL, AI_CATEGORY_SENTINEL=AI_CATEGORY_SENTINEL,
    AI_THINKING_SENTINEL=AI_THINKING_SENTINEL, MODE_COMMAND_PALETTE=MODE_COMMAND_PALETTE,
    MODE_CONFIRM=MODE_CONFIRM, MODE_HELP=MODE_HELP, MODE_UNDO_HISTORY=MODE_UNDO_HISTORY,
    VIEW_STARTUP=VIEW_STARTUP, VIEW_TRANSACTIONS=VIEW_TRANSACTIONS,
    VIEW_TREE=VIEW_TREE, VIEW_TREE_TRANSACTIONS=VIEW_TREE_TRANSACTIONS, VIEW_AI=VIEW_AI,
    MODE_NORMAL=MODE_NORMAL, MODE_SEARCH=MODE_SEARCH, MODE_CATEGORY=MODE_CATEGORY,
    parse_date=parse_date, filter_transactions=filter_transactions,
    parse_search_query=parse_search_query,
    _description_to_search_query=description_to_search_query,
    _build_fuzzy_pattern=_build_fuzzy_pattern, _is_regex=_is_regex,
    CategoriesUI=CategoriesUI,
)


# ---------------------------------------------------------------------------
# Posting dataclass
# ---------------------------------------------------------------------------

class TestPosting:
    def _posting(self, account='expenses:food:grocery', amount='$90.41'):
        return ui.Posting(account=account, amount=amount, raw='')

    def test_is_expense(self):
        assert self._posting('expenses:food:grocery').is_expense
        assert not self._posting('income:salary').is_expense

    def test_is_income(self):
        assert self._posting('income:salary').is_income
        assert not self._posting('expenses:food').is_income

    def test_is_uncategorized(self):
        assert self._posting('expenses:uncategorized').is_uncategorized
        assert not self._posting('expenses:food').is_uncategorized

    def test_numeric_amount(self):
        p = self._posting(amount='$90.41')
        assert p.numeric_amount == Decimal('90.41')

    def test_numeric_amount_negative(self):
        p = self._posting(amount='-$1,234.56')
        assert p.numeric_amount == Decimal('-1234.56')

    def test_numeric_amount_invalid(self):
        p = self._posting(amount='abc')
        assert p.numeric_amount == Decimal('0')


# ---------------------------------------------------------------------------
# Transaction dataclass
# ---------------------------------------------------------------------------

class TestTransaction:
    def _txn(self, postings=None):
        if postings is None:
            postings = [
                ui.Posting(account='assets:bank:prosperity:YMaximum-x0697',
                           amount='$-90.41', raw=''),
                ui.Posting(account='expenses:food:grocery',
                           amount='$90.41', raw=''),
            ]
        return ui.Transaction(
            date='2026-01-15', description='Walmart',
            status='', code='', postings=postings,
            line_number=1, end_line=3, file_path='test.journal',
        )

    def test_category(self):
        txn = self._txn()
        assert txn.category == 'expenses:food:grocery'

    def test_category_no_expense(self):
        txn = self._txn(postings=[
            ui.Posting(account='assets:bank:a', amount='$-100', raw=''),
            ui.Posting(account='assets:bank:b', amount='$100', raw=''),
        ])
        assert txn.category == ''

    def test_amount(self):
        txn = self._txn()
        assert txn.amount == '$90.41'

    def test_numeric_amount(self):
        txn = self._txn()
        assert txn.numeric_amount == Decimal('90.41')

    def test_is_uncategorized(self):
        txn = self._txn(postings=[
            ui.Posting(account='assets:bank', amount='$-50', raw=''),
            ui.Posting(account='expenses:uncategorized', amount='$50', raw=''),
        ])
        assert txn.is_uncategorized

    def test_not_uncategorized(self):
        txn = self._txn()
        assert not txn.is_uncategorized

    def test_expense_posting_index(self):
        txn = self._txn()
        assert txn.expense_posting_index == 1

    def test_expense_posting_index_not_found(self):
        txn = self._txn(postings=[
            ui.Posting(account='assets:bank:a', amount='$-100', raw=''),
            ui.Posting(account='assets:bank:b', amount='$100', raw=''),
        ])
        assert txn.expense_posting_index == -1


# ---------------------------------------------------------------------------
# parse_journal
# ---------------------------------------------------------------------------

class TestParseJournal:
    def test_parses_transactions(self, sample_journal):
        txns = ui.parse_journal(sample_journal)
        assert len(txns) == 7

    def test_transaction_fields(self, sample_journal):
        txns = ui.parse_journal(sample_journal)
        assert txns[0].date == '2026-01-15'
        assert 'Walmart' in txns[0].description
        assert len(txns[0].postings) == 2
        assert txns[0].file_path == sample_journal

    def test_missing_file_returns_empty(self, tmp_path):
        result = ui.parse_journal(str(tmp_path / 'no.journal'))
        assert result == []

    def test_status_parsing(self, tmp_path):
        journal = tmp_path / 'status.journal'
        journal.write_text(textwrap.dedent("""\
            2026-01-15 * Cleared Transaction
                expenses:food  $10.00
                assets:bank    $-10.00

            2026-01-16 ! Pending Transaction
                expenses:food  $20.00
                assets:bank    $-20.00
        """))
        txns = ui.parse_journal(str(journal))
        assert txns[0].status == '*'
        assert txns[1].status == '!'


# ---------------------------------------------------------------------------
# resolve_journal
# ---------------------------------------------------------------------------

class TestResolveJournal:
    def test_returns_arg(self, sample_journal):
        assert ui.resolve_journal(sample_journal) == sample_journal

    def test_env_variable(self, sample_journal, monkeypatch):
        monkeypatch.setenv('LEDGER_FILE', sample_journal)
        assert ui.resolve_journal(None) == sample_journal

    def test_exits_when_not_found(self, tmp_path, monkeypatch):
        monkeypatch.delenv('LEDGER_FILE', raising=False)
        monkeypatch.chdir(tmp_path)
        with pytest.raises(SystemExit):
            ui.resolve_journal(None)


# ---------------------------------------------------------------------------
# find_all_journal_files / _collect_includes
# ---------------------------------------------------------------------------

class TestFindAllJournalFiles:
    def test_single_file(self, sample_journal):
        files = ui.find_all_journal_files(sample_journal)
        assert len(files) == 1

    def test_follows_includes(self, tmp_path):
        child = tmp_path / 'child.journal'
        child.write_text(textwrap.dedent("""\
            2026-01-15 Test
                expenses:food  $10
                assets:bank    $-10
        """))
        parent = tmp_path / 'parent.journal'
        parent.write_text(f"include {child}\n")
        files = ui.find_all_journal_files(str(parent))
        assert len(files) == 2

    def test_handles_cycles(self, tmp_path):
        a = tmp_path / 'a.journal'
        b = tmp_path / 'b.journal'
        a.write_text(f"include {b}\n")
        b.write_text(f"include {a}\n")
        files = ui.find_all_journal_files(str(a))
        assert len(files) == 2


# ---------------------------------------------------------------------------
# collect_accounts
# ---------------------------------------------------------------------------

class TestCollectAccounts:
    def test_collects_unique(self, sample_journal):
        txns = ui.parse_journal(sample_journal)
        accounts = ui.collect_accounts(txns)
        assert 'expenses:food:grocery' in accounts
        assert 'assets:bank:prosperity:YMaximum-x0697' in accounts
        assert accounts == sorted(accounts)


# ---------------------------------------------------------------------------
# build_category_tree / flatten_tree
# ---------------------------------------------------------------------------

class TestCategoryTree:
    def _make_txns(self):
        return [
            ui.Transaction(
                date='2026-01-15', description='a', status='', code='',
                postings=[
                    ui.Posting(account='assets:bank', amount='$-50', raw=''),
                    ui.Posting(account='expenses:food:grocery', amount='$50', raw=''),
                ],
                line_number=1, end_line=3, file_path='',
            ),
            ui.Transaction(
                date='2026-01-16', description='b', status='', code='',
                postings=[
                    ui.Posting(account='assets:bank', amount='$-20', raw=''),
                    ui.Posting(account='expenses:food:dining', amount='$20', raw=''),
                ],
                line_number=4, end_line=6, file_path='',
            ),
            ui.Transaction(
                date='2026-01-17', description='c', status='', code='',
                postings=[
                    ui.Posting(account='assets:bank', amount='$-100', raw=''),
                    ui.Posting(account='expenses:uncategorized', amount='$100', raw=''),
                ],
                line_number=7, end_line=9, file_path='',
            ),
        ]

    def test_build_tree_structure(self):
        root = ui.build_category_tree(self._make_txns())
        assert 'expenses' in root.children
        assert 'food' in root.children['expenses'].children

    def test_propagated_totals(self):
        root = ui.build_category_tree(self._make_txns())
        expenses = root.children['expenses']
        assert expenses.transaction_count == 3

    def test_flatten_uncategorized_first(self):
        root = ui.build_category_tree(self._make_txns())
        root.children['expenses'].expanded = True
        rows = ui.flatten_tree(root)
        exp_node = rows[0]
        assert exp_node.name == 'expenses'
        exp_node.expanded = True
        rows2 = ui.flatten_tree(root)
        names = [r.name for r in rows2]
        uncat_idx = names.index('uncategorized') if 'uncategorized' in names else -1
        food_idx = names.index('food') if 'food' in names else -1
        if uncat_idx >= 0 and food_idx >= 0:
            assert uncat_idx < food_idx


# ---------------------------------------------------------------------------
# recategorize_transaction
# ---------------------------------------------------------------------------

class TestRecategorizeTransaction:
    def test_successful_recategorize(self, tmp_path):
        journal = tmp_path / 'recat.journal'
        journal.write_text(textwrap.dedent("""\
            2026-01-15 Walmart
                assets:bank:prosperity:YMaximum-x0697         $-90.41
                expenses:uncategorized                         $90.41
        """))
        txns = ui.parse_journal(str(journal))
        assert len(txns) == 1
        result = ui.recategorize_transaction(txns[0], 'expenses:food:grocery')
        assert result is True
        content = journal.read_text()
        assert 'expenses:food:grocery' in content
        assert 'expenses:uncategorized' not in content

    def test_no_expense_posting(self, tmp_path):
        journal = tmp_path / 'noexp.journal'
        journal.write_text(textwrap.dedent("""\
            2026-01-15 Transfer
                assets:bank:a    $-100.00
                assets:bank:b    $100.00
        """))
        txns = ui.parse_journal(str(journal))
        result = ui.recategorize_transaction(txns[0], 'expenses:food')
        assert result is False

    def test_whitespace_alignment_short_category(self, tmp_path):
        journal = tmp_path / 'align.journal'
        journal.write_text(
            "2026-01-15 Walmart\n"
            "    assets:bank:prosperity:YMaximum-x0697         $-90.41\n"
            "    expenses:uncategorized                         $90.41\n"
        )
        txns = ui.parse_journal(str(journal))
        assert len(txns) == 1
        result = ui.recategorize_transaction(txns[0], 'expenses:food:grocery')
        assert result is True
        content = journal.read_text()
        lines = content.splitlines()
        asset_line = [l for l in lines if 'assets:bank' in l][0]
        expense_line = [l for l in lines if 'expenses:food:grocery' in l][0]
        asset_dollar = asset_line.index('$')
        expense_dollar = expense_line.index('$')
        assert asset_dollar == expense_dollar

    def test_whitespace_alignment_long_category(self, tmp_path):
        journal = tmp_path / 'long.journal'
        journal.write_text(
            "2026-01-15 Walmart\n"
            "    assets:bank:prosperity:YMaximum-x0697         $-90.41\n"
            "    expenses:uncategorized                         $90.41\n"
        )
        txns = ui.parse_journal(str(journal))
        long_cat = 'expenses:children:activities:soccer:league:registration'
        result = ui.recategorize_transaction(txns[0], long_cat)
        assert result is True
        content = journal.read_text()
        lines = content.splitlines()
        expense_line = [l for l in lines if long_cat in l][0]
        assert long_cat + '   $90.41' in expense_line


# ---------------------------------------------------------------------------
# truncate_start
# ---------------------------------------------------------------------------

class TestTruncateStart:
    def test_short_string(self):
        assert ui.truncate_start('foo', 10) == 'foo'

    def test_exact_fit(self):
        assert ui.truncate_start('abcdef', 6) == 'abcdef'

    def test_truncation(self):
        assert ui.truncate_start('expenses:food:grocery', 15) == '..:food:grocery'

    def test_very_short_maxlen(self):
        assert ui.truncate_start('abcdef', 3) == 'def'

    def test_empty_string(self):
        assert ui.truncate_start('', 5) == ''


# ---------------------------------------------------------------------------
# parse_date
# ---------------------------------------------------------------------------

class TestParseDate:
    def test_iso(self):
        d = ui.parse_date('2026-01-15')
        assert d is not None
        assert d.year == 2026 and d.month == 1 and d.day == 15

    def test_year_month(self):
        d = ui.parse_date('2026-01')
        assert d is not None
        assert d.year == 2026 and d.month == 1

    def test_invalid(self):
        assert ui.parse_date('not-a-date') is None


# ---------------------------------------------------------------------------
# parse_search_query
# ---------------------------------------------------------------------------

class TestParseSearchQuery:
    def test_category_filters(self):
        cats, amts, terms = ui.parse_search_query('#food walmart')
        assert cats == ['food']
        assert amts == []
        assert terms == ['walmart']

    def test_multiple_categories(self):
        cats, amts, terms = ui.parse_search_query('#food #grocery')
        assert cats == ['food', 'grocery']
        assert amts == []
        assert terms == []

    def test_no_filters(self):
        cats, amts, terms = ui.parse_search_query('walmart groceries')
        assert cats == []
        assert amts == []
        assert terms == ['walmart', 'groceries']

    def test_amount_filters(self):
        cats, amts, terms = ui.parse_search_query('$90 walmart')
        assert cats == []
        assert amts == ['90']
        assert terms == ['walmart']

    def test_amount_and_category(self):
        cats, amts, terms = ui.parse_search_query('#food $1234')
        assert cats == ['food']
        assert amts == ['1234']
        assert terms == []

    def test_bare_dollar_stays_text(self):
        cats, amts, terms = ui.parse_search_query('$ walmart')
        assert cats == []
        assert amts == []
        assert terms == ['$', 'walmart']


# ---------------------------------------------------------------------------
# filter_transactions
# ---------------------------------------------------------------------------

class TestFilterTransactions:
    def _txns(self):
        return [
            ui.Transaction(
                date='2026-01-15', description='Walmart', status='', code='',
                postings=[
                    ui.Posting(account='assets:bank', amount='$-50', raw=''),
                    ui.Posting(account='expenses:food:grocery', amount='$50', raw=''),
                ],
                line_number=1, end_line=3, file_path='',
            ),
            ui.Transaction(
                date='2026-02-01', description='Amazon', status='', code='',
                postings=[
                    ui.Posting(account='assets:bank', amount='$-100', raw=''),
                    ui.Posting(account='expenses:uncategorized', amount='$100', raw=''),
                ],
                line_number=4, end_line=6, file_path='',
            ),
        ]

    def test_no_filter(self):
        assert len(ui.filter_transactions(self._txns())) == 2

    def test_begin_filter(self):
        result = ui.filter_transactions(self._txns(), begin='2026-02')
        assert len(result) == 1
        assert result[0].description == 'Amazon'

    def test_end_filter(self):
        result = ui.filter_transactions(self._txns(), end='2026-02')
        assert len(result) == 1
        assert result[0].description == 'Walmart'

    def test_uncategorized_only(self):
        result = ui.filter_transactions(self._txns(), uncategorized_only=True)
        assert len(result) == 1
        assert result[0].description == 'Amazon'

    def test_category_filter(self):
        result = ui.filter_transactions(self._txns(),
                                        category_filter='expenses:food')
        assert len(result) == 1

    def test_query_filter(self):
        result = ui.filter_transactions(self._txns(), query='Walmart')
        assert len(result) == 1

    def test_category_hash_filter(self):
        result = ui.filter_transactions(self._txns(), query='#food')
        assert len(result) == 1
        assert result[0].description == 'Walmart'

    def test_amount_dollar_filter(self):
        result = ui.filter_transactions(self._txns(), query='$50')
        assert len(result) == 1
        assert result[0].description == 'Walmart'

    def test_amount_dollar_filter_100(self):
        result = ui.filter_transactions(self._txns(), query='$100')
        assert len(result) == 1
        assert result[0].description == 'Amazon'

    def test_amount_dollar_with_text(self):
        result = ui.filter_transactions(self._txns(), query='$50 Walmart')
        assert len(result) == 1
        assert result[0].description == 'Walmart'

    def test_amount_dollar_no_match(self):
        result = ui.filter_transactions(self._txns(), query='$999')
        assert len(result) == 0
# _is_regex / _build_fuzzy_pattern
# ---------------------------------------------------------------------------

class TestRegexHelpers:
    def test_is_regex_true(self):
        assert ui._is_regex('foo.*bar')
        assert ui._is_regex('foo[0-9]')

    def test_is_regex_false(self):
        assert not ui._is_regex('walmart')
        assert not ui._is_regex('food grocery')

    def test_build_fuzzy_pattern(self):
        import re
        pattern = ui._build_fuzzy_pattern('wal')
        compiled = re.compile(pattern, re.IGNORECASE)
        assert compiled.search('W-a-l-mart')
        assert compiled.search('walmart')


# ---------------------------------------------------------------------------
# UndoEntry / UndoManager
# ---------------------------------------------------------------------------

class TestUndoEntry:
    def test_fields(self):
        entry = ui.UndoEntry(
            old_account='expenses:uncategorized',
            new_account='expenses:food:grocery',
            file_path='test.journal',
            line_number=10,
            txn_date='2026-01-15',
            txn_description='Walmart',
        )
        assert entry.old_account == 'expenses:uncategorized'
        assert entry.new_account == 'expenses:food:grocery'
        assert entry.timestamp > 0

    def test_default_timestamp(self):
        e1 = ui.UndoEntry('a', 'b', 'f', 1, 'd', 'desc')
        e2 = ui.UndoEntry('a', 'b', 'f', 1, 'd', 'desc')
        assert abs(e1.timestamp - e2.timestamp) < 1.0


class TestUndoManager:
    def test_initial_state(self):
        mgr = ui.UndoManager()
        assert mgr.undo_count == 0
        assert mgr.redo_count == 0
        assert mgr.all_entries == []

    def test_push_and_undo(self):
        mgr = ui.UndoManager()
        entries = [ui.UndoEntry('a', 'b', 'f', 1, 'd', 'desc')]
        mgr.push_undo(entries)
        assert mgr.undo_count == 1
        popped = mgr.pop_undo()
        assert popped == entries
        assert mgr.undo_count == 0
        assert mgr.redo_count == 1

    def test_undo_then_redo(self):
        mgr = ui.UndoManager()
        entries = [ui.UndoEntry('a', 'b', 'f', 1, 'd', 'desc')]
        mgr.push_undo(entries)
        mgr.pop_undo()
        assert mgr.redo_count == 1
        restored = mgr.pop_redo()
        assert restored == entries
        assert mgr.undo_count == 1
        assert mgr.redo_count == 0

    def test_push_clears_redo(self):
        mgr = ui.UndoManager()
        mgr.push_undo([ui.UndoEntry('a', 'b', 'f', 1, 'd', 'desc')])
        mgr.pop_undo()
        assert mgr.redo_count == 1
        mgr.push_undo([ui.UndoEntry('x', 'y', 'f', 2, 'd', 'desc2')])
        assert mgr.redo_count == 0

    def test_pop_undo_empty(self):
        mgr = ui.UndoManager()
        assert mgr.pop_undo() == []

    def test_pop_redo_empty(self):
        mgr = ui.UndoManager()
        assert mgr.pop_redo() == []

    def test_all_entries_property(self):
        mgr = ui.UndoManager()
        mgr.push_undo([ui.UndoEntry('a', 'b', 'f', 1, 'd', 'desc')])
        mgr.push_undo([ui.UndoEntry('c', 'd', 'f', 2, 'd', 'desc')])
        mgr.pop_undo()
        entries = mgr.all_entries
        assert len(entries) == 2

    def test_batch_undo(self):
        mgr = ui.UndoManager()
        batch = [
            ui.UndoEntry('a1', 'b1', 'f', 1, 'd', 'desc'),
            ui.UndoEntry('a2', 'b2', 'f', 2, 'd', 'desc'),
        ]
        mgr.push_undo(batch)
        popped = mgr.pop_undo()
        assert len(popped) == 2

    def test_interleaved_undo_redo(self):
        mgr = ui.UndoManager()
        mgr.push_undo([ui.UndoEntry('a', 'b', 'f', 1, 'd', 'desc1')])
        mgr.push_undo([ui.UndoEntry('c', 'd', 'f', 2, 'd', 'desc2')])
        mgr.push_undo([ui.UndoEntry('e', 'f_', 'f', 3, 'd', 'desc3')])

        mgr.pop_undo()
        mgr.pop_undo()
        assert mgr.undo_count == 1
        assert mgr.redo_count == 2

        mgr.pop_redo()
        assert mgr.undo_count == 2
        assert mgr.redo_count == 1


# ---------------------------------------------------------------------------
# AccountCompleter with prefix
# ---------------------------------------------------------------------------

class TestAccountCompleterPrefix:
    def test_no_prefix(self):
        c = ui.AccountCompleter(['expenses:food:grocery', 'expenses:food:dining'])
        assert c.prefix == ''

    def test_prefix_stored(self):
        c = ui.AccountCompleter(
            ['expenses:food:grocery', 'expenses:food:dining'],
            prefix='expenses:food')
        assert c.prefix == 'expenses:food'

    def test_get_selection_new_category_with_prefix(self):
        c = ui.AccountCompleter(
            ['expenses:food:grocery', 'expenses:food:dining'],
            prefix='expenses:food')
        c.input_text = 'takeout'
        c.matches = [ui.NEW_CATEGORY_SENTINEL]
        c.selected = 0
        sel = c.get_selection()
        assert sel == 'expenses:food:takeout'

    def test_get_selection_new_category_already_prefixed(self):
        c = ui.AccountCompleter(
            ['expenses:food:grocery'],
            prefix='expenses:food')
        c.input_text = 'expenses:food:bakery'
        c.matches = [ui.NEW_CATEGORY_SENTINEL]
        c.selected = 0
        sel = c.get_selection()
        assert sel == 'expenses:food:bakery'

    def test_get_selection_regular_account(self):
        c = ui.AccountCompleter(['expenses:food:grocery'], prefix='expenses:food')
        c.update('gro')
        c.selected = 0
        sel = c.get_selection()
        assert sel == 'expenses:food:grocery'

    def test_get_selection_ai_suggestion(self):
        c = ui.AccountCompleter(['expenses:food:grocery'])
        c.ai_suggestion = 'expenses:food:dining'
        c.update('')
        sentinel_prefix = ui.AI_CATEGORY_SENTINEL + ': '
        for i, m in enumerate(c.matches):
            if m.startswith(sentinel_prefix):
                c.selected = i
                break
        sel = c.get_selection()
        assert sel == 'expenses:food:dining'

    def test_get_selection_ai_thinking(self):
        c = ui.AccountCompleter(['expenses:food:grocery'])
        c.ai_thinking = True
        c.update('')
        c.selected = 0
        sel = c.get_selection()
        assert sel == ''

    def test_get_selection_empty_matches_with_prefix(self):
        """When matches list is empty, prefix should still be prepended."""
        c = ui.AccountCompleter([], prefix='expenses:children:activities')
        c.input_text = 'birthday'
        c.matches = []
        sel = c.get_selection()
        assert sel == 'expenses:children:activities:birthday'

    def test_get_selection_empty_matches_already_prefixed(self):
        """When input already has prefix, don't double-prepend."""
        c = ui.AccountCompleter([], prefix='expenses:children:activities')
        c.input_text = 'expenses:children:activities:birthday'
        c.matches = []
        sel = c.get_selection()
        assert sel == 'expenses:children:activities:birthday'

    def test_get_selection_empty_matches_no_prefix(self):
        """When no prefix set, return raw input."""
        c = ui.AccountCompleter([])
        c.input_text = 'birthday'
        c.matches = []
        sel = c.get_selection()
        assert sel == 'birthday'


# ---------------------------------------------------------------------------
# Parent category computation
# ---------------------------------------------------------------------------

class TestParentCategory:
    def test_single_segment(self):
        assert ':'.join('expenses'.split(':')[:-1]) == ''

    def test_two_segments(self):
        assert ':'.join('expenses:food'.split(':')[:-1]) == 'expenses'

    def test_deep_nesting(self):
        cat = 'expenses:children:activities:traillife'
        parent = ':'.join(cat.split(':')[:-1])
        assert parent == 'expenses:children:activities'

    def test_empty_string(self):
        assert ':'.join(''.split(':')[:-1]) == ''


# ---------------------------------------------------------------------------
# _fmt_tool_args (static method on CategoriesUI)
# ---------------------------------------------------------------------------

class TestFmtToolArgs:
    def test_empty_dict(self):
        assert ui.CategoriesUI._fmt_tool_args({}) == ''

    def test_bool_true(self):
        result = ui.CategoriesUI._fmt_tool_args({'monthly': True})
        assert result == 'monthly'

    def test_bool_false_excluded(self):
        result = ui.CategoriesUI._fmt_tool_args({'flat': False})
        assert result == ''

    def test_string_value(self):
        result = ui.CategoriesUI._fmt_tool_args({'query': 'expenses'})
        assert 'query="expenses"' in result

    def test_numeric_value(self):
        result = ui.CategoriesUI._fmt_tool_args({'depth': 3})
        assert 'depth=3' in result

    def test_mixed_types(self):
        result = ui.CategoriesUI._fmt_tool_args({
            'monthly': True, 'depth': 2, 'query': 'food',
        })
        assert 'monthly' in result
        assert 'depth=2' in result
        assert 'query="food"' in result


# ---------------------------------------------------------------------------
# LineEditor
# ---------------------------------------------------------------------------

class TestLineEditor:
    def _make(self, text=''):
        return ui.LineEditor(text)

    def test_initial_state(self):
        ed = self._make()
        assert ed.text == ''
        assert ed.cursor == 0

    def test_initial_with_text(self):
        ed = self._make('hello')
        assert ed.text == 'hello'
        assert ed.cursor == 5

    def test_printable_insert(self):
        ed = self._make()
        ed.handle_key(ord('a'))
        assert ed.text == 'a'
        assert ed.cursor == 1

    def test_backspace(self):
        ed = self._make('ab')
        ed.handle_key(127)
        assert ed.text == 'a'

    def test_ctrl_a_beginning(self):
        ed = self._make('hello')
        ed.handle_key(1)  # C-a
        assert ed.cursor == 0

    def test_ctrl_e_end(self):
        ed = self._make('hello')
        ed.cursor = 0
        ed.handle_key(5)  # C-e
        assert ed.cursor == 5

    def test_ctrl_k_kill(self):
        ed = self._make('hello')
        ed.cursor = 2
        ed.handle_key(11)  # C-k
        assert ed.text == 'he'
        assert ed.kill_ring == 'llo'

    def test_ctrl_u_kill_backward(self):
        ed = self._make('hello')
        ed.cursor = 3
        ed.handle_key(21)  # C-u
        assert ed.text == 'lo'
        assert ed.cursor == 0

    def test_ctrl_y_yank(self):
        ed = self._make('hello')
        ed.cursor = 5
        ed.handle_key(11)  # C-k (nothing to kill at end)
        ed.cursor = 0
        ed.handle_key(11)  # C-k (kill everything)
        assert ed.kill_ring == 'hello'
        ed.handle_key(25)  # C-y
        assert ed.text == 'hello'

    def test_submit(self):
        ed = self._make('hello')
        result = ed.handle_key(ord('\n'))
        assert result == 'submit'

    def test_cancel(self):
        ed = self._make('hello')
        result = ed.handle_key(27)
        assert result == 'cancel'

    def test_printable_returns_none(self):
        ed = self._make()
        result = ed.handle_key(ord('x'))
        assert result is None

    def test_ctrl_f_forward(self):
        ed = self._make('hello')
        ed.cursor = 0
        ed.handle_key(6)  # C-f
        assert ed.cursor == 1

    def test_ctrl_b_backward(self):
        ed = self._make('hello')
        ed.handle_key(2)  # C-b
        assert ed.cursor == 4

    def test_ctrl_d_delete(self):
        ed = self._make('abc')
        ed.cursor = 1
        ed.handle_key(4)  # C-d
        assert ed.text == 'ac'

    def test_ctrl_w_kill_word(self):
        ed = self._make('hello world')
        ed.handle_key(23)  # C-w
        assert ed.text == 'hello '
        assert ed.kill_ring == 'world'


# ---------------------------------------------------------------------------
# AccountCompleter.update
# ---------------------------------------------------------------------------

class TestAccountCompleterUpdate:
    def test_empty_input_shows_all(self):
        accounts = ['expenses:food:grocery', 'expenses:food:dining']
        c = ui.AccountCompleter(accounts)
        c.update('')
        assert len(c.matches) == 2

    def test_filter_by_substring(self):
        accounts = ['expenses:food:grocery', 'expenses:food:dining',
                     'expenses:transportation:fuel']
        c = ui.AccountCompleter(accounts)
        c.update('food')
        assert all('food' in m for m in c.matches)

    def test_new_category_sentinel_shown(self):
        accounts = ['expenses:food:grocery']
        c = ui.AccountCompleter(accounts)
        c.update('expenses:food:newcat')
        assert ui.NEW_CATEGORY_SENTINEL in c.matches

    def test_new_category_not_shown_without_colon(self):
        accounts = ['expenses:food:grocery']
        c = ui.AccountCompleter(accounts)
        c.update('newcat')
        assert ui.NEW_CATEGORY_SENTINEL not in c.matches

    def test_new_category_not_shown_for_existing(self):
        accounts = ['expenses:food:grocery']
        c = ui.AccountCompleter(accounts)
        c.update('expenses:food:grocery')
        assert ui.NEW_CATEGORY_SENTINEL not in c.matches

    def test_ai_thinking_sentinel(self):
        accounts = ['expenses:food:grocery']
        c = ui.AccountCompleter(accounts)
        c.ai_thinking = True
        c.update('')
        assert ui.AI_THINKING_SENTINEL in c.matches

    def test_ai_suggestion_sentinel(self):
        accounts = ['expenses:food:grocery']
        c = ui.AccountCompleter(accounts)
        c.ai_suggestion = 'expenses:food:dining'
        c.update('')
        found = [m for m in c.matches if m.startswith(ui.AI_CATEGORY_SENTINEL)]
        assert len(found) == 1

    def test_fuzzy_match(self):
        accounts = ['expenses:food:grocery', 'expenses:food:dining']
        c = ui.AccountCompleter(accounts)
        c.update('exp gro')
        assert 'expenses:food:grocery' in c.matches


# ---------------------------------------------------------------------------
# View / Mode constants
# ---------------------------------------------------------------------------

class TestConstants:
    def test_view_constants_exist(self):
        assert hasattr(ui, 'VIEW_STARTUP')
        assert hasattr(ui, 'VIEW_TRANSACTIONS')
        assert hasattr(ui, 'VIEW_TREE')
        assert hasattr(ui, 'VIEW_TREE_TRANSACTIONS')
        assert hasattr(ui, 'VIEW_AI')

    def test_mode_constants_exist(self):
        assert hasattr(ui, 'MODE_NORMAL')
        assert hasattr(ui, 'MODE_SEARCH')
        assert hasattr(ui, 'MODE_CATEGORY')
        assert hasattr(ui, 'MODE_CONFIRM')
        assert hasattr(ui, 'MODE_HELP')
        assert hasattr(ui, 'MODE_UNDO_HISTORY')
        assert hasattr(ui, 'MODE_COMMAND_PALETTE')

    def test_menu_items_has_entries(self):
        assert len(ui.CategoriesUI.MENU_ITEMS) >= 2
        names = [item[0] for item in ui.CategoriesUI.MENU_ITEMS]
        assert 'Transaction List' in names
        assert 'Category Tree' in names


# ---------------------------------------------------------------------------
# _description_to_search_query
# ---------------------------------------------------------------------------

class TestDescriptionToSearchQuery:
    def test_strips_special_characters(self):
        result = ui._description_to_search_query('Walmart.com #1234')
        assert '#' not in result
        assert '.' not in result

    def test_removes_short_tokens(self):
        result = ui._description_to_search_query('AB CD EFG HIJ')
        assert 'AB' not in result
        assert 'CD' not in result
        assert 'EFG' in result
        assert 'HIJ' in result

    def test_removes_noise_words(self):
        result = ui._description_to_search_query('Debit Card Sig Purchase Walmart')
        assert 'Debit' not in result.split()
        assert 'Card' not in result.split()
        assert 'Sig' not in result.split()
        assert 'Purchase' not in result.split()
        assert 'Walmart' in result

    def test_removes_pure_digit_tokens(self):
        result = ui._description_to_search_query('Walmart 12345 Bentonville')
        assert '12345' not in result
        assert 'Walmart' in result
        assert 'Bentonville' in result

    def test_preserves_meaningful_words(self):
        result = ui._description_to_search_query('Sig Walmart.com BENTONVILLE AR #1919')
        assert 'Walmart' in result

    def test_empty_description(self):
        assert ui._description_to_search_query('') == ''

    def test_all_noise_returns_empty(self):
        result = ui._description_to_search_query('Debit Card - Sig #0')
        assert result == ''

    def test_real_bank_description(self):
        desc = 'Debit Card - Sig Walmart.com BENTONVILLE AR #1919 #0'
        result = ui._description_to_search_query(desc)
        words = result.split()
        assert 'Walmart' in words or 'Walmartcom' in words or any('Walmart' in w for w in words)

    def test_spaces_collapsed(self):
        result = ui._description_to_search_query('Hello   World')
        assert '  ' not in result

    def test_mixed_case_noise_removal(self):
        result = ui._description_to_search_query('DEBIT CARD TARGET')
        assert 'DEBIT' not in result.split()
        assert 'CARD' not in result.split()
        assert 'TARGET' in result


# ---------------------------------------------------------------------------
# CTRL+ALT+P command palette hotkey
# ---------------------------------------------------------------------------

class TestCommandPaletteHotkey:
    def test_help_text_shows_ctrl_alt_p_in_list(self):
        app = ui.CategoriesUI.__new__(ui.CategoriesUI)
        lines = app._list_help_lines()
        text = '\n'.join(str(pair) for pair in lines)
        assert 'C-M-p' in text

    def test_help_text_shows_ctrl_alt_p_in_tree(self):
        app = ui.CategoriesUI.__new__(ui.CategoriesUI)
        lines = app._tree_help_lines()
        text = '\n'.join(str(pair) for pair in lines)
        assert 'C-M-p' in text

    def test_help_text_shows_ctrl_alt_p_in_tree_txn(self):
        app = ui.CategoriesUI.__new__(ui.CategoriesUI)
        lines = app._tree_txn_help_lines()
        text = '\n'.join(str(pair) for pair in lines)
        assert 'C-M-p' in text

    def test_help_text_does_not_mention_ctrl_space(self):
        app = ui.CategoriesUI.__new__(ui.CategoriesUI)
        for method in [app._list_help_lines, app._tree_help_lines,
                       app._tree_txn_help_lines]:
            lines = method()
            text = '\n'.join(str(pair) for pair in lines)
            assert 'C-Space' not in text

    def test_colon_still_listed(self):
        app = ui.CategoriesUI.__new__(ui.CategoriesUI)
        lines = app._list_help_lines()
        text = '\n'.join(str(pair) for pair in lines)
        assert ':' in text

    def test_mode_command_palette_constant(self):
        assert ui.MODE_COMMAND_PALETTE == 'command_palette'
