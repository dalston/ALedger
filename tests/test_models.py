"""Tests for hl.hl_models — core domain objects and utilities."""

from decimal import Decimal

import pytest

from hl.hl_models import (
    ZERO,
    CategoryNode,
    Posting,
    Transaction,
    UndoEntry,
    UndoManager,
    build_category_tree,
    flatten_tree,
    format_amount,
)


# ── Posting ──────────────────────────────────────────────────────────────


class TestPosting:
    def test_is_expense_true(self):
        p = Posting(account="expenses:food:grocery", amount="$90.41", raw="")
        assert p.is_expense is True

    def test_is_expense_false_for_income(self):
        p = Posting(account="income:salary", amount="$3500", raw="")
        assert p.is_expense is False

    def test_is_expense_false_for_assets(self):
        p = Posting(account="assets:bank:checking", amount="$100", raw="")
        assert p.is_expense is False

    def test_is_income_true(self):
        p = Posting(account="income:salary", amount="$-3500", raw="")
        assert p.is_income is True

    def test_is_income_false(self):
        p = Posting(account="expenses:food:dining", amount="$12.50", raw="")
        assert p.is_income is False

    def test_is_uncategorized_true(self):
        p = Posting(account="expenses:uncategorized", amount="$50", raw="")
        assert p.is_uncategorized is True

    def test_is_uncategorized_false_for_subcategory(self):
        p = Posting(account="expenses:uncategorized:misc", amount="$50", raw="")
        assert p.is_uncategorized is False

    def test_is_uncategorized_false_for_categorized(self):
        p = Posting(account="expenses:food:grocery", amount="$50", raw="")
        assert p.is_uncategorized is False

    def test_numeric_amount_simple(self):
        p = Posting(account="expenses:food", amount="$90.41", raw="")
        assert p.numeric_amount == Decimal("90.41")

    def test_numeric_amount_negative(self):
        p = Posting(account="assets:bank", amount="$-90.41", raw="")
        assert p.numeric_amount == Decimal("-90.41")

    def test_numeric_amount_with_commas(self):
        p = Posting(account="income:salary", amount="$3,500.00", raw="")
        assert p.numeric_amount == Decimal("3500.00")

    def test_numeric_amount_no_dollar_sign(self):
        p = Posting(account="expenses:food", amount="42.00", raw="")
        assert p.numeric_amount == Decimal("42.00")

    def test_numeric_amount_invalid_returns_zero(self):
        p = Posting(account="expenses:food", amount="N/A", raw="")
        assert p.numeric_amount == ZERO

    def test_numeric_amount_empty_returns_zero(self):
        p = Posting(account="expenses:food", amount="", raw="")
        assert p.numeric_amount == ZERO


# ── Transaction ──────────────────────────────────────────────────────────


def _make_txn(postings=None, **kwargs):
    """Helper to build a Transaction with sensible defaults."""
    defaults = dict(
        date="2026-01-15",
        description="Test transaction",
        status="",
        code="",
    )
    defaults.update(kwargs)
    txn = Transaction(**defaults)
    if postings:
        txn.postings = postings
    return txn


