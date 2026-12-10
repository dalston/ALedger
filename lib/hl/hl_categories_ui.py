#!/usr/bin/env python3
"""hl_categories_ui — core orchestrator for hledger Categories UI.

Assembles the CategoriesUI application from independently developed mixin
modules (tree view, list view, command palette, AI assistant) and provides
the main event loop, initialisation, drawing dispatch, and CLI entry point.

Usage as library:
    from hl.hl_categories_ui import CategoriesUI

Usage from CLI:
    python -m hl.hl_categories_ui --help
    python -m hl.hl_categories_ui -f main.journal --view list
    python -m hl.hl_categories_ui --batch --uncategorized
"""

from __future__ import annotations

import argparse
import curses
import logging
import os
import sys
import termios
import textwrap
import threading
import time
from collections import defaultdict
from datetime import datetime, timedelta
from decimal import Decimal

from hl.hl_models import (
    UndoEntry,
    UndoManager,
    build_category_tree,
    flatten_tree,
    ZERO,
)
from hl.hl_journal import (
    collect_accounts,
    collect_all_transactions,
    hledger_accounts,
    recategorize_transaction,
    resolve_journal,
)
from hl.hl_filter import (
    filter_transactions,
    parse_search_query,
    strip_specials,
)
from hl.hl_config import (
    load_ai_config,
    AI_DEFAULT_MODEL,
    AI_DEFAULT_STATUS_DURATION,
)
from hl.hl_curses_ui import (
    COLOR_CURSOR,
    COLOR_CYAN,
    COLOR_DIM,
    COLOR_GREEN,
    COLOR_POPUP,
    COLOR_POPUP_BORDER,
    COLOR_YELLOW,
    VIEW_STARTUP,
    VIEW_TRANSACTIONS,
    VIEW_TREE,
    VIEW_TREE_TRANSACTIONS,
    MODE_NORMAL,
    MODE_SEARCH,
    MODE_CATEGORY,
    MODE_CONFIRM,
    MODE_HELP,
    MODE_UNDO_HISTORY,
    MODE_COMMAND_PALETTE,
    MODE_RENAME,
    MODE_SPLIT,
    MODE_TAG,
    SORT_DATE_ASC,
    SORT_DATE_DESC,
    SORT_AMOUNT_ASC,
    SORT_AMOUNT_DESC,
    SORT_CATEGORY,
    SORT_DESCRIPTION,
    SORT_LABELS,
    SORT_CYCLE,
    PANEL_HIDDEN,
    PANEL_STATS,
    PANEL_SETTINGS,
    PANEL_CYCLE,
    init_colors,
    safe_addstr,
    enable_mouse,
    draw_footer,
    draw_help_overlay,
    help_lines_to_sections,
    LineEditor,
    AccountCompleter,
)

__all__ = [
    "CategoriesUI",
]

logger = logging.getLogger(__name__)

# ── Optional mixin imports (graceful degradation) ─────────────────────

_mixins: list[type] = []

try:
    from hl.hl_tree_ui import TreeMixin
    _mixins.append(TreeMixin)
except ImportError:
    logger.debug("hl_tree_ui not available — tree view disabled")

try:
    from hl.hl_list_ui import ListMixin
    _mixins.append(ListMixin)
except ImportError:
    logger.debug("hl_list_ui not available — list view disabled")

try:
    from hl.hl_palette_ui import PaletteMixin
    _mixins.append(PaletteMixin)
except ImportError:
    logger.debug("hl_palette_ui not available — command palette disabled")

try:
    from hl.hl_ai_ui import AIMixin
    _mixins.append(AIMixin)
except ImportError:
    logger.debug("hl_ai_ui not available — AI features disabled")


# ── CategoriesUI ──────────────────────────────────────────────────────

