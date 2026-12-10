#!/usr/bin/env python3
"""hl_palette_ui — command palette mixin for hledger Categories UI.

Provides the PaletteMixin class containing the command palette overlay,
all palette action methods, the undo-history viewer, and their keyboard
handlers and drawing routines.

Usage as library:
    from hl.hl_palette_ui import PaletteMixin

Usage from CLI:
    python -m hl.hl_palette_ui --help
    python -m hl.hl_palette_ui --verify
"""

from __future__ import annotations

import argparse
import curses
import logging
import sys
import textwrap

__all__ = [
    "PaletteMixin",
]

logger = logging.getLogger(__name__)


# ── PaletteMixin ─────────────────────────────────────────────────────────

class PaletteMixin:
    """Mixin providing command-palette behaviour for CategoriesUI.

    Expects the host class to supply the following instance attributes:

        mode, view, _palette_editor, _palette_commands, _palette_filtered,
        _palette_cursor, changes_made, _quit_requested,
        category_editor, completer, all_accounts, selected, filtered,
        cursor, show_detail, search_text, sort_mode, last_category,
        uncategorized_only, _subcategorize_prefix,
        tree_txn_list, tree_txn_cursor, tree_txn_selected, tree_txn_detail,
        tree_category_filter, confirm_action, confirm_text,
        _undo_mgr, _undo_cursor, _undo_scroll,

    and methods:

        _set_status(), _refilter(), reload(), _rebuild_tree(),
        _update_tree_transactions(), _apply_undo_entries(),
        _get_action_targets(), _get_tree_txn_targets(),
        _expand_tree_to(), _apply_sort(), _cycle_sort(),
    """

    # ── Open palette ──────────────────────────────────────────────────

    def _open_command_palette(self):
        """Open the command palette overlay."""
        from hl.hl_curses_ui import LineEditor, MODE_COMMAND_PALETTE
        self._palette_editor = LineEditor()
        self._palette_commands = self._build_palette_commands()
        self._palette_filtered = list(self._palette_commands)
        self._palette_cursor = 0
        self.mode = MODE_COMMAND_PALETTE
        curses.curs_set(1)

    def _build_palette_commands(self):
        """Build the list of available palette commands based on current view."""
        from hl.hl_curses_ui import VIEW_TRANSACTIONS, VIEW_TREE, VIEW_TREE_TRANSACTIONS

        cmds = []

        cmds.append(('Search', 'C-f', lambda: self._palette_action_search()))
        cmds.append(('Undo', 'C-z', lambda: self._palette_action_undo()))
        cmds.append(('Redo', 'C-r', lambda: self._palette_action_redo()))
        cmds.append(('Undo History', 'C-h', lambda: self._palette_action_undo_history()))
        cmds.append(('Reload', 'R', lambda: self._palette_action_reload()))
        cmds.append(('Help', '?', lambda: self._palette_action_help()))
        cmds.append(('Quit', 'C-q', lambda: self._palette_action_quit()))

        if self.view in (VIEW_TRANSACTIONS, VIEW_TREE_TRANSACTIONS):
            cmds.append(('Categorize', 'c', lambda: self._palette_action_categorize()))
            cmds.append(('Apply Last Category', '.', lambda: self._palette_action_apply_last()))
            cmds.append(('Uncategorize', 'u', lambda: self._palette_action_uncategorize()))
            cmds.append(('Subcategorize', 'S', lambda: self._palette_action_subcategorize()))
            cmds.append(('Move to Parent Category', 'P', lambda: self._palette_action_parent()))
            cmds.append(('Select All / Deselect All', 'a', lambda: self._palette_action_select_all()))
            cmds.append(('Select All Uncategorized', '*', lambda: self._palette_action_select_uncat()))
            cmds.append(('Toggle Detail', 'Enter', lambda: self._palette_action_detail()))
            cmds.append(('Open in Editor', 'E', lambda: self._palette_action_editor()))
            cmds.append(('Sort', 's', lambda: self._palette_action_sort()))

        if self.view == VIEW_TRANSACTIONS:
            cmds.append(('Switch to Tree View', 'Tab', lambda: self._palette_action_tree_view()))
            cmds.append(('Jump to Category in Tree', 'C', lambda: self._palette_action_jump_cat()))
            cmds.append(('Toggle Uncategorized Filter', 'U', lambda: self._palette_action_uncat_filter()))
            cmds.append(('Find Similar Transactions', 'F', lambda: self._palette_action_find_similar()))
            cmds.append(('Statistics', 'i', lambda: self._palette_action_stats()))

        if self.view == VIEW_TREE:
            cmds.append(('Expand / Collapse', 'Enter', None))
            cmds.append(('Switch to List View', 'Tab', lambda: self._palette_action_list_view()))
            cmds.append(('Toggle Flat Mode', 'F', None))

        if self.view == VIEW_TREE_TRANSACTIONS:
            cmds.append(('Back to Tree', 'Esc', lambda: self._palette_action_back_tree()))

        cmds.append(('Next Period', ']', lambda: self._palette_action_period(1)))
        cmds.append(('Previous Period', '[', lambda: self._palette_action_period(-1)))
        cmds.append(('Cycle Timeframe', 'T', None))

        return cmds

    def _filter_palette(self):
        """Filter palette commands based on current editor text."""
        text = self._palette_editor.text.lower()
        if not text:
            self._palette_filtered = list(self._palette_commands)
        else:
            self._palette_filtered = [
                c for c in self._palette_commands
                if text in c[0].lower() or text in c[1].lower()
            ]
        if self._palette_cursor >= len(self._palette_filtered):
            self._palette_cursor = max(0, len(self._palette_filtered) - 1)

    # ── Key handler ───────────────────────────────────────────────────

    def _handle_command_palette_key(self, key, stdscr) -> bool:
        """Handle a keypress in the command palette overlay.

        Returns True if the key was consumed.
        """
        from hl.hl_curses_ui import MODE_NORMAL

        if key == 27 or key == ord('q') and not self._palette_editor.text:
            self.mode = MODE_NORMAL
            curses.curs_set(0)
            return True

        if key == curses.KEY_DOWN or key == 14:
            if self._palette_cursor < len(self._palette_filtered) - 1:
                self._palette_cursor += 1
            return True

        if key == curses.KEY_UP or key == 16:
            if self._palette_cursor > 0:
                self._palette_cursor -= 1
            return True

        if key == ord('\n') or key == curses.KEY_ENTER:
            if self._palette_filtered:
                _, _, callback = self._palette_filtered[self._palette_cursor]
                self.mode = MODE_NORMAL
                curses.curs_set(0)
                if callback:
                    callback()
            else:
                self.mode = MODE_NORMAL
                curses.curs_set(0)
            return True

        self._palette_editor.handle_key(key)
        self._filter_palette()
        return True

    # ── Undo history key handler ──────────────────────────────────────

    def _handle_undo_history_key(self, key, stdscr) -> bool:
        """Handle a keypress in the undo-history viewer.

        Returns True if the key was consumed.
        """
        from hl.hl_curses_ui import MODE_NORMAL

        if key == 27 or key == ord('q'):
            self.mode = MODE_NORMAL
            return True

        total = len(self._undo_mgr.all_entries)
        if key == curses.KEY_DOWN or key == ord('j'):
            if self._undo_cursor < total:
                self._undo_cursor += 1
            return True
        if key == curses.KEY_UP or key == ord('k'):
            if self._undo_cursor > 0:
                self._undo_cursor -= 1
            return True

        if key == ord('\n') or key == curses.KEY_ENTER:
            target = self._undo_cursor
            current = self._undo_mgr.undo_count
            if target < current:
                for _ in range(current - target):
                    entries = self._undo_mgr.pop_undo()
                    if entries:
                        self._apply_undo_entries(entries, reverse=True)
            elif target > current:
                for _ in range(target - current):
                    entries = self._undo_mgr.pop_redo()
                    if entries:
                        self._apply_undo_entries(entries, reverse=False)
            self._set_status(f'Jumped to state {target}')
            self.mode = MODE_NORMAL
            return True

        return False

    # ── Palette actions ───────────────────────────────────────────────

    def _palette_action_search(self):
        from hl.hl_curses_ui import (
            MODE_SEARCH, VIEW_STARTUP, VIEW_TRANSACTIONS, VIEW_TREE,
            VIEW_TREE_TRANSACTIONS,
        )
        if self.view == VIEW_STARTUP:
            self.view = VIEW_TRANSACTIONS
        elif self.view == VIEW_TREE_TRANSACTIONS:
            self.view = VIEW_TREE
        self.mode = MODE_SEARCH
        curses.curs_set(1)

    def _palette_action_undo(self):
        entries = self._undo_mgr.pop_undo()
        if entries:
            self._apply_undo_entries(entries, reverse=True)
            e = entries[0]
            n = len(entries)
            label = f'{e.txn_description[:30]}' if n == 1 else f'{n} txns'
            self._set_status(f'Undo: {label} ({e.new_account} \u2192 {e.old_account})')
        else:
            self._set_status('Nothing to undo')

    def _palette_action_redo(self):
        entries = self._undo_mgr.pop_redo()
        if entries:
            self._apply_undo_entries(entries, reverse=False)
            e = entries[0]
            n = len(entries)
            label = f'{e.txn_description[:30]}' if n == 1 else f'{n} txns'
            self._set_status(f'Redo: {label} ({e.old_account} \u2192 {e.new_account})')
        else:
            self._set_status('Nothing to redo')

    def _palette_action_undo_history(self):
        from hl.hl_curses_ui import MODE_UNDO_HISTORY
        if not self._undo_mgr.undo_count and not self._undo_mgr.redo_count:
            self._set_status('No undo history')
        else:
            self.mode = MODE_UNDO_HISTORY
            self._undo_cursor = self._undo_mgr.undo_count
            self._undo_scroll = 0

    def _palette_action_reload(self):
        from hl.hl_curses_ui import VIEW_TREE_TRANSACTIONS
        self.reload()
        self._rebuild_tree()
        if self.view == VIEW_TREE_TRANSACTIONS:
            self._update_tree_transactions()
        self._set_status('Reloaded')

    def _palette_action_help(self):
        from hl.hl_curses_ui import MODE_HELP
        self.mode = MODE_HELP

    def _palette_action_quit(self):
        from hl.hl_curses_ui import MODE_CONFIRM
        if self.changes_made > 0:
            self.confirm_action = ('quit', [], None)
            self.mode = MODE_CONFIRM
        else:
            self._quit_requested = True

    def _palette_action_categorize(self):
        from hl.hl_curses_ui import (
            MODE_CATEGORY, VIEW_TREE_TRANSACTIONS,
            LineEditor, AccountCompleter,
        )
        targets = (self._get_tree_txn_targets() if self.view == VIEW_TREE_TRANSACTIONS
                   else self._get_action_targets())
        if not targets:
            self._set_status('No transactions selected')
            return
        self.category_editor = LineEditor()
        self.completer = AccountCompleter(self.all_accounts)
        self.completer.visible = True
        self.mode = MODE_CATEGORY
        curses.curs_set(1)

    def _palette_action_apply_last(self):
        from hl.hl_curses_ui import MODE_CONFIRM, VIEW_TREE_TRANSACTIONS
        if not self.last_category:
            self._set_status('No previous category to apply')
            return
        targets = (self._get_tree_txn_targets() if self.view == VIEW_TREE_TRANSACTIONS
                   else self._get_action_targets())
        if not targets:
            self._set_status('No transactions selected')
            return
        action = 'apply_last_tree' if self.view == VIEW_TREE_TRANSACTIONS else 'apply_last'
        self.confirm_action = (action, targets, self.last_category)
        self.mode = MODE_CONFIRM

    def _palette_action_uncategorize(self):
        from hl.hl_curses_ui import MODE_CONFIRM, VIEW_TREE_TRANSACTIONS
        targets = (self._get_tree_txn_targets() if self.view == VIEW_TREE_TRANSACTIONS
                   else self._get_action_targets())
        if not targets:
            self._set_status('No transactions selected')
            return
        action = 'uncategorize_tree' if self.view == VIEW_TREE_TRANSACTIONS else 'uncategorize'
        self.confirm_action = (action, targets, 'expenses:uncategorized')
        self.mode = MODE_CONFIRM

    def _palette_action_subcategorize(self):
        from hl.hl_curses_ui import (
            MODE_CATEGORY, VIEW_TREE_TRANSACTIONS,
            LineEditor, AccountCompleter,
        )
        targets = (self._get_tree_txn_targets() if self.view == VIEW_TREE_TRANSACTIONS
                   else self._get_action_targets())
        if not targets:
            self._set_status('No transactions selected')
            return
        cat = targets[0].category
        subs = sorted(a for a in self.all_accounts if a.startswith(cat + ':'))
        if not subs:
            self._set_status(f'No subcategories under {cat}')
            return
        self._subcategorize_prefix = cat
        self.category_editor = LineEditor()
        self.completer = AccountCompleter(subs, prefix=cat)
        self.completer.visible = True
        self.mode = MODE_CATEGORY
        curses.curs_set(1)

    def _palette_action_parent(self):
        from hl.hl_curses_ui import MODE_CONFIRM, VIEW_TREE_TRANSACTIONS
        targets = (self._get_tree_txn_targets() if self.view == VIEW_TREE_TRANSACTIONS
                   else self._get_action_targets())
        if not targets:
            self._set_status('No transactions selected')
            return
        cat = targets[0].category
        parent = ':'.join(cat.split(':')[:-1])
        if not parent:
            self._set_status('Already at top-level category')
            return
        action = 'categorize_tree' if self.view == VIEW_TREE_TRANSACTIONS else 'categorize'
        self.confirm_action = (action, targets, parent)
        self.mode = MODE_CONFIRM

    def _palette_action_select_all(self):
        from hl.hl_curses_ui import VIEW_TREE_TRANSACTIONS
        if self.view == VIEW_TREE_TRANSACTIONS:
            if self.tree_txn_selected:
                self.tree_txn_selected.clear()
            else:
                for t in self.tree_txn_list:
                    self.tree_txn_selected.add(id(t))
        else:
            if self.selected:
                self.selected.clear()
            else:
                for t in self.filtered:
                    self.selected.add(id(t))

    def _palette_action_select_uncat(self):
        from hl.hl_curses_ui import VIEW_TREE_TRANSACTIONS
        if self.view == VIEW_TREE_TRANSACTIONS:
            for t in self.tree_txn_list:
                if t.is_uncategorized:
                    self.tree_txn_selected.add(id(t))
        else:
            for t in self.filtered:
                if t.is_uncategorized:
                    self.selected.add(id(t))

    def _palette_action_detail(self):
        from hl.hl_curses_ui import VIEW_TREE_TRANSACTIONS
        if self.view == VIEW_TREE_TRANSACTIONS:
            if self.tree_txn_detail == self.tree_txn_cursor:
                self.tree_txn_detail = -1
            else:
                self.tree_txn_detail = self.tree_txn_cursor
        else:
            if self.show_detail == self.cursor:
                self.show_detail = -1
            else:
                self.show_detail = self.cursor

    def _palette_action_editor(self):
        from hl.hl_curses_ui import VIEW_TREE_TRANSACTIONS
        from hl.hl_journal import open_editor
        if self.view == VIEW_TREE_TRANSACTIONS:
            txns = self.tree_txn_list
            idx = self.tree_txn_cursor
        else:
            txns = self.filtered
            idx = self.cursor
        if 0 <= idx < len(txns):
            txn = txns[idx]
            open_editor(txn.file_path, txn.line_number)

    def _palette_action_sort(self):
        from hl.hl_curses_ui import (
            SORT_DATE_ASC, SORT_DATE_DESC, SORT_AMOUNT_ASC,
            SORT_AMOUNT_DESC, SORT_CATEGORY, SORT_DESCRIPTION,
            SORT_LABELS,
        )
        modes = [SORT_DATE_ASC, SORT_DATE_DESC, SORT_AMOUNT_ASC,
                 SORT_AMOUNT_DESC, SORT_CATEGORY, SORT_DESCRIPTION]
        idx = modes.index(self.sort_mode) if self.sort_mode in modes else 0
        self.sort_mode = modes[(idx + 1) % len(modes)]
        self._apply_sort()
        self._set_status(f'Sort: {SORT_LABELS[self.sort_mode]}')

    def _palette_action_tree_view(self):
        from hl.hl_curses_ui import VIEW_TREE
        self.view = VIEW_TREE
        self._rebuild_tree()

    def _palette_action_list_view(self):
        from hl.hl_curses_ui import VIEW_TRANSACTIONS
        self.view = VIEW_TRANSACTIONS

    def _palette_action_jump_cat(self):
        from hl.hl_curses_ui import VIEW_TREE
        if self.filtered and 0 <= self.cursor < len(self.filtered):
            cat = self.filtered[self.cursor].category
            if cat:
                self._expand_tree_to(cat)
                self.view = VIEW_TREE
                self._set_status(f'Category: {cat}')

    def _palette_action_uncat_filter(self):
        self.uncategorized_only = not self.uncategorized_only
        self._refilter()
        label = 'on' if self.uncategorized_only else 'off'
        self._set_status(f'Uncategorized filter: {label}')

    def _palette_action_stats(self):
        pass

    def _palette_action_find_similar(self):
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

    def _palette_action_back_tree(self):
        from hl.hl_curses_ui import VIEW_TREE
        self.view = VIEW_TREE
        self.tree_txn_selected.clear()
        self.tree_txn_detail = -1

    def _palette_action_period(self, direction):
        pass

    # ── Draw methods ──────────────────────────────────────────────────

    def _draw_command_palette(self, stdscr, h: int, w: int):
        """Draw the command palette overlay."""
        from hl.hl_curses_ui import (
            COLOR_POPUP, COLOR_POPUP_SEL, COLOR_POPUP_BORDER, COLOR_CYAN,
            safe_addstr,
        )

        box_w = max(40, min(w * 3 // 5, 72))
        max_items = min(len(self._palette_filtered), 16)
        box_h = max_items + 3
        box_x = (w - box_w) // 2
        box_y = max(1, h // 4 - 1)
        if box_y + box_h >= h:
            box_h = h - box_y - 1
            max_items = box_h - 3

        border_attr = curses.color_pair(COLOR_POPUP_BORDER)
        bg_attr = curses.color_pair(COLOR_POPUP)
        sel_attr = curses.color_pair(COLOR_POPUP_SEL) | curses.A_BOLD

        top_border = '\u250c' + '\u2500' * (box_w - 2) + '\u2510'
        bot_border = '\u2514' + '\u2500' * (box_w - 2) + '\u2518'
        safe_addstr(stdscr, box_y, box_x, top_border, border_attr)
        for dy in range(1, box_h - 1):
            safe_addstr(stdscr, box_y + dy, box_x, '\u2502', border_attr)
            safe_addstr(stdscr, box_y + dy, box_x + 1,
                        ' ' * (box_w - 2), bg_attr)
            safe_addstr(stdscr, box_y + dy, box_x + box_w - 1,
                        '\u2502', border_attr)
        safe_addstr(stdscr, box_y + box_h - 1, box_x, bot_border, border_attr)

        inner_w = box_w - 4
        prompt = '> '
        text = self._palette_editor.text if self._palette_editor else ''
        safe_addstr(stdscr, box_y + 1, box_x + 2, prompt,
                    curses.color_pair(COLOR_CYAN) | curses.A_BOLD)
        safe_addstr(stdscr, box_y + 1, box_x + 2 + len(prompt),
                    text[:inner_w - len(prompt)], bg_attr)

        sep = '\u2500' * (box_w - 2)
        safe_addstr(stdscr, box_y + 2, box_x + 1, sep, border_attr)

        scroll = 0
        if self._palette_cursor >= scroll + max_items:
            scroll = self._palette_cursor - max_items + 1
        if self._palette_cursor < scroll:
            scroll = self._palette_cursor

        for i in range(max_items):
            idx = scroll + i
            if idx >= len(self._palette_filtered):
                break
            row_y = box_y + 3 + i
            name, hint, _ = self._palette_filtered[idx]
            is_sel = idx == self._palette_cursor
            attr = sel_attr if is_sel else bg_attr

            safe_addstr(stdscr, row_y, box_x + 1, ' ' * (box_w - 2), attr)
            safe_addstr(stdscr, row_y, box_x + 2, name[:inner_w - 12], attr)
            if hint:
                hint_x = box_x + box_w - 2 - len(hint)
                hint_attr = attr if is_sel else (bg_attr | curses.A_DIM)
                safe_addstr(stdscr, row_y, max(box_x + 2, hint_x),
                            hint[:inner_w], hint_attr)

        try:
            cursor_x = box_x + 2 + len(prompt) + (self._palette_editor.cursor if self._palette_editor else 0)
            if cursor_x < box_x + box_w - 1 and box_y + 1 < h:
                stdscr.move(box_y + 1, cursor_x)
        except curses.error:
            pass

    def _draw_undo_history(self, stdscr, top: int, height: int, w: int):
        """Draw the undo history viewer."""
        from hl.hl_curses_ui import (
            COLOR_DIM, COLOR_GREEN, COLOR_CURSOR,
            safe_addstr, truncate,
        )

        history = self._undo_mgr.all_entries
        if not history:
            safe_addstr(stdscr, top + 1, 2, 'No undo history', curses.A_DIM)
            return

        safe_addstr(stdscr, top, 2, 'Undo History', curses.A_BOLD)
        safe_addstr(stdscr, top, 16, '  (j/k navigate, Enter jump, q/Esc close)',
                    curses.A_DIM)
        row_top = top + 1
        row_h = height - 1
        total = len(history)

        if self._undo_cursor < self._undo_scroll:
            self._undo_scroll = self._undo_cursor
        elif self._undo_cursor >= self._undo_scroll + row_h:
            self._undo_scroll = self._undo_cursor - row_h + 1

        undo_count = self._undo_mgr.undo_count
        for i in range(row_h):
            idx = self._undo_scroll + i
            if idx > total:
                break
            row = row_top + i

            if idx == undo_count:
                marker = '\u25b6 current state'
                attr = curses.A_BOLD | curses.color_pair(COLOR_GREEN)
                if idx == self._undo_cursor:
                    attr = curses.color_pair(COLOR_CURSOR) | curses.A_BOLD
                safe_addstr(stdscr, row, 0, ' ' * w,
                            curses.color_pair(COLOR_CURSOR) if idx == self._undo_cursor else curses.A_NORMAL)
                safe_addstr(stdscr, row, 2, marker, attr)
                continue

            if idx < undo_count:
                prefix = '  '
                state_hint = 'applied'
            else:
                prefix = '  '
                state_hint = 'undone'

            actual_idx = idx if idx < undo_count else idx - 1
            if actual_idx < 0 or actual_idx >= len(history):
                continue
            entries = history[actual_idx]
            if not entries:
                continue

            e = entries[0]
            n = len(entries)
            desc = e.txn_description[:30]
            if n > 1:
                desc = f'{n} txns'
            line = f'{prefix}{e.txn_date}  {desc}  {e.old_account} \u2192 {e.new_account}  [{state_hint}]'

            is_cursor = idx == self._undo_cursor
            attr = curses.A_NORMAL
            if is_cursor:
                attr = curses.color_pair(COLOR_CURSOR)
            elif state_hint == 'undone':
                attr = curses.A_DIM

            safe_addstr(stdscr, row, 0, ' ' * w, attr)
            safe_addstr(stdscr, row, 0, truncate(line, w - 1), attr)


# ── CLI entry point ──────────────────────────────────────────────────────

def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hl_palette_ui",
        description="Command palette mixin for hledger Categories UI.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            This module provides PaletteMixin — the command palette overlay,
            all palette action methods (~28), the undo-history viewer, and
            their keyboard handlers and drawing routines.

            Run --verify to check that all expected methods are present.
        """),
    )
    parser.add_argument(
        "--verify", action="store_true",
        help="verify the module loads and list all mixin methods",
    )
    parser.add_argument(
        "--methods", action="store_true",
        help="list all public methods provided by PaletteMixin",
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
            name for name in dir(PaletteMixin)
            if not name.startswith('__')
        )
        print(f"PaletteMixin: {len(methods)} methods")
        for m in methods:
            print(f"  {m}")
        if args.verify:
            expected = {
                '_open_command_palette', '_build_palette_commands',
                '_filter_palette', '_handle_command_palette_key',
                '_handle_undo_history_key',
                '_draw_command_palette', '_draw_undo_history',
                '_palette_action_search', '_palette_action_undo',
                '_palette_action_redo', '_palette_action_undo_history',
                '_palette_action_reload', '_palette_action_help',
                '_palette_action_quit', '_palette_action_categorize',
                '_palette_action_apply_last', '_palette_action_uncategorize',
                '_palette_action_subcategorize', '_palette_action_parent',
                '_palette_action_select_all', '_palette_action_select_uncat',
                '_palette_action_detail', '_palette_action_editor',
                '_palette_action_sort', '_palette_action_tree_view',
                '_palette_action_list_view', '_palette_action_jump_cat',
                '_palette_action_uncat_filter', '_palette_action_stats',
                '_palette_action_find_similar', '_palette_action_back_tree',
                '_palette_action_period',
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
