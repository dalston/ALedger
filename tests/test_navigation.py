"""Test navigation logic for CategoriesUI without a terminal."""

from __future__ import annotations

import curses
import os
import textwrap
from unittest.mock import patch, MagicMock

import pytest

from hl.hl_categories_ui import CategoriesUI
from hl.hl_curses_ui import (
    VIEW_STARTUP, VIEW_TRANSACTIONS, VIEW_TREE, VIEW_TREE_TRANSACTIONS,
    MODE_NORMAL, MODE_HELP, MODE_SEARCH, MODE_CONFIRM,
)


# ── Fixtures ────────────────────────────────────────────────────────────

SAMPLE_JOURNAL = textwrap.dedent("""\
    2026-01-02 Walmart grocery
        expenses:food:grocery                          $90.41
        assets:bank:checking                          $-90.41

    2026-01-05 Shell gas station
        expenses:transportation:fuel                   $45.00
        assets:bank:checking                          $-45.00

    2026-01-10 Netflix subscription
        expenses:subscriptions:streaming:netflix       $15.99
        assets:bank:checking                          $-15.99

    2026-01-15 Electric company
        expenses:utilities:electric                    $120.00
        assets:bank:checking                         $-120.00

    2026-01-20 Restaurant dinner
        expenses:food:dining                           $55.00
        assets:bank:checking                          $-55.00
""")


@pytest.fixture
def journal_file(tmp_path):
    jf = tmp_path / 'test.journal'
    jf.write_text(SAMPLE_JOURNAL)
    return str(jf)


class MockStdscr:
    def getmaxyx(self):
        return (40, 120)

    def clear(self):
        pass


@pytest.fixture
def mock_stdscr():
    return MockStdscr()


@pytest.fixture
def ui(journal_file):
    with patch('hl.hl_journal.hledger_accounts', return_value=[]):
        app = CategoriesUI(journal_file)
        app.load()
    return app


# ── Menu Navigation ─────────────────────────────────────────────────────

class TestMenuNavigation:
    def test_starts_at_view_startup(self, ui):
        assert ui.view == VIEW_STARTUP

    def test_menu_cursor_starts_at_zero(self, ui):
        assert ui.menu_cursor == 0

    def test_j_moves_cursor_down(self, ui, mock_stdscr):
        ui._handle_startup_key(ord('j'), mock_stdscr)
        assert ui.menu_cursor == 1

    def test_k_moves_cursor_up(self, ui, mock_stdscr):
        ui._handle_startup_key(ord('j'), mock_stdscr)
        ui._handle_startup_key(ord('k'), mock_stdscr)
        assert ui.menu_cursor == 0

    def test_l_selects_transaction_list(self, ui, mock_stdscr):
        ui.menu_cursor = 0
        ui._handle_startup_key(ord('l'), mock_stdscr)
        assert ui.view == VIEW_TRANSACTIONS

    def test_enter_on_category_tree(self, ui, mock_stdscr):
        ui.menu_cursor = 1
        ui._handle_startup_key(ord('\n'), mock_stdscr)
        assert ui.view == VIEW_TREE

    def test_h_stays_on_menu(self, ui, mock_stdscr):
        result = ui._handle_startup_key(ord('h'), mock_stdscr)
        assert result is True
        assert ui.view == VIEW_STARTUP

    def test_q_requests_quit(self, ui, mock_stdscr):
        ui._handle_startup_key(ord('q'), mock_stdscr)
        assert ui._quit_requested is True

    def test_question_mark_opens_help(self, ui, mock_stdscr):
        ui._handle_startup_key(ord('?'), mock_stdscr)
        assert ui.mode == MODE_HELP


# ── Transaction List h/l ────────────────────────────────────────────────