class CategoriesUI(*_mixins):
    """Interactive transaction categorisation interface for hledger journals.

    Inherits view-specific behaviour from optional mixin classes and
    provides the event loop, state management, drawing dispatch, and
    CLI wiring.
    """

    MENU_ITEMS = [
        ('Transaction List', VIEW_TRANSACTIONS),
        ('Category Tree', VIEW_TREE),
    ]

    _FOOTER_NORMAL_TXN = [
        ('q', 'back'), ('Tab', 'tree'), ('/', 'search'),
        ('Space', 'sel'), ('c', 'cat'), ('.', 'repeat'),
        ('s', 'sort'), ('?', 'help'),
    ]
    _FOOTER_NORMAL_TREE = [
        ('q', 'back'), ('Tab', 'list'), ('h/LEFT', 'collapse'),
        ('l/RIGHT', 'expand'), ('Enter', 'drill'),
        ('/', 'search'), ('?', 'help'),
    ]
    _FOOTER_NORMAL_TREE_TXN = [
        ('q', 'back'), ('h/LEFT', 'back'), ('/', 'search'),
        ('Space', 'sel'), ('c', 'cat'), ('.', 'repeat'),
        ('s', 'sort'), ('?', 'help'),
    ]
    _FOOTER_SEARCH = [
        ('Enter', 'done'), ('Esc', 'cancel'), ('C-a/e', 'home/end'),
        ('C-k', 'kill'), ('C-w', 'word-del'), ('M-f/b', 'word'),
    ]
    _FOOTER_CATEGORY = [
        ('Tab', 'complete'), ('\u2191\u2193', 'navigate'),
        ('Enter', 'apply'), ('Esc', 'cancel'),
    ]
    _FOOTER_CONFIRM = [('y', 'confirm'), ('n', 'cancel')]
    _FOOTER_HELP = [('any key', 'return')]
    _FOOTER_UNDO_HISTORY = [
        ('\u2191\u2193', 'navigate'), ('Enter', 'restore'),
        ('q/Esc', 'back'),
    ]
    _FOOTER_COMMAND_PALETTE = [
        ('\u2191\u2193', 'navigate'), ('Enter', 'select'),
        ('Esc', 'cancel'), ('type', 'filter'),
    ]

    # ── Initialisation ────────────────────────────────────────────────

    def __init__(self, root_file: str, begin: str = '', end: str = '',
                 period: str = '', account: str = '',
                 uncategorized: bool = False, query_args: list = None,
                 initial_view: str = ''):
        self.root_file = root_file
        self.begin = begin
        self.end = end
        self.period = period
        self.account_filter = account
        self.uncategorized_only = uncategorized
        self.initial_query = ' '.join(query_args) if query_args else ''
        self.initial_view = initial_view

        self.all_txns: list = []
        self.all_accounts: list = []
        self.filtered: list = []
        self.completer = None
        self.category_tree = None

        # Transaction list state
        self.cursor = 0
        self.scroll = 0
        self.selected: set = set()
        self.show_detail = -1
        self.sort_mode = SORT_DATE_ASC

        # Tree view state
        self.tree_rows: list = []
        self.tree_cursor = 0
        self.tree_scroll = 0
        self.tree_category_filter = ''
        self._tree_flat_mode = False
        self.tree_txn_list: list = []
        self.tree_txn_cursor = 0
        self.tree_txn_scroll = 0
        self.tree_txn_selected: set = set()
        self.tree_txn_detail = -1

        # Side panel (stats / settings)
        self.panel_mode = PANEL_HIDDEN

        # Search state
        self.search_editor = LineEditor(self.initial_query)
        self.mode = MODE_NORMAL
        self.view = VIEW_STARTUP if not initial_view else initial_view
        self.category_editor = LineEditor()
        self.last_category = ''
        self.status_msg = ''
        self.status_time = 0
        self.confirm_action = None
        self.confirm_text = ''
        self.changes_made = 0
        self._quit_requested = False
        self.exit_reason = 'quit'

        # ESC sequence detection
        self._esc_pending = False
        self._esc_time = 0

        # Menu state
        self.menu_cursor = 0
        self._menu_h_times: list = []

        # AI / processing state
        self._ai_config = load_ai_config()
        self._ai_thread = None
        self._ai_cancel = threading.Event()
        self._ai_suggestion = None
        self._ai_error = None

        # Subcategorize mode
        self._subcategorize_prefix = ''

        # Undo/redo
        self._undo_mgr = UndoManager()
        self._undo_cursor = 0
        self._undo_scroll = 0

        # Command palette
        self._palette_editor = None
        self._palette_commands: list = []
        self._palette_filtered: list = []
        self._palette_cursor = 0

        # AI chat state
        self._ai_messages: list = []
        self._ai_chat_history: list = []
        self._ai_chat_input = None
        self._ai_chat_scroll = 0
        self._ai_chat_thread = None
        self._ai_chat_pending = ''
        self._ai_chat_error = ''

        # Transient processing message (right side of bottom bar)
        self._processing_msg = ''
        self._processing_start = 0
        self._processing_show_delay = 0.5
        self._processing_time = 0
        self._status_duration = self._ai_config.get(
            'status_duration', AI_DEFAULT_STATUS_DURATION)

        # Timeframe filter state
        self._cli_begin = begin
        self._cli_end = end
        self._timeframe_mode = 'all'
        self._timeframe_anchor = datetime.now()
        self._timeframe_modes = ['all', 'year', 'quarter', 'month', 'week']

        self._apply_period()

    # ── Period / timeframe helpers ────────────────────────────────────

    def _apply_period(self):
        if not self.period:
            return
        p = self.period.lower().strip()
        now = datetime.now()
        if p in ('this month', 'thismonth'):
            self.begin = now.strftime('%Y-%m-01')
            if now.month == 12:
                self.end = f'{now.year + 1}-01-01'
            else:
                self.end = f'{now.year}-{now.month + 1:02d}-01'
        elif p in ('last month', 'lastmonth'):
            if now.month == 1:
                self.begin = f'{now.year - 1}-12-01'
                self.end = f'{now.year}-01-01'
            else:
                self.begin = f'{now.year}-{now.month - 1:02d}-01'
                self.end = f'{now.year}-{now.month:02d}-01'
        elif p in ('this year', 'thisyear'):
            self.begin = f'{now.year}-01-01'
            self.end = f'{now.year + 1}-01-01'
        elif p in ('this quarter', 'thisquarter'):
            q = (now.month - 1) // 3
            self.begin = f'{now.year}-{q * 3 + 1:02d}-01'
            nm = q * 3 + 4
            ny = now.year
            if nm > 12:
                nm -= 12
                ny += 1
            self.end = f'{ny}-{nm:02d}-01'

    def _compute_timeframe_dates(self):
        mode = self._timeframe_mode
        anchor = self._timeframe_anchor
        if mode == 'all':
            self.begin = self._cli_begin
            self.end = self._cli_end
        elif mode == 'year':
            self.begin = f'{anchor.year}-01-01'
            self.end = f'{anchor.year + 1}-01-01'
        elif mode == 'quarter':
            q = (anchor.month - 1) // 3
            m1 = q * 3 + 1
            self.begin = f'{anchor.year}-{m1:02d}-01'
            nm, ny = m1 + 3, anchor.year
            if nm > 12:
                nm -= 12
                ny += 1
            self.end = f'{ny}-{nm:02d}-01'
        elif mode == 'month':
            self.begin = f'{anchor.year}-{anchor.month:02d}-01'
            nm, ny = anchor.month + 1, anchor.year
            if nm > 12:
                nm -= 12
                ny += 1
            self.end = f'{ny}-{nm:02d}-01'
        elif mode == 'week':
            monday = anchor - timedelta(days=anchor.weekday())
            self.begin = monday.strftime('%Y-%m-%d')
            self.end = (monday + timedelta(days=7)).strftime('%Y-%m-%d')

    def _timeframe_label(self) -> str:
        mode = self._timeframe_mode
        anchor = self._timeframe_anchor
        if mode == 'all':
            return 'All'
        elif mode == 'year':
            return str(anchor.year)
        elif mode == 'quarter':
            q = (anchor.month - 1) // 3 + 1
            return f'{anchor.year}Q{q}'
        elif mode == 'month':
            return f'{anchor.year}-{anchor.month:02d}'
        elif mode == 'week':
            monday = anchor - timedelta(days=anchor.weekday())
            return f'{monday.strftime("%Y-%m-%d")}..w'
        return ''

    def _shift_timeframe(self, direction: int):
        mode = self._timeframe_mode
        anchor = self._timeframe_anchor
        if mode == 'all':
            return
        elif mode == 'year':
            self._timeframe_anchor = anchor.replace(year=anchor.year + direction)
        elif mode == 'quarter':
            m = anchor.month + direction * 3
            y = anchor.year
            while m < 1:
                m += 12
                y -= 1
            while m > 12:
                m -= 12
                y += 1
            day = min(anchor.day, 28)
            self._timeframe_anchor = anchor.replace(year=y, month=m, day=day)
        elif mode == 'month':
            m = anchor.month + direction
            y = anchor.year
            while m < 1:
                m += 12
                y -= 1
            while m > 12:
                m -= 12
                y += 1
            day = min(anchor.day, 28)
            self._timeframe_anchor = anchor.replace(year=y, month=m, day=day)
        elif mode == 'week':
            self._timeframe_anchor = anchor + timedelta(weeks=direction)

    def _zoom_timeframe(self, direction: int):
        modes = self._timeframe_modes
        idx = modes.index(self._timeframe_mode)
        new_idx = idx + direction
        if 0 <= new_idx < len(modes):
            self._timeframe_mode = modes[new_idx]

    # ── Properties ────────────────────────────────────────────────────

    @property
    def search_text(self) -> str:
        return self.search_editor.text

    @search_text.setter
    def search_text(self, val: str):
        self.search_editor.text = val
        self.search_editor.cursor = len(val)

    # ── Data loading ──────────────────────────────────────────────────

    def load(self):
        self.all_txns = collect_all_transactions(self.root_file)
        txn_accts = collect_accounts(self.all_txns)
        ledger_accts = hledger_accounts(self.root_file)
        self.all_accounts = sorted(set(txn_accts) | set(ledger_accts))
        self.completer = AccountCompleter(self.all_accounts)
        self._refilter()
        self._rebuild_tree()

    def reload(self):
        old_cursor_date = ''
        old_cursor_desc = ''
        if self.filtered and self.cursor < len(self.filtered):
            t = self.filtered[self.cursor]
            old_cursor_date = t.date
            old_cursor_desc = t.description
        self.load()
        if old_cursor_date:
            for i, t in enumerate(self.filtered):
                if t.date == old_cursor_date and t.description == old_cursor_desc:
                    self.cursor = i
                    break

    def _refilter(self):
        self.filtered = filter_transactions(
            self.all_txns,
            query=self.search_text,
            begin=self.begin,
            end=self.end,
            account_filter=self.account_filter,
            uncategorized_only=self.uncategorized_only,
        )
        self._apply_sort()
        if self.cursor >= len(self.filtered):
            self.cursor = max(0, len(self.filtered) - 1)
        self.selected = {s for s in self.selected
                         if any(id(t) == s for t in self.filtered)}
        self._update_tree_transactions()

    def _apply_sort(self):
        def _uncat(t):
            return 0 if t.is_uncategorized else 1

        if self.sort_mode == SORT_DATE_ASC:
            self.filtered.sort(key=lambda t: (_uncat(t), t.date))
        elif self.sort_mode == SORT_DATE_DESC:
            self.filtered.sort(key=lambda t: (_uncat(t), t.date), reverse=True)
            self.filtered.sort(key=_uncat)
        elif self.sort_mode == SORT_AMOUNT_ASC:
            self.filtered.sort(key=lambda t: (_uncat(t), t.numeric_amount))
        elif self.sort_mode == SORT_AMOUNT_DESC:
            self.filtered.sort(key=lambda t: (_uncat(t), t.numeric_amount), reverse=True)
            self.filtered.sort(key=_uncat)
        elif self.sort_mode == SORT_CATEGORY:
            self.filtered.sort(key=lambda t: (_uncat(t), t.category, t.date))
        elif self.sort_mode == SORT_DESCRIPTION:
            self.filtered.sort(key=lambda t: (_uncat(t), t.description.lower(), t.date))

    def _cycle_sort(self, reverse: bool = False):
        idx = SORT_CYCLE.index(self.sort_mode) if self.sort_mode in SORT_CYCLE else 0
        if reverse:
            idx = (idx - 1) % len(SORT_CYCLE)
        else:
            idx = (idx + 1) % len(SORT_CYCLE)
        self.sort_mode = SORT_CYCLE[idx]
        self._apply_sort()
        self._set_status(f'Sort: {SORT_LABELS[self.sort_mode]}')

    # ── Status / processing ───────────────────────────────────────────

    def _set_status(self, msg: str):
        self.status_msg = msg
        self.status_time = time.time()

    def _set_processing(self, msg: str):
        self._processing_msg = msg
        self._processing_start = time.time()
        self._processing_time = time.time()

    def _clear_processing(self):
        self._processing_msg = ''
        self._processing_start = 0

    # ── Undo helpers ──────────────────────────────────────────────────

    def _apply_undo_entries(self, entries: list, reverse: bool = True):
        failed = 0
        for e in reversed(entries) if reverse else entries:
            target_cat = e.old_account if reverse else e.new_account
            matched = False
            for txn in self.all_txns:
                if (txn.file_path == e.file_path and
                        txn.line_number == e.line_number):
                    matched = True
                    try:
                        if not recategorize_transaction(txn, target_cat):
                            failed += 1
                    except (OSError, ValueError, IndexError):
                        failed += 1
                    break
            if not matched:
                failed += 1
        self.reload()
        self._rebuild_tree()
        if self.view == VIEW_TREE_TRANSACTIONS:
            self._update_tree_transactions()
        if failed:
            self._set_status(f'Warning: {failed} entr{"ies" if failed != 1 else "y"} could not be applied')

    # ── Main loop ─────────────────────────────────────────────────────

    def run(self, stdscr):
        init_colors()
        curses.curs_set(0)
        stdscr.timeout(50)
        stdscr.keypad(True)
        enable_mouse()

        fd = sys.stdin.fileno()
        old_attr = termios.tcgetattr(fd)
        new_attr = termios.tcgetattr(fd)
        new_attr[0] &= ~termios.IXON
        termios.tcsetattr(fd, termios.TCSANOW, new_attr)

        try:
            return self._run_loop(stdscr)
        finally:
            termios.tcsetattr(fd, termios.TCSANOW, old_attr)

    def _run_loop(self, stdscr):
        self.load()
        if self.initial_query:
            self._refilter()

        if self.view == VIEW_STARTUP:
            pass
        elif self.view == VIEW_TRANSACTIONS:
            pass
        elif self.view == VIEW_TREE:
            pass

        while True:
            try:
                self._draw(stdscr)
                key = stdscr.getch()
            except KeyboardInterrupt:
                key = 3
            except curses.error:
                continue

            if key == curses.KEY_RESIZE:
                try:
                    curses.update_lines_cols()
                except AttributeError:
                    pass
                stdscr.clear()
                stdscr.refresh()
                continue

            if key == curses.KEY_MOUSE:
                try:
                    _, mx, my, _, bstate = curses.getmouse()
                except curses.error:
                    continue
                h, w = stdscr.getmaxyx()
                list_h = h - 4
                if self.view == VIEW_TRANSACTIONS:
                    self._handle_list_mouse(bstate, mx, my, 3, list_h)
                elif self.view == VIEW_TREE:
                    self._handle_tree_mouse(bstate, mx, my, 3, list_h)
                elif self.view == VIEW_TREE_TRANSACTIONS:
                    self._handle_tree_txn_mouse(
                        bstate, mx, my, 3, list_h,
                    )
                continue

            if key == -1:
                if self._esc_pending and time.time() - self._esc_time > 0.05:
                    self._esc_pending = False
                    self._dispatch_esc(stdscr)
                if self.status_msg and time.time() - self.status_time > 3:
                    self.status_msg = ''
                if self._processing_msg and self._processing_time and \
                        time.time() - self._processing_time > self._status_duration:
                    self._clear_processing()
                if self._ai_suggestion and self.mode == MODE_CATEGORY:
                    suggestion = self._ai_suggestion
                    self._ai_suggestion = None
                    self._clear_processing()
                    self.completer.ai_thinking = False
                    self.completer.ai_suggestion = suggestion
                    self.completer.update(self.category_editor.text)
                elif self._ai_error:
                    err = self._ai_error
                    self._ai_error = None
                    self._clear_processing()
                    self.completer.ai_thinking = False
                    self.completer.ai_suggestion = None
                    self.completer.update(self.category_editor.text)
                    self._set_status(f'AI error: {err[:60]}')
                elif self._ai_suggestion and self.mode != MODE_CATEGORY:
                    self._ai_suggestion = None
                    self._clear_processing()
                    self.completer.ai_thinking = False
                    self.completer.ai_suggestion = None
                continue

            if self._esc_pending:
                self._esc_pending = False
                if self._handle_meta_key(key, stdscr):
                    continue

            if key == 27:
                if self.mode == MODE_SEARCH:
                    self._esc_pending = True
                    self._esc_time = time.time()
                    continue
                elif self.mode == MODE_CATEGORY:
                    self._esc_pending = True
                    self._esc_time = time.time()
                    continue
                else:
                    self._esc_pending = True
                    self._esc_time = time.time()
                    continue

            # Ctrl+C: immediate exit
            if key == 3:
                self._quit_requested = True
                break

            # Ctrl+Q: quit with confirmation
            if key == 17:
                self._prev_mode = self.mode
                self._prev_view = self.view
                self.confirm_action = ('quit', [], '')
                self.confirm_text = 'Quit? (Y/n)'
                self.mode = MODE_CONFIRM
                curses.curs_set(0)
                continue

            # Shift+Arrow: timeframe filter
            if self.view != VIEW_STARTUP and key in (
                    curses.KEY_SR, curses.KEY_SF,
                    curses.KEY_SLEFT, curses.KEY_SRIGHT):
                if key == curses.KEY_SR:
                    self._zoom_timeframe(-1)
                elif key == curses.KEY_SF:
                    self._zoom_timeframe(1)
                elif key == curses.KEY_SLEFT:
                    self._shift_timeframe(-1)
                elif key == curses.KEY_SRIGHT:
                    self._shift_timeframe(1)
                self._compute_timeframe_dates()
                self._refilter()
                self._rebuild_tree()
                self._set_status(f'Period: {self._timeframe_label()}')
                continue

            # a / A / u: quick data entry, batch entry, undo last entry
            if self.mode == MODE_NORMAL and self.view != VIEW_STARTUP \
                    and key in (ord('a'), ord('A'), ord('u')):
                expense_default = ''
                if self.view == VIEW_TREE and self.tree_rows \
                        and 0 <= self.tree_cursor < len(self.tree_rows):
                    node = self.tree_rows[self.tree_cursor]
                    fp = getattr(node, 'full_path', '') or ''
                    if fp.startswith('expenses:'):
                        expense_default = fp
                elif self.view == VIEW_TRANSACTIONS and self.filtered \
                        and 0 <= self.cursor < len(self.filtered):
                    cat = getattr(self.filtered[self.cursor], 'category', '') or ''
                    if cat.startswith('expenses:'):
                        expense_default = cat
                if key == ord('u'):
                    try:
                        from hl.hl_entry import undo_last_commit
                        res = undo_last_commit(self.root_file)
                    except Exception:
                        res = {'ok': False}
                    if res.get('ok'):
                        self.all_txns = collect_all_transactions(self.root_file)
                        self._refilter()
                        self._rebuild_tree()
                        self._set_status('Undid last entry')
                    else:
                        self._set_status('Nothing to undo (entry ring empty)')
                    continue
                try:
                    from hl.hl_entry_tui import open_entry_modal, EntryStatus
                except ImportError:
                    self._set_status('Entry modal unavailable')
                    continue
                result = open_entry_modal(
                    stdscr, self.root_file, self.all_txns,
                    expense_default=expense_default,
                    batch=(key == ord('A')),
                )
                if result.status in (EntryStatus.COMMITTED, EntryStatus.COMMITTED_CONTINUE):
                    self.all_txns = collect_all_transactions(self.root_file)
                    self._refilter()
                    self._rebuild_tree()
                    self._set_status('Entry added')
                stdscr.clear()
                curses.curs_set(0)
                continue

            # H/J/K/L: vim-style timeframe filter (normal mode only)
            if self.view != VIEW_STARTUP and self.mode == MODE_NORMAL and key in (
                    ord('H'), ord('J'), ord('K'), ord('L')):
                if key == ord('K'):
                    self._zoom_timeframe(-1)
                elif key == ord('J'):
                    self._zoom_timeframe(1)
                elif key == ord('H'):
                    self._shift_timeframe(-1)
                elif key == ord('L'):
                    self._shift_timeframe(1)
                self._compute_timeframe_dates()
                self._refilter()
                self._rebuild_tree()
                self._set_status(f'Period: {self._timeframe_label()}')
                continue

            # Ctrl+S: cycle side panel (hidden -> stats -> settings -> hidden)
            if key == 19 and self.view != VIEW_STARTUP:
                idx = PANEL_CYCLE.index(self.panel_mode)
                self.panel_mode = PANEL_CYCLE[(idx + 1) % len(PANEL_CYCLE)]
                continue

            # Ctrl+F: global search
            if key == 6:
                if self.mode == MODE_SEARCH:
                    continue
                if self.view == VIEW_STARTUP:
                    self.view = VIEW_TRANSACTIONS
                elif self.view == VIEW_TREE_TRANSACTIONS:
                    self.view = VIEW_TREE
                self.mode = MODE_SEARCH
                curses.curs_set(1)
                continue

            # Ctrl+Z: undo
            if key == 26 and self.mode == MODE_NORMAL:
                entries = self._undo_mgr.pop_undo()
                if entries:
                    self._apply_undo_entries(entries, reverse=True)
                    e = entries[0]
                    n = len(entries)
                    label = f'{e.txn_description[:30]}' if n == 1 else f'{n} txns'
                    self._set_status(f'Undo: {label} ({e.new_account} \u2192 {e.old_account})')
                else:
                    self._set_status('Nothing to undo')
                continue

            # Ctrl+R: redo
            if key == 18 and self.mode == MODE_NORMAL:
                entries = self._undo_mgr.pop_redo()
                if entries:
                    self._apply_undo_entries(entries, reverse=False)
                    e = entries[0]
                    n = len(entries)
                    label = f'{e.txn_description[:30]}' if n == 1 else f'{n} txns'
                    self._set_status(f'Redo: {label} ({e.old_account} \u2192 {e.new_account})')
                else:
                    self._set_status('Nothing to redo')
                continue

            # Ctrl+H: undo history
            if key == 8 and self.mode == MODE_NORMAL:
                if not self._undo_mgr.undo_count and not self._undo_mgr.redo_count:
                    self._set_status('No undo history')
                else:
                    self.mode = MODE_UNDO_HISTORY
                    self._undo_cursor = self._undo_mgr.undo_count
                    self._undo_scroll = 0
                continue

            # ':' command palette
            if (key == ord(':') and self.mode == MODE_NORMAL) \
                    and self.mode in (MODE_NORMAL, MODE_COMMAND_PALETTE):
                if self.mode != MODE_COMMAND_PALETTE:
                    self._open_command_palette()
                continue

            if self.mode == MODE_COMMAND_PALETTE:
                if self._handle_command_palette_key(key, stdscr):
                    continue

            if self.mode == MODE_UNDO_HISTORY:
                if self._handle_undo_history_key(key, stdscr):
                    continue

            if self.mode == MODE_HELP:
                self.mode = MODE_NORMAL
                continue

            if self.mode == MODE_CONFIRM:
                if self._handle_confirm(key):
                    continue

            if self.mode == MODE_SEARCH:
                if self._handle_search_key(key):
                    continue

            if self.mode == MODE_SPLIT:
                if self._handle_split_key(key):
                    continue

            if self.mode == MODE_TAG:
                if self._handle_tag_key(key):
                    continue

            if self.mode == MODE_CATEGORY:
                if self._handle_category_key(key, stdscr):
                    continue

            if self.mode == MODE_RENAME:
                if self._handle_rename_key(key, stdscr):
                    continue

            if self.mode == MODE_NORMAL:
                if key == ord('v') and self.view in (
                    VIEW_TRANSACTIONS, VIEW_TREE, VIEW_TREE_TRANSACTIONS,
                ):
                    if self.view == VIEW_TRANSACTIONS:
                        self.view = VIEW_TREE
                        self._rebuild_tree()
                    else:
                        self.view = VIEW_TRANSACTIONS
                        self.list_scroll = 0
                        self.selected.clear()
                        self.list_detail = -1
                    continue
                if self.view == VIEW_STARTUP:
                    if self._handle_startup_key(key, stdscr):
                        continue
                elif self.view == VIEW_TRANSACTIONS:
                    if self._handle_list_key(key, stdscr):
                        continue
                    if key == ord('q') or key in (curses.KEY_BACKSPACE, 127, 8):
                        if self.search_text:
                            self.search_text = ''
                            self._refilter()
                            continue
                        if self._timeframe_mode != 'all' or self.uncategorized_only:
                            self._timeframe_mode = 'all'
                            self._timeframe_anchor = datetime.now()
                            self._compute_timeframe_dates()
                            self.uncategorized_only = False
                            self._refilter()
                            self._set_status('Filters cleared')
                            continue
                        if self.initial_view == VIEW_TRANSACTIONS:
                            self.exit_reason = 'back'
                            self._quit_requested = True
                        else:
                            self.view = VIEW_STARTUP
                        continue
                elif self.view == VIEW_TREE:
                    if self._handle_tree_key(key, stdscr):
                        continue
                    if key == ord('q') or key in (curses.KEY_BACKSPACE, 127, 8):
                        if self.search_text:
                            self.search_text = ''
                            self._refilter()
                            self._update_tree_rows()
                            continue
                        if self._timeframe_mode != 'all' or self.uncategorized_only:
                            self._timeframe_mode = 'all'
                            self._timeframe_anchor = datetime.now()
                            self._compute_timeframe_dates()
                            self.uncategorized_only = False
                            self._refilter()
                            self._rebuild_tree()
                            self._set_status('Filters cleared')
                            continue
                        if self.initial_view == VIEW_TREE:
                            self.exit_reason = 'back'
                            self._quit_requested = True
                        else:
                            self.view = VIEW_STARTUP
                        continue
                elif self.view == VIEW_TREE_TRANSACTIONS:
                    if self._handle_tree_txn_key(key, stdscr):
                        continue
                    if key == ord('q') or key in (curses.KEY_BACKSPACE, 127, 8):
                        self.view = VIEW_TREE
                        self.tree_txn_selected.clear()
                        self.tree_txn_detail = -1
                        continue
            if self._quit_requested:
                break

        return self.changes_made

    # ── ESC and Meta key handling ─────────────────────────────────────

    def _dispatch_esc(self, stdscr):
        if self.mode == MODE_COMMAND_PALETTE:
            self.mode = MODE_NORMAL
            curses.curs_set(0)
        elif self.mode == MODE_UNDO_HISTORY:
            self.mode = MODE_NORMAL
        elif self.mode == MODE_SEARCH:
            self.mode = MODE_NORMAL
            curses.curs_set(0)
        elif self.mode == MODE_CATEGORY:
            self._cancel_ai()
            self.completer.ai_thinking = False
            self.completer.ai_suggestion = None
            self.mode = MODE_NORMAL
            self.completer.visible = False
            curses.curs_set(0)
            if self._subcategorize_prefix:
                self._subcategorize_prefix = ''
                self.completer = AccountCompleter(self.all_accounts)
        elif self.view == VIEW_TREE_TRANSACTIONS:
            self.view = VIEW_TREE
            self.tree_txn_selected.clear()
            self.tree_txn_detail = -1
        elif self.view in (VIEW_TRANSACTIONS, VIEW_TREE):
            if self.search_text:
                self.search_text = ''
                self._refilter()
                self._update_tree_rows()
            elif self._timeframe_mode != 'all' or self.uncategorized_only:
                self._timeframe_mode = 'all'
                self._timeframe_anchor = datetime.now()
                self._compute_timeframe_dates()
                self.uncategorized_only = False
                self._refilter()
                self._rebuild_tree()
                self._set_status('Filters cleared')
            else:
                if self.initial_view and self.view == self.initial_view:
                    self.exit_reason = 'back'
                    self._quit_requested = True
                else:
                    self.view = VIEW_STARTUP
        elif self.view == VIEW_STARTUP:
            self.exit_reason = 'back'
            self._quit_requested = True

    def _handle_meta_key(self, key: int, stdscr) -> bool:
        if key == 16 and self.mode in (MODE_NORMAL, MODE_COMMAND_PALETTE):
            if self.mode != MODE_COMMAND_PALETTE:
                self._open_command_palette()
            return True

        if self.mode == MODE_SEARCH:
            if key == ord('f'):
                self.search_editor.forward_word()
                return True
            if key == ord('b'):
                self.search_editor.backward_word()
                return True
            if key == ord('d'):
                i = self.search_editor.cursor
                text = self.search_editor.text
                while i < len(text) and text[i] == ' ':
                    i += 1
                while i < len(text) and text[i] != ' ':
                    i += 1
                self.search_editor.kill_ring = text[self.search_editor.cursor:i]
                self.search_editor.text = text[:self.search_editor.cursor] + text[i:]
                self._refilter()
                self._update_tree_rows()
                return True
            self._dispatch_esc(stdscr)
            return True

        if self.mode == MODE_CATEGORY:
            if key == ord('f'):
                self.category_editor.forward_word()
                return True
            if key == ord('b'):
                self.category_editor.backward_word()
                return True
            self._dispatch_esc(stdscr)
            return True

        self._dispatch_esc(stdscr)
        return True

    # ── Startup screen ────────────────────────────────────────────────

    def _handle_startup_key(self, key, stdscr) -> bool:
        if key == curses.KEY_DOWN or key == ord('j') or key == 14:
            self.menu_cursor = min(self.menu_cursor + 1, len(self.MENU_ITEMS) - 1)
            return True
        if key == curses.KEY_UP or key == ord('k') or key == 16:
            self.menu_cursor = max(self.menu_cursor - 1, 0)
            return True
        if key == ord('1') or key == ord('t'):
            self._clear_search_for_menu()
            self.view = VIEW_TRANSACTIONS
            return True
        if key == ord('2') or key == ord('c'):
            self._clear_search_for_menu()
            self.view = VIEW_TREE
            return True
        if key == ord('\n') or key == curses.KEY_ENTER or key == curses.KEY_RIGHT \
                or key == ord('l'):
            target = self.MENU_ITEMS[self.menu_cursor][1]
            self._clear_search_for_menu()
            self.view = target
            return True
        if key == ord('h') or key == curses.KEY_LEFT:
            return True
        if key == ord('q'):
            self.exit_reason = 'back'
            self._quit_requested = True
            return True
        if key in (curses.KEY_BACKSPACE, 127, 8):
            self.exit_reason = 'back'
            self._quit_requested = True
            return True
        if key == ord('?'):
            self.mode = MODE_HELP
            return True
        return False

    def _clear_search_for_menu(self):
        if self.search_text:
            self.search_text = ''
            self._refilter()
            self._rebuild_tree()

    # ── Mode handlers ─────────────────────────────────────────────────

    def _handle_search_key(self, key) -> bool:
        if key == curses.KEY_UP or key == curses.KEY_DOWN:
            return True

        if key in (curses.KEY_BACKSPACE, 127, 8) and not self.search_text:
            self.mode = MODE_NORMAL
            curses.curs_set(0)
            return True

        result = self.search_editor.handle_key(key)
        if result == 'submit':
            self.mode = MODE_NORMAL
            curses.curs_set(0)
            return True
        if result == 'cancel':
            return True
        self._refilter()
        self._update_tree_rows()
        return True

    def _handle_category_key(self, key, stdscr) -> bool:
        if key == curses.KEY_UP or key == 16:
            self.completer.move_up()
            return True
        if key == curses.KEY_DOWN or key == 14:
            self.completer.move_down()
            return True
        if key == ord('\t'):
            sel = self.completer.get_selection()
            if sel:
                self.category_editor.text = sel
                self.category_editor.cursor = len(sel)
                self.completer.update(sel)
            return True

        if key == 1:
            if not (self._ai_thread and self._ai_thread.is_alive()):
                self.completer.ai_thinking = True
                self.completer.ai_suggestion = None
                self.completer.update(self.category_editor.text)
                self._request_ai_suggestion()
            return True

        is_ctrl_enter = key in (529, 530, 531, 532, 533, 534, 535, 536, 537)
        if is_ctrl_enter:
            new_cat = self.completer.get_selection() or self.category_editor.text.strip()
            if self._subcategorize_prefix and new_cat and not new_cat.startswith(self._subcategorize_prefix):
                new_cat = self._subcategorize_prefix + ':' + new_cat
            if new_cat:
                self._apply_category_immediate(new_cat)
            return True

        result = self.category_editor.handle_key(key)
        if result == 'submit':
            new_cat = self.completer.get_selection() or self.category_editor.text.strip()
            if self._subcategorize_prefix and new_cat and not new_cat.startswith(self._subcategorize_prefix):
                new_cat = self._subcategorize_prefix + ':' + new_cat
            if new_cat:
                if self.view == VIEW_TREE_TRANSACTIONS:
                    targets = self._get_tree_txn_targets()
                    action = 'categorize_tree'
                else:
                    targets = self._get_action_targets()
                    action = 'categorize'
                self.confirm_action = (action, targets, new_cat)
                n = len(targets)
                self.confirm_text = (
                    f"Set category to '{new_cat}' for {n} txn{'s' if n != 1 else ''}? (y/n)"
                )
                self.mode = MODE_CONFIRM
                self.completer.visible = False
                curses.curs_set(0)
            return True
        if result == 'cancel':
            self._cancel_ai()
            self.completer.ai_thinking = False
            self.completer.ai_suggestion = None
            return True

        self.completer.update(self.category_editor.text)
        return True

    def _apply_category_immediate(self, new_cat: str):
        if self._subcategorize_prefix and new_cat and not new_cat.startswith(self._subcategorize_prefix):
            new_cat = self._subcategorize_prefix + ':' + new_cat
        if self.view == VIEW_TREE_TRANSACTIONS:
            targets = self._get_tree_txn_targets()
            is_tree = True
        else:
            targets = self._get_action_targets()
            is_tree = False
        count = 0
        undo_entries = []
        for txn in targets:
            old_cat = txn.category
            if recategorize_transaction(txn, new_cat):
                count += 1
                undo_entries.append(UndoEntry(
                    old_account=old_cat, new_account=new_cat,
                    file_path=txn.file_path, line_number=txn.line_number,
                    txn_date=txn.date, txn_description=txn.description))
        if undo_entries:
            self._undo_mgr.push_undo(undo_entries)
        self.last_category = new_cat
        self.changes_made += count
        if is_tree:
            self.tree_txn_selected.clear()
        else:
            self.selected.clear()
        self.mode = MODE_NORMAL
        self.completer.visible = False
        curses.curs_set(0)
        self._subcategorize_prefix = ''
        self.reload()
        if is_tree:
            self.tree_txn_cursor = 0
            self.tree_txn_scroll = 0
        else:
            self.cursor = 0
            self.scroll = 0
        self._rebuild_tree()
        if self.view == VIEW_TREE_TRANSACTIONS:
            self._update_tree_transactions()
        self._set_status(f'Recategorized {count} txn{"s" if count != 1 else ""}')

    def _handle_confirm(self, key) -> bool:
        action, targets, new_cat = self.confirm_action
        is_quit = action == 'quit'

        if key == ord('y') or key == ord('Y') or (is_quit and (key == ord('\n') or key == curses.KEY_ENTER)):
            if is_quit:
                self._quit_requested = True
                return True
            count = 0
            undo_entries = []
            if action == 'rename_category':
                old_name = getattr(self, '_rename_old_category', '')
                for txn in targets:
                    old_cat = txn.category
                    if old_cat == old_name:
                        target_cat = new_cat
                    elif old_cat.startswith(old_name + ':'):
                        target_cat = new_cat + old_cat[len(old_name):]
                    else:
                        continue
                    if recategorize_transaction(txn, target_cat):
                        count += 1
                        undo_entries.append(UndoEntry(
                            old_account=old_cat, new_account=target_cat,
                            file_path=txn.file_path, line_number=txn.line_number,
                            txn_date=txn.date, txn_description=txn.description))
                self._rename_old_category = ''
            else:
                for txn in targets:
                    old_cat = txn.category
                    if recategorize_transaction(txn, new_cat):
                        count += 1
                        undo_entries.append(UndoEntry(
                            old_account=old_cat, new_account=new_cat,
                            file_path=txn.file_path, line_number=txn.line_number,
                            txn_date=txn.date, txn_description=txn.description))
            if undo_entries:
                self._undo_mgr.push_undo(undo_entries)
            self.last_category = new_cat
            self.changes_made += count
            if action in ('categorize_tree', 'apply_last_tree', 'uncategorize_tree', 'rename_category'):
                self.tree_txn_selected.clear()
            else:
                self.selected.clear()
            self.mode = MODE_NORMAL
            self.confirm_action = None
            self._subcategorize_prefix = ''
            self.reload()
            self._rebuild_tree()
            if self.view == VIEW_TREE_TRANSACTIONS:
                self._update_tree_transactions()
            label = 'Renamed' if action == 'rename_category' else 'Recategorized'
            self._set_status(f'{label} {count} txn{"s" if count != 1 else ""}')
            return True
        if key == ord('n') or key == ord('N') or key == 27:
            self.mode = MODE_NORMAL
            self.confirm_action = None
            return True
        return True

    # ── Drawing ───────────────────────────────────────────────────────

    def _draw(self, stdscr):
        stdscr.erase()
        h, w = stdscr.getmaxyx()
        if h < 5 or w < 40:
            safe_addstr(stdscr, 0, 0, 'Terminal too small', curses.A_BOLD)
            stdscr.refresh()
            return

        if self.view == VIEW_STARTUP:
            self._draw_startup(stdscr, h, w)
            stdscr.refresh()
            return

        from hl.hl_stats import SIDEBAR_WIDTH
        sidebar_w = SIDEBAR_WIDTH if self.panel_mode != PANEL_HIDDEN and w > 80 else 0
        content_w = w - sidebar_w

        self._draw_title_bar(stdscr, w)
        self._draw_search_bar(stdscr, w)

        list_top = 2
        list_h = h - 4
        if self.mode == MODE_CATEGORY:
            list_h -= 1
        elif self.mode == MODE_RENAME:
            list_h -= 2

        if self.mode == MODE_HELP:
            self._draw_help(stdscr, list_top, list_h, content_w)
        elif self.mode == MODE_UNDO_HISTORY:
            self._draw_undo_history(stdscr, list_top, list_h, content_w)
        elif self.view == VIEW_TRANSACTIONS:
            if self.show_detail >= 0 and self.show_detail < len(self.filtered):
                split = min(list_h // 2, max(list_h - 8, list_h * 2 // 3))
                self._draw_list(stdscr, list_top, split, content_w)
                self._draw_detail(stdscr, list_top + split, list_h - split, content_w,
                                  self.filtered, self.show_detail)
            else:
                self._draw_list(stdscr, list_top, list_h, content_w)
        elif self.view == VIEW_TREE:
            self._draw_tree(stdscr, list_top, list_h, content_w)
        elif self.view == VIEW_TREE_TRANSACTIONS:
            if self.tree_txn_detail >= 0 and self.tree_txn_detail < len(self.tree_txn_list):
                split = min(list_h // 2, max(list_h - 8, list_h * 2 // 3))
                self._draw_tree_txn_list(stdscr, list_top, split, content_w)
                self._draw_detail(stdscr, list_top + split, list_h - split, content_w,
                                  self.tree_txn_list, self.tree_txn_detail)
            else:
                self._draw_tree_txn_list(stdscr, list_top, list_h, content_w)

        if sidebar_w:
            if self.panel_mode == PANEL_STATS:
                self._draw_stats_sidebar(stdscr, h, w, content_w)
            elif self.panel_mode == PANEL_SETTINGS:
                self._draw_settings_sidebar(stdscr, h, w, content_w)

        if self.mode == MODE_CATEGORY:
            self._draw_category_input(stdscr, h, w)

        if self.mode == MODE_RENAME:
            self._draw_rename_input(stdscr, h, w)

        if self.mode == MODE_CONFIRM:
            self._draw_confirm(stdscr, h, w)

        if self.mode == MODE_SPLIT:
            self._draw_split_popup(stdscr, h, w)

        if self.mode == MODE_TAG:
            self._draw_tag_popup(stdscr, h, w)

        if self.mode == MODE_COMMAND_PALETTE:
            self._draw_command_palette(stdscr, h, w)

        self._draw_footer(stdscr, h, w)

        try:
            if self.mode in (MODE_SEARCH, MODE_CATEGORY, MODE_RENAME, MODE_SPLIT, MODE_TAG):
                curses.curs_set(1)
            else:
                curses.curs_set(0)
        except curses.error:
            pass

        stdscr.refresh()

    def _draw_stats_sidebar(self, stdscr, h, w, content_w):
        from hl.hl_stats import compute_stats, format_stats_lines, SIDEBAR_WIDTH
        panel_w = SIDEBAR_WIDTH
        x = content_w
        border_attr = curses.color_pair(COLOR_POPUP_BORDER)
        bg_attr = curses.color_pair(COLOR_POPUP)

        for row in range(1, h - 1):
            safe_addstr(stdscr, row, x, " " * panel_w, bg_attr)
            safe_addstr(stdscr, row, x, "│", border_attr)

        safe_addstr(stdscr, 1, x + 1, " Statistics".ljust(panel_w - 2), bg_attr | curses.A_BOLD)
        safe_addstr(stdscr, 2, x + 1, "─" * (panel_w - 2), border_attr)

        txns = self.filtered
        if self.view == VIEW_TREE_TRANSACTIONS and self.tree_txn_list:
            txns = self.tree_txn_list

        stats = compute_stats(txns)
        lines = format_stats_lines(stats, panel_w)

        row = 3
        for text, style in lines:
            if row >= h - 2:
                break
            attr = bg_attr
            if style == "header":
                attr = bg_attr | curses.A_BOLD
            elif style == "value":
                attr = bg_attr | curses.A_DIM
            safe_addstr(stdscr, row, x + 1, text[: panel_w - 2].ljust(panel_w - 2), attr)
            row += 1

    def _draw_settings_sidebar(self, stdscr, h, w, content_w):
        from hl.hl_stats import SIDEBAR_WIDTH
        from hl.hl_config import load_config, sanitize_config, EDITABLE_KEYS
        panel_w = SIDEBAR_WIDTH
        x = content_w
        border_attr = curses.color_pair(COLOR_POPUP_BORDER)
        bg_attr = curses.color_pair(COLOR_POPUP)

        for row in range(1, h - 1):
            safe_addstr(stdscr, row, x, " " * panel_w, bg_attr)
            safe_addstr(stdscr, row, x, "│", border_attr)

        safe_addstr(stdscr, 1, x + 1, " Settings".ljust(panel_w - 2), bg_attr | curses.A_BOLD)
        safe_addstr(stdscr, 2, x + 1, "─" * (panel_w - 2), border_attr)

        try:
            cfg = sanitize_config(load_config())
        except (OSError, ValueError, KeyError) as exc:
            logger.warning("Config load failed: %s", exc)
            safe_addstr(stdscr, 3, x + 2, "Config unavailable", bg_attr | curses.A_DIM)
            return

        row = 3
        val_attr = bg_attr | curses.A_DIM
        field_w = panel_w - 4
        for key, path in EDITABLE_KEYS.items():
            if row + 2 >= h - 2:
                break
            value = cfg.get(key, cfg.get(path[-1], ""))
            safe_addstr(stdscr, row, x + 2, key[:field_w].ljust(field_w), bg_attr | curses.A_BOLD)
            row += 1
            safe_addstr(stdscr, row, x + 2, str(value)[:field_w].ljust(field_w), val_attr)
            row += 2

        if row < h - 3:
            safe_addstr(stdscr, row + 1, x + 2, "Edit via web UI (4)", bg_attr | curses.A_DIM)

    def _draw_startup(self, stdscr, h, w):
        journal_name = os.path.basename(self.root_file)
        title = f' {journal_name} menu'
        safe_addstr(stdscr, 0, 0, title.ljust(w), curses.A_REVERSE)

        if self.mode == MODE_HELP:
            help_lines = self._startup_help_lines()
            safe_addstr(stdscr, 2, 2, 'Keyboard Reference',
                        curses.A_BOLD | curses.color_pair(COLOR_CYAN))
            for i, (left, right) in enumerate(help_lines):
                row = 4 + i
                if row >= h - 2:
                    break
                if not left and not right:
                    continue
                if not right:
                    safe_addstr(stdscr, row, 2, left,
                                curses.A_BOLD | curses.color_pair(COLOR_YELLOW))
                else:
                    safe_addstr(stdscr, row, 2, left.ljust(22), curses.A_BOLD)
                    safe_addstr(stdscr, row, 24, right, curses.A_NORMAL)
            foot = ' Press any key to return '
            safe_addstr(stdscr, h - 1, 0, foot.ljust(w)[:w], curses.A_REVERSE)
            return

        n_txns = len(self.all_txns)
        n_cats = len(set(t.category for t in self.all_txns if t.category))

        labels = [
            (f'Transaction List', f'{n_txns} transactions'),
            (f'Category Tree', f'{n_cats} accounts'),
        ]

        for i, (label, info) in enumerate(labels):
            row = 2 + i
            is_cursor = i == self.menu_cursor
            attr = curses.color_pair(COLOR_CURSOR) if is_cursor else curses.A_NORMAL
            safe_addstr(stdscr, row, 0, ' ' * w, attr)
            safe_addstr(stdscr, row, 1, label, attr | curses.A_BOLD)
            info_attr = attr
            if not is_cursor:
                info_attr |= curses.color_pair(COLOR_DIM)
            safe_addstr(stdscr, row, 26, info, info_attr)

        if self.begin or self.end:
            date_range = ''
            if self.begin:
                date_range += self.begin
            date_range += '..'
            if self.end:
                date_range += self.end
            safe_addstr(stdscr, 2 + len(labels) + 1, 1, f'Period: {date_range}',
                        curses.color_pair(COLOR_DIM))

        foot = ' l/Enter:select  j/k:move  ?:help  ESC/q:back  C-c:quit '
        safe_addstr(stdscr, h - 1, 0, foot.ljust(w)[:w], curses.A_REVERSE)

    def _draw_title_bar(self, stdscr, w):
        journal_name = os.path.basename(self.root_file)
        parts = [f' {journal_name}']

        if self.view == VIEW_TRANSACTIONS:
            n = len(self.filtered)
            total = len(self.all_txns)
            sel = len(self.selected)
            parts.append('transactions')
            if n != total:
                parts.append(f'({n}/{total})')
            if sel:
                parts.append(f'[{sel} selected]')
        elif self.view == VIEW_TREE:
            mode_label = 'flat' if self._tree_flat_mode else 'tree'
            parts.append(f'account balances [{mode_label}]')
            parts.append(f'({len(self.tree_rows)} accounts)')
        elif self.view == VIEW_TREE_TRANSACTIONS:
            n = len(self.tree_txn_list)
            sel = len(self.tree_txn_selected)
            cat = self.tree_category_filter
            parts.append(f'{cat}')
            parts.append(f'({n} transactions)')
            if sel:
                parts.append(f'[{sel} selected]')

        if self._timeframe_mode != 'all':
            parts.append(f'[{self._timeframe_label()}]')
        elif self.begin or self.end:
            date_range = ''
            if self.begin:
                date_range += self.begin
            date_range += '..'
            if self.end:
                date_range += self.end
            parts.append(f'in {date_range}')

        if self.uncategorized_only:
            parts.append('[uncategorized]')

        if self.sort_mode != SORT_DATE_ASC and self.view != VIEW_TREE:
            parts.append(f'sort:{SORT_LABELS[self.sort_mode]}')

        title = ' '.join(parts) + ' '
        safe_addstr(stdscr, 0, 0, title.ljust(w), curses.A_REVERSE)

    def _draw_search_bar(self, stdscr, w):
        prefix = '/'
        if self.mode == MODE_SEARCH:
            attr = curses.A_BOLD
        else:
            attr = curses.color_pair(COLOR_DIM)

        safe_addstr(stdscr, 1, 0, prefix, attr | curses.A_BOLD)
        text = self.search_text if self.search_text else (
            '' if self.mode == MODE_SEARCH else 'type / to search... (#category for tags)'
        )
        text_attr = curses.A_NORMAL if self.search_text or self.mode == MODE_SEARCH \
            else curses.A_DIM
        safe_addstr(stdscr, 1, len(prefix), text[:w - len(prefix) - 1], text_attr)

        if self.mode == MODE_SEARCH:
            cx = len(prefix) + self.search_editor.cursor
            if cx < w:
                try:
                    stdscr.move(1, cx)
                except curses.error:
                    pass

    def _draw_category_input(self, stdscr, h: int, w: int):
        prompt_y = h - 3
        prompt = 'Category: '
        safe_addstr(stdscr, prompt_y, 0, prompt,
                    curses.A_BOLD | curses.color_pair(COLOR_CYAN))
        input_text = self.category_editor.text
        safe_addstr(stdscr, prompt_y, len(prompt),
                    input_text[:w - len(prompt) - 1], curses.A_NORMAL)

        cursor_x = len(prompt) + self.category_editor.cursor
        try:
            if cursor_x < w:
                stdscr.move(prompt_y, cursor_x)
        except curses.error:
            pass

        date_w = 10
        amt_w = 12
        if self.view == VIEW_TREE_TRANSACTIONS:
            txns_for_cat = self.tree_txn_list
        else:
            txns_for_cat = self.filtered
        max_cat = max((len(t.category) for t in txns_for_cat), default=18)
        cat_w = min(max_cat, max(18, w - date_w - amt_w - 20))
        desc_w = w - date_w - amt_w - cat_w - 6
        cat_col_x = 2 + date_w + 1 + max(10, desc_w) + 1

        list_top = 2
        target_row = None
        if self.view == VIEW_TREE_TRANSACTIONS:
            txns = self.tree_txn_list
            scroll = self.tree_txn_scroll
            selected = self.tree_txn_selected
            cursor_idx = self.tree_txn_cursor
        else:
            txns = self.filtered
            scroll = self.scroll
            selected = self.selected
            cursor_idx = self.cursor

        if selected:
            for i in range(len(txns)):
                idx = scroll + i
                if idx >= len(txns):
                    break
                if id(txns[idx]) in selected:
                    target_row = list_top + i
                    break
        if target_row is None:
            target_row = list_top + (cursor_idx - scroll)

        longest_match = max((len(a) for a in self.completer.matches), default=20)
        comp_w = min(w - 2, max(longest_match + 3, 25))
        n_visible = min(self.completer.max_visible, len(self.completer.matches))
        comp_y = target_row + 1
        if comp_y + n_visible > prompt_y:
            comp_y = max(list_top, target_row - n_visible)
        comp_x = min(cat_col_x, w - comp_w - 2)
        comp_x = max(0, comp_x)
        self.completer.draw(stdscr, comp_y, comp_x, comp_w, prompt_y)

    def _draw_rename_input(self, stdscr, h: int, w: int):
        prompt_y = h - 3
        old_label = f"Renaming: {self._rename_old_category}"
        safe_addstr(stdscr, prompt_y - 1, 0, old_label[:w - 1],
                    curses.A_DIM | curses.color_pair(COLOR_CYAN))
        prompt = 'Rename to: '
        safe_addstr(stdscr, prompt_y, 0, prompt,
                    curses.A_BOLD | curses.color_pair(COLOR_CYAN))
        input_text = self._rename_editor.text
        safe_addstr(stdscr, prompt_y, len(prompt),
                    input_text[:w - len(prompt) - 1], curses.A_NORMAL)

        cursor_x = len(prompt) + self._rename_editor.cursor
        try:
            if cursor_x < w:
                stdscr.move(prompt_y, cursor_x)
        except curses.error:
            pass

        longest_match = max((len(a) for a in self._rename_completer.matches), default=20)
        comp_w = min(w - 2, max(longest_match + 3, 25))
        n_visible = min(self._rename_completer.max_visible, len(self._rename_completer.matches))
        comp_y = prompt_y - 1 - n_visible
        comp_y = max(2, comp_y)
        comp_x = len(prompt)
        comp_x = min(comp_x, w - comp_w - 2)
        comp_x = max(0, comp_x)
        self._rename_completer.draw(stdscr, comp_y, comp_x, comp_w, prompt_y - 1)

    def _draw_confirm(self, stdscr, h: int, w: int):
        cy = h // 2
        max_box_w = w - 4
        box_w = min(max_box_w, len(self.confirm_text) + 6)
        box_w = max(box_w, 30)
        box_x = (w - box_w) // 2

        text = self.confirm_text
        inner_w = box_w - 4
        lines = []
        while text:
            if len(text) <= inner_w:
                lines.append(text)
                break
            split_at = text.rfind(' ', 0, inner_w)
            if split_at <= 0:
                split_at = inner_w
            lines.append(text[:split_at])
            text = text[split_at:].lstrip()

        box_h = len(lines) + 2
        start_y = cy - box_h // 2

        for dy in range(box_h):
            safe_addstr(stdscr, start_y + dy, box_x, ' ' * box_w, curses.A_REVERSE)

        for i, line in enumerate(lines):
            safe_addstr(stdscr, start_y + 1 + i, box_x + 2, line[:inner_w],
                        curses.A_REVERSE | curses.A_BOLD)

    def _draw_help(self, stdscr, top: int, height: int, w: int):
        if self.view == VIEW_TREE:
            help_lines = self._tree_help_lines()
        elif self.view == VIEW_TREE_TRANSACTIONS:
            help_lines = self._tree_txn_help_lines()
        else:
            help_lines = self._list_help_lines()
        sections = help_lines_to_sections(help_lines)
        draw_help_overlay(stdscr, "Keyboard Reference", sections)

    def _draw_footer(self, stdscr, h: int, w: int):
        if self.status_msg:
            safe_addstr(stdscr, h - 2, 1, self.status_msg,
                        curses.color_pair(COLOR_GREEN) | curses.A_BOLD)

        right_msg = ''
        if self._processing_msg:
            elapsed = time.time() - self._processing_start
            if elapsed >= self._processing_show_delay:
                right_msg = self._processing_msg
        if not right_msg and self.last_category and self.view != VIEW_STARTUP:
            right_msg = f'last: {self.last_category}'

        if right_msg:
            rx = max(0, w - len(right_msg) - 1)
            attr = curses.color_pair(COLOR_DIM)
            if self._processing_msg:
                attr = curses.color_pair(COLOR_YELLOW) | curses.A_BOLD
            safe_addstr(stdscr, h - 2, rx, right_msg, attr)

        if self.mode == MODE_NORMAL:
            if self.view == VIEW_TRANSACTIONS:
                items = self._FOOTER_NORMAL_TXN
            elif self.view == VIEW_TREE:
                items = self._FOOTER_NORMAL_TREE
            elif self.view == VIEW_TREE_TRANSACTIONS:
                items = self._FOOTER_NORMAL_TREE_TXN
            else:
                items = []
        elif self.mode == MODE_SEARCH:
            items = self._FOOTER_SEARCH
        elif self.mode == MODE_CATEGORY:
            items = self._FOOTER_CATEGORY
        elif self.mode == MODE_CONFIRM:
            items = self._FOOTER_CONFIRM
        elif self.mode == MODE_HELP:
            items = self._FOOTER_HELP
        elif self.mode == MODE_UNDO_HISTORY:
            items = self._FOOTER_UNDO_HISTORY
        elif self.mode == MODE_COMMAND_PALETTE:
            items = self._FOOTER_COMMAND_PALETTE
        else:
            items = []

        draw_footer(stdscr, h - 1, items, bg_attr=curses.A_REVERSE)

    def _startup_help_lines(self):
        return [
            ('Navigation', ''),
            ('  j/↓  k/↑', 'Move cursor down / up'),
            ('  l/→/Enter', 'Open selected view'),
            ('', ''),
            ('Shortcuts', ''),
            ('  1 / t', 'Transaction List'),
            ('  2 / c', 'Category Tree'),
            ('', ''),
            ('General', ''),
            ('  ?', 'This help screen'),
            ('  Ctrl-Q', 'Quit (with confirmation)'),
        ]


# ── Batch mode ────────────────────────────────────────────────────────

def run_batch(filepath: str, args):
    """Print matching transactions to stdout without launching the TUI."""
    all_txns = collect_all_transactions(filepath)
    begin = args.begin or ''
    end = args.end or ''
    query = ' '.join(args.query) if args.query else ''

    if args.period:
        ui = CategoriesUI(filepath, period=args.period)
        begin = ui.begin
        end = ui.end

    filtered = filter_transactions(
        all_txns,
        query=query,
        begin=begin,
        end=end,
        account_filter=args.account or '',
        uncategorized_only=args.uncategorized,
    )

    for txn in filtered:
        cat = txn.category or '(none)'
        amt = txn.amount or '?'
        print(f"{txn.date}  {amt:>12s}  {cat:<30s}  {txn.description}")

    print(f"\n--- {len(filtered)} transactions ---", file=sys.stderr)


# ── CLI ───────────────────────────────────────────────────────────────

def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='hl_categories_ui',
        description='Interactive transaction categorization for hledger journals.',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            examples:
              %(prog)s                                  # start with view selection
              %(prog)s --view list                      # go straight to transaction list
              %(prog)s --view tree                      # go straight to category tree
              %(prog)s -f main.journal                  # explicit journal
              %(prog)s -b 2026-01 -e 2026-04           # Q1 2026
              %(prog)s -p 'this month'                  # current month
              %(prog)s --uncategorized                  # only expenses:uncategorized
              %(prog)s '#food grocery'                  # search with category tag + text
              %(prog)s -b 2026-01 grocery              # search within date range

            views:
              Transaction List  Flat list of all transactions with search, sort,
                                multi-select, and batch category operations.
              Category Tree     Navigate the account hierarchy to drill down into
                                categories and their transactions.

            search syntax:
              #food             Filter by category (substring match)
              #expenses:food    More specific category filter
              walmart           Case-insensitive text/regex match on all fields
              #food walmart     Combine category and text filters

            keyboard:
              /          Live search (filters as you type)
              Space      Select/deselect transaction
              c          Set category (autocomplete, supports new categories)
              .          Apply last-used category
              C          Jump to category tree for current transaction
              s/S        Cycle sort mode
              Tab        Switch between views
              n/N        Jump to next/prev uncategorized
              *          Select all uncategorized
              u          Reset to expenses:uncategorized
              E          Open in $EDITOR at transaction line
              H/L        Shift period earlier/later
              J/K        Zoom period in/out (year↔quarter↔month↔week)
              ?          Full keyboard reference
        """),
    )
    parser.add_argument('-f', '--file',
                        help='path to hledger journal file')
    parser.add_argument('-b', '--begin',
                        help='include transactions on or after DATE (YYYY-MM-DD)')
    parser.add_argument('-e', '--end',
                        help='include transactions before DATE (YYYY-MM-DD)')
    parser.add_argument('-p', '--period',
                        help='period expression (e.g. "this month", "last month")')
    parser.add_argument('--account',
                        help='filter to transactions touching ACCOUNT')
    parser.add_argument('--uncategorized', action='store_true',
                        help='show only uncategorized transactions')
    parser.add_argument('--view', choices=['list', 'tree'],
                        help='start directly in a view (skip selection screen)')
    parser.add_argument('--batch', action='store_true',
                        help='list matching transactions to stdout (no UI)')
    parser.add_argument('--verbose', '-v', action='store_true',
                        help='enable debug logging')
    parser.add_argument('--dry-run', action='store_true',
                        help='load data but do not launch the UI (verify mode)')
    parser.add_argument('query', nargs='*',
                        help='search terms (#tag for category, text for regex)')
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format='%(levelname)s: %(message)s',
    )

    filepath = resolve_journal(args.file)
    if not os.path.isfile(filepath):
        print(f"Error: file not found: {filepath}", file=sys.stderr)
        return 1

    if args.batch:
        run_batch(filepath, args)
        return 0

    view_map = {
        'list': VIEW_TRANSACTIONS,
        'tree': VIEW_TREE,
    }
    initial_view = view_map.get(args.view, '')

    ui = CategoriesUI(
        root_file=filepath,
        begin=args.begin or '',
        end=args.end or '',
        period=args.period or '',
        account=args.account or '',
        uncategorized=args.uncategorized,
        query_args=args.query,
        initial_view=initial_view,
    )

    if args.dry_run:
        ui.load()
        n = len(ui.all_txns)
        c = len(ui.all_accounts)
        print(f"Loaded {n} transactions, {c} accounts from {filepath}")
        print("Dry-run complete — no UI launched.")
        return 0

    try:
        changes = curses.wrapper(ui.run)
    except KeyboardInterrupt:
        changes = None
    if changes:
        print(f"Saved {changes} categorization change{'s' if changes != 1 else ''}.",
              file=sys.stderr)
    return 2 if ui.exit_reason == 'back' else 0


if __name__ == '__main__':
    sys.exit(main())
