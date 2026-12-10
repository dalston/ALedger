#!/usr/bin/env python3
"""hl_tree_ui — category tree view mixin for hledger Categories UI.

Provides the TreeMixin class containing all tree-view rendering and keyboard
handling logic: the category tree browser, the drilled-down transaction list
within a category, scrolling, expand/collapse, and navigation helpers.

Usage as library:
    from hl.hl_tree_ui import TreeMixin

Usage from CLI:
    python -m hl.hl_tree_ui --help
    python -m hl.hl_tree_ui --verify
"""

from __future__ import annotations

import argparse
import curses
import logging
import os
import sys
import textwrap

__all__ = [
    "TreeMixin",
]

logger = logging.getLogger(__name__)


# ── TreeMixin ────────────────────────────────────────────────────────────

class TreeMixin:
    """Mixin providing category-tree view behaviour for CategoriesUI.

    Expects the host class to supply the following instance attributes:

        tree_rows, tree_cursor, tree_scroll, category_tree,
        tree_txn_list, tree_txn_cursor, tree_txn_scroll,
        tree_txn_selected, tree_txn_detail, tree_category_filter,
        _tree_flat_mode, filtered, all_accounts, search_text,
        last_category, mode, view, status_msg, status_time,
        _subcategorize_prefix, begin, end, account_filter,
        uncategorized_only, all_txns,

    and methods:

        _set_status(), _refilter(), reload(), _cycle_sort(),
        _rebuild_tree() [provided here], _update_tree_rows() [provided here],
    """

    # ── State management ──────────────────────────────────────────────

    def _rebuild_tree(self):
        """Rebuild the category tree from filtered transactions."""
        from hl.hl_filter import filter_transactions
        from hl.hl_models import build_category_tree

        base_txns = filter_transactions(
            self.all_txns,
            begin=self.begin,
            end=self.end,
            account_filter=self.account_filter,
            uncategorized_only=self.uncategorized_only,
        )
        self.category_tree = build_category_tree(base_txns)
        if not self._tree_flat_mode and not self.search_text:
            self._expand_all(self.category_tree)
        self._update_tree_rows()

    def _update_tree_rows(self):
        """Refresh the flat list of visible tree rows."""
        from hl.hl_filter import parse_search_query, match_categories, strip_specials
        from hl.hl_models import flatten_tree

        if self.category_tree:
            if self._tree_flat_mode:
                self.tree_rows = self._flatten_tree_flat(self.category_tree)
            else:
                self.tree_rows = flatten_tree(self.category_tree)
            if self.search_text:
                txn_cat_paths = set()
                for t in self.filtered:
                    cat = t.category
                    if cat:
                        parts = cat.split(':')
                        for i in range(1, len(parts) + 1):
                            txn_cat_paths.add(':'.join(parts[:i]))

                cat_filters, _amt_filters, text_parts = parse_search_query(self.search_text)
                if cat_filters:
                    self.tree_rows = [
                        r for r in self.tree_rows
                        if match_categories(r.full_path.lower(), cat_filters)
                    ]
                if text_parts:
                    query_lower = strip_specials(' '.join(text_parts)).lower()
                    self.tree_rows = [
                        r for r in self.tree_rows
                        if query_lower in strip_specials(r.full_path).lower()
                        or query_lower in strip_specials(r.name).lower()
                        or r.full_path in txn_cat_paths
                    ]
        if self.tree_cursor >= len(self.tree_rows):
            self.tree_cursor = max(0, len(self.tree_rows) - 1)

    def _update_tree_transactions(self):
        """Refresh the transaction list for the selected category."""
        if self.tree_category_filter:
            self.tree_txn_list = [
                t for t in self.filtered
                if t.category.startswith(self.tree_category_filter)
            ]
        else:
            self.tree_txn_list = []
        if self.tree_txn_cursor >= len(self.tree_txn_list):
            self.tree_txn_cursor = max(0, len(self.tree_txn_list) - 1)
        self.tree_txn_selected = {
            s for s in self.tree_txn_selected
            if any(id(t) == s for t in self.tree_txn_list)
        }

    # ── Tree helpers ──────────────────────────────────────────────────

    def _enter_tree_transactions(self, category_path: str):
        """Drill down into transactions for *category_path*."""
        from hl.hl_curses_ui import VIEW_TREE_TRANSACTIONS

        self.tree_category_filter = category_path
        self._update_tree_transactions()
        self.tree_txn_cursor = 0
        self.tree_txn_scroll = 0
        self.tree_txn_selected.clear()
        self.tree_txn_detail = -1
        self.view = VIEW_TREE_TRANSACTIONS

    def _expand_tree_to(self, category: str):
        """Expand tree nodes along the path to *category* and move cursor."""
        parts = category.split(':')
        node = self.category_tree
        for part in parts:
            if part in node.children:
                node.children[part].expanded = True
                node = node.children[part]
            else:
                break
        self._update_tree_rows()
        for i, row in enumerate(self.tree_rows):
            if row.full_path == category:
                self.tree_cursor = i
                break

    def _expand_all(self, node):
        """Recursively expand *node* and all descendants."""
        node.expanded = True
        for child in node.children.values():
            self._expand_all(child)

    def _collapse_all(self, node):
        """Recursively collapse *node* and all descendants."""
        node.expanded = False
        for child in node.children.values():
            self._collapse_all(child)

    def _flatten_tree_flat(self, root) -> list:
        """Return all leaf and branch nodes sorted by full path."""
        rows = []
        def _collect(node):
            for name in sorted(node.children.keys()):
                child = node.children[name]
                rows.append(child)
                _collect(child)
        _collect(root)
        rows.sort(key=lambda n: n.full_path)
        return rows

    def _tree_scroll_into_view(self, list_h: int):
        """Adjust tree_scroll so tree_cursor is visible."""
        if self.tree_cursor < self.tree_scroll:
            self.tree_scroll = self.tree_cursor
        if self.tree_cursor >= self.tree_scroll + list_h:
            self.tree_scroll = self.tree_cursor - list_h + 1

    def _tree_txn_scroll_into_view(self, list_h: int):
        """Adjust tree_txn_scroll so tree_txn_cursor is visible."""
        if self.tree_txn_cursor < self.tree_txn_scroll:
            self.tree_txn_scroll = self.tree_txn_cursor
        if self.tree_txn_cursor >= self.tree_txn_scroll + list_h:
            self.tree_txn_scroll = self.tree_txn_cursor - list_h + 1

    def _handle_tree_mouse(self, bstate, mx, my, tree_top, tree_h) -> bool:
        """Handle a mouse event in the category tree view.

        Returns True if the event was consumed, False otherwise.
        """
        if not self.tree_rows:
            return False

        if bstate & curses.BUTTON4_PRESSED:
            self.tree_cursor = max(self.tree_cursor - 3, 0)
            self._tree_scroll_into_view(tree_h)
            return True

        if bstate & curses.BUTTON5_PRESSED:
            self.tree_cursor = min(
                self.tree_cursor + 3, len(self.tree_rows) - 1,
            )
            self._tree_scroll_into_view(tree_h)
            return True

        if bstate & curses.BUTTON1_CLICKED:
            idx = self.tree_scroll + (my - tree_top)
            if 0 <= idx < len(self.tree_rows):
                self.tree_cursor = idx
                self._tree_scroll_into_view(tree_h)
            return True

        if bstate & curses.BUTTON1_DOUBLE_CLICKED:
            idx = self.tree_scroll + (my - tree_top)
            if 0 <= idx < len(self.tree_rows):
                self.tree_cursor = idx
                node = self.tree_rows[idx]
                if node.children and not node.expanded:
                    node.expanded = True
                    self._update_tree_rows()
                else:
                    self._enter_tree_transactions(node.full_path)
            return True

        return False

    def _handle_tree_txn_mouse(
        self, bstate, mx, my, list_top, list_h,
    ) -> bool:
        """Handle a mouse event in the tree-transaction drill-down view.

        Returns True if the event was consumed, False otherwise.
        """
        txns = self.tree_txn_list
        if not txns:
            return False

        if bstate & curses.BUTTON4_PRESSED:
            self.tree_txn_cursor = max(self.tree_txn_cursor - 3, 0)
            self.tree_txn_detail = -1
            self._tree_txn_scroll_into_view(list_h)
            return True

        if bstate & curses.BUTTON5_PRESSED:
            self.tree_txn_cursor = min(
                self.tree_txn_cursor + 3, len(txns) - 1,
            )
            self.tree_txn_detail = -1
            self._tree_txn_scroll_into_view(list_h)
            return True

        if bstate & (curses.BUTTON1_CLICKED | curses.BUTTON1_DOUBLE_CLICKED):
            idx = self.tree_txn_scroll + (my - list_top)
            if idx < 0 or idx >= len(txns):
                return True
            if bstate & getattr(curses, 'BUTTON_SHIFT', 0):
                lo = min(self.tree_txn_cursor, idx)
                hi = max(self.tree_txn_cursor, idx)
                for i in range(lo, hi + 1):
                    self.tree_txn_selected.add(id(txns[i]))
            elif bstate & getattr(curses, 'BUTTON_CTRL', 0):
                tid = id(txns[idx])
                if tid in self.tree_txn_selected:
                    self.tree_txn_selected.discard(tid)
                else:
                    self.tree_txn_selected.add(tid)
            else:
                self.tree_txn_cursor = idx
                self.tree_txn_detail = -1
            self._tree_txn_scroll_into_view(list_h)
            return True

        return False

    def _get_tree_txn_targets(self) -> list:
        """Return selected tree transactions, or cursor transaction."""
        targets = [t for t in self.tree_txn_list if id(t) in self.tree_txn_selected]
        if not targets and self.tree_txn_list:
            targets = [self.tree_txn_list[self.tree_txn_cursor]]
        return targets

    def _jump_uncategorized_tree(self, forward: bool, list_h: int):
        """Jump to next/previous uncategorized transaction in tree txn list."""
        txns = self.tree_txn_list
        if not txns:
            return
        start = self.tree_txn_cursor
        step = 1 if forward else -1
        i = start + step
        while 0 <= i < len(txns):
            if txns[i].is_uncategorized:
                self.tree_txn_cursor = i
                self.tree_txn_detail = -1
                self._tree_txn_scroll_into_view(list_h)
                return
            i += step
        self._set_status('No more uncategorized')

    # ── Key handlers ──────────────────────────────────────────────────

    def _handle_tree_key(self, key, stdscr) -> bool:
        """Handle keyboard input in the category tree view.

        Returns True if the key was consumed, False otherwise.
        """
        from hl.hl_curses_ui import (
            MODE_HELP, MODE_SEARCH, VIEW_STARTUP, VIEW_TRANSACTIONS,
        )

        h, w = stdscr.getmaxyx()
        list_h = h - 4

        if key == curses.KEY_DOWN or key == ord('j') or key == 14:
            self.tree_cursor = min(self.tree_cursor + 1, len(self.tree_rows) - 1)
            self._tree_scroll_into_view(list_h)
            return True
        if key == curses.KEY_UP or key == ord('k') or key == 16:
            self.tree_cursor = max(self.tree_cursor - 1, 0)
            self._tree_scroll_into_view(list_h)
            return True
        if key == curses.KEY_NPAGE or key == 4:
            self.tree_cursor = min(self.tree_cursor + list_h, len(self.tree_rows) - 1)
            self._tree_scroll_into_view(list_h)
            return True
        if key == curses.KEY_PPAGE or key == 21:
            self.tree_cursor = max(self.tree_cursor - list_h, 0)
            self._tree_scroll_into_view(list_h)
            return True
        if key == curses.KEY_HOME or key == ord('g'):
            self.tree_cursor = 0
            self.tree_scroll = 0
            return True
        if key == curses.KEY_END or key == ord('G'):
            self.tree_cursor = max(0, len(self.tree_rows) - 1)
            self._tree_scroll_into_view(list_h)
            return True

        if key == ord('\n') or key == curses.KEY_ENTER:
            if self.tree_rows:
                node = self.tree_rows[self.tree_cursor]
                if self._tree_flat_mode:
                    self._enter_tree_transactions(node.full_path)
                elif node.children and not node.expanded:
                    node.expanded = True
                    self._update_tree_rows()
                else:
                    self._enter_tree_transactions(node.full_path)
            return True

        if key == curses.KEY_RIGHT or key == ord('l'):
            if self.tree_rows:
                node = self.tree_rows[self.tree_cursor]
                if self._tree_flat_mode:
                    self._enter_tree_transactions(node.full_path)
                elif node.children and not node.expanded:
                    node.expanded = True
                    self._update_tree_rows()
                elif node.children and node.expanded:
                    for i, r in enumerate(self.tree_rows):
                        if r.full_path.startswith(node.full_path + ':') and r.depth == node.depth + 1:
                            self.tree_cursor = i
                            self._tree_scroll_into_view(list_h)
                            break
                else:
                    self._enter_tree_transactions(node.full_path)
            return True

        if key == curses.KEY_LEFT or key == ord('h'):
            if self.tree_rows:
                node = self.tree_rows[self.tree_cursor]
                if not self._tree_flat_mode and node.expanded:
                    node.expanded = False
                    self._update_tree_rows()
                else:
                    parent_path = ':'.join(node.full_path.split(':')[:-1])
                    if parent_path:
                        for i, r in enumerate(self.tree_rows):
                            if r.full_path == parent_path:
                                self.tree_cursor = i
                                self._tree_scroll_into_view(list_h)
                                break
                    else:
                        if self.search_text:
                            self.search_text = ''
                            self._refilter()
                            self._update_tree_rows()
                        else:
                            self.view = VIEW_STARTUP
            return True

        if key == ord(' '):
            if self.tree_rows:
                node = self.tree_rows[self.tree_cursor]
                self._enter_tree_transactions(node.full_path)
            return True

        if key == ord('/') or key == ord('f'):
            self.mode = MODE_SEARCH
            curses.curs_set(1)
            return True

        if key == ord('\t') or key == 9:
            self.view = VIEW_TRANSACTIONS
            self._refilter()
            return True

        if key == ord('e'):
            if not self._tree_flat_mode:
                self._expand_all(self.category_tree)
                self._update_tree_rows()
            return True

        if key == ord('w'):
            if not self._tree_flat_mode:
                self._collapse_all(self.category_tree)
                self._update_tree_rows()
            return True

        if key == ord('t'):
            self._tree_flat_mode = not self._tree_flat_mode
            self._update_tree_rows()
            label = 'Flat' if self._tree_flat_mode else 'Tree'
            self._set_status(f'Category display: {label}')
            return True

        if key == ord('r'):
            if self.tree_rows:
                from hl.hl_curses_ui import MODE_RENAME, LineEditor, AccountCompleter
                node = self.tree_rows[self.tree_cursor]
                self._rename_old_category = node.full_path
                self._rename_editor = LineEditor(node.full_path)
                self._rename_completer = AccountCompleter(self.all_accounts)
                self._rename_completer.update(node.full_path)
                self._rename_completer.visible = True
                self._rename_completer.selected = 0
                self.mode = MODE_RENAME
                curses.curs_set(1)
            return True

        if key == ord('?'):
            self.mode = MODE_HELP
            return True

        if key == ord('R'):
            self.reload()
            self._rebuild_tree()
            self._set_status('Reloaded')
            return True

        if key == 12:  # Ctrl-L
            stdscr.clear()
            return True

        return False

    def _handle_rename_key(self, key, stdscr) -> bool:
        """Handle keyboard input in category rename mode.

        Returns True if the key was consumed, False otherwise.
        """
        from hl.hl_curses_ui import MODE_CONFIRM, MODE_NORMAL
        from hl.hl_journal import recategorize_transaction

        editor = self._rename_editor
        completer = self._rename_completer

        if key == 27:  # Escape
            self.mode = MODE_NORMAL
            curses.curs_set(0)
            self._rename_old_category = ''
            return True

        if key == curses.KEY_UP:
            if completer.visible and completer.matches:
                completer.selected = max(0, completer.selected - 1)
            return True

        if key == curses.KEY_DOWN:
            if completer.visible and completer.matches:
                completer.selected = min(len(completer.matches) - 1, completer.selected + 1)
            return True

        if key == 9:  # Tab
            if completer.visible and completer.matches:
                pick = completer.matches[completer.selected]
                editor.set_text(pick)
                completer.update(pick)
            return True

        if key in (curses.KEY_ENTER, ord('\n')):
            if completer.visible and completer.matches:
                pick = completer.matches[completer.selected]
                editor.set_text(pick)
                completer.visible = False

            new_name = editor.text.strip()
            old_name = self._rename_old_category

            if not new_name or new_name == old_name:
                self.mode = MODE_NORMAL
                curses.curs_set(0)
                self._rename_old_category = ''
                return True

            matching = []
            for t in self.all_txns:
                cat = t.category
                if cat == old_name or cat.startswith(old_name + ':'):
                    matching.append(t)

            n = len(matching)
            if n == 0:
                self._set_status(f'No transactions in {old_name}')
                self.mode = MODE_NORMAL
                curses.curs_set(0)
                self._rename_old_category = ''
                return True

            self._rename_new_category = new_name
            self._rename_targets = matching
            self.confirm_action = ('rename_category', matching, new_name)
            self.confirm_text = (
                f"Rename '{old_name}' → '{new_name}' ({n} txn{'s' if n != 1 else ''})? (y/n)"
            )
            self.mode = MODE_CONFIRM
            curses.curs_set(0)
            return True

        if key in (curses.KEY_BACKSPACE, 127, 8):
            editor.handle_key(key)
            completer.update(editor.text)
            return True

        if 32 <= key <= 126:
            editor.handle_key(key)
            completer.update(editor.text)
            return True

        return True

    def _handle_tree_txn_key(self, key, stdscr) -> bool:
        """Handle keyboard input in the tree-transactions drill-down view.

        Returns True if the key was consumed, False otherwise.
        """
        from hl.hl_curses_ui import (
            MODE_CATEGORY, MODE_CONFIRM, MODE_HELP, MODE_SEARCH,
            VIEW_TREE, AccountCompleter, LineEditor,
        )
        from hl.hl_journal import open_editor

        h, w = stdscr.getmaxyx()
        list_h = h - 4

        txns = self.tree_txn_list

        if key == curses.KEY_DOWN or key == ord('j') or key == 14:
            self.tree_txn_cursor = min(self.tree_txn_cursor + 1, len(txns) - 1)
            self.tree_txn_detail = -1
            self._tree_txn_scroll_into_view(list_h)
            return True
        if key == curses.KEY_UP or key == ord('k') or key == 16:
            self.tree_txn_cursor = max(self.tree_txn_cursor - 1, 0)
            self.tree_txn_detail = -1
            self._tree_txn_scroll_into_view(list_h)
            return True
        if key == curses.KEY_NPAGE or key == 4:
            self.tree_txn_cursor = min(self.tree_txn_cursor + list_h, len(txns) - 1)
            self.tree_txn_detail = -1
            self._tree_txn_scroll_into_view(list_h)
            return True
        if key == curses.KEY_PPAGE or key == 21:
            self.tree_txn_cursor = max(self.tree_txn_cursor - list_h, 0)
            self.tree_txn_detail = -1
            self._tree_txn_scroll_into_view(list_h)
            return True
        if key == curses.KEY_HOME or key == ord('g'):
            self.tree_txn_cursor = 0
            self.tree_txn_scroll = 0
            self.tree_txn_detail = -1
            return True
        if key == curses.KEY_END or key == ord('G'):
            self.tree_txn_cursor = max(0, len(txns) - 1)
            self.tree_txn_detail = -1
            self._tree_txn_scroll_into_view(list_h)
            return True

        if key == ord('\n') or key == curses.KEY_ENTER or key == curses.KEY_RIGHT \
                or key == ord('l'):
            if txns:
                if self.tree_txn_detail == self.tree_txn_cursor:
                    self.tree_txn_detail = -1
                else:
                    self.tree_txn_detail = self.tree_txn_cursor
            return True

        if key == curses.KEY_LEFT or key == ord('h'):
            if self.tree_txn_detail >= 0:
                self.tree_txn_detail = -1
                return True
            self.view = VIEW_TREE
            self.tree_txn_selected.clear()
            self.tree_txn_detail = -1
            return True

        if key == ord(' '):
            if txns:
                tid = id(txns[self.tree_txn_cursor])
                if tid in self.tree_txn_selected:
                    self.tree_txn_selected.discard(tid)
                else:
                    self.tree_txn_selected.add(tid)
                self.tree_txn_cursor = min(self.tree_txn_cursor + 1, len(txns) - 1)
                self._tree_txn_scroll_into_view(list_h)
            return True

        if key == ord('a') or key == 1:
            if txns:
                all_ids = {id(t) for t in txns}
                if self.tree_txn_selected >= all_ids:
                    self.tree_txn_selected.clear()
                else:
                    self.tree_txn_selected = all_ids
            return True

        if key == ord('c'):
            targets = self._get_tree_txn_targets()
            if targets:
                self.mode = MODE_CATEGORY
                self.category_editor = LineEditor()
                self.completer.update('')
                self.completer.visible = True
                self.completer.selected = 0
                curses.curs_set(1)
            else:
                self._set_status('No transactions selected')
            return True

        if key == ord('S'):
            targets = self._get_tree_txn_targets()
            if targets:
                cat = targets[0].category
                subs = [a for a in self.all_accounts if a.startswith(cat + ':')]
                if not subs:
                    self._set_status(f'No subcategories under {cat}')
                else:
                    self._subcategorize_prefix = cat
                    self.mode = MODE_CATEGORY
                    self.category_editor = LineEditor()
                    self.completer = AccountCompleter(subs, prefix=cat)
                    self.completer.update('')
                    self.completer.visible = True
                    self.completer.selected = 0
                    curses.curs_set(1)
            else:
                self._set_status('No transactions selected')
            return True

        if key == ord('P'):
            targets = self._get_tree_txn_targets()
            if targets:
                cat = targets[0].category
                parent = ':'.join(cat.split(':')[:-1])
                if not parent:
                    self._set_status('Already at top-level category')
                else:
                    n = len(targets)
                    self.confirm_action = ('categorize_tree', targets, parent)
                    self.confirm_text = (
                        f"Move {n} txn{'s' if n != 1 else ''} to parent '{parent}'? (y/n)"
                    )
                    self.mode = MODE_CONFIRM
            else:
                self._set_status('No transactions selected')
            return True

        if key == ord('.'):
            if self.last_category:
                targets = self._get_tree_txn_targets()
                if targets:
                    self.confirm_action = ('apply_last_tree', targets, self.last_category)
                    n = len(targets)
                    self.confirm_text = (
                        f"Apply '{self.last_category}' to {n} txn{'s' if n != 1 else ''}? (y/n)"
                    )
                    self.mode = MODE_CONFIRM
                else:
                    self._set_status('No transactions selected')
            else:
                self._set_status('No previous category to apply')
            return True

        if key == ord('u'):
            targets = self._get_tree_txn_targets()
            if targets:
                self.confirm_action = ('uncategorize_tree', targets, 'expenses:uncategorized')
                n = len(targets)
                self.confirm_text = (
                    f"Reset {n} txn{'s' if n != 1 else ''} to expenses:uncategorized? (y/n)"
                )
                self.mode = MODE_CONFIRM
            else:
                self._set_status('No transactions selected')
            return True

        if key == ord('E'):
            if txns and self.tree_txn_cursor < len(txns):
                txn = txns[self.tree_txn_cursor]
                curses.endwin()
                open_editor(txn.file_path, txn.line_number)
                stdscr.clear()
                stdscr.refresh()
                curses.doupdate()
                curses.curs_set(0)
                self.reload()
                self._rebuild_tree()
                self._set_status('Reloaded after edit')
            return True

        if key == ord('/') or key == ord('f'):
            self.mode = MODE_SEARCH
            curses.curs_set(1)
            return True

        if key == ord('s'):
            self._cycle_sort()
            self._update_tree_transactions()
            return True
        # Note: 'S' for subcategorize is handled above (before this point)

        if key == ord('?'):
            self.mode = MODE_HELP
            return True

        if key == ord('*'):
            uncat_ids = {id(t) for t in txns if t.is_uncategorized}
            if uncat_ids <= self.tree_txn_selected:
                self.tree_txn_selected -= uncat_ids
            else:
                self.tree_txn_selected |= uncat_ids
            return True

        if key == ord('n'):
            self._jump_uncategorized_tree(forward=True, list_h=list_h)
            return True
        if key == ord('N'):
            self._jump_uncategorized_tree(forward=False, list_h=list_h)
            return True

        if key == 12:  # Ctrl-L
            stdscr.clear()
            return True

        return False

    # ── Draw methods ──────────────────────────────────────────────────

    def _draw_tree(self, stdscr, top: int, height: int, w: int):
        """Render the category tree view."""
        from hl.hl_curses_ui import (
            COLOR_CURSOR, COLOR_CYAN, COLOR_DIM, COLOR_GREEN,
            COLOR_RED, COLOR_TREE_BRANCH, COLOR_YELLOW,
            format_amount, safe_addstr, truncate,
        )

        if not self.tree_rows:
            safe_addstr(stdscr, top + 1, 2, 'No categories found', curses.A_DIM)
            return

        amt_w = 14
        count_w = 8
        name_w = w - amt_w - count_w - 4

        for i in range(height):
            idx = self.tree_scroll + i
            if idx >= len(self.tree_rows):
                break
            node = self.tree_rows[idx]
            row = top + i
            is_cursor = idx == self.tree_cursor

            line_attr = curses.color_pair(COLOR_CURSOR) if is_cursor else curses.A_NORMAL
            safe_addstr(stdscr, row, 0, ' ' * w, line_attr)

            if self._tree_flat_mode:
                indent = 0
                marker = ''
            else:
                indent = node.depth * 2
                if node.children:
                    marker = '▾ ' if node.expanded else '▸ '
                else:
                    marker = '  '

            col = 1 + indent
            tree_attr = line_attr
            if not is_cursor:
                if node.full_path.startswith('income'):
                    tree_attr |= curses.color_pair(COLOR_GREEN)
                elif node.full_path.startswith('expenses:uncategorized'):
                    tree_attr |= curses.color_pair(COLOR_RED)
                elif node.full_path.startswith('expenses'):
                    tree_attr |= curses.color_pair(COLOR_YELLOW)
                elif node.full_path.startswith('transfers'):
                    tree_attr |= curses.color_pair(COLOR_CYAN)

            if marker:
                branch_attr = line_attr
                if not is_cursor:
                    branch_attr |= curses.color_pair(COLOR_TREE_BRANCH)
                safe_addstr(stdscr, row, col, marker, branch_attr | curses.A_BOLD)
                col += len(marker)

            display_name = node.full_path if self._tree_flat_mode else node.name
            label = truncate(display_name, max(6, name_w - indent - len(marker)))
            safe_addstr(stdscr, row, col, label, tree_attr | curses.A_BOLD)

            count_str = f"{node.transaction_count:>5d}"
            count_col = w - amt_w - count_w
            safe_addstr(stdscr, row, count_col, count_str,
                        line_attr | (curses.color_pair(COLOR_DIM) if not is_cursor else 0))

            amt_str = format_amount(node.total_amount).rjust(amt_w)
            amt_attr = line_attr
            if not is_cursor:
                if node.full_path.startswith('income'):
                    amt_attr |= curses.color_pair(COLOR_GREEN)
            safe_addstr(stdscr, row, w - amt_w - 1, amt_str, amt_attr)

    def _draw_tree_txn_list(self, stdscr, top: int, height: int, w: int):
        """Render the transaction list within a drilled-down category."""
        from hl.hl_curses_ui import COLOR_DIM, safe_addstr
        from hl.hl_models import ZERO

        txns = self.tree_txn_list
        if not txns:
            msg = f'No transactions in {self.tree_category_filter}'
            safe_addstr(stdscr, top + 1, 2, msg, curses.A_DIM)
            return

        cat_prefix = ''
        filt = self.tree_category_filter
        if filt:
            parts = filt.split(':')
            if len(parts) >= 2:
                cat_prefix = ':'.join(parts[:-1]) + ':'
            else:
                cat_prefix = ''

        date_w = 10
        amt_w = 12
        if cat_prefix:
            max_cat = max((len(t.category[len(cat_prefix):]) if t.category.startswith(cat_prefix) else len(t.category) for t in txns), default=18)
        else:
            max_cat = max((len(t.category) for t in txns), default=18)
        cat_w = min(max_cat, max(18, w - date_w - amt_w - 20))
        desc_w = w - date_w - amt_w - cat_w - 6

        total = sum((t.numeric_amount for t in txns), ZERO)
        if total != ZERO:
            total_str = f"${total:,.2f}"
            safe_addstr(stdscr, top, w - amt_w - 1, total_str.rjust(amt_w),
                        curses.A_DIM)
        top += 1
        height -= 1

        separator_drawn = False
        for i in range(height):
            idx = self.tree_txn_scroll + i
            if idx >= len(txns):
                break
            txn = txns[idx]
            row = top + i

            if not separator_drawn and not txn.is_uncategorized and idx > 0 \
                    and txns[idx - 1].is_uncategorized:
                safe_addstr(stdscr, row, 0, '·' * w, curses.color_pair(COLOR_DIM))
                separator_drawn = True
                continue

            is_cursor = idx == self.tree_txn_cursor
            is_selected = id(txn) in self.tree_txn_selected

            self._draw_txn_row(stdscr, row, w, txn, is_cursor, is_selected,
                               date_w, desc_w, cat_w, amt_w,
                               cat_prefix=cat_prefix)

    # ── Help text ─────────────────────────────────────────────────────

    def _tree_help_lines(self):
        """Return help-screen entries for the category tree view."""
        return [
            ('Navigation', ''),
            ('  j/↓  k/↑', 'Move cursor down / up'),
            ('  PgDn/C-d  PgUp/C-u', 'Page down / up'),
            ('  g/Home  G/End', 'First / last category'),
            ('  →/l', 'Expand / move to child / drill into leaf'),
            ('  ←/h', 'Collapse / go to parent / back to menu'),
            ('  Space', 'View transactions in category'),
            ('', ''),
            ('Tree Controls', ''),
            ('  e', 'Expand all categories'),
            ('  w', 'Collapse all categories'),
            ('', ''),
            ('Search & Filter', ''),
            ('  / or f or C-f', 'Open search (#tag filters categories)'),
            ('', '  Also matches categories by transaction content'),
            ('', ''),
            ('Views', ''),
            ('  v', 'Toggle Transaction List / Tree view'),
            ('  Tab', 'Switch to Transaction List view'),
            ('', ''),
            ('Period Filter', ''),
            ('  H / S-Left', 'Earlier period'),
            ('  L / S-Right', 'Later period'),
            ('  K / S-Up', 'Zoom out (month→quarter→year)'),
            ('  J / S-Down', 'Zoom in (year→quarter→month)'),
            ('', ''),
            ('General', ''),
            ('  Ctrl+S', 'Toggle statistics sidebar'),
            ('  C-M-p / :', 'Command palette'),
            ('  ?', 'This help screen'),
            ('  R', 'Reload from disk'),
            ('  q / Esc', 'Back to menu (clears search first)'),
            ('  Ctrl-Q', 'Quit (with confirmation)'),
            ('  Ctrl-L', 'Redraw screen'),
        ]

    def _tree_txn_help_lines(self):
        """Return help-screen entries for the tree-transactions view."""
        return [
            ('Navigation', ''),
            ('  j/↓  k/↑', 'Move cursor down / up'),
            ('  PgDn/C-d  PgUp/C-u', 'Page down / up'),
            ('  g/Home  G/End', 'First / last transaction'),
            ('  Enter/→/l', 'Toggle transaction detail'),
            ('  ←/h', 'Close detail / back to category tree'),
            ('  n / N', 'Jump to next / prev uncategorized'),
            ('', ''),
            ('Selection', ''),
            ('  Space', 'Toggle select + advance cursor'),
            ('  a', 'Select all / deselect all'),
            ('  *', 'Select all uncategorized'),
            ('', ''),
            ('Actions', ''),
            ('  c', 'Set category (autocomplete)'),
            ('  .', 'Apply last-used category'),
            ('  u', 'Reset to expenses:uncategorized'),
            ('  S', 'Subcategorize (show only subcategories)'),
            ('  P', 'Move to parent category'),
            ('  E', 'Open in $EDITOR at line'),
            ('  s / S', 'Cycle sort forward / backward'),
            ('', ''),
            ('Undo/Redo', ''),
            ('  Ctrl-Z', 'Undo last categorization'),
            ('  Ctrl-R', 'Redo'),
            ('  Ctrl-H', 'View undo history'),
            ('', ''),
            ('Search & Filter', ''),
            ('  / or f or C-f', 'Open search'),
            ('', ''),
            ('Period Filter', ''),
            ('  H / S-Left', 'Earlier period'),
            ('  L / S-Right', 'Later period'),
            ('  K / S-Up', 'Zoom out (month→quarter→year)'),
            ('  J / S-Down', 'Zoom in (year→quarter→month)'),
            ('', ''),
            ('General', ''),
            ('  v', 'Toggle Transaction List / Tree view'),
            ('  Ctrl+S', 'Toggle statistics sidebar'),
            ('  C-M-p / :', 'Command palette'),
            ('  ?', 'This help screen'),
            ('  q', 'Back to category tree'),
            ('  Ctrl-Q', 'Quit (with confirmation)'),
            ('  Ctrl-L', 'Redraw screen'),
        ]