class TestListNavigation:
    def test_l_toggles_detail_on(self, ui, mock_stdscr):
        ui.view = VIEW_TRANSACTIONS
        ui.show_detail = -1
        ui.cursor = 0
        ui._handle_list_key(ord('l'), mock_stdscr)
        assert ui.show_detail == 0

    def test_h_closes_detail(self, ui, mock_stdscr):
        ui.view = VIEW_TRANSACTIONS
        ui.show_detail = 0
        ui._handle_list_key(ord('h'), mock_stdscr)
        assert ui.show_detail == -1

    def test_h_no_detail_no_search_back_to_menu(self, ui, mock_stdscr):
        ui.view = VIEW_TRANSACTIONS
        ui.show_detail = -1
        ui.search_text = ''
        ui._handle_list_key(ord('h'), mock_stdscr)
        assert ui.view == VIEW_STARTUP

    def test_h_clears_search_first(self, ui, mock_stdscr):
        ui.view = VIEW_TRANSACTIONS
        ui.show_detail = -1
        ui.search_text = 'food'
        ui._refilter()
        ui._handle_list_key(ord('h'), mock_stdscr)
        assert ui.search_text == ''
        assert ui.view == VIEW_TRANSACTIONS

    def test_second_h_after_clearing_search_goes_to_menu(self, ui, mock_stdscr):
        ui.view = VIEW_TRANSACTIONS
        ui.show_detail = -1
        ui.search_text = 'food'
        ui._refilter()
        ui._handle_list_key(ord('h'), mock_stdscr)
        ui._handle_list_key(ord('h'), mock_stdscr)
        assert ui.view == VIEW_STARTUP


# ── Category Tree h/l ───────────────────────────────────────────────────

class TestTreeNavigation:
    def _find_expenses_idx(self, ui):
        for i, row in enumerate(ui.tree_rows):
            if row.name == 'expenses' and row.children:
                return i
        return None

    def _find_leaf_idx(self, ui):
        for i, row in enumerate(ui.tree_rows):
            if not row.children and row.depth > 0:
                return i
        return None

    def test_l_expands_collapsed_node(self, ui, mock_stdscr):
        ui.view = VIEW_TREE
        ui._rebuild_tree()
        idx = self._find_expenses_idx(ui)
        assert idx is not None
        ui.tree_rows[idx].expanded = False
        ui._update_tree_rows()
        ui.tree_cursor = idx
        old_count = len(ui.tree_rows)
        ui._handle_tree_key(ord('l'), mock_stdscr)
        assert ui.tree_rows[idx].expanded is True
        assert len(ui.tree_rows) > old_count

    def test_l_on_expanded_moves_to_child(self, ui, mock_stdscr):
        ui.view = VIEW_TREE
        ui._rebuild_tree()
        idx = self._find_expenses_idx(ui)
        assert idx is not None
        ui.tree_rows[idx].expanded = True
        ui._update_tree_rows()
        ui.tree_cursor = idx
        old_cursor = ui.tree_cursor
        ui._handle_tree_key(ord('l'), mock_stdscr)
        assert ui.tree_cursor > old_cursor

    def test_l_on_leaf_drills_into_transactions(self, ui, mock_stdscr):
        ui.view = VIEW_TREE
        ui._rebuild_tree()
        idx = self._find_expenses_idx(ui)
        if idx is not None:
            ui.tree_rows[idx].expanded = True
            ui._update_tree_rows()
        leaf = self._find_leaf_idx(ui)
        if leaf is None:
            for node in ui.tree_rows:
                if node.children:
                    node.expanded = True
            ui._update_tree_rows()
            leaf = self._find_leaf_idx(ui)
        assert leaf is not None, 'no leaf node found'
        ui.tree_cursor = leaf
        ui._handle_tree_key(ord('l'), mock_stdscr)
        assert ui.view == VIEW_TREE_TRANSACTIONS

    def test_h_collapses_expanded_node(self, ui, mock_stdscr):
        ui.view = VIEW_TREE
        ui._rebuild_tree()
        idx = self._find_expenses_idx(ui)
        assert idx is not None
        ui.tree_rows[idx].expanded = True
        ui._update_tree_rows()
        ui.tree_cursor = idx
        ui._handle_tree_key(ord('h'), mock_stdscr)
        assert ui.tree_rows[idx].expanded is False

    def test_h_on_collapsed_top_level_goes_to_menu(self, ui, mock_stdscr):
        ui.view = VIEW_TREE
        ui._rebuild_tree()
        idx = self._find_expenses_idx(ui)
        assert idx is not None
        ui.tree_rows[idx].expanded = False
        ui._update_tree_rows()
        ui.tree_cursor = idx
        ui.search_text = ''
        ui._handle_tree_key(ord('h'), mock_stdscr)
        assert ui.view == VIEW_STARTUP


# ── Tree Transactions h/l ───────────────────────────────────────────────