class TestTransaction:
    def test_category_returns_first_non_asset(self):
        txn = _make_txn(postings=[
            Posting("assets:bank:checking", "$-50", ""),
            Posting("expenses:food:grocery", "$50", ""),
        ])
        assert txn.category == "expenses:food:grocery"

    def test_category_skips_equity(self):
        txn = _make_txn(postings=[
            Posting("equity:start", "$-1000", ""),
            Posting("assets:bank:checking", "$1000", ""),
        ])
        assert txn.category == ""

    def test_category_skips_liabilities(self):
        txn = _make_txn(postings=[
            Posting("liabilities:credit", "$-100", ""),
            Posting("expenses:food:dining", "$100", ""),
        ])
        assert txn.category == "expenses:food:dining"

    def test_category_empty_when_only_assets(self):
        txn = _make_txn(postings=[
            Posting("assets:bank:a", "$-500", ""),
            Posting("assets:bank:b", "$500", ""),
        ])
        assert txn.category == ""

    def test_category_empty_no_postings(self):
        txn = _make_txn()
        assert txn.category == ""

    def test_amount_from_negative_asset(self):
        txn = _make_txn(postings=[
            Posting("assets:bank:checking", "$-90.41", ""),
            Posting("expenses:food:grocery", "$90.41", ""),
        ])
        assert txn.amount == "$90.41"

    def test_amount_from_positive_asset_income(self):
        txn = _make_txn(postings=[
            Posting("assets:bank:checking", "$3,500.00", ""),
            Posting("income:salary", "$-3,500.00", ""),
        ])
        assert txn.amount == "$3,500.00"

    def test_amount_fallback_to_positive_posting(self):
        txn = _make_txn(postings=[
            Posting("expenses:food:grocery", "$50", ""),
            Posting("expenses:food:dining", "$-50", ""),
        ])
        assert txn.amount == "$50"

    def test_amount_empty_no_postings(self):
        txn = _make_txn()
        assert txn.amount == ""

    def test_numeric_amount_from_asset(self):
        txn = _make_txn(postings=[
            Posting("assets:bank:checking", "$-90.41", ""),
            Posting("expenses:food:grocery", "$90.41", ""),
        ])
        assert txn.numeric_amount == Decimal("90.41")

    def test_numeric_amount_fallback(self):
        txn = _make_txn(postings=[
            Posting("expenses:food", "$42.00", ""),
            Posting("expenses:other", "$-42.00", ""),
        ])
        assert txn.numeric_amount == Decimal("42.00")

    def test_numeric_amount_zero_no_postings(self):
        txn = _make_txn()
        assert txn.numeric_amount == ZERO

    def test_is_uncategorized_true(self):
        txn = _make_txn(postings=[
            Posting("assets:bank:checking", "$-50", ""),
            Posting("expenses:uncategorized", "$50", ""),
        ])
        assert txn.is_uncategorized is True

    def test_is_uncategorized_false(self):
        txn = _make_txn(postings=[
            Posting("assets:bank:checking", "$-50", ""),
            Posting("expenses:food:grocery", "$50", ""),
        ])
        assert txn.is_uncategorized is False

    def test_expense_posting_index_found(self):
        txn = _make_txn(postings=[
            Posting("assets:bank:checking", "$-50", ""),
            Posting("expenses:food:grocery", "$50", ""),
        ])
        assert txn.expense_posting_index == 1

    def test_expense_posting_index_first(self):
        txn = _make_txn(postings=[
            Posting("expenses:food:grocery", "$50", ""),
            Posting("assets:bank:checking", "$-50", ""),
        ])
        assert txn.expense_posting_index == 0

    def test_expense_posting_index_not_found(self):
        txn = _make_txn(postings=[
            Posting("assets:bank:a", "$-50", ""),
            Posting("assets:bank:b", "$50", ""),
        ])
        assert txn.expense_posting_index == -1

    def test_expense_posting_index_skips_equity_and_liabilities(self):
        txn = _make_txn(postings=[
            Posting("equity:start", "$-100", ""),
            Posting("liabilities:credit", "$-50", ""),
            Posting("income:salary", "$150", ""),
        ])
        assert txn.expense_posting_index == 2


# ── UndoManager ──────────────────────────────────────────────────────────


class TestUndoManager:
    def _entry(self, old="expenses:uncategorized", new="expenses:food:grocery"):
        return UndoEntry(
            old_account=old,
            new_account=new,
            file_path="test.journal",
            line_number=1,
            txn_date="2026-01-15",
            txn_description="Test",
        )

    def test_initial_state(self):
        mgr = UndoManager()
        assert mgr.undo_count == 0
        assert mgr.redo_count == 0
        assert mgr.all_entries == []

    def test_push_undo(self):
        mgr = UndoManager()
        entry = self._entry()
        mgr.push_undo([entry])
        assert mgr.undo_count == 1
        assert mgr.redo_count == 0

    def test_pop_undo_returns_entries(self):
        mgr = UndoManager()
        entry = self._entry()
        mgr.push_undo([entry])
        result = mgr.pop_undo()
        assert result == [entry]
        assert mgr.undo_count == 0
        assert mgr.redo_count == 1

    def test_pop_undo_empty_returns_empty(self):
        mgr = UndoManager()
        assert mgr.pop_undo() == []

    def test_pop_redo_returns_entries(self):
        mgr = UndoManager()
        entry = self._entry()
        mgr.push_undo([entry])
        mgr.pop_undo()
        result = mgr.pop_redo()
        assert result == [entry]
        assert mgr.undo_count == 1
        assert mgr.redo_count == 0

    def test_pop_redo_empty_returns_empty(self):
        mgr = UndoManager()
        assert mgr.pop_redo() == []

    def test_push_undo_clears_redo(self):
        mgr = UndoManager()
        mgr.push_undo([self._entry()])
        mgr.pop_undo()
        assert mgr.redo_count == 1
        mgr.push_undo([self._entry(new="expenses:shopping")])
        assert mgr.redo_count == 0

    def test_all_entries_ordering(self):
        mgr = UndoManager()
        e1 = self._entry(new="expenses:food:grocery")
        e2 = self._entry(new="expenses:shopping")
        e3 = self._entry(new="expenses:transport")
        mgr.push_undo([e1])
        mgr.push_undo([e2])
        mgr.push_undo([e3])
        mgr.pop_undo()  # e3 moves to redo
        entries = mgr.all_entries
        assert entries == [[e2], [e1], [e3]]

    def test_multiple_push_pop_cycle(self):
        mgr = UndoManager()
        mgr.push_undo([self._entry(new="a")])
        mgr.push_undo([self._entry(new="b")])
        mgr.pop_undo()
        mgr.pop_undo()
        assert mgr.undo_count == 0
        assert mgr.redo_count == 2
        mgr.pop_redo()
        assert mgr.undo_count == 1
        assert mgr.redo_count == 1


