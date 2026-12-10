#!/usr/bin/env python3
"""hl_list_ui — transaction list view mixin for hledger Categories UI.

Provides the ListMixin class containing all flat-list transaction rendering,
keyboard handling, selection, detail panel, and shared row-drawing helpers
used by both the list view and the tree-drilldown view.

Usage as library:
    from hl.hl_list_ui import ListMixin

Usage from CLI:
    python -m hl.hl_list_ui --help
    python -m hl.hl_list_ui --verify
"""

from __future__ import annotations

import argparse
import curses
import logging
import os
import sys
import textwrap
from collections import defaultdict
from decimal import Decimal, InvalidOperation

__all__ = [
    "ListMixin",
]

logger = logging.getLogger(__name__)


# ── ListMixin ────────────────────────────────────────────────────────────

class ListMixin:
    """Mixin providing flat-list transaction view behaviour for CategoriesUI.

    Expects the host class to supply the following instance attributes:

        filtered, cursor, scroll, selected, show_detail,
        search_text, mode, view, sort_mode, last_category,
        all_accounts, uncategorized_only, _subcategorize_prefix,
        confirm_action, confirm_text, all_txns,

    and methods:

        _set_status(), _refilter(), reload(), _cycle_sort(),
        _expand_tree_to(), _enter_tree_transactions(),
        _rebuild_tree(),

    Shared drawing methods (_draw_txn_row, _draw_detail) are also used by
    TreeMixin through the MRO chain.
    """

    # ── Key handler ───────────────────────────────────────────────────

    def _handle_list_key(self, key, stdscr) -> bool:
        """Handle a keypress in the flat transaction-list view.

        Returns True if the key was consumed, False otherwise.
        """
        from hl.hl_curses_ui import (
            MODE_SEARCH, MODE_CATEGORY, MODE_CONFIRM, MODE_HELP,
            VIEW_STARTUP, VIEW_TREE,
            COLOR_DIM, SORT_LABELS,
            LineEditor, AccountCompleter,
        )
        from hl.hl_journal import open_editor

        h, w = stdscr.getmaxyx()
        list_h = h - 4

        # -- Navigation --

        if key == curses.KEY_DOWN or key == ord('j') or key == 14:
            self.cursor = min(self.cursor + 1, len(self.filtered) - 1)
            self.show_detail = -1
            self._scroll_into_view(list_h)
            return True
        if key == curses.KEY_UP or key == ord('k') or key == 16:
            self.cursor = max(self.cursor - 1, 0)
            self.show_detail = -1
            self._scroll_into_view(list_h)
            return True
        if key == curses.KEY_NPAGE or key == 4:
            self.cursor = min(self.cursor + list_h, len(self.filtered) - 1)
            self.show_detail = -1
            self._scroll_into_view(list_h)
            return True
        if key == curses.KEY_PPAGE or key == 21:
            self.cursor = max(self.cursor - list_h, 0)
            self.show_detail = -1
            self._scroll_into_view(list_h)
            return True
        if key == curses.KEY_HOME or key == ord('g'):
            self.cursor = 0
            self.scroll = 0
            self.show_detail = -1
            return True
        if key == curses.KEY_END or key == ord('G'):
            self.cursor = max(0, len(self.filtered) - 1)
            self.show_detail = -1
            self._scroll_into_view(list_h)
            return True

        # -- Search --

        if key == ord('/') or key == ord('f'):
            self.mode = MODE_SEARCH
            curses.curs_set(1)
            return True

        # -- Selection --

        if key == ord(' '):
            if self.filtered:
                tid = id(self.filtered[self.cursor])
                if tid in self.selected:
                    self.selected.discard(tid)
                else:
                    self.selected.add(tid)
                self.cursor = min(self.cursor + 1, len(self.filtered) - 1)
                self._scroll_into_view(list_h)
            return True

        if key == ord('a') or key == 1:
            if self.filtered:
                all_ids = {id(t) for t in self.filtered}
                if self.selected >= all_ids:
                    self.selected.clear()
                else:
                    self.selected = all_ids
            return True

        # -- Detail toggle --

        if key == ord('\n') or key == curses.KEY_ENTER or key == curses.KEY_RIGHT \
                or key == ord('l'):
            if self.filtered:
                if self.show_detail == self.cursor:
                    self.show_detail = -1
                else:
                    self.show_detail = self.cursor
            return True

        # -- Back / close --

        if key == curses.KEY_LEFT or key == ord('h'):
            if self.show_detail >= 0:
                self.show_detail = -1
                return True
            if self.search_text:
                self.search_text = ''
                self._refilter()
                self.cursor = 0
                self.scroll = 0
                return True
            self.view = VIEW_STARTUP
            return True

        # -- Categorize --

        if key == ord('c'):
            targets = self._get_action_targets()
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

        # -- Subcategorize --

        if key == ord('S'):
            targets = self._get_action_targets()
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

        # -- Move to parent --

        if key == ord('P'):
            targets = self._get_action_targets()
            if targets:
                cat = targets[0].category
                parent = ':'.join(cat.split(':')[:-1])
                if not parent:
                    self._set_status('Already at top-level category')
                else:
                    n = len(targets)
                    self.confirm_action = ('categorize', targets, parent)
                    self.confirm_text = (
                        f"Move {n} txn{'s' if n != 1 else ''} to parent '{parent}'? (y/n)"
                    )
                    self.mode = MODE_CONFIRM
            else:
                self._set_status('No transactions selected')
            return True

        # -- Apply last category --

        if key == ord('.'):
            if self.last_category:
                targets = self._get_action_targets()
                if targets:
                    self.confirm_action = ('apply_last', targets, self.last_category)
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

        # -- Reset to uncategorized --

        if key == ord('u'):
            targets = self._get_action_targets()
            if targets:
                self.confirm_action = ('uncategorize', targets, 'expenses:uncategorized')
                n = len(targets)
                self.confirm_text = (
                    f"Reset {n} txn{'s' if n != 1 else ''} to expenses:uncategorized? (y/n)"
                )
                self.mode = MODE_CONFIRM
            else:
                self._set_status('No transactions selected')
            return True

        # -- Open in editor --

        if key == ord('E'):
            if self.filtered:
                txn = self.filtered[self.cursor]
                curses.endwin()
                open_editor(txn.file_path, txn.line_number)
                stdscr.clear()
                stdscr.refresh()
                curses.doupdate()
                curses.curs_set(0)
                self.reload()
                self._set_status('Reloaded after edit')
            return True

        # -- Toggle uncategorized filter --

        if key == ord('U'):
            self.uncategorized_only = not self.uncategorized_only
            self._refilter()
            self.cursor = 0
            self.scroll = 0
            label = 'ON' if self.uncategorized_only else 'OFF'
            self._set_status(f'Uncategorized filter: {label}')
            return True

        # -- Reload --

        if key == ord('R'):
            self.reload()
            self._set_status('Reloaded')
            return True

        # -- Help --

        if key == ord('?'):
            self.mode = MODE_HELP
            return True

        # -- Redraw --

        if key == 12:  # Ctrl-L
            stdscr.clear()
            return True

        # -- Jump to category in tree --

        if key == ord('C'):
            if self.filtered:
                txn = self.filtered[self.cursor]
                cat = txn.category
                if cat:
                    self._expand_tree_to(cat)
                    self.view = VIEW_TREE
                    self.tree_category_filter = cat
                    self._enter_tree_transactions(cat)
                    self._set_status(f'Category: {cat}')
            return True

        # -- Sort --

        if key == ord('s'):
            self._cycle_sort()
            return True
        if key == ord('S'):
            # Note: 'S' is handled by subcategorize above (comes first)
            # This branch is unreachable but kept for completeness
            self._cycle_sort(reverse=True)
            return True

        # -- Switch to tree view --

        if key == ord('\t') or key == 9:
            self.view = VIEW_TREE
            self._rebuild_tree()
            return True

        # -- Summary stats --

        if key == ord('i'):
            from hl.hl_models import format_amount
            summary = self._get_summary(self.filtered)
            msg = f"{summary['count']} txns, total: {format_amount(summary['total'])}"
            if summary['top_categories']:
                top = summary['top_categories'][0]
                msg += f" | top: {top[0]} ({format_amount(top[1])})"
            self._set_status(msg)
            return True

        # -- Find similar --

        if key == ord('F'):
            from hl.hl_filter import description_to_search_query
            if self.filtered:
                txn = self.filtered[self.cursor]
                q = description_to_search_query(txn.description)
                if q:
                    self.search_text = q
                    self._refilter()
                    self.cursor = 0
                    self._set_status(f'Find similar: {q}')
                else:
                    self._set_status('No searchable words in description')
            return True

        # -- Jump to uncategorized --

        if key == ord('n'):
            self._jump_uncategorized(forward=True, list_h=list_h)
            return True
        if key == ord('N'):
            self._jump_uncategorized(forward=False, list_h=list_h)
            return True

        # -- Select all uncategorized --

        if key == ord('*'):
            uncat_ids = {id(t) for t in self.filtered if t.is_uncategorized}
            if uncat_ids <= self.selected:
                self.selected -= uncat_ids
                self._set_status(f'Deselected {len(uncat_ids)} uncategorized')
            else:
                self.selected |= uncat_ids
                self._set_status(f'Selected {len(uncat_ids)} uncategorized')
            return True

        # -- Tag transaction --

        if key == ord('t'):
            if self.filtered:
                from hl.hl_curses_ui import MODE_TAG, LineEditor
                txn = self.filtered[self.cursor]
                self._tag_txn = txn
                self._tag_editor = LineEditor()
                existing = ' '.join(f'{k}: {v}' for k, v in
                                    sorted(txn.tags.items())) if txn.tags else ''
                self._tag_editor.text = existing
                self._tag_editor.cursor = len(existing)
                self.mode = MODE_TAG
                curses.curs_set(1)
            return True

        # -- Split transaction --

        if key == ord('x'):
            if self.filtered:
                from hl.hl_curses_ui import MODE_SPLIT, LineEditor, AccountCompleter
                txn = self.filtered[self.cursor]
                idx = txn.expense_posting_index
                if idx < 0:
                    self._set_status('No expense posting to split')
                else:
                    self._split_txn = txn
                    self._split_entries = []
                    self._split_phase = 'account'
                    self._split_editor = LineEditor()
                    self._split_amount_editor = LineEditor()
                    self._split_account = ''
                    self._split_completer = AccountCompleter(
                        self.all_accounts)
                    self._split_completer.update('')
                    self._split_completer.visible = True
                    self._split_completer.selected = 0
                    self.mode = MODE_SPLIT
                    curses.curs_set(1)
            return True

        if key == 25:  # Ctrl-Y — copy transaction to clipboard
            if self.filtered:
                txn = self.filtered[self.cursor]
                lines = [f'{txn.date} {txn.description}']
                for p in txn.postings:
                    lines.append(f'    {p.account:<40s} {p.amount}')
                from hl.hl_curses_ui import copy_to_clipboard
                if copy_to_clipboard('\n'.join(lines)):
                    self._set_status('Copied to clipboard')
                else:
                    self._set_status('Clipboard unavailable')
            return True

        if key == 5:  # Ctrl-E — export filtered view to CSV
            if self.filtered:
                from hl.hl_curses_ui import export_transactions_csv
                try:
                    path = export_transactions_csv(self.filtered)
                    self._set_status(f'Exported {len(self.filtered)} txns → {path}')
                except OSError as exc:
                    self._set_status(f'Export failed: {exc}')
            else:
                self._set_status('Nothing to export')
            return True

        return False

    # ── List helpers ──────────────────────────────────────────────────

    def _get_action_targets(self) -> list:
        """Return selected transactions, or cursor transaction if none selected."""
        targets = [t for t in self.filtered if id(t) in self.selected]
        if not targets and self.filtered:
            targets = [self.filtered[self.cursor]]
        return targets

    def _scroll_into_view(self, list_h: int):
        """Adjust scroll offset so cursor is visible."""
        if self.cursor < self.scroll:
            self.scroll = self.cursor
        if self.cursor >= self.scroll + list_h:
            self.scroll = self.cursor - list_h + 1

    def _handle_list_mouse(self, bstate, mx, my, list_top, list_h) -> bool:
        """Handle a mouse event in the flat transaction-list view.

        Returns True if the event was consumed, False otherwise.
        """
        if not self.filtered:
            return False

        if bstate & curses.BUTTON4_PRESSED:
            self.cursor = max(self.cursor - 3, 0)
            self.show_detail = -1
            self._scroll_into_view(list_h)
            return True

        if bstate & curses.BUTTON5_PRESSED:
            self.cursor = min(self.cursor + 3, len(self.filtered) - 1)
            self.show_detail = -1
            self._scroll_into_view(list_h)
            return True

        if bstate & (curses.BUTTON1_CLICKED | curses.BUTTON1_DOUBLE_CLICKED):
            idx = self.scroll + (my - list_top)
            if idx < 0 or idx >= len(self.filtered):
                return True
            if bstate & getattr(curses, 'BUTTON_SHIFT', 0):
                lo = min(self.cursor, idx)
                hi = max(self.cursor, idx)
                for i in range(lo, hi + 1):
                    self.selected.add(id(self.filtered[i]))
            elif bstate & getattr(curses, 'BUTTON_CTRL', 0):
                tid = id(self.filtered[idx])
                if tid in self.selected:
                    self.selected.discard(tid)
                else:
                    self.selected.add(tid)
            else:
                self.cursor = idx
                self.show_detail = -1
            self._scroll_into_view(list_h)
            return True

        return False

    # ── Split transaction helpers ──────────────────────────────────────

    def _split_remaining(self) -> Decimal:
        """Return the remaining amount after all entered splits."""
        old = self._split_txn.postings[
            self._split_txn.expense_posting_index].numeric_amount
        if old is None:
            return Decimal(0)
        total = sum((Decimal(a.replace('$', '').replace(',', ''))
                      for _, a in self._split_entries), Decimal(0))
        return old - total

    def _cancel_split(self):
        from hl.hl_curses_ui import MODE_NORMAL
        self.mode = MODE_NORMAL
        self._split_txn = None
        self._split_entries = []
        self._split_phase = 'account'
        self._split_editor = None
        self._split_amount_editor = None
        self._split_account = ''
        self._split_completer = None
        try:
            curses.curs_set(0)
        except curses.error:
            pass

    def _cancel_tag(self):
        from hl.hl_curses_ui import MODE_NORMAL
        self.mode = MODE_NORMAL
        self._tag_txn = None
        self._tag_editor = None
        try:
            curses.curs_set(0)
        except curses.error:
            pass

    def _handle_tag_key(self, key) -> bool:
        """Handle a keypress while in MODE_TAG.

        The editor text is ``key: value`` pairs separated by spaces/commas.
        Submit parses them and calls ``tag_transaction()``.
        Returns True if the key was consumed.
        """
        from hl.hl_curses_ui import MODE_NORMAL

        if key == 27:  # Esc — cancel
            self._cancel_tag()
            self._set_status('Tag edit cancelled')
            return True

        result = self._tag_editor.handle_key(key)
        if result == 'cancel':
            self._cancel_tag()
            self._set_status('Tag edit cancelled')
            return True

        if result == 'submit':
            import re
            from hl.hl_journal import tag_transaction
            text = self._tag_editor.text.strip()
            tags: dict[str, str] = {}
            remove: list[str] = []
            if text:
                for m in re.finditer(r'([\w-]+):\s*(\S+)', text):
                    tags[m.group(1)] = m.group(2)
            old_keys = set(self._tag_txn.tags or {})
            new_keys = set(tags)
            remove = list(old_keys - new_keys)
            if tag_transaction(self._tag_txn, tags, remove=remove):
                self._set_status(f'Tags updated: {len(tags)} set, {len(remove)} removed')
            else:
                self._set_status('Failed to update tags')
            self._cancel_tag()
            return True

        return True

    def _draw_tag_popup(self, stdscr, h: int, w: int):
        """Draw the tag editor popup overlay."""
        from hl.hl_curses_ui import safe_addstr

        txn = getattr(self, '_tag_txn', None)
        if txn is None:
            return

        title = 'Edit Tags'
        desc_line = f'{txn.date} {txn.description}'
        hint = 'Format: key: value  (space-separated pairs)'
        existing_line = 'Current: ' + (
            ', '.join(f'{k}: {v}' for k, v in sorted(txn.tags.items()))
            if txn.tags else '(none)')

        content_lines = [desc_line, '', existing_line, '', hint, '', 'Tags: ']
        content_lines.append('')
        content_lines.append('[Enter] save  [Esc] cancel')

        box_w = min(w - 4, max(60, max(len(l) for l in content_lines) + 6))
        box_h = min(h - 2, len(content_lines) + 2)
        box_x = (w - box_w) // 2
        box_y = max(1, (h - box_h) // 2)
        inner_w = box_w - 4

        border_attr = curses.A_REVERSE
        for dy in range(box_h):
            safe_addstr(stdscr, box_y + dy, box_x,
                        ' ' * box_w, border_attr)

        safe_addstr(stdscr, box_y, box_x + 2,
                    f' {title} ', curses.A_REVERSE | curses.A_BOLD)

        for i, line in enumerate(content_lines):
            if i + 1 >= box_h - 1:
                break
            safe_addstr(stdscr, box_y + 1 + i, box_x + 2,
                        line[:inner_w], curses.A_REVERSE)

        input_row = box_y + 1 + 6  # 'Tags: ' line
        input_col = box_x + 2 + len('Tags: ')
        input_text = self._tag_editor.text
        input_cursor = self._tag_editor.cursor

        safe_addstr(stdscr, input_row, input_col,
                    input_text[:inner_w - 8], curses.A_REVERSE)

        try:
            stdscr.move(input_row,
                        min(input_col + input_cursor, box_x + box_w - 3))
        except curses.error:
            pass

    def _handle_split_key(self, key) -> bool:
        """Handle a keypress while in MODE_SPLIT.

        Returns True if the key was consumed.
        """
        from hl.hl_curses_ui import MODE_NORMAL

        if key == 27:  # Esc — cancel split
            self._cancel_split()
            self._set_status('Split cancelled')
            return True

        if self._split_phase == 'account':
            if key == curses.KEY_UP or key == 16:
                self._split_completer.move_up()
                return True
            if key == curses.KEY_DOWN or key == 14:
                self._split_completer.move_down()
                return True
            if key == ord('\t'):
                sel = self._split_completer.get_selection()
                if sel:
                    self._split_editor.text = sel
                    self._split_editor.cursor = len(sel)
                    self._split_completer.update(sel)
                return True

            result = self._split_editor.handle_key(key)
            if result == 'cancel':
                self._cancel_split()
                self._set_status('Split cancelled')
                return True
            if result == 'submit':
                acct = (self._split_completer.get_selection()
                        or self._split_editor.text.strip())
                if acct:
                    self._split_account = acct
                    self._split_phase = 'amount'
                    remaining = self._split_remaining()
                    self._split_amount_editor.text = f'${remaining:,.2f}'
                    self._split_amount_editor.cursor = len(
                        self._split_amount_editor.text)
                return True
            if result == 'changed':
                self._split_completer.update(self._split_editor.text)
            return True

        if self._split_phase == 'amount':
            result = self._split_amount_editor.handle_key(key)
            if result == 'cancel':
                self._split_phase = 'account'
                self._split_account = ''
                self._split_editor.text = ''
                self._split_editor.cursor = 0
                self._split_completer.update('')
                self._split_completer.visible = True
                self._split_completer.selected = 0
                return True
            if result == 'submit':
                amt_text = self._split_amount_editor.text.strip()
                if not amt_text:
                    return True
                if not amt_text.startswith('$'):
                    amt_text = f'${amt_text}'
                import re
                clean = re.sub(r'[^0-9.\-]', '', amt_text)
                try:
                    val = Decimal(clean)
                except (InvalidOperation, ValueError, ArithmeticError):
                    self._set_status('Invalid amount')
                    return True
                if val <= 0:
                    self._set_status('Amount must be positive')
                    return True

                self._split_entries.append(
                    (self._split_account, amt_text))

                remaining = self._split_remaining()
                if remaining == Decimal(0) and len(self._split_entries) >= 2:
                    from hl.hl_journal import split_transaction
                    if split_transaction(self._split_txn,
                                         self._split_entries):
                        n = len(self._split_entries)
                        self._cancel_split()
                        self.reload()
                        self._set_status(
                            f'Split into {n} postings')
                    else:
                        self._cancel_split()
                        self._set_status('Split failed')
                    return True
                if remaining < Decimal(0):
                    self._split_entries.pop()
                    self._set_status(
                        'Amount exceeds remaining balance')
                    return True

                self._split_phase = 'account'
                self._split_account = ''
                self._split_editor.text = ''
                self._split_editor.cursor = 0
                self._split_completer.update('')
                self._split_completer.visible = True
                self._split_completer.selected = 0
                return True
            return True

        return False

    def _draw_split_popup(self, stdscr, h: int, w: int):
        """Draw the split transaction popup overlay."""
        from hl.hl_curses_ui import safe_addstr

        txn = self._split_txn
        if txn is None:
            return

        idx = txn.expense_posting_index
        original = txn.postings[idx].amount
        remaining = self._split_remaining()

        title = 'Split Transaction'
        desc_line = f'{txn.date} {txn.description}'
        orig_line = f'Original: {original}'
        remain_line = f'Remaining: ${remaining:,.2f}'

        content_lines = [desc_line, orig_line, '']
        for i, (acct, amt) in enumerate(self._split_entries):
            content_lines.append(f'  {i + 1}. {acct:<35s} {amt}')
        content_lines.append('')
        content_lines.append(remain_line)
        content_lines.append('')

        if self._split_phase == 'account':
            content_lines.append('Account: ')
            input_text = self._split_editor.text
            input_cursor = self._split_editor.cursor
        else:
            content_lines.append(f'Account: {self._split_account}')
            content_lines.append('Amount:  ')
            input_text = self._split_amount_editor.text
            input_cursor = self._split_amount_editor.cursor

        content_lines.append('')
        content_lines.append('[Enter] confirm  [Tab] complete  [Esc] cancel')

        box_w = min(w - 4, max(60, max(len(l) for l in content_lines) + 6))
        box_h = min(h - 2, len(content_lines) + 2)
        box_x = (w - box_w) // 2
        box_y = max(1, (h - box_h) // 2)
        inner_w = box_w - 4

        border_attr = curses.A_REVERSE
        for dy in range(box_h):
            safe_addstr(stdscr, box_y + dy, box_x,
                        ' ' * box_w, border_attr)

        safe_addstr(stdscr, box_y, box_x + 2,
                    f' {title} ', curses.A_REVERSE | curses.A_BOLD)

        for i, line in enumerate(content_lines):
            if i + 1 >= box_h - 1:
                break
            safe_addstr(stdscr, box_y + 1 + i, box_x + 2,
                        line[:inner_w], curses.A_REVERSE)

        if self._split_phase == 'account':
            input_row = box_y + 1 + len(content_lines) - 3
            input_col = box_x + 2 + len('Account: ')
        else:
            input_row = box_y + 1 + len(content_lines) - 3
            input_col = box_x + 2 + len('Amount:  ')

        safe_addstr(stdscr, input_row, input_col,
                    input_text[:inner_w - 12], curses.A_REVERSE)

        try:
            stdscr.move(input_row,
                        min(input_col + input_cursor, box_x + box_w - 3))
        except curses.error:
            pass

        if (self._split_phase == 'account'
                and self._split_completer
                and self._split_completer.visible):
            matches = self._split_completer.matches[:8]
            if matches:
                comp_y = input_row + 1
                comp_x = input_col
                for ci, m in enumerate(matches):
                    attr = curses.A_REVERSE
                    if ci == self._split_completer.selected:
                        attr = curses.A_BOLD | curses.A_UNDERLINE
                    if comp_y + ci < box_y + box_h - 1:
                        safe_addstr(stdscr, comp_y + ci, comp_x,
                                    m[:inner_w - 12], attr)

    def _jump_uncategorized(self, forward: bool, list_h: int):
        """Jump cursor to the next/previous uncategorized transaction."""
        if not self.filtered:
            return
        start = self.cursor
        step = 1 if forward else -1
        i = start + step
        while 0 <= i < len(self.filtered):
            if self.filtered[i].is_uncategorized:
                self.cursor = i
                self.show_detail = -1
                self._scroll_into_view(list_h)
                return
            i += step
        self._set_status('No more uncategorized')

    def _get_summary(self, txns) -> dict:
        """Compute summary statistics for a list of transactions."""
        from hl.hl_models import ZERO
        total = sum((t.numeric_amount for t in txns), ZERO)
        count = len(txns)
        cats: dict[str, Decimal] = defaultdict(lambda: ZERO)
        for t in txns:
            cats[t.category] += t.numeric_amount
        top_cats = sorted(cats.items(), key=lambda x: x[1], reverse=True)[:5]
        return {'total': total, 'count': count, 'top_categories': top_cats}

    # ── Draw methods (shared with tree view via MRO) ──────────────────

    def _draw_list(self, stdscr, top: int, height: int, w: int):
        """Render the flat transaction list."""
        from hl.hl_curses_ui import COLOR_DIM, safe_addstr
        from hl.hl_models import ZERO

        if not self.filtered:
            msg = 'No matching transactions'
            if self.search_text:
                msg += f' for "{self.search_text}"'
            safe_addstr(stdscr, top + 1, 2, msg, curses.A_DIM)
            return

        has_source = any(getattr(t, 'source', '') for t in self.filtered)
        src_w = 5 if has_source else 0
        date_w = 10
        amt_w = 12
        max_cat = max((len(t.category) for t in self.filtered), default=18)
        fixed = date_w + amt_w + src_w + 7 + (1 if src_w else 0)
        cat_w = min(max_cat, max(18, w - fixed - 14))
        desc_w = w - date_w - amt_w - cat_w - src_w - 7 - (1 if src_w else 0)

        total = sum((t.numeric_amount for t in self.filtered), ZERO)
        if total != ZERO:
            total_str = f"${total:,.2f}"
            amt_x = src_w + (1 if src_w else 0) + 2 + date_w + 1
            safe_addstr(stdscr, top, amt_x, total_str.rjust(amt_w), curses.A_DIM)
        top += 1
        height -= 1

        separator_drawn = False
        for i in range(height):
            idx = self.scroll + i
            if idx >= len(self.filtered):
                break
            txn = self.filtered[idx]
            row = top + i

            if not separator_drawn and not txn.is_uncategorized and idx > 0 \
                    and self.filtered[idx - 1].is_uncategorized:
                safe_addstr(stdscr, row, 0, '·' * w, curses.color_pair(COLOR_DIM))
                separator_drawn = True
                continue

            is_cursor = idx == self.cursor
            is_selected = id(txn) in self.selected

            self._draw_txn_row(stdscr, row, w, txn, is_cursor, is_selected,
                               date_w, desc_w, cat_w, amt_w,
                               src_w=src_w)

    def _draw_txn_row(self, stdscr, row, w, txn, is_cursor, is_selected,
                      date_w, desc_w, cat_w, amt_w, cat_prefix='',
                      src_w=0):
        """Render a single transaction row. Shared between list and tree views.

        Column order: Source, Date, Amount, Description, Category.
        Source column is only rendered when *src_w* > 0.
        """
        from hl.hl_curses_ui import (
            COLOR_CURSOR, COLOR_DIM, COLOR_RED, COLOR_GREEN,
            COLOR_YELLOW, COLOR_CYAN,
            safe_addstr, truncate, truncate_start,
        )

        sel_mark = '*' if is_selected else ' '
        date_str = txn.date
        desc_str = truncate(txn.description, max(10, desc_w))
        display_cat = txn.category
        if cat_prefix and display_cat.startswith(cat_prefix):
            display_cat = display_cat[len(cat_prefix):]
        cat_str = truncate_start(display_cat, cat_w)
        amt_str = txn.amount.rjust(amt_w)

        line_attr = curses.A_NORMAL
        if is_cursor:
            line_attr = curses.color_pair(COLOR_CURSOR)
        elif is_selected:
            line_attr = curses.A_BOLD

        safe_addstr(stdscr, row, 0, ' ' * w, line_attr)

        col = 0
        safe_addstr(stdscr, row, col, sel_mark, line_attr | curses.A_BOLD)
        col += 2

        if src_w:
            src_str = getattr(txn, 'source', '--') or '--'
            safe_addstr(stdscr, row, col,
                        src_str[:src_w].ljust(src_w),
                        line_attr | curses.color_pair(COLOR_DIM))
            col += src_w + 1

        safe_addstr(stdscr, row, col, date_str, line_attr)
        col += date_w + 1

        amt_attr = line_attr | curses.A_BOLD
        if not is_cursor:
            if txn.is_uncategorized:
                amt_attr |= curses.color_pair(COLOR_RED)
            elif txn.category.startswith('income:'):
                amt_attr |= curses.color_pair(COLOR_GREEN)
            elif txn.category.startswith('expenses:'):
                amt_attr |= curses.color_pair(COLOR_YELLOW)
            elif txn.category.startswith('transfers:'):
                amt_attr |= curses.color_pair(COLOR_CYAN)
        safe_addstr(stdscr, row, col, amt_str, amt_attr)
        col += amt_w + 2

        safe_addstr(stdscr, row, col, desc_str.ljust(max(10, desc_w)), line_attr)
        col += max(10, desc_w) + 1

        cat_attr = line_attr
        if not is_cursor:
            if txn.is_uncategorized:
                cat_attr |= curses.color_pair(COLOR_RED)
            elif txn.category.startswith('income:'):
                cat_attr |= curses.color_pair(COLOR_GREEN)
            elif txn.category.startswith('expenses:'):
                cat_attr |= curses.color_pair(COLOR_YELLOW)
            elif txn.category.startswith('transfers:'):
                cat_attr |= curses.color_pair(COLOR_CYAN)
        safe_addstr(stdscr, row, col, cat_str.ljust(cat_w), cat_attr)

    def _draw_detail(self, stdscr, top: int, height: int, w: int,
                     txn_list: list, detail_idx: int):
        """Render the transaction detail panel. Shared between list and tree views."""
        from hl.hl_curses_ui import (
            COLOR_DIM, COLOR_CYAN, COLOR_RED, COLOR_GREEN, COLOR_YELLOW,
            safe_addstr, truncate,
        )

        if detail_idx < 0 or detail_idx >= len(txn_list):
            return
        txn = txn_list[detail_idx]

        safe_addstr(stdscr, top, 0, '─' * w, curses.color_pair(COLOR_DIM))
        row = top + 1

        header = f'{txn.date}'
        if txn.status:
            header += f' {txn.status}'
        if txn.code:
            header += f' ({txn.code})'
        header += f' {txn.description}'
        safe_addstr(stdscr, row, 1, truncate(header, w - 2),
                    curses.A_BOLD | curses.color_pair(COLOR_CYAN))
        row += 1

        if txn.comment:
            safe_addstr(stdscr, row, 3, f'; {txn.comment}', curses.A_DIM)
            row += 1

        for p in txn.postings:
            if row >= top + height:
                break
            acct = p.account
            amt = p.amount
            if p.is_uncategorized:
                attr = curses.color_pair(COLOR_RED)
            elif p.is_expense:
                attr = curses.color_pair(COLOR_YELLOW)
            elif p.is_income:
                attr = curses.color_pair(COLOR_GREEN)
            else:
                attr = curses.A_NORMAL

            pad = max(4, w - len(acct) - len(amt) - 8)
            line = f'    {acct}' + ' ' * pad + amt
            safe_addstr(stdscr, row, 0, truncate(line, w - 1), attr)
            row += 1

        row += 1
        if row < top + height:
            loc = f'{os.path.basename(txn.file_path)}:{txn.line_number}'
            safe_addstr(stdscr, row, 3, loc, curses.A_DIM)

    # ── Help ──────────────────────────────────────────────────────────

    def _list_help_lines(self):
        """Return help text tuples for the flat transaction-list view."""
        return [
            ('Navigation', ''),
            ('  j/↓  k/↑', 'Move cursor down / up'),
            ('  PgDn/C-d  PgUp/C-u', 'Page down / up'),
            ('  g/Home  G/End', 'First / last transaction'),
            ('  Enter/→/l', 'Toggle transaction detail'),
            ('  ←/h', 'Close detail / clear search / back to menu'),
            ('  n / N', 'Jump to next / prev uncategorized'),
            ('', ''),
            ('Search & Filter', ''),
            ('  / or f or C-f', 'Open search (live filter)'),
            ('', '  #tag filters by category'),
            ('', '  Regex supported in text terms'),
            ('  C-a C-e C-f C-b', 'Emacs line editing in search'),
            ('  C-k C-w C-y', 'Kill/yank in search'),
            ('  M-f M-b M-d', 'Word movement/delete'),
            ('  U', 'Toggle uncategorized-only filter'),
            ('  F', 'Find similar transactions'),
            ('', ''),
            ('Sort', ''),
            ('  s / S', 'Cycle sort forward / backward'),
            ('', '  Date ↑↓, Amount ↑↓, Category, Description'),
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
            ('  E', 'Open in $EDITOR at line'),
            ('  S', 'Subcategorize (show only subcategories)'),
            ('  P', 'Move to parent category'),
            ('  R', 'Reload journal from disk'),
            ('  i', 'Show summary statistics'),
            ('  x', 'Split transaction into multiple categories'),
            ('  t', 'Edit tags (key: value pairs)'),
            ('  Ctrl-Y', 'Copy transaction to clipboard'),
            ('  Ctrl-E', 'Export filtered view to CSV'),
            ('', ''),
            ('Undo/Redo', ''),
            ('  Ctrl-Z', 'Undo last categorization'),
            ('  Ctrl-R', 'Redo'),
            ('  Ctrl-H', 'View undo history'),
            ('', ''),
            ('Category Input', ''),
            ('  Tab', 'Accept autocomplete suggestion'),
            ('  ↑/↓', 'Navigate autocomplete list'),
            ('  Enter', 'Confirm category'),
            ('  Esc', 'Cancel'),
            ('', '  New categories with ":" auto-offered'),
            ('', ''),
            ('Views', ''),
            ('  v', 'Toggle Transaction List / Tree view'),
            ('  Tab', 'Switch to Category Tree view'),
            ('  C', 'Jump to current txn\'s category in tree'),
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
            ('  q / Esc', 'Back to menu (clears search first)'),
            ('  Ctrl-Q', 'Quit (with confirmation)'),
            ('  Ctrl-L', 'Redraw screen'),
        ]


# ── CLI entry point ──────────────────────────────────────────────────────

def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hl_list_ui",
        description="Transaction list view mixin for hledger Categories UI.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            This module provides ListMixin — the flat transaction-list view
            with selection, sorting, detail panel, and shared row-drawing
            helpers used by both the list and tree views.

            Run --verify to check that all expected methods are present.
        """),
    )
    parser.add_argument(
        "--verify", action="store_true",
        help="verify the module loads and list all mixin methods",
    )
    parser.add_argument(
        "--methods", action="store_true",
        help="list all public methods provided by ListMixin",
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
            name for name in dir(ListMixin)
            if not name.startswith('__')
        )
        print(f"ListMixin: {len(methods)} methods")
        for m in methods:
            print(f"  {m}")
        if args.verify:
            expected = {
                '_handle_list_key',
                '_draw_list', '_draw_txn_row', '_draw_detail',
                '_get_action_targets', '_scroll_into_view',
                '_jump_uncategorized', '_get_summary',
                '_list_help_lines',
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