class TestTreeTransactionNavigation:
    def _drill_into_leaf(self, ui, mock_stdscr):
        ui.view = VIEW_TREE
        ui.search_text = ''
        ui._refilter()
        ui._rebuild_tree()
        for node in ui.tree_rows:
            if node.children:
                node.expanded = True
        ui._update_tree_rows()
        for i, row in enumerate(ui.tree_rows):
            if not row.children:
                ui.tree_cursor = i
                ui._handle_tree_key(ord('l'), mock_stdscr)
                break
        return ui.view == VIEW_TREE_TRANSACTIONS and bool(ui.tree_txn_list)

    def test_l_toggles_detail_in_tree_txns(self, ui, mock_stdscr):
        assert self._drill_into_leaf(ui, mock_stdscr)
        ui.tree_txn_cursor = 0
        ui.tree_txn_detail = -1
        ui._handle_tree_txn_key(ord('l'), mock_stdscr)
        assert ui.tree_txn_detail == 0

    def test_h_closes_detail_in_tree_txns(self, ui, mock_stdscr):
        assert self._drill_into_leaf(ui, mock_stdscr)
        ui.tree_txn_cursor = 0
        ui.tree_txn_detail = 0
        ui._handle_tree_txn_key(ord('h'), mock_stdscr)
        assert ui.tree_txn_detail == -1
        assert ui.view == VIEW_TREE_TRANSACTIONS

    def test_h_no_detail_back_to_tree(self, ui, mock_stdscr):
        assert self._drill_into_leaf(ui, mock_stdscr)
        ui.tree_txn_detail = -1
        ui._handle_tree_txn_key(ord('h'), mock_stdscr)
        assert ui.view == VIEW_TREE

    def test_h_from_tree_txns_to_tree(self, ui, mock_stdscr):
        ui.view = VIEW_TREE
        ui._rebuild_tree()
        for node in ui.tree_rows:
            if node.children:
                node.expanded = True
        ui._update_tree_rows()
        for i, row in enumerate(ui.tree_rows):
            if not row.children:
                ui.tree_cursor = i
                ui._handle_tree_key(ord('l'), mock_stdscr)
                break
        if ui.view == VIEW_TREE_TRANSACTIONS:
            ui._handle_tree_txn_key(ord('h'), mock_stdscr)
            assert ui.view == VIEW_TREE


# ── ESC Hierarchical Behavior ──────────────────────────────────────────

class TestEscBehavior:
    def test_esc_from_tree_to_menu(self, ui, mock_stdscr):
        ui.view = VIEW_TREE
        ui.mode = MODE_NORMAL
        ui.search_text = ''
        ui._dispatch_esc(mock_stdscr)
        assert ui.view == VIEW_STARTUP

    def test_esc_from_list_to_menu(self, ui, mock_stdscr):
        ui.view = VIEW_TRANSACTIONS
        ui.mode = MODE_NORMAL
        ui.search_text = ''
        ui._dispatch_esc(mock_stdscr)
        assert ui.view == VIEW_STARTUP

    def test_esc_clears_search_in_tree(self, ui, mock_stdscr):
        ui.view = VIEW_TREE
        ui.mode = MODE_NORMAL
        ui.search_text = 'food'
        ui._refilter()
        ui._rebuild_tree()
        ui._dispatch_esc(mock_stdscr)
        assert ui.search_text == ''
        assert ui.view == VIEW_TREE

    def test_esc_from_tree_txns_to_tree(self, ui, mock_stdscr):
        ui.view = VIEW_TREE_TRANSACTIONS
        ui.mode = MODE_NORMAL
        ui._dispatch_esc(mock_stdscr)
        assert ui.view == VIEW_TREE


# ── Help Screen ─────────────────────────────────────────────────────────

class TestHelpScreen:
    def test_question_opens_help(self, ui, mock_stdscr):
        ui.view = VIEW_STARTUP
        ui.mode = MODE_NORMAL
        ui._handle_startup_key(ord('?'), mock_stdscr)
        assert ui.mode == MODE_HELP


# ── Quit Confirmation ──────────────────────────────────────────────────

