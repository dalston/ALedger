"""hl_classify_ui — curses TUI for interactively classifying CSV transactions.

Launched by ``hl classify`` when no ``-o`` output file is given and stdout
is a TTY.  Presents transactions in a scrollable list with inline category
editing, autocomplete, and the ability to import classified transactions
directly into an hledger journal.

Usage as library:
    from hl.hl_classify_ui import ClassifyUI
    import curses
    ui = ClassifyUI(transactions, csv_headers, known_accounts, ...)
    curses.wrapper(ui.run)
"""
from __future__ import annotations

import curses
import logging
import os
import sys
import tempfile
import termios
import time
from decimal import Decimal

from hl.hl_csv import csv_date_to_iso, parse_amount, resolve_journal, write_atomic
from hl.hl_curses_ui import (
    init_colors,
    safe_addstr,
    truncate,
    format_amount,
    enable_mouse,
    draw_footer,
    draw_help_overlay,
    help_lines_to_sections,
    LineEditor,
    AccountCompleter,
    VIEW_STARTUP,
    VIEW_TRANSACTIONS,
    VIEW_TREE,
    VIEW_TREE_TRANSACTIONS,
    MODE_NORMAL,
    MODE_SEARCH,
    MODE_CATEGORY,
    MODE_CONFIRM,
    MODE_HELP,
    COLOR_NORMAL,
    COLOR_GREEN,
    COLOR_RED,
    COLOR_YELLOW,
    COLOR_CYAN,
    COLOR_BLUE,
    COLOR_MAGENTA,
    COLOR_DIM,
    COLOR_STATUS_BAR,
    COLOR_CURSOR,
    COLOR_POPUP,
    COLOR_POPUP_SEL,
    COLOR_POPUP_BORDER,
    SORT_DATE_ASC,
    SORT_DATE_DESC,
    SORT_AMOUNT_ASC,
    SORT_AMOUNT_DESC,
    SORT_CATEGORY,
    SORT_DESCRIPTION,
    SORT_CYCLE,
    SORT_LABELS,
)
from hl.hl_list_ui import ListMixin
from hl.hl_tree_ui import TreeMixin
from hl.hl_models import UndoEntry, UndoManager
from hl.hl_filter import filter_transactions
from hl.hl_classify import (
    CsvTransaction,
    RuleBlock,
    detect_column,
    match_rules,
    parse_rules_file,
    extract_accounts_from_rules,
)

__all__ = ['ClassifyUI']

logger = logging.getLogger(__name__)

ZERO = Decimal("0")

DATE_ALIASES = ['date', 'transaction date', 'posted date', 'posting date']
AMOUNT_ALIASES = ['amount', 'debit', 'credit', 'total']


# ── Helper functions ────────────────────────────────────────────────────


def _detect_date_col(headers: list) -> str:
    return detect_column(headers, DATE_ALIASES)


def _detect_amount_col(headers: list) -> str:
    return detect_column(headers, AMOUNT_ALIASES)


def _generate_journal_entries(
    transactions: list,
    date_col: str,
    amount_col: str,
    source_account: str,
    default_account: str,
) -> str:
    lines: list[str] = []
    for txn in transactions:
        raw = txn.raw
        date_raw = raw.get(date_col, '') if date_col else ''
        date_str = csv_date_to_iso(date_raw) if date_raw else '0000-00-00'
        amount = parse_amount(raw.get(amount_col, '') if amount_col else '')
        category = txn.category or default_account or 'expenses:uncategorized'
        desc = txn.description or '(no description)'

        if amount < ZERO:
            expense_amount = -amount
        else:
            expense_amount = amount

        lines.append(f'{date_str} {desc}')
        lines.append(f'    {source_account:<50s}  ${amount}')
        lines.append(f'    {category:<50s}  ${expense_amount}')
        lines.append('')
    return '\n'.join(lines)


# ── CsvTransactionAdapter ──────────────────────────────────────────────


