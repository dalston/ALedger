#!/usr/bin/env python3
"""hl_curses_ui — shared curses utilities for hledger terminal interfaces.

Provides color constants, view/mode/sort enumerations, safe drawing helpers,
the LineEditor widget, and the AccountCompleter autocomplete dropdown.

Usage as library:
    from hl.hl_curses_ui import (
        init_colors, safe_addstr, truncate, LineEditor, AccountCompleter,
        COLOR_GREEN, VIEW_TRANSACTIONS, MODE_NORMAL, SORT_DATE_ASC,
    )

Usage from CLI:
    python -m hl.hl_curses_ui --help
    python -m hl.hl_curses_ui --demo
    python -m hl.hl_curses_ui --check
"""

from __future__ import annotations

import os
os.environ.setdefault('ESCDELAY', '25')

import argparse
import curses
import logging
import subprocess
import sys
import textwrap
from decimal import Decimal
from typing import Optional

from hl.hl_themes import (
    apply_shared_theme,
    CP_SH_STATUS_BAR, CP_SH_TREE_BRANCH, CP_SH_CURSOR,
    CP_SH_POPUP, CP_SH_POPUP_SEL, CP_SH_POPUP_BORDER, CP_SH_DIM,
)

__all__ = [
    # Color constants
    "COLOR_NORMAL",
    "COLOR_GREEN",
    "COLOR_RED",
    "COLOR_YELLOW",
    "COLOR_CYAN",
    "COLOR_BLUE",
    "COLOR_MAGENTA",
    "COLOR_DIM",
    "COLOR_STATUS_BAR",
    "COLOR_TREE_BRANCH",
    "COLOR_CURSOR",
    "COLOR_POPUP",
    "COLOR_POPUP_SEL",
    "COLOR_POPUP_BORDER",
    # View constants
    "VIEW_STARTUP",
    "VIEW_TRANSACTIONS",
    "VIEW_TREE",
    "VIEW_TREE_TRANSACTIONS",
    "VIEW_AI",
    # Mode constants
    "MODE_NORMAL",
    "MODE_SEARCH",
    "MODE_CATEGORY",
    "MODE_CONFIRM",
    "MODE_HELP",
    "MODE_UNDO_HISTORY",
    "MODE_COMMAND_PALETTE",
    "MODE_RENAME",
    "MODE_SPLIT",
    "MODE_TAG",
    # Sort constants
    "SORT_DATE_ASC",
    "SORT_DATE_DESC",
    "SORT_AMOUNT_ASC",
    "SORT_AMOUNT_DESC",
    "SORT_CATEGORY",
    "SORT_DESCRIPTION",
    "SORT_LABELS",
    "SORT_CYCLE",
    # Panel mode constants
    "PANEL_HIDDEN",
    "PANEL_STATS",
    "PANEL_SETTINGS",
    "PANEL_CYCLE",
    # Sentinel values
    "AI_CATEGORY_SENTINEL",
    "AI_THINKING_SENTINEL",
    "NEW_CATEGORY_SENTINEL",
    # Functions
    "init_colors",
    "check_term_size",
    "draw_size_warning",
    "MIN_ROWS",
    "MIN_COLS",
    "copy_to_clipboard",
    "export_transactions_csv",
    "safe_addstr",
    "truncate",
    "truncate_start",
    "format_amount",
    "enable_mouse",
    # Shared chrome
    "draw_status_bar",
    "draw_footer",
    "draw_help_overlay",
    "help_lines_to_sections",
    # Classes
    "LineEditor",
    "AccountCompleter",
]

logger = logging.getLogger(__name__)

# ── Color pair indices ───────────────────────────────────────────────────