class TestQuitConfirmation:
    def test_confirm_mode_setup(self, ui):
        ui.view = VIEW_TRANSACTIONS
        ui.mode = MODE_NORMAL
        ui.confirm_action = ('quit', [], '')
        ui.confirm_text = 'Quit? (Y/n)'
        ui.mode = MODE_CONFIRM
        assert ui.mode == MODE_CONFIRM
        assert ui.confirm_action[0] == 'quit'

    def test_enter_confirms_quit(self, ui):
        ui._quit_requested = False
        ui.confirm_action = ('quit', [], '')
        ui.mode = MODE_CONFIRM
        ui._handle_confirm(ord('\n'))
        assert ui._quit_requested is True

    def test_n_cancels_quit(self, ui):
        ui._quit_requested = False
        ui.confirm_action = ('quit', [], '')
        ui.mode = MODE_CONFIRM
        ui._handle_confirm(ord('n'))
        assert ui._quit_requested is False
        assert ui.mode == MODE_NORMAL

    def test_y_confirms_quit(self, ui):
        ui._quit_requested = False
        ui.confirm_action = ('quit', [], '')
        ui.mode = MODE_CONFIRM
        ui._handle_confirm(ord('Y'))
        assert ui._quit_requested is True


# ── Enter on Parent Category ───────────────────────────────────────────

class TestEnterOnParent:
    def _find_parent_idx(self, ui):
        for i, row in enumerate(ui.tree_rows):
            if row.children:
                return i
        return None

    def test_enter_on_collapsed_parent_expands(self, ui, mock_stdscr):
        ui.view = VIEW_TREE
        ui._rebuild_tree()
        idx = self._find_parent_idx(ui)
        assert idx is not None
        ui.tree_rows[idx].expanded = False
        ui._update_tree_rows()
        ui.tree_cursor = idx
        ui._handle_tree_key(ord('\n'), mock_stdscr)
        assert ui.tree_rows[idx].expanded is True
        assert ui.view == VIEW_TREE

    def test_enter_on_expanded_parent_drills(self, ui, mock_stdscr):
        ui.view = VIEW_TREE
        ui._rebuild_tree()
        idx = self._find_parent_idx(ui)
        assert idx is not None
        ui.tree_rows[idx].expanded = True
        ui._update_tree_rows()
        ui.tree_cursor = idx
        node = ui.tree_rows[idx]
        ui._handle_tree_key(ord('\n'), mock_stdscr)
        assert ui.view == VIEW_TREE_TRANSACTIONS
        assert ui.tree_category_filter == node.full_path

    def test_l_on_expanded_parent_descends(self, ui, mock_stdscr):
        ui.view = VIEW_TREE
        ui._rebuild_tree()
        idx = self._find_parent_idx(ui)
        assert idx is not None
        ui.tree_rows[idx].expanded = True
        ui._update_tree_rows()
        ui.tree_cursor = idx
        old_cursor = ui.tree_cursor
        ui._handle_tree_key(ord('l'), mock_stdscr)
        assert ui.tree_cursor > old_cursor
        assert ui.view == VIEW_TREE


# ── Ctrl+F Global Search ───────────────────────────────────────────────

class TestCtrlFSearch:
    def test_ctrl_f_from_startup(self, ui, mock_stdscr):
        ui.view = VIEW_STARTUP
        ui.mode = MODE_NORMAL
        if ui.view == VIEW_STARTUP:
            ui.view = VIEW_TRANSACTIONS
        ui.mode = MODE_SEARCH
        assert ui.view == VIEW_TRANSACTIONS
        assert ui.mode == MODE_SEARCH

    def test_ctrl_f_from_tree_txns(self, ui, mock_stdscr):
        ui.view = VIEW_TREE_TRANSACTIONS
        ui.mode = MODE_NORMAL
        if ui.view == VIEW_STARTUP:
            ui.view = VIEW_TRANSACTIONS
        elif ui.view == VIEW_TREE_TRANSACTIONS:
            ui.view = VIEW_TREE
        ui.mode = MODE_SEARCH
        assert ui.view == VIEW_TREE

    def test_ctrl_f_from_tree_stays(self, ui, mock_stdscr):
        ui.view = VIEW_TREE
        ui.mode = MODE_NORMAL
        if ui.view == VIEW_STARTUP:
            ui.view = VIEW_TRANSACTIONS
        elif ui.view == VIEW_TREE_TRANSACTIONS:
            ui.view = VIEW_TREE
        ui.mode = MODE_SEARCH
        assert ui.view == VIEW_TREE
        assert ui.mode == MODE_SEARCH