class CsvTransactionAdapter:
    code = ''
    status = ''
    comment = ''
    tags = {}

    def __init__(self, txn, date_col, amount_col, csv_path):
        self._txn = txn
        self._date_col = date_col
        self._amount_col = amount_col
        self._csv_path = csv_path

    @property
    def date(self):
        raw = self._txn.raw.get(self._date_col, '') if self._date_col else ''
        return csv_date_to_iso(raw) if raw else ''

    @property
    def description(self):
        return ' '.join(self._txn.description.split())

    @property
    def category(self):
        return self._txn.category

    @category.setter
    def category(self, val):
        self._txn.rule_category = val

    @property
    def numeric_amount(self):
        raw = self._txn.raw.get(self._amount_col, '') if self._amount_col else ''
        return abs(parse_amount(raw))

    @property
    def amount(self):
        return format_amount(self.numeric_amount)

    @property
    def is_uncategorized(self):
        cat = self.category
        return not cat or cat == 'expenses:uncategorized'

    @property
    def postings(self):
        return []

    @property
    def file_path(self):
        return self._csv_path

    @property
    def line_number(self):
        return self._txn.row_number

    @property
    def source(self):
        from hl.hl_import_categorize import SOURCE_LABELS
        return SOURCE_LABELS.get(
            getattr(self._txn, 'category_source', ''), '--')


# ── ClassifyUI ──────────────────────────────────────────────────────────