COLOR_NORMAL = 0
COLOR_GREEN = 1
COLOR_RED = 2
COLOR_YELLOW = 3
COLOR_CYAN = 4
COLOR_BLUE = 5
COLOR_MAGENTA = 6
COLOR_DIM = 7
COLOR_STATUS_BAR = CP_SH_STATUS_BAR
COLOR_TREE_BRANCH = CP_SH_TREE_BRANCH
COLOR_CURSOR = CP_SH_CURSOR
COLOR_POPUP = CP_SH_POPUP
COLOR_POPUP_SEL = CP_SH_POPUP_SEL
COLOR_POPUP_BORDER = CP_SH_POPUP_BORDER

# ── View identifiers ────────────────────────────────────────────────────

VIEW_STARTUP = "startup"
VIEW_TRANSACTIONS = "transactions"
VIEW_TREE = "tree"
VIEW_TREE_TRANSACTIONS = "tree_transactions"
VIEW_AI = "ai"

# ── Mode identifiers ────────────────────────────────────────────────────

MODE_NORMAL = "normal"
MODE_SEARCH = "search"
MODE_CATEGORY = "category"
MODE_CONFIRM = "confirm"
MODE_HELP = "help"
MODE_UNDO_HISTORY = "undo_history"
MODE_COMMAND_PALETTE = "command_palette"
MODE_RENAME = "rename"
MODE_SPLIT = "split"
MODE_TAG = "tag"

# ── Sort identifiers ────────────────────────────────────────────────────

SORT_DATE_ASC = "date_asc"
SORT_DATE_DESC = "date_desc"
SORT_AMOUNT_ASC = "amount_asc"
SORT_AMOUNT_DESC = "amount_desc"
SORT_CATEGORY = "category"
SORT_DESCRIPTION = "description"

SORT_LABELS = {
    SORT_DATE_ASC: "Date \u2191",
    SORT_DATE_DESC: "Date \u2193",
    SORT_AMOUNT_ASC: "Amount \u2191",
    SORT_AMOUNT_DESC: "Amount \u2193",
    SORT_CATEGORY: "Category",
    SORT_DESCRIPTION: "Description",
}

SORT_CYCLE = [
    SORT_DATE_ASC, SORT_DATE_DESC, SORT_AMOUNT_DESC,
    SORT_AMOUNT_ASC, SORT_CATEGORY, SORT_DESCRIPTION,
]

# ── Panel mode identifiers ───────────────────────────────────────────────

PANEL_HIDDEN = "hidden"
PANEL_STATS = "stats"
PANEL_SETTINGS = "settings"

PANEL_CYCLE = [PANEL_HIDDEN, PANEL_STATS, PANEL_SETTINGS]

# ── Sentinel values ──────────────────────────────────────────────────────

AI_CATEGORY_SENTINEL = "\u2728 AI suggestion"
AI_THINKING_SENTINEL = "\u231b Thinking..."
NEW_CATEGORY_SENTINEL = "+ Add new category..."

_ZERO = Decimal("0")


# ── Color initialization ────────────────────────────────────────────────

def init_colors() -> None:
    """Initialize curses color pairs.  Safe to call multiple times.

    Basic color pairs (1-7) are set directly.  Semantic pairs (status bar,
    cursor, popup, etc.) are initialized via the shared theme system so
    they stay consistent across all TUI interfaces.
    """
    curses.use_default_colors()
    # Basic color pairs — same across all themes
    curses.init_pair(COLOR_GREEN, curses.COLOR_GREEN, -1)
    curses.init_pair(COLOR_RED, curses.COLOR_RED, -1)
    curses.init_pair(COLOR_YELLOW, curses.COLOR_YELLOW, -1)
    curses.init_pair(COLOR_CYAN, curses.COLOR_CYAN, -1)
    curses.init_pair(COLOR_BLUE, curses.COLOR_BLUE, -1)
    curses.init_pair(COLOR_MAGENTA, curses.COLOR_MAGENTA, -1)
    curses.init_pair(COLOR_DIM, curses.COLOR_WHITE, -1)
    # Semantic pairs — driven by the active theme
    apply_shared_theme()
    # Override popup pairs with 256-color variants when available
    try:
        if curses.COLORS >= 256:
            curses.init_pair(COLOR_POPUP, curses.COLOR_WHITE, 238)
            curses.init_pair(COLOR_POPUP_SEL, curses.COLOR_BLACK, curses.COLOR_CYAN)
            curses.init_pair(COLOR_POPUP_BORDER, 248, 238)
    except (curses.error, ValueError):
        pass