# ── format_amount ────────────────────────────────────────────────────────


class TestFormatAmount:
    def test_zero(self):
        assert format_amount(ZERO) == "$0.00"

    def test_small_amount(self):
        assert format_amount(Decimal("12.50")) == "$12.50"

    def test_large_amount_with_commas(self):
        assert format_amount(Decimal("1234.56")) == "$1,234.56"

    def test_very_large_amount(self):
        assert format_amount(Decimal("1234567.89")) == "$1,234,567.89"

    def test_negative_amount(self):
        assert format_amount(Decimal("-42.00")) == "$-42.00"

    def test_whole_number(self):
        assert format_amount(Decimal("100")) == "$100.00"


# ── build_category_tree / flatten_tree ───────────────────────────────────


class TestBuildCategoryTree:
    def _txn(self, category, amount):
        return _make_txn(postings=[
            Posting("assets:bank:checking", f"$-{amount}", ""),
            Posting(category, f"${amount}", ""),
        ])

    def test_empty_list(self):
        root = build_category_tree([])
        assert root.name == "(all)"
        assert root.children == {}
        assert root.transaction_count == 0
        assert root.total_amount == ZERO

    def test_single_transaction(self):
        txns = [self._txn("expenses:food:grocery", "90.41")]
        root = build_category_tree(txns)
        assert root.transaction_count == 1
        assert "expenses" in root.children
        food = root.children["expenses"].children["food"]
        grocery = food.children["grocery"]
        assert grocery.transaction_count == 1
        assert grocery.total_amount == Decimal("90.41")

    def test_multiple_categories(self):
        txns = [
            self._txn("expenses:food:grocery", "90.41"),
            self._txn("expenses:food:dining", "12.50"),
            self._txn("expenses:transportation:fuel", "42.00"),
        ]
        root = build_category_tree(txns)
        assert root.transaction_count == 3
        food = root.children["expenses"].children["food"]
        assert food.transaction_count == 2

    def test_totals_propagate_up(self):
        txns = [
            self._txn("expenses:food:grocery", "100"),
            self._txn("expenses:food:dining", "50"),
        ]
        root = build_category_tree(txns)
        food = root.children["expenses"].children["food"]
        assert food.total_amount == Decimal("150")
        assert root.children["expenses"].total_amount == Decimal("150")
        assert root.total_amount == Decimal("150")

    def test_depth_is_set(self):
        txns = [self._txn("expenses:food:grocery", "10")]
        root = build_category_tree(txns)
        assert root.children["expenses"].depth == 0
        assert root.children["expenses"].children["food"].depth == 1
        assert root.children["expenses"].children["food"].children["grocery"].depth == 2

    def test_flatten_empty_tree(self):
        root = build_category_tree([])
        assert flatten_tree(root) == []

    def test_flatten_returns_leaf_nodes(self):
        txns = [
            self._txn("expenses:food:grocery", "90.41"),
            self._txn("expenses:food:dining", "12.50"),
        ]
        root = build_category_tree(txns)
        rows = flatten_tree(root)
        assert len(rows) == 1
        assert rows[0].name == "expenses"

    def test_flatten_with_expanded(self):
        txns = [
            self._txn("expenses:food:grocery", "90.41"),
            self._txn("expenses:food:dining", "12.50"),
        ]
        root = build_category_tree(txns)
        root.children["expenses"].expanded = True
        rows = flatten_tree(root)
        assert len(rows) == 2
        assert rows[0].name == "expenses"
        assert rows[1].name == "food"

    def test_flatten_uncategorized_sorts_first(self):
        txns = [
            self._txn("expenses:food:grocery", "50"),
            self._txn("expenses:uncategorized", "25"),
        ]
        root = build_category_tree(txns)
        root.children["expenses"].expanded = True
        rows = flatten_tree(root)
        names = [r.name for r in rows]
        assert names.index("uncategorized") < names.index("food")


# ── Spinner ──────────────────────────────────────────────────────────────


class TestSpinner:
    def test_context_manager(self):
        from hl.hl_models import Spinner
        with Spinner("testing") as s:
            assert s is not None