class ClassifyUI(TreeMixin, ListMixin):

    MENU_ITEMS = [
        ('Auto-detect rules from journal (hl rgen)', 'rgen'),
        ('AI-assisted classification (LLM)', 'ai'),
        ('Manual classification', 'manual'),
    ]

    _FOOTER_NORMAL_TXN = [
        ('q', 'back'), ('Tab', 'tree'), ('/', 'search'),
        ('Space', 'sel'), ('c', 'cat'), ('.', 'repeat'),
        ('s', 'sort'), ('I', 'import'), ('?', 'help'),
    ]
    _FOOTER_NORMAL_TREE = [
        ('q', 'back'), ('Tab', 'list'), ('h/LEFT', 'collapse'),
        ('l/RIGHT', 'expand'), ('Enter', 'drill'),
        ('/', 'search'), ('?', 'help'),
    ]
    _FOOTER_NORMAL_TREE_TXN = [
        ('q', 'back'), ('h/LEFT', 'back'), ('/', 'search'),
        ('Space', 'sel'), ('c', 'cat'), ('.', 'repeat'),
        ('s', 'sort'), ('I', 'import'), ('?', 'help'),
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

    def __init__(
        self,
        transactions: list,
        csv_headers: list,
        known_accounts: list,
        rules: list,
        rules_path: str | None,
        default_account: str,
        source_account: str,
        args,
    ) -> None:
        self.transactions = transactions
        self.csv_headers = csv_headers
        self.known_accounts = list(known_accounts)
        self.rules = rules
        self.rules_path = rules_path
        self.default_account = default_account
        self.source_account = source_account
        self.args = args

        self.date_col = _detect_date_col(csv_headers)
        self.amount_col = _detect_amount_col(csv_headers)

        # Core data (populated in load())
        self.all_txns: list = []
        self.all_accounts: list = []
        self.filtered: list = []
        self.completer: AccountCompleter | None = None
        self.category_tree = None

        # List state
        self.cursor = 0
        self.scroll = 0
        self.selected: set = set()
        self.show_detail = -1
        self.sort_mode = SORT_DATE_ASC

        # Tree state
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

        # Editors — must exist at init (persistent, never None)
        self.search_editor = LineEditor('')
        self.category_editor = LineEditor()

        # Mode/view
        self.mode = MODE_NORMAL
        self.view = VIEW_TRANSACTIONS if rules_path else VIEW_STARTUP
        self.menu_cursor = 0

        # Misc state
        self.last_category = ''
        self.status_msg = ''
        self.status_time = 0.0
        self.confirm_action = None
        self.confirm_text = ''
        self.changes_made = 0
        self._undo_mgr = UndoManager()
        self._quit_requested = False
        self._esc_pending = False
        self._esc_time = 0.0
        self._subcategorize_prefix = ''
        self._imported = False

        # Filter params (not meaningful for CSV but required by mixins)
        self.begin = ''
        self.end = ''
        self.account_filter = ''
        self.uncategorized_only = False

    # ── search_text property (delegates to search_editor) ────────────

    @property
    def search_text(self):
        return self.search_editor.text

    @search_text.setter
    def search_text(self, val):
        self.search_editor.text = val
        self.search_editor.cursor = len(val)

    # ── Data loading ─────────────────────────────────────────────────

    def load(self):
        csv_path = getattr(self.args, 'csv_file', '') or ''
        adapters = []
        for txn in self.transactions:
            raw = txn.raw or {}
            has_amount = any(
                v.strip() for k, v in raw.items()
                if k.lower() in ('amount', 'credit', 'debit') and v
            )
            if not txn.description and not txn.category and not has_amount:
                continue
            adapters.append(
                CsvTransactionAdapter(txn, self.date_col, self.amount_col, csv_path)
            )
        self.all_txns = adapters
        self.all_accounts = sorted(set(self.known_accounts))
        self.completer = AccountCompleter(self.all_accounts)
        self._refilter()
        self._rebuild_tree()

    def reload(self):
        self._refilter()
        self._rebuild_tree()

    # ── Filtering and sorting ────────────────────────────────────────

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

    # ── Status message ───────────────────────────────────────────────

    def _set_status(self, msg: str) -> None:
        self.status_msg = msg
        self.status_time = time.time()

    # ── Run ──────────────────────────────────────────────────────────

    def run(self, stdscr) -> None:
        init_colors()
        curses.curs_set(0)
        stdscr.timeout(50)
        stdscr.keypad(True)
        enable_mouse()

        fd = sys.stdin.fileno()
        old_attr = termios.tcgetattr(fd)
        try:
            new_attr = termios.tcgetattr(fd)
            new_attr[0] &= ~termios.IXON
            termios.tcsetattr(fd, termios.TCSANOW, new_attr)
            self._run_loop(stdscr)
        finally:
            termios.tcsetattr(fd, termios.TCSANOW, old_attr)

    def _run_loop(self, stdscr) -> None:
        self.load()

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
                continue

            if self._esc_pending:
                self._esc_pending = False
                if self._handle_meta_key(key, stdscr):
                    continue

            if key == 27:
                self._esc_pending = True
                self._esc_time = time.time()
                continue

            # Ctrl+C / Ctrl+Q: quit with confirmation
            if key in (3, 17):
                self.confirm_action = ('quit', [], '')
                self.confirm_text = 'Quit without importing? (Y/n)'
                self.mode = MODE_CONFIRM
                curses.curs_set(0)
                continue

            if self.mode == MODE_HELP:
                self.mode = MODE_NORMAL
                continue

            if self.mode == MODE_CONFIRM:
                self._handle_confirm(key)
                if self._quit_requested:
                    raise _QuitException()
                continue

            if self.mode == MODE_SEARCH:
                self._handle_search_key(key)
                continue

            if self.mode == MODE_CATEGORY:
                self._handle_category_key(key, stdscr)
                continue

            # Ctrl+Z: undo
            if key == 26 and self.mode == MODE_NORMAL:
                entries = self._undo_mgr.pop_undo()
                if entries:
                    self._apply_undo_entries(entries, reverse=True)
                    e = entries[0]
                    n = len(entries)
                    label = (
                        f'{e.txn_description[:30]}'
                        if n == 1 else f'{n} txns'
                    )
                    self._set_status(
                        f'Undo: {label} '
                        f'({e.new_account} \u2192 {e.old_account})',
                    )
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
                    label = (
                        f'{e.txn_description[:30]}'
                        if n == 1 else f'{n} txns'
                    )
                    self._set_status(
                        f'Redo: {label} '
                        f'({e.old_account} \u2192 {e.new_account})',
                    )
                else:
                    self._set_status('Nothing to redo')
                continue

            # a / u: quick data entry, undo last entry
            if self.mode == MODE_NORMAL and key in (ord('a'), ord('u')):
                journal_path = resolve_journal(
                    getattr(self.args, 'file', None), required=False
                )
                if not journal_path:
                    self._set_status('No journal file (use -f)')
                    continue
                if key == ord('u'):
                    try:
                        from hl.hl_entry import undo_last_commit
                        res = undo_last_commit(journal_path)
                    except Exception:
                        res = {'ok': False}
                    if res.get('ok'):
                        self._set_status('Undid last entry')
                    else:
                        self._set_status('Nothing to undo (entry ring empty)')
                    continue
                expense_default = ''
                if self.filtered and 0 <= self.cursor < len(self.filtered):
                    cat = getattr(self.filtered[self.cursor], 'category', '') or ''
                    if cat.startswith('expenses:'):
                        expense_default = cat
                try:
                    from hl.hl_entry_tui import open_entry_modal, EntryStatus
                    from hl.hl_journal import collect_all_transactions as _cat
                except ImportError:
                    self._set_status('Entry modal unavailable')
                    continue
                try:
                    journal_txns = _cat(journal_path)
                except Exception:
                    journal_txns = []
                result = open_entry_modal(
                    stdscr, journal_path, journal_txns,
                    expense_default=expense_default,
                    batch=False,
                )
                if result.status in (EntryStatus.COMMITTED, EntryStatus.COMMITTED_CONTINUE):
                    self._set_status('Entry added to journal')
                stdscr.clear()
                curses.curs_set(0)
                continue

            # MODE_NORMAL: v toggles views
            if self.mode == MODE_NORMAL:
                if key == ord('v') and self.view in (
                    VIEW_TRANSACTIONS, VIEW_TREE, VIEW_TREE_TRANSACTIONS,
                ):
                    if self.view == VIEW_TRANSACTIONS:
                        self.view = VIEW_TREE
                        self._rebuild_tree()
                    else:
                        self.view = VIEW_TRANSACTIONS
                        self.scroll = 0
                        self.selected.clear()
                        self.show_detail = -1
                    continue

                if self.view == VIEW_STARTUP:
                    self._handle_startup_key(key, stdscr)
                    continue

                if self.view == VIEW_TRANSACTIONS:
                    if self._handle_list_key(key, stdscr):
                        continue
                    # Keys not consumed by ListMixin
                    if key == ord('I'):
                        self._start_import()
                        continue
                    if key in (ord('q'), curses.KEY_BACKSPACE, 127, 8):
                        if self.search_text:
                            self.search_text = ''
                            self._refilter()
                            continue
                        if self._imported:
                            raise _QuitException()
                        self.confirm_action = ('quit', [], '')
                        self.confirm_text = 'Quit without importing? (Y/n)'
                        self.mode = MODE_CONFIRM
                        continue

                elif self.view == VIEW_TREE:
                    if self._handle_tree_key(key, stdscr):
                        continue
                    if key in (ord('q'), curses.KEY_BACKSPACE, 127, 8):
                        if self.search_text:
                            self.search_text = ''
                            self._refilter()
                            self._update_tree_rows()
                            continue
                        self.view = VIEW_TRANSACTIONS
                        continue

                elif self.view == VIEW_TREE_TRANSACTIONS:
                    if self._handle_tree_key(key, stdscr):
                        continue
                    if key == ord('I'):
                        self._start_import()
                        continue
                    if key in (ord('q'), curses.KEY_BACKSPACE, 127, 8):
                        self.view = VIEW_TREE
                        self.tree_txn_selected.clear()
                        self.tree_txn_detail = -1
                        continue

    # ── ESC dispatch ─────────────────────────────────────────────────

    def _dispatch_esc(self, stdscr) -> None:
        if self.mode == MODE_CATEGORY:
            self.completer.visible = False
            self.mode = MODE_NORMAL
            self._subcategorize_prefix = ''
            curses.curs_set(0)
        elif self.mode == MODE_SEARCH:
            self.mode = MODE_NORMAL
            curses.curs_set(0)
        elif self.mode == MODE_CONFIRM:
            self.mode = MODE_NORMAL
            self.confirm_action = None
            self.confirm_text = ''
        elif self.view == VIEW_TREE_TRANSACTIONS:
            self.view = VIEW_TREE
            self.tree_txn_selected.clear()
            self.tree_txn_detail = -1
        elif self.view in (VIEW_TRANSACTIONS, VIEW_TREE):
            if self.search_text:
                self.search_text = ''
                self._refilter()
                self._update_tree_rows()
            else:
                if self.view == VIEW_TREE:
                    self.view = VIEW_TRANSACTIONS
                else:
                    self.confirm_action = ('quit', [], '')
                    self.confirm_text = 'Quit without importing? (Y/n)'
                    self.mode = MODE_CONFIRM
        elif self.view == VIEW_STARTUP:
            self.confirm_action = ('quit', [], '')
            self.confirm_text = 'Quit? (Y/n)'
            self.mode = MODE_CONFIRM

    # ── Meta key handling (Alt+key) ──────────────────────────────────

    def _handle_meta_key(self, key: int, stdscr) -> bool:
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

    # ── Search key handler ───────────────────────────────────────────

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

    # ── Category key handler ─────────────────────────────────────────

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

        # Ctrl+Enter: immediate apply without confirm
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
            return True

        self.completer.update(self.category_editor.text)
        return True

    # ── Apply category immediately (Ctrl+Enter) ─────────────────────

    def _apply_category_immediate(self, new_cat: str):
        if self._subcategorize_prefix and new_cat and not new_cat.startswith(self._subcategorize_prefix):
            new_cat = self._subcategorize_prefix + ':' + new_cat
        if self.view == VIEW_TREE_TRANSACTIONS:
            targets = self._get_tree_txn_targets()
            is_tree = True
        else:
            targets = self._get_action_targets()
            is_tree = False
        undo_entries = []
        count = 0
        for adapter in targets:
            undo_entries.append(UndoEntry(
                old_account=adapter.category,
                new_account=new_cat,
                file_path=adapter.file_path,
                line_number=adapter.line_number,
                txn_date=adapter.date,
                txn_description=adapter.description,
            ))
            adapter.category = new_cat
            count += 1
        if undo_entries:
            self._undo_mgr.push_undo(undo_entries)
        self.last_category = new_cat
        self.changes_made += count
        if new_cat not in self.all_accounts:
            self.all_accounts.append(new_cat)
            self.all_accounts.sort()
            self.completer = AccountCompleter(self.all_accounts)
        if is_tree:
            self.tree_txn_selected.clear()
        else:
            self.selected.clear()
        self.mode = MODE_NORMAL
        self.completer.visible = False
        curses.curs_set(0)
        self._subcategorize_prefix = ''
        self.reload()
        self._rebuild_tree()
        if self.view == VIEW_TREE_TRANSACTIONS:
            self._update_tree_transactions()
        self._set_status(f'Recategorized {count} txn{"s" if count != 1 else ""}')

    # ── Confirm handler ──────────────────────────────────────────────

    def _handle_confirm(self, key) -> bool:
        action, targets, new_cat = self.confirm_action

        if key in (ord('y'), ord('Y')) or (action == 'quit' and key in (10, 13)):
            if action == 'quit':
                self._quit_requested = True
                return True
            if action in ('categorize', 'categorize_tree'):
                undo_entries = []
                count = 0
                for adapter in targets:
                    undo_entries.append(UndoEntry(
                        old_account=adapter.category,
                        new_account=new_cat,
                        file_path=adapter.file_path,
                        line_number=adapter.line_number,
                        txn_date=adapter.date,
                        txn_description=adapter.description,
                    ))
                    adapter.category = new_cat
                    count += 1
                if undo_entries:
                    self._undo_mgr.push_undo(undo_entries)
                self.last_category = new_cat
                self.changes_made += count
                if new_cat not in self.all_accounts:
                    self.all_accounts.append(new_cat)
                    self.all_accounts.sort()
                    self.completer = AccountCompleter(self.all_accounts)
                if action == 'categorize_tree':
                    self.tree_txn_selected.clear()
                else:
                    self.selected.clear()
                self.reload()
                self._rebuild_tree()
                self._set_status(f'Set {count} transaction(s) to {new_cat}')
            elif action == 'import':
                self._execute_import()
            self.mode = MODE_NORMAL
            self.confirm_action = None
            self.confirm_text = ''
            return True

        if key in (ord('n'), ord('N'), 27):
            self.mode = MODE_NORMAL
            self.confirm_action = None
            self.confirm_text = ''
            return True

        return True

    # ── Undo helpers ──────────────────────────────────────────────────

    def _apply_undo_entries(self, entries: list, reverse: bool = True):
        """Revert (reverse=True) or re-apply categorizations in-memory."""
        for e in reversed(entries) if reverse else entries:
            target_cat = e.old_account if reverse else e.new_account
            for adapter in self.all_txns:
                if (adapter.file_path == e.file_path
                        and adapter.line_number == e.line_number):
                    adapter.category = target_cat
                    break
        self.reload()
        self._rebuild_tree()
        if self.view == VIEW_TREE_TRANSACTIONS:
            self._update_tree_transactions()

    # ── Startup view ─────────────────────────────────────────────────

    def _handle_startup_key(self, key, stdscr) -> None:
        if key in (ord('j'), curses.KEY_DOWN):
            self.menu_cursor = min(self.menu_cursor + 1, len(self.MENU_ITEMS) - 1)
        elif key in (ord('k'), curses.KEY_UP):
            self.menu_cursor = max(self.menu_cursor - 1, 0)
        elif key in (10, 13, ord('l'), curses.KEY_RIGHT):
            self._execute_startup_choice(stdscr)
        elif key == ord('q'):
            self.confirm_action = ('quit', [], '')
            self.confirm_text = 'Quit?'
            self.mode = MODE_CONFIRM
        elif key == ord('?'):
            self.mode = MODE_HELP

    def _execute_startup_choice(self, stdscr) -> None:
        _, action = self.MENU_ITEMS[self.menu_cursor]
        if action == 'rgen':
            self._do_rgen(stdscr)
        elif action == 'ai':
            self._do_ai_classify(stdscr)
        elif action == 'manual':
            self.view = VIEW_TRANSACTIONS
            self._set_status('Manual mode — press c to classify transactions')

    # ── Rgen (auto-generate rules from journal) ──────────────────────

    def _do_rgen(self, stdscr) -> None:
        self._set_status('Generating rules from journal...')
        self._draw(stdscr)
        stdscr.refresh()
        try:
            from hl.hl_rules_gen import main as rgen_main
            journal_path = resolve_journal(
                getattr(self.args, 'file', None), required=False
            )
            if not journal_path:
                self._set_status('Error: No journal file found')
                return

            tmp = tempfile.NamedTemporaryFile(
                mode='w', suffix='.rules', delete=False, prefix='hl_rgen_'
            )
            tmp_path = tmp.name
            tmp.close()

            template_path = self.rules_path
            rgen_argv = ['-f', journal_path, '-o', tmp_path]
            if template_path:
                rgen_argv += ['-t', template_path]
            rc = rgen_main(rgen_argv)
            if rc != 0:
                self._set_status('Error: Rules generation failed')
                try:
                    os.unlink(tmp_path)
                except OSError:
                    logger.debug("Failed to remove temp rules file %s", tmp_path, exc_info=True)
                return

            rules, default_account, source_account = parse_rules_file(tmp_path)
            if rules:
                self.rules = rules
                if default_account:
                    self.default_account = default_account
                if source_account:
                    self.source_account = source_account
                self.rules_path = tmp_path
                self.known_accounts = extract_accounts_from_rules(rules, default_account)
                self._apply_rules()
                matched = sum(1 for t in self.transactions if t.rule_category)
                self._set_status(f'Generated {len(rules)} rules, matched {matched}/{len(self.transactions)} transactions')
            else:
                self._set_status('Warning: No rules generated from journal')
                try:
                    os.unlink(tmp_path)
                except OSError:
                    logger.debug("Failed to remove temp rules file %s", tmp_path, exc_info=True)
        except (OSError, ValueError, KeyError) as exc:
            self._set_status(f'Error: {exc}')
            logger.exception('rgen failed')
        self.view = VIEW_TRANSACTIONS
        self._refilter()
        self._rebuild_tree()

    # ── AI classification ────────────────────────────────────────────

    def _do_ai_classify(self, stdscr) -> None:
        self._set_status('Running AI classification...')
        self._draw(stdscr)
        stdscr.refresh()
        try:
            from hl.hl_classify import categorize_with_llm, check_ollama_connectivity
            api_url = getattr(self.args, 'api_url', 'http://localhost:11434')
            model = getattr(self.args, 'model', 'qwen2.5:3b')
            timeout = getattr(self.args, 'timeout', 30)
            batch_size = getattr(self.args, 'batch_size', 10)

            reachable, model_found, _ = check_ollama_connectivity(api_url, model, timeout)
            if not reachable:
                self._set_status('Error: Cannot reach Ollama API')
                self.view = VIEW_TRANSACTIONS
                return
            if not model_found:
                self._set_status(f'Error: Model {model} not found')
                self.view = VIEW_TRANSACTIONS
                return

            categorize_with_llm(
                self.transactions, self.known_accounts,
                model, api_url, batch_size, timeout,
                verbose=getattr(self.args, 'verbose', False),
            )
            matched = sum(1 for t in self.transactions if t.category)
            self._set_status(f'AI classified {matched}/{len(self.transactions)} transactions')
        except (ConnectionError, TimeoutError, OSError, ValueError) as exc:
            self._set_status(f'AI error: {exc}')
            logger.exception('AI classify failed')
        self.view = VIEW_TRANSACTIONS
        self._refilter()
        self._rebuild_tree()

    # ── Apply rules ──────────────────────────────────────────────────

    def _apply_rules(self) -> None:
        for txn in self.transactions:
            if not txn.rule_category:
                cat = match_rules(txn, self.rules)
                if cat:
                    txn.rule_category = cat

    # ── Import ───────────────────────────────────────────────────────

    def _start_import(self) -> None:
        journal_path = resolve_journal(
            getattr(self.args, 'file', None), required=False
        )
        if not journal_path:
            self._set_status('Error: No journal file found — use -f to specify')
            return

        uncategorized = sum(1 for t in self.transactions if not t.category)
        n = len(self.transactions)
        msg = f'Import {n} transactions into {journal_path}?'
        if uncategorized > 0:
            msg += f' ({uncategorized} still uncategorized)'
        self.confirm_text = msg
        self.confirm_action = ('import', [journal_path], '')
        self.mode = MODE_CONFIRM

    def _execute_import(self) -> None:
        if not self.confirm_action or self.confirm_action[0] != 'import':
            return
        journal_path = self.confirm_action[1][0]

        source = self.source_account or 'assets:unknown'
        entries = _generate_journal_entries(
            self.transactions,
            self.date_col,
            self.amount_col,
            source,
            self.default_account,
        )

        try:
            with open(journal_path, 'a') as f:
                f.write('\n')
                f.write(entries)
            self._imported = True
            self._set_status(f'Imported {len(self.transactions)} transactions to {journal_path}')
        except OSError as exc:
            self._set_status(f'Error writing {journal_path}: {exc}')

    # ── Detail panel override (CSV columns instead of postings) ──────

    def _draw_detail(self, stdscr, top: int, height: int, w: int,
                     txn_list: list, detail_idx: int):
        if detail_idx < 0 or detail_idx >= len(txn_list):
            return
        txn = txn_list[detail_idx]

        safe_addstr(stdscr, top, 0, '─' * w, curses.color_pair(COLOR_DIM))
        row = top + 1

        header = f'{txn.date} {txn.description}'
        safe_addstr(stdscr, row, 1, truncate(header, w - 2),
                    curses.A_BOLD | curses.color_pair(COLOR_CYAN))
        row += 1

        cat = txn.category
        if cat:
            cat_attr = curses.color_pair(COLOR_GREEN) if not txn.is_uncategorized else curses.color_pair(COLOR_RED)
            safe_addstr(stdscr, row, 3, f'Category: {cat}', cat_attr)
            row += 1

        amt = txn.amount
        if amt:
            safe_addstr(stdscr, row, 3, f'Amount: {amt}', curses.A_NORMAL)
            row += 1

        row += 1
        if row < top + height:
            safe_addstr(stdscr, row, 3, 'CSV Columns:', curses.A_BOLD | curses.color_pair(COLOR_YELLOW))
            row += 1

        if hasattr(txn, '_txn') and hasattr(txn._txn, 'raw'):
            raw = txn._txn.raw
            for col_name, col_val in raw.items():
                if row >= top + height:
                    break
                label = truncate(col_name, 20).ljust(22)
                val = truncate(str(col_val), w - 28)
                safe_addstr(stdscr, row, 5, label, curses.color_pair(COLOR_DIM))
                safe_addstr(stdscr, row, 27, val, curses.A_NORMAL)
                row += 1

        row += 1
        if row < top + height:
            loc = f'{os.path.basename(txn.file_path)}:{txn.line_number}'
            safe_addstr(stdscr, row, 3, loc, curses.A_DIM)

    # ── Drawing ──────────────────────────────────────────────────────

    def _draw(self, stdscr) -> None:
        stdscr.erase()
        h, w = stdscr.getmaxyx()
        if h < 5 or w < 40:
            safe_addstr(stdscr, 0, 0, 'Terminal too small', curses.A_BOLD)
            stdscr.refresh()
            return

        if self.view == VIEW_STARTUP:
            self._draw_startup(stdscr, h, w)
            if self.mode == MODE_HELP:
                self._draw_help(stdscr, 2, h - 4, w)
            if self.mode == MODE_CONFIRM:
                self._draw_confirm(stdscr, h, w)
            stdscr.refresh()
            return

        self._draw_title_bar(stdscr, w)
        self._draw_search_bar(stdscr, w)

        list_top = 2
        list_h = h - 4

        if self.mode == MODE_HELP:
            self._draw_help(stdscr, list_top, list_h, w)
        elif self.view == VIEW_TRANSACTIONS:
            if self.show_detail >= 0 and self.show_detail < len(self.filtered):
                split = min(list_h // 2, max(list_h - 8, list_h * 2 // 3))
                self._draw_list(stdscr, list_top, split, w)
                self._draw_detail(stdscr, list_top + split, list_h - split, w,
                                  self.filtered, self.show_detail)
            else:
                self._draw_list(stdscr, list_top, list_h, w)
        elif self.view == VIEW_TREE:
            self._draw_tree(stdscr, list_top, list_h, w)
        elif self.view == VIEW_TREE_TRANSACTIONS:
            if self.tree_txn_detail >= 0 and self.tree_txn_detail < len(self.tree_txn_list):
                split = min(list_h // 2, max(list_h - 8, list_h * 2 // 3))
                self._draw_tree_txn_list(stdscr, list_top, split, w)
                self._draw_detail(stdscr, list_top + split, list_h - split, w,
                                  self.tree_txn_list, self.tree_txn_detail)
            else:
                self._draw_tree_txn_list(stdscr, list_top, list_h, w)

        if self.mode == MODE_CATEGORY:
            self._draw_category_input(stdscr, h, w)

        if self.mode == MODE_CONFIRM:
            self._draw_confirm(stdscr, h, w)

        self._draw_footer(stdscr, h, w)

        try:
            if self.mode in (MODE_SEARCH, MODE_CATEGORY):
                curses.curs_set(1)
            else:
                curses.curs_set(0)
        except curses.error:
            pass

        stdscr.refresh()

    # ── Title bar ────────────────────────────────────────────────────

    def _draw_title_bar(self, stdscr, w) -> None:
        csv_name = os.path.basename(getattr(self.args, 'csv_file', '') or 'classify')
        parts = [f' {csv_name}']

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

        if self.uncategorized_only:
            parts.append('[uncategorized]')

        if self.sort_mode != SORT_DATE_ASC and self.view != VIEW_TREE:
            parts.append(f'sort:{SORT_LABELS[self.sort_mode]}')

        title = ' '.join(parts) + ' '
        safe_addstr(stdscr, 0, 0, title.ljust(w), curses.A_REVERSE)

    # ── Search bar ───────────────────────────────────────────────────

    def _draw_search_bar(self, stdscr, w) -> None:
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

    # ── Category input overlay ───────────────────────────────────────

    def _draw_category_input(self, stdscr, h, w) -> None:
        if not self.completer:
            return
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

        # Position completer near the category column of the focused row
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

    # ── Confirm dialog ───────────────────────────────────────────────

    def _draw_confirm(self, stdscr, h, w) -> None:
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

    # ── Help overlay ─────────────────────────────────────────────────

    def _draw_help(self, stdscr, top: int, height: int, w: int) -> None:
        if self.view == VIEW_TREE:
            help_lines = self._tree_help_lines()
        elif self.view == VIEW_TREE_TRANSACTIONS:
            help_lines = self._tree_txn_help_lines()
        else:
            help_lines = self._list_help_lines()
        sections = help_lines_to_sections(help_lines)
        sections.append(("Classify-specific", [
            ("I", "Import transactions to journal"),
            ("v", "Toggle list/tree view"),
        ]))
        draw_help_overlay(stdscr, "Keyboard Reference", sections)

    # ── Startup view ─────────────────────────────────────────────────

    def _draw_startup(self, stdscr, h, w) -> None:
        n = len(self.transactions)
        cats = sum(1 for t in self.transactions if t.category)
        title = f' hl classify — {n} transactions ({cats} pre-categorized)'
        title = title.ljust(w)
        safe_addstr(stdscr, 0, 0, title[:w], curses.A_REVERSE | curses.A_BOLD)

        row = 2
        safe_addstr(stdscr, row, 2, 'No rules file specified. Choose how to classify:', curses.A_BOLD)
        row += 2

        for i, (label, _) in enumerate(self.MENU_ITEMS):
            prefix = '> ' if i == self.menu_cursor else '  '
            attr = curses.color_pair(COLOR_CURSOR) | curses.A_BOLD if i == self.menu_cursor else 0
            safe_addstr(stdscr, row, 2, prefix + label, attr)
            row += 1

        row += 1
        info_lines = [
            ('a)', 'Generate rules from existing journal transactions (hl rgen)'),
            ('b)', 'Use AI (Ollama LLM) to suggest categories'),
            ('c)', 'Skip auto-classification — classify manually'),
        ]
        for prefix, desc in info_lines:
            safe_addstr(stdscr, row, 4, prefix, curses.A_BOLD | curses.color_pair(COLOR_CYAN))
            safe_addstr(stdscr, row, 7, desc, curses.color_pair(COLOR_DIM))
            row += 1

        footer = ' j/k:navigate  Enter:select  q:quit  ?:help'
        safe_addstr(stdscr, h - 1, 0, footer.ljust(w)[:w], curses.A_REVERSE)

    # ── Footer ───────────────────────────────────────────────────────

    def _draw_footer(self, stdscr, h, w) -> None:
        if self.status_msg:
            safe_addstr(stdscr, h - 2, 1, self.status_msg[:w - 2],
                        curses.color_pair(COLOR_GREEN) | curses.A_BOLD)

        right_msg = ''
        if self._imported:
            right_msg = ' IMPORTED '
        elif self.last_category and self.view != VIEW_STARTUP:
            right_msg = f'last: {self.last_category}'

        if right_msg:
            rx = max(0, w - len(right_msg) - 1)
            attr = curses.color_pair(COLOR_DIM)
            if self._imported:
                attr = curses.color_pair(COLOR_GREEN) | curses.A_BOLD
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
        else:
            items = []

        draw_footer(stdscr, h - 1, items, bg_attr=curses.A_REVERSE)


class _QuitException(Exception):
    pass