# ── Terminal size guard ──────────────────────────────────────────────────

MIN_ROWS = 10
MIN_COLS = 40


def check_term_size(
    stdscr,
    min_rows: int = MIN_ROWS,
    min_cols: int = MIN_COLS,
) -> bool:
    """Return True if the terminal meets minimum dimensions."""
    h, w = stdscr.getmaxyx()
    return h >= min_rows and w >= min_cols


def draw_size_warning(
    stdscr,
    min_rows: int = MIN_ROWS,
    min_cols: int = MIN_COLS,
) -> None:
    """Show a centered 'terminal too small' message.

    Clears the screen and displays the current and required dimensions.
    Safe to call even when the terminal is extremely small.
    """
    h, w = stdscr.getmaxyx()
    stdscr.erase()
    msg1 = "Terminal too small"
    msg2 = f"Current: {w}x{h}"
    msg3 = f"Minimum: {min_cols}x{min_rows}"
    msg4 = "Resize your terminal to continue"
    for i, msg in enumerate((msg1, msg2, msg3, "", msg4)):
        row = max(0, h // 2 - 2 + i)
        col = max(0, (w - len(msg)) // 2)
        if row < h:
            try:
                stdscr.addnstr(row, col, msg, max(0, w - col))
            except curses.error:
                pass
    stdscr.refresh()


# ── Clipboard ─────────────────────────────────────────────────────────

def copy_to_clipboard(text: str) -> bool:
    """Copy *text* to the system clipboard.

    Tries xclip, xsel, pbcopy, and wl-copy in order.
    Returns ``True`` on success, ``False`` if no clipboard tool is available.
    """
    for cmd in (
        ['xclip', '-selection', 'clipboard'],
        ['xsel', '--clipboard', '--input'],
        ['pbcopy'],
        ['wl-copy'],
    ):
        try:
            proc = subprocess.Popen(
                cmd, stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            proc.communicate(text.encode('utf-8'), timeout=2)
            if proc.returncode == 0:
                return True
        except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
            continue
    return False


# ── Export ─────────────────────────────────────────────────────────────

def export_transactions_csv(transactions, label: str = 'export') -> str:
    """Export a list of transactions to a timestamped CSV file in ``reports/``.

    Each posting becomes one row with columns: date, description, account,
    amount.  Returns the output file path.
    """
    import csv
    from datetime import datetime
    from pathlib import Path

    reports_dir = Path('reports')
    reports_dir.mkdir(exist_ok=True)
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
    outpath = reports_dir / f'{label}-{stamp}.csv'
    with open(outpath, 'w', newline='') as fh:
        writer = csv.writer(fh)
        writer.writerow(['date', 'description', 'account', 'amount'])
        for txn in transactions:
            for p in txn.postings:
                writer.writerow([txn.date, txn.description, p.account,
                                 p.amount])
    return str(outpath)


# ── Drawing helpers ──────────────────────────────────────────────────────

def safe_addstr(
    stdscr, y: int, x: int, text: str,
    attr: int = curses.A_NORMAL, max_w: int | None = None,
) -> None:
    """Write *text* to the screen, clipping to available width.

    Silently ignores writes outside the screen boundaries.
    """
    h, w = stdscr.getmaxyx()
    if y < 0 or y >= h or x >= w:
        return
    if max_w is None:
        max_w = w
    avail = min(max_w, w) - x
    if avail <= 0:
        return
    try:
        stdscr.addnstr(y, x, text, avail, attr)
    except curses.error:
        pass


def truncate(s: str, maxlen: int) -> str:
    """Truncate *s* to *maxlen* characters, adding ``..`` if shortened."""
    if len(s) <= maxlen:
        return s
    if maxlen <= 3:
        return s[:maxlen]
    return s[: maxlen - 2] + ".."


def truncate_start(s: str, maxlen: int) -> str:
    """Truncate *s* from the left, prefixing with ``..`` if shortened."""
    if len(s) <= maxlen:
        return s
    if maxlen <= 3:
        return s[-maxlen:]
    return ".." + s[-(maxlen - 2):]


def format_amount(amt: Decimal) -> str:
    """Format a :class:`~decimal.Decimal` amount as a USD string."""
    if amt == _ZERO:
        return "$0.00"
    return f"${amt:,.2f}"


# ── Mouse support ────────────────────────────────────────────────────────

def enable_mouse() -> None:
    """Enable mouse events for the current curses session.

    Uses ALL_MOUSE_EVENTS only (not REPORT_MOUSE_POSITION) so that
    native terminal text selection and copy/paste remain functional.
    """
    try:
        curses.mousemask(curses.ALL_MOUSE_EVENTS)
    except (AttributeError, curses.error):
        pass


# ── LineEditor ───────────────────────────────────────────────────────────

class LineEditor:
    """A single-line text editor with emacs key bindings."""

    def __init__(self, initial: str = ""):
        self.text = initial
        self.cursor = len(initial)
        self.kill_ring = ""

    @property
    def before_cursor(self) -> str:
        return self.text[: self.cursor]

    @property
    def after_cursor(self) -> str:
        return self.text[self.cursor :]

    def handle_key(self, key: int) -> Optional[str]:
        """Handle a keypress.  Returns ``'submit'`` / ``'cancel'`` / ``None``."""
        if key == ord("\n") or key == curses.KEY_ENTER:
            return "submit"
        if key == 27:
            return "cancel"

        # C-a: beginning of line
        if key == 1:
            self.cursor = 0
        # C-e: end of line
        elif key == 5:
            self.cursor = len(self.text)
        # C-f / RIGHT: forward char
        elif key == 6 or key == curses.KEY_RIGHT:
            if self.cursor < len(self.text):
                self.cursor += 1
        # C-b / LEFT: backward char
        elif key == 2 or key == curses.KEY_LEFT:
            if self.cursor > 0:
                self.cursor -= 1
        # C-d / DEL: delete char at cursor
        elif key == 4:
            if self.cursor < len(self.text):
                self.text = self.text[: self.cursor] + self.text[self.cursor + 1 :]
        # C-k: kill to end of line
        elif key == 11:
            self.kill_ring = self.text[self.cursor :]
            self.text = self.text[: self.cursor]
        # C-u: kill to beginning of line
        elif key == 21:
            self.kill_ring = self.text[: self.cursor]
            self.text = self.text[self.cursor :]
            self.cursor = 0
        # C-y: yank
        elif key == 25:
            self.text = self.text[: self.cursor] + self.kill_ring + self.text[self.cursor :]
            self.cursor += len(self.kill_ring)
        # C-w: kill word backward
        elif key == 23:
            if self.cursor > 0:
                i = self.cursor - 1
                while i > 0 and self.text[i - 1] == " ":
                    i -= 1
                while i > 0 and self.text[i - 1] != " ":
                    i -= 1
                self.kill_ring = self.text[i : self.cursor]
                self.text = self.text[:i] + self.text[self.cursor :]
                self.cursor = i
        # BACKSPACE
        elif key == curses.KEY_BACKSPACE or key == 127 or key == 263:
            if self.cursor > 0:
                self.text = self.text[: self.cursor - 1] + self.text[self.cursor :]
                self.cursor -= 1
        # HOME
        elif key == curses.KEY_HOME:
            self.cursor = 0
        # END
        elif key == curses.KEY_END:
            self.cursor = len(self.text)
        # Printable character
        elif 32 <= key <= 126:
            self.text = self.text[: self.cursor] + chr(key) + self.text[self.cursor :]
            self.cursor += 1

        return None

    def forward_word(self) -> None:
        i = self.cursor
        while i < len(self.text) and self.text[i] == " ":
            i += 1
        while i < len(self.text) and self.text[i] != " ":
            i += 1
        self.cursor = i

    def backward_word(self) -> None:
        i = self.cursor
        while i > 0 and self.text[i - 1] == " ":
            i -= 1
        while i > 0 and self.text[i - 1] != " ":
            i -= 1
        self.cursor = i


# ── AccountCompleter ─────────────────────────────────────────────────────

class AccountCompleter:
    """Autocomplete dropdown for account/category selection."""

    def __init__(self, accounts: list, prefix: str = ""):
        self.all_accounts = accounts
        self.prefix = prefix
        self.input_text = ""
        self.matches: list[str] = []
        self.selected = 0
        self.visible = False
        self.max_visible = 12
        self.show_new = False
        self.ai_suggestion: str | None = None
        self.ai_thinking = False

    def update(self, text: str) -> None:
        self.input_text = text
        if not text:
            self.matches = self.all_accounts[: self.max_visible * 2]
            self.show_new = False
        else:
            lower = text.lower()
            exact = [a for a in self.all_accounts if lower in a.lower()]
            parts = lower.replace(":", " ").split()
            fuzzy = [
                a for a in self.all_accounts
                if all(p in a.lower() for p in parts) and a not in exact
            ]
            self.matches = (exact + fuzzy)[: self.max_visible * 2]
            self.show_new = text.strip() not in self.all_accounts and ":" in text.strip()
        if self.show_new:
            self.matches = [NEW_CATEGORY_SENTINEL] + self.matches
        if self.ai_thinking:
            self.matches = [AI_THINKING_SENTINEL] + self.matches
        elif self.ai_suggestion:
            self.matches = [AI_CATEGORY_SENTINEL + ": " + self.ai_suggestion] + self.matches
        self.selected = min(self.selected, max(0, len(self.matches) - 1))

    def move_up(self) -> None:
        if self.matches:
            self.selected = max(0, self.selected - 1)

    def move_down(self) -> None:
        if self.matches:
            self.selected = min(len(self.matches) - 1, self.selected + 1)

    def get_selection(self) -> str:
        if self.matches:
            sel = self.matches[self.selected]
            if sel == NEW_CATEGORY_SENTINEL:
                raw = self.input_text.strip()
                if self.prefix and raw and not raw.startswith(self.prefix):
                    return self.prefix + ":" + raw
                return raw
            if sel == AI_THINKING_SENTINEL:
                return ""
            if sel.startswith(AI_CATEGORY_SENTINEL + ": "):
                return sel[len(AI_CATEGORY_SENTINEL) + 2 :]
            return sel
        raw = self.input_text.strip()
        if self.prefix and raw and not raw.startswith(self.prefix):
            return self.prefix + ":" + raw
        return raw

    def draw(self, stdscr, y: int, x: int, width: int, max_h: int) -> None:
        if not self.visible:
            return
        visible = self.matches[: min(self.max_visible, max_h - 2)]
        n_items = len(visible)
        if n_items == 0:
            return
        border_attr = curses.color_pair(COLOR_POPUP_BORDER)
        bx = max(0, x - 1)
        bw = width + 2
        top_row = y - 1
        bot_row = y + n_items
        if 0 <= top_row < max_h:
            top_line = "\u250c" + "\u2500" * (bw - 2) + "\u2510"
            try:
                stdscr.addstr(
                    top_row, bx,
                    top_line[: max(0, stdscr.getmaxyx()[1] - bx)],
                    border_attr,
                )
            except curses.error:
                pass
        if bot_row < max_h:
            bot_line = "\u2514" + "\u2500" * (bw - 2) + "\u2518"
            try:
                stdscr.addstr(
                    bot_row, bx,
                    bot_line[: max(0, stdscr.getmaxyx()[1] - bx)],
                    border_attr,
                )
            except curses.error:
                pass
        for i, acct in enumerate(visible):
            row = y + i
            if row >= max_h:
                break
            is_sel = i == self.selected
            is_special = (
                acct == NEW_CATEGORY_SENTINEL
                or acct == AI_THINKING_SENTINEL
                or acct.startswith(AI_CATEGORY_SENTINEL)
            )
            if is_special:
                attr = curses.color_pair(COLOR_POPUP_SEL if is_sel else COLOR_POPUP) | curses.A_BOLD
            else:
                attr = curses.color_pair(COLOR_POPUP_SEL if is_sel else COLOR_POPUP)
            label = acct[: width - 2]
            try:
                if bx >= 0:
                    stdscr.addstr(row, bx, "\u2502", border_attr)
                stdscr.addstr(row, x, " " + label.ljust(width - 1), attr)
                rbx = x + width
                if rbx < stdscr.getmaxyx()[1]:
                    stdscr.addstr(row, rbx, "\u2502", border_attr)
            except curses.error:
                pass


# ── Shared chrome ────────────────────────────────────────────────────────


def draw_status_bar(
    stdscr, y: int, left: str = "", right: str = "",
    pair: int = COLOR_STATUS_BAR,
) -> None:
    """Draw a full-width status bar at row *y* with left/right text."""
    h, w = stdscr.getmaxyx()
    if y < 0 or y >= h:
        return
    pad = max(0, w - len(left) - len(right) - 2)
    bar = " " + left + " " * pad + right + " "
    safe_addstr(
        stdscr, y, 0, bar[:w],
        curses.color_pair(pair) | curses.A_BOLD,
    )


def draw_footer(
    stdscr, y: int, items: list[tuple[str, str]],
    key_attr: int = curses.A_BOLD,
    desc_attr: int = curses.A_DIM,
    bg_attr: int | None = None,
) -> None:
    """Draw a keybinding footer at row *y*.

    *items* is a list of ``(key, description)`` pairs,
    e.g. ``[("q", "Quit"), ("?", "Help")]``.

    If *bg_attr* is given the entire row is filled with that attribute
    first and *key_attr* / *desc_attr* are OR-ed onto it.
    """
    h, w = stdscr.getmaxyx()
    if y < 0 or y >= h:
        return
    if bg_attr is not None:
        safe_addstr(stdscr, y, 0, ' ' * w, bg_attr)
        key_attr = bg_attr | key_attr
        desc_attr = bg_attr | desc_attr
    col = 1
    for key, desc in items:
        text = f" {key}"
        if col + len(text) + len(desc) + 2 > w:
            break
        safe_addstr(stdscr, y, col, text, key_attr)
        col += len(text)
        sep = f" {desc}  "
        safe_addstr(stdscr, y, col, sep, desc_attr)
        col += len(sep)


def help_lines_to_sections(
    lines: list[tuple[str, str | None]],
) -> list[tuple[str, list[tuple[str, str]]]]:
    """Convert flat help-line tuples to headed sections.

    Accepts the two formats used throughout the project:

    * **Mixin style** – heading ``('Navigation', '')``, blank ``('', '')``,
      binding ``('  j/k', 'Move')``
    * **Calendar style** – heading ``('Navigation', None)``, blank
      ``('', None)``, binding ``('j/k', 'Move')``

    Returns ``[(heading, [(key, desc), ...]), ...]`` suitable for
    :func:`draw_help_overlay`.
    """
    sections: list[tuple[str, list[tuple[str, str]]]] = []
    current_heading = ""
    current_bindings: list[tuple[str, str]] = []
    for left, right in lines:
        is_blank = (not left and (right is None or right == ""))
        is_heading = (bool(left) and (right is None or right == "")
                      and not left.startswith(" "))
        if is_heading:
            if current_heading or current_bindings:
                sections.append((current_heading, current_bindings))
            current_heading = left.strip()
            current_bindings = []
        elif is_blank:
            continue
        else:
            current_bindings.append((left.strip(), right or ""))
    if current_heading or current_bindings:
        sections.append((current_heading, current_bindings))
    return sections


def draw_help_overlay(
    stdscr, title: str,
    sections: list[tuple[str, list[tuple[str, str]]]],
    pair_bg: int = COLOR_POPUP,
    pair_border: int = COLOR_POPUP_BORDER,
) -> None:
    """Draw a centered help overlay with sections of keybindings.

    *sections* is a list of ``(heading, [(key, description), ...])``
    groups.
    """
    lines: list[tuple[str, ...]] = []
    for heading, bindings in sections:
        lines.append(("heading", heading))
        for key, desc in bindings:
            lines.append(("binding", key, desc))
        lines.append(("blank",))

    h, w = stdscr.getmaxyx()
    box_h = min(len(lines) + 4, h - 4)
    box_w = min(60, w - 4)
    top = max(0, (h - box_h) // 2)
    left = max(0, (w - box_w) // 2)

    attr_border = curses.color_pair(pair_border)
    attr_bg = curses.color_pair(pair_bg)
    for row in range(top, top + box_h):
        safe_addstr(stdscr, row, left, " " * box_w, attr_bg)
    safe_addstr(
        stdscr, top, left + 2, f" {title} ",
        attr_border | curses.A_BOLD,
    )
    row = top + 2
    for line in lines:
        if row >= top + box_h - 1:
            break
        if line[0] == "heading":
            safe_addstr(
                stdscr, row, left + 2, line[1],
                attr_bg | curses.A_BOLD,
            )
        elif line[0] == "binding":
            safe_addstr(
                stdscr, row, left + 3, line[1].ljust(12),
                attr_bg | curses.A_BOLD,
            )
            safe_addstr(
                stdscr, row, left + 16, line[2], attr_bg,
            )
        row += 1


# ── CLI ──────────────────────────────────────────────────────────────────

def _build_parser() -> argparse.ArgumentParser:
    return argparse.ArgumentParser(
        prog="hl_curses_ui",
        description="Shared curses UI components for hledger tools.",
        epilog=textwrap.dedent("""\
            examples:
              hl_curses_ui --check     Verify terminal supports required colors
              hl_curses_ui --demo      Launch interactive widget demo
              hl_curses_ui --list      List all exported constants
        """),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )


def _add_arguments(parser: argparse.ArgumentParser) -> None:
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--check", action="store_true",
        help="check terminal color support and exit",
    )
    group.add_argument(
        "--demo", action="store_true",
        help="launch an interactive demo of the LineEditor widget",
    )
    group.add_argument(
        "--list", action="store_true",
        help="list all exported constants and their values",
    )
    parser.add_argument(
        "--verbose", "-v", action="store_true",
        help="show detailed output",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="read-only mode (default behavior for this module)",
    )


def _run_check(stdscr) -> list[str]:
    """Check terminal capabilities.  Returns a list of report lines."""
    lines = []
    lines.append(f"  Terminal:  {curses.longname()}")
    lines.append(f"  Colors:   {curses.COLORS}")
    lines.append(f"  Pairs:    {curses.COLOR_PAIRS}")
    h, w = stdscr.getmaxyx()
    lines.append(f"  Size:     {w}x{h}")
    lines.append(f"  256-color: {'yes' if curses.COLORS >= 256 else 'no'}")
    try:
        init_colors()
        lines.append("  Color init: OK")
    except (curses.error, ValueError, RuntimeError) as exc:
        lines.append(f"  Color init: FAILED ({exc})")
    return lines


def _run_demo(stdscr) -> None:
    """Interactive demo: type text, press Enter to submit, Esc to quit."""
    init_colors()
    curses.curs_set(1)
    editor = LineEditor()
    stdscr.clear()
    h, w = stdscr.getmaxyx()
    safe_addstr(stdscr, 0, 0, "hl_curses_ui demo — LineEditor", curses.A_BOLD)
    safe_addstr(stdscr, 1, 0, "Type text, Enter to submit, Esc to quit", curses.A_DIM)
    safe_addstr(stdscr, 2, 0, "\u2500" * min(60, w - 1))
    prompt_y = 4
    while True:
        safe_addstr(stdscr, prompt_y, 0, "> " + editor.text.ljust(w - 3))
        stdscr.move(prompt_y, 2 + editor.cursor)
        stdscr.refresh()
        key = stdscr.getch()
        result = editor.handle_key(key)
        if result == "cancel":
            break
        if result == "submit":
            safe_addstr(stdscr, prompt_y + 2, 0, f"  Submitted: {editor.text!r}".ljust(w - 1))
            editor = LineEditor()


def main(argv: list = None) -> int:
    parser = _build_parser()
    _add_arguments(parser)
    args = parser.parse_args(argv)

    level = logging.DEBUG if args.verbose else logging.WARNING
    logging.basicConfig(
        level=level, format="%(levelname)s: %(message)s", stream=sys.stderr
    )

    if args.list:
        print("\nhl_curses_ui — exported constants\n")
        sections = [
            ("Colors", [
                ("COLOR_NORMAL", COLOR_NORMAL), ("COLOR_GREEN", COLOR_GREEN),
                ("COLOR_RED", COLOR_RED), ("COLOR_YELLOW", COLOR_YELLOW),
                ("COLOR_CYAN", COLOR_CYAN), ("COLOR_BLUE", COLOR_BLUE),
                ("COLOR_MAGENTA", COLOR_MAGENTA), ("COLOR_DIM", COLOR_DIM),
                ("COLOR_STATUS_BAR", COLOR_STATUS_BAR),
                ("COLOR_TREE_BRANCH", COLOR_TREE_BRANCH),
                ("COLOR_CURSOR", COLOR_CURSOR), ("COLOR_POPUP", COLOR_POPUP),
                ("COLOR_POPUP_SEL", COLOR_POPUP_SEL),
                ("COLOR_POPUP_BORDER", COLOR_POPUP_BORDER),
            ]),
            ("Views", [
                ("VIEW_STARTUP", VIEW_STARTUP),
                ("VIEW_TRANSACTIONS", VIEW_TRANSACTIONS),
                ("VIEW_TREE", VIEW_TREE),
                ("VIEW_TREE_TRANSACTIONS", VIEW_TREE_TRANSACTIONS),
                ("VIEW_AI", VIEW_AI),
            ]),
            ("Modes", [
                ("MODE_NORMAL", MODE_NORMAL), ("MODE_SEARCH", MODE_SEARCH),
                ("MODE_CATEGORY", MODE_CATEGORY), ("MODE_CONFIRM", MODE_CONFIRM),
                ("MODE_HELP", MODE_HELP),
                ("MODE_UNDO_HISTORY", MODE_UNDO_HISTORY),
                ("MODE_COMMAND_PALETTE", MODE_COMMAND_PALETTE),
                ("MODE_RENAME", MODE_RENAME),
            ]),
            ("Sort", [
                ("SORT_DATE_ASC", SORT_DATE_ASC),
                ("SORT_DATE_DESC", SORT_DATE_DESC),
                ("SORT_AMOUNT_ASC", SORT_AMOUNT_ASC),
                ("SORT_AMOUNT_DESC", SORT_AMOUNT_DESC),
                ("SORT_CATEGORY", SORT_CATEGORY),
                ("SORT_DESCRIPTION", SORT_DESCRIPTION),
            ]),
        ]
        for section_name, items in sections:
            print(f"  {section_name}:")
            for name, val in items:
                print(f"    {name:<24} = {val!r}")
            print()
        return 0

    if args.check:
        print("\nhl_curses_ui — terminal check\n")
        lines = curses.wrapper(_run_check)
        for line in lines:
            print(line)
        print()
        return 0

    if args.demo:
        curses.wrapper(_run_demo)
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