# ── CLI entry point ──────────────────────────────────────────────────────

def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hl_tree_ui",
        description="Category tree view mixin for hledger Categories UI.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            examples:
              python -m hl.hl_tree_ui --verify
              python -m hl.hl_tree_ui --methods

            This module provides the TreeMixin class used by the Categories UI
            orchestrator. It is not normally run standalone — the --verify flag
            confirms that the module loads correctly and all expected methods
            are present.
        """),
    )
    parser.add_argument(
        "--verify", action="store_true",
        help="verify the module loads and list all mixin methods",
    )
    parser.add_argument(
        "--methods", action="store_true",
        help="list all public methods provided by TreeMixin",
    )
    parser.add_argument(
        "--verbose", "-v", action="store_true",
        help="enable debug logging",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s: %(message)s",
    )

    if args.methods or args.verify:
        methods = sorted(
            name for name in dir(TreeMixin)
            if not name.startswith('__')
        )
        print(f"TreeMixin: {len(methods)} methods")
        for m in methods:
            print(f"  {m}")
        if args.verify:
            expected = {
                '_handle_tree_key', '_handle_tree_txn_key',
                '_draw_tree', '_draw_tree_txn_list',
                '_rebuild_tree', '_update_tree_rows',
                '_update_tree_transactions', '_enter_tree_transactions',
                '_expand_tree_to', '_expand_all', '_collapse_all',
                '_flatten_tree_flat', '_tree_scroll_into_view',
                '_tree_txn_scroll_into_view', '_get_tree_txn_targets',
                '_jump_uncategorized_tree',
                '_tree_help_lines', '_tree_txn_help_lines',
            }
            present = set(methods)
            missing = expected - present
            if missing:
                print(f"\nMISSING methods: {', '.join(sorted(missing))}")
                return 1
            print("\nAll expected methods present.")
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
