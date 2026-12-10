"""hl_calendar — searchable calendar TUI for hledger transactions.

Browse transactions in day/week/month/quarter/year views with
color-coded categories, search bar, and a slide-in legend panel.

Usage as library:
    from hl.hl_calendar import main

Usage from CLI:
    python -m hl.hl_calendar -f main.journal
    hl calendar
    hl cal
"""

from __future__ import annotations

import argparse
import calendar
import curses
import logging
import os
import re
import sys
import textwrap
from collections import Counter, defaultdict
from datetime import date, timedelta
from decimal import Decimal
from enum import IntEnum
from typing import Optional

from hl.hl_curses_ui import (
    LineEditor, init_colors, enable_mouse,
    check_term_size, draw_size_warning,
    copy_to_clipboard, export_transactions_csv,
    draw_help_overlay, help_lines_to_sections,
    COLOR_STATUS_BAR, COLOR_DIM, COLOR_RED, COLOR_GREEN,
    COLOR_CYAN, COLOR_POPUP, COLOR_POPUP_BORDER,
)

__all__ = [
    "TimeScale",
    "SCALE_ORDER",
    "CategoryColorMap",
    "CalendarState",
    "group_transactions_by_date",
    "dates_in_month",
    "week_bounds",
    "quarter_bounds",
    "main",
]

logger = logging.getLogger(__name__)

_ZERO = Decimal("0")


# ── Time scale ───────────────────────────────────────────────────────────

class TimeScale(IntEnum):
    DAY = 0
    WEEK = 1
    MONTH = 2
    QUARTER = 3
    YEAR = 4


SCALE_ORDER: list[TimeScale] = list(TimeScale)
SCALE_LABELS: dict[TimeScale, str] = {
    TimeScale.DAY: "Day",
    TimeScale.WEEK: "Week",
    TimeScale.MONTH: "Month",
    TimeScale.QUARTER: "Quarter",
    TimeScale.YEAR: "Year",
}


# ── Date helpers ─────────────────────────────────────────────────────────

def _parse_date(s: str) -> date:
    """Parse YYYY-MM-DD string to date."""
    y, m, d = s.split("-")
    return date(int(y), int(m), int(d))


def dates_in_month(year: int, month: int) -> list[date]:
    """Return all dates in a given month."""
    _, ndays = calendar.monthrange(year, month)
    return [date(year, month, d) for d in range(1, ndays + 1)]


def week_bounds(d: date) -> tuple[date, date]:
    """Return (Monday, Sunday) of the week containing *d*."""
    mon = d - timedelta(days=d.weekday())
    sun = mon + timedelta(days=6)
    return mon, sun


def quarter_of(d: date) -> int:
    """Return 1-based quarter number."""
    return (d.month - 1) // 3 + 1


def quarter_bounds(year: int, quarter: int) -> tuple[date, date]:
    """Return (first_day, last_day) of a quarter."""
    start_month = (quarter - 1) * 3 + 1
    end_month = start_month + 2
    _, end_day = calendar.monthrange(year, end_month)
    return date(year, start_month, 1), date(year, end_month, end_day)


def group_transactions_by_date(txns: list) -> dict[str, list]:
    """Group transactions by date string -> list of Transaction."""
    by_date: dict[str, list] = defaultdict(list)
    for t in txns:
        by_date[t.date].append(t)
    return dict(by_date)


# ── Category color mapping ───────────────────────────────────────────────

_CATEGORY_COLORS = [
    curses.COLOR_GREEN,
    curses.COLOR_CYAN,
    curses.COLOR_YELLOW,
    curses.COLOR_BLUE,
    curses.COLOR_MAGENTA,
    curses.COLOR_RED,
    curses.COLOR_WHITE,
]

_CAT_PAIR_START = 20


class CategoryColorMap:
    """Assigns stable curses color-pair indices to top-level categories."""

    def __init__(self, txns: list | None = None):
        self._map: dict[str, int] = {}
        self._pair_next = _CAT_PAIR_START
        if txns:
            self.scan(txns)

    def scan(self, txns: list) -> None:
        seen: set[str] = set()
        for t in txns:
            cat = t.category
            if cat:
                key = self._bucket(cat)
                seen.add(key)
        for key in sorted(seen):
            if key not in self._map:
                self._assign(key)

    @staticmethod
    def _bucket(category: str) -> str:
        parts = category.split(":")
        if len(parts) >= 2:
            return ":".join(parts[:2])
        return parts[0]

    def _assign(self, key: str) -> None:
        idx = len(self._map) % len(_CATEGORY_COLORS)
        pair_id = self._pair_next
        self._pair_next += 1
        self._map[key] = pair_id
        self._fg_color = _CATEGORY_COLORS[idx]
        try:
            curses.init_pair(pair_id, _CATEGORY_COLORS[idx], -1)
        except (curses.error, ValueError):
            pass

    def pair_for(self, category: str) -> int:
        if not category:
            return 0
        key = self._bucket(category)
        return self._map.get(key, 0)

    def attr_for(self, category: str) -> int:
        pair = self.pair_for(category)
        if pair == 0:
            return curses.A_NORMAL
        return curses.color_pair(pair)

    def items(self) -> list[tuple[str, int]]:
        return sorted(self._map.items())

    def init_pairs(self) -> None:
        for key, pair_id in self._map.items():
            idx = list(self._map.keys()).index(key) % len(_CATEGORY_COLORS)
            try:
                curses.init_pair(pair_id, _CATEGORY_COLORS[idx], -1)
            except (curses.error, ValueError):
                pass


# ── Calendar state ───────────────────────────────────────────────────────

class CalendarState:
    """Holds all calendar view state — data, filters, navigation."""

    def __init__(self, txns: list, journal_file: str = ""):
        self.all_txns: list = txns
        self.filtered: list = txns
        self.journal_file: str = journal_file
        self.by_date: dict[str, list] = group_transactions_by_date(txns)

        self.scale: TimeScale = TimeScale.MONTH
        self.initial_scale: TimeScale = TimeScale.MONTH
        self.anchor: date = date.today()
        self.cursor_date: date = date.today()

        self.search_text: str = ""
        self.legend_visible: bool = False
        self.stats_visible: bool = False
        self.help_visible: bool = False
        self.list_mode: bool = False
        self.detail_scroll: int = 0
        self.day_cursor: int = 0
        self.list_cursor: int = 0
        self.list_scroll: int = 0

        self.color_map = CategoryColorMap(txns)

    def refilter(self, query: str = "") -> None:
        from hl.hl_filter import filter_transactions
        self.search_text = query
        if query:
            self.filtered = filter_transactions(self.all_txns, query=query)
        else:
            self.filtered = self.all_txns
        self.by_date = group_transactions_by_date(self.filtered)
        self.list_cursor = 0
        self.list_scroll = 0
        self.snap_cursor()

    def txns_for_date(self, d: date) -> list:
        return self.by_date.get(d.isoformat(), [])

    def txns_in_range(self, start: date, end: date) -> list:
        result = []
        cur = start
        while cur <= end:
            result.extend(self.txns_for_date(cur))
            cur += timedelta(days=1)
        return result

    def day_total(self, d: date) -> Decimal:
        total = _ZERO
        for t in self.txns_for_date(d):
            amt = t.numeric_amount
            if amt is not None:
                total += amt
        return total

    def range_total(self, start: date, end: date) -> Decimal:
        total = _ZERO
        for t in self.txns_in_range(start, end):
            amt = t.numeric_amount
            if amt is not None:
                total += amt
        return total

    def month_total(self, year: int, month: int) -> Decimal:
        start = date(year, month, 1)
        if month == 12:
            end = date(year, 12, 31)
        else:
            end = date(year, month + 1, 1) - timedelta(days=1)
        return self.range_total(start, end)

    def zoom_in(self) -> None:
        if self.scale > TimeScale.DAY:
            self.scale = TimeScale(self.scale - 1)
            self.day_cursor = 0
            self.detail_scroll = 0
            self.snap_cursor()

    def zoom_out(self) -> None:
        if self.scale < TimeScale.YEAR:
            self.scale = TimeScale(self.scale + 1)
            self.day_cursor = 0
            self.detail_scroll = 0
            self.snap_cursor()

    def navigate(self, delta: int) -> None:
        if self.scale == TimeScale.DAY:
            self.anchor += timedelta(days=delta)
        elif self.scale == TimeScale.WEEK:
            self.anchor += timedelta(weeks=delta)
        elif self.scale == TimeScale.MONTH:
            m = self.anchor.month + delta
            y = self.anchor.year
            while m < 1:
                m += 12
                y -= 1
            while m > 12:
                m -= 12
                y += 1
            day = min(self.anchor.day, calendar.monthrange(y, m)[1])
            self.anchor = date(y, m, day)
        elif self.scale == TimeScale.QUARTER:
            q = quarter_of(self.anchor)
            q += delta
            y = self.anchor.year
            while q < 1:
                q += 4
                y -= 1
            while q > 4:
                q -= 4
                y += 1
            s, _ = quarter_bounds(y, q)
            self.anchor = s
        elif self.scale == TimeScale.YEAR:
            self.anchor = self.anchor.replace(year=self.anchor.year + delta)
        self.cursor_date = self.anchor
        self.detail_scroll = 0
        self.day_cursor = 0
        self.snap_cursor()

    def move_cursor(self, delta_days: int) -> None:
        """Move cursor_date by delta_days, crossing period boundaries in month view."""
        new_date = self.cursor_date + timedelta(days=delta_days)
        if self.scale == TimeScale.MONTH:
            first = date(self.anchor.year, self.anchor.month, 1)
            _, ndays = calendar.monthrange(self.anchor.year, self.anchor.month)
            last = date(self.anchor.year, self.anchor.month, ndays)
            if new_date < first or new_date > last:
                self.anchor = new_date.replace(day=1)
                self.cursor_date = new_date
                self.day_cursor = 0
                return
        elif self.scale == TimeScale.WEEK:
            first, last = week_bounds(self.anchor)
        elif self.scale == TimeScale.QUARTER:
            first, last = quarter_bounds(self.anchor.year, quarter_of(self.anchor))
        elif self.scale == TimeScale.YEAR:
            first = date(self.anchor.year, 1, 1)
            last = date(self.anchor.year, 12, 31)
        else:
            self.cursor_date = new_date
            self.day_cursor = 0
            return
        new_date = max(first, min(last, new_date))
        direction = 1 if delta_days > 0 else -1
        if not self.txns_for_date(new_date):
            d = new_date
            while first <= d <= last:
                if self.txns_for_date(d):
                    new_date = d
                    break
                d += timedelta(days=direction)
            else:
                d = new_date
                while first <= d <= last:
                    if self.txns_for_date(d):
                        new_date = d
                        break
                    d -= timedelta(days=direction)
        if new_date != self.cursor_date:
            self.cursor_date = new_date
        self.day_cursor = 0

    def period_bounds(self) -> tuple[date, date]:
        """Return (start, end) dates of the current view period."""
        if self.scale == TimeScale.DAY:
            return self.anchor, self.anchor
        elif self.scale == TimeScale.WEEK:
            return week_bounds(self.anchor)
        elif self.scale == TimeScale.MONTH:
            first = date(self.anchor.year, self.anchor.month, 1)
            _, ndays = calendar.monthrange(self.anchor.year, self.anchor.month)
            return first, date(self.anchor.year, self.anchor.month, ndays)
        elif self.scale == TimeScale.QUARTER:
            return quarter_bounds(self.anchor.year, quarter_of(self.anchor))
        else:
            return date(self.anchor.year, 1, 1), date(self.anchor.year, 12, 31)

    def next_date_with_txns(self, direction: int = 1) -> date | None:
        """Find next/prev date with transactions from cursor_date."""
        start, end = self.period_bounds()
        d = self.cursor_date + timedelta(days=direction)
        while start <= d <= end:
            if self.txns_for_date(d):
                return d
            d += timedelta(days=direction)
        return None

    def snap_cursor(self) -> None:
        """Snap cursor_date to the nearest date with transactions in period."""
        if self.scale == TimeScale.DAY:
            return
        start, end = self.period_bounds()
        self.cursor_date = max(start, min(end, self.cursor_date))
        if self.txns_for_date(self.cursor_date):
            return
        fwd, bwd = self.cursor_date, self.cursor_date
        while True:
            fwd += timedelta(days=1)
            if start <= fwd <= end and self.txns_for_date(fwd):
                self.cursor_date = fwd
                return
            bwd -= timedelta(days=1)
            if start <= bwd <= end and self.txns_for_date(bwd):
                self.cursor_date = bwd
                return
            if fwd > end and bwd < start:
                self.cursor_date = max(start, min(end, self.cursor_date))
                return

    def build_list_rows(self) -> list[tuple[str, date | None, object | None]]:
        """Build flat list of ('header'|'txn', date|None, txn|None) rows."""
        start, end = self.period_bounds()
        rows: list[tuple[str, date | None, object | None]] = []
        d = start
        while d <= end:
            txns = self.txns_for_date(d)
            if txns:
                rows.append(("header", d, None))
                for t in txns:
                    rows.append(("txn", d, t))
            d += timedelta(days=1)
        return rows

    def title(self) -> str:
        if self.scale == TimeScale.DAY:
            return self.anchor.strftime("%A, %B %-d, %Y")
        elif self.scale == TimeScale.WEEK:
            mon, sun = week_bounds(self.anchor)
            return f"Week of {mon.strftime('%b %-d')} – {sun.strftime('%b %-d, %Y')}"
        elif self.scale == TimeScale.MONTH:
            return self.anchor.strftime("%B %Y")
        elif self.scale == TimeScale.QUARTER:
            q = quarter_of(self.anchor)
            return f"Q{q} {self.anchor.year}"
        else:
            return str(self.anchor.year)


# ── TUI rendering ───────────────────────────────────────────────────────

MODE_NORMAL = "normal"
MODE_SEARCH = "search"
MODE_DAY_DETAIL = "day_detail"
MODE_GOTO = "goto"

_MONTH_NAMES = {
    "jan": 1, "january": 1, "feb": 2, "february": 2,
    "mar": 3, "march": 3, "apr": 4, "april": 4,
    "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}


def parse_goto_input(text: str) -> tuple[date | None, TimeScale | None]:
    """Parse flexible date input, returning (target_date, scale) or (None, None).

    Supported formats:
      2026-03-15, 3/15/2026, 03/15/2026       → (date, DAY)
      March 2026, Mar 2026, 2026-03, 3/2026    → (1st of month, MONTH)
      Q1 2026, q2 2026                          → (1st of quarter, QUARTER)
      2026                                      → (Jan 1, YEAR)
    """
    text = text.strip()
    if not text:
        return None, None

    # ISO date: 2026-03-15
    m = re.match(r'^(\d{4})-(\d{1,2})-(\d{1,2})$', text)
    if m:
        try:
            return date(int(m[1]), int(m[2]), int(m[3])), TimeScale.DAY
        except ValueError:
            return None, None

    # US date: 3/15/2026 or 03/15/2026
    m = re.match(r'^(\d{1,2})/(\d{1,2})/(\d{4})$', text)
    if m:
        try:
            return date(int(m[3]), int(m[1]), int(m[2])), TimeScale.DAY
        except ValueError:
            return None, None

    # ISO month: 2026-03
    m = re.match(r'^(\d{4})-(\d{1,2})$', text)
    if m:
        try:
            return date(int(m[1]), int(m[2]), 1), TimeScale.MONTH
        except ValueError:
            return None, None

    # Month/year: 3/2026
    m = re.match(r'^(\d{1,2})/(\d{4})$', text)
    if m:
        try:
            return date(int(m[2]), int(m[1]), 1), TimeScale.MONTH
        except ValueError:
            return None, None

    # Quarter: Q1 2026, q2 2026
    m = re.match(r'^[qQ]([1-4])\s+(\d{4})$', text)
    if m:
        q = int(m[1])
        yr = int(m[2])
        month = (q - 1) * 3 + 1
        return date(yr, month, 1), TimeScale.QUARTER

    # Year only: 2026
    m = re.match(r'^(\d{4})$', text)
    if m:
        return date(int(m[1]), 1, 1), TimeScale.YEAR

    # Month name + year: March 2026, Mar 2026
    m = re.match(r'^([a-zA-Z]+)\s+(\d{4})$', text)
    if m:
        mn = _MONTH_NAMES.get(m[1].lower())
        if mn:
            return date(int(m[2]), mn, 1), TimeScale.MONTH

    # Month name + day + year: Mar 15 2026
    m = re.match(r'^([a-zA-Z]+)\s+(\d{1,2})\s+(\d{4})$', text)
    if m:
        mn = _MONTH_NAMES.get(m[1].lower())
        if mn:
            try:
                return date(int(m[3]), mn, int(m[2])), TimeScale.DAY
            except ValueError:
                return None, None

    return None, None

_WEEKDAY_HEADERS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
_MONTH_ABBRS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

_HELP_LINES = [
    ("Navigation", None),
    ("", None),
    ("h / ←", "Move cursor left"),
    ("l / →", "Move cursor right"),
    ("k / ↑", "Move cursor up / scroll"),
    ("j / ↓", "Move cursor down / scroll"),
    ("H / Shift+←", "Previous period"),
    ("L / Shift+→", "Next period"),
    ("K / Shift+↑", "Zoom out (day→week→…→year)"),
    ("J / Shift+↓", "Zoom in (year→…→week→day)"),
    ("Ctrl+H", "First day of previous month"),
    ("Ctrl+L", "First day of next month"),
    ("Ctrl+K", "Jump up (week / period)"),
    ("Ctrl+D", "Jump down (week / period)"),
    ("t", "Jump to today"),
    ("g", "Go to date (e.g. Mar 2026, Q1 2026)"),
    ("Enter", "Select day / open transaction"),
    ("Backspace", "Back (exit if at top level)"),
    ("Tab", "Next day with transactions"),
    ("Shift+Tab", "Previous day with transactions"),
    ("v", "Toggle list view"),
    ("", None),
    ("Search", None),
    ("", None),
    ("/", "Open search bar"),
    ("Esc", "Clear search / back"),
    ("#food", "Filter by category"),
    ("", None),
    ("Panels", None),
    ("", None),
    ("Ctrl+S", "Toggle statistics sidebar"),
    ("Ctrl+]", "Toggle legend panel"),
    ("?", "Toggle this help"),
    ("Ctrl+Y", "Copy transaction to clipboard"),
    ("Ctrl+E", "Export current view to CSV"),
    ("", None),
    ("Other", None),
    ("", None),
    ("PgUp/PgDn", "Navigate period"),
    ("q / ESC", "Back (exit at top level)"),
    ("Ctrl+C", "Quit"),
]


class CalendarUI:
    """Curses TUI for the calendar view."""

    def __init__(self, stdscr, state: CalendarState):
        self.stdscr = stdscr
        self.state = state
        self.mode: str = MODE_NORMAL
        self.running: bool = True
        self.exit_reason: str = "quit"

        init_colors()
        state.color_map.init_pairs()

        self.editor = LineEditor()
        self.goto_editor = LineEditor()
        self.goto_error: str = ""
        self.stdscr.timeout(100)
        curses.curs_set(0)
        self.stdscr.keypad(True)
        enable_mouse()

    def _reload_journal(self) -> None:
        """Re-read transactions after an entry/undo commit."""
        try:
            from hl.hl_journal import collect_all_transactions
            txns = collect_all_transactions(self.state.journal_file)
            self.state.all_txns = txns
            self.state.refilter(self.state.search_text)
        except Exception:
            pass

    def _open_entry_modal(self, batch: bool) -> None:
        try:
            from hl.hl_entry_tui import open_entry_modal, EntryStatus
        except ImportError:
            return
        result = open_entry_modal(
            self.stdscr,
            self.state.journal_file,
            self.state.all_txns,
            date_default=self.state.cursor_date,
            batch=batch,
        )
        if result.status in (EntryStatus.COMMITTED,
                             EntryStatus.COMMITTED_CONTINUE):
            self._reload_journal()
        self.stdscr.clear()
        curses.curs_set(0)

    def _undo_last_entry(self) -> None:
        try:
            from hl.hl_entry import undo_last_commit
        except ImportError:
            return
        try:
            res = undo_last_commit(self.state.journal_file)
        except Exception:
            res = {"ok": False}
        if res.get("ok"):
            self._reload_journal()

    def _go_back(self) -> None:
        """Layered back: close overlays > clear search > exit list > zoom out > exit."""
        if self.state.help_visible:
            self.state.help_visible = False
        elif self.state.search_text:
            self.state.refilter("")
            self.editor.text = ""
            self.editor.cursor = 0
        elif self.state.list_mode:
            self.state.list_mode = False
            self.state.list_cursor = 0
            self.state.list_scroll = 0
        elif self.state.scale < self.state.initial_scale:
            self.state.zoom_out()
        else:
            self.exit_reason = "back"
            self.running = False

    def run(self) -> None:
        while self.running:
            self._draw()
            self._handle_input()

    # ── Drawing ──────────────────────────────────────────────────────

    def _draw(self) -> None:
        self.stdscr.erase()
        h, w = self.stdscr.getmaxyx()
        if not check_term_size(self.stdscr):
            draw_size_warning(self.stdscr)
            return

        content_w = w - (32 if self.state.legend_visible else 0)
        from hl.hl_stats import SIDEBAR_WIDTH as _STATS_W
        stats_w = _STATS_W if self.state.stats_visible and content_w > 80 else 0
        content_w -= stats_w

        self._draw_status_bar(h, w)
        self._draw_search_bar(w)
        self._draw_title(content_w)

        body_y = 3
        body_h = h - 4
        scale = self.state.scale

        show_detail = (
            self.mode == MODE_NORMAL
            and not self.state.list_mode
            and scale in (TimeScale.WEEK, TimeScale.MONTH,
                          TimeScale.QUARTER, TimeScale.YEAR)
        )

        detail_side = False
        detail_below = False
        main_w = content_w
        main_h = body_h
        detail_x = 0
        detail_y = body_y
        detail_w = 0
        detail_h = 0

        if show_detail:
            if content_w >= 120:
                detail_w = max(40, content_w // 3)
                main_w = content_w - detail_w - 1
                detail_x = main_w + 1
                detail_h = body_h
                detail_side = True
            elif body_h >= 16:
                main_h = (body_h * 2) // 3
                detail_h = body_h - main_h - 1
                detail_y = body_y + main_h + 1
                detail_w = content_w
                detail_x = 0
                detail_below = True

        if self.mode == MODE_DAY_DETAIL:
            self._draw_day_detail(body_y, body_h, content_w)
        elif self.state.list_mode and scale != TimeScale.DAY:
            self._draw_list_view(body_y, body_h, content_w)
        elif scale == TimeScale.DAY:
            self._draw_day(body_y, body_h, content_w)
        elif scale == TimeScale.WEEK:
            self._draw_week(body_y, main_h, main_w)
        elif scale == TimeScale.MONTH:
            self._draw_month(body_y, main_h, main_w)
        elif scale == TimeScale.QUARTER:
            self._draw_quarter(body_y, main_h, main_w)
        else:
            self._draw_year(body_y, main_h, main_w)

        if detail_side:
            for row in range(body_y, body_y + body_h):
                _safe(self.stdscr, row, detail_x - 1, "│", curses.A_DIM)
            self._draw_detail_pane(detail_y, detail_h, detail_w, detail_x)
        elif detail_below:
            _safe(self.stdscr, detail_y - 1, 0,
                  "─" * min(content_w, w - 1), curses.A_DIM)
            self._draw_detail_pane(detail_y, detail_h, detail_w, detail_x)

        if stats_w:
            self._draw_stats_sidebar(h, w, content_w)

        if self.state.legend_visible:
            self._draw_legend(h, w)

        if self.state.help_visible:
            self._draw_help(h, w)

        self.stdscr.noutrefresh()
        curses.doupdate()

    def _draw_status_bar(self, h: int, w: int) -> None:
        bar = f" {SCALE_LABELS[self.state.scale]} view"
        if self.state.list_mode and self.state.scale != TimeScale.DAY:
            bar = f" {SCALE_LABELS[self.state.scale]} list"
        if self.mode == MODE_DAY_DETAIL:
            bar = f" Day detail: {self.state.cursor_date.strftime('%b %-d')}"
        count = len(self.state.filtered)
        total = len(self.state.all_txns)
        right = f"{count}/{total} txns "
        if self.state.search_text:
            right = f'"{self.state.search_text}" {right}'

        hints = " ←→↑↓:move  Tab:next txn  S-←→:period  S-↑↓:zoom  v:list  /:search  ?:help  q:back"
        if self.state.list_mode and self.state.scale != TimeScale.DAY:
            hints = " ↑↓:select  ←→:period  S-↑↓:zoom  v:calendar  Enter:detail  /:search  ?:help  q:back"
        if self.mode == MODE_DAY_DETAIL:
            hints = " ↑↓:select  Tab:next  Enter:open in hl cat  ESC/q/Bksp:back"

        mid = hints
        pad = w - len(bar) - len(right) - len(mid)
        if pad < 0:
            mid = ""
            pad = w - len(bar) - len(right)
        if pad < 0:
            pad = 0
        line = bar + mid + " " * pad + right
        attr = curses.color_pair(COLOR_STATUS_BAR)
        _safe(self.stdscr, h - 1, 0, line[:w].ljust(w), attr)

    def _draw_search_bar(self, w: int) -> None:
        y = 0
        if self.mode == MODE_SEARCH:
            prefix = "/"
            text = self.editor.text
            _safe(self.stdscr, y, 0, prefix, curses.A_BOLD)
            _safe(self.stdscr, y, 1, text)
            cursor_x = 1 + self.editor.cursor
            if cursor_x < w:
                try:
                    self.stdscr.move(y, cursor_x)
                    curses.curs_set(1)
                except curses.error:
                    pass
        elif self.mode == MODE_GOTO:
            prefix = "Go to: "
            text = self.goto_editor.text
            _safe(self.stdscr, y, 0, prefix, curses.A_BOLD)
            _safe(self.stdscr, y, len(prefix), text)
            if self.goto_error:
                err_x = len(prefix) + len(text) + 2
                _safe(self.stdscr, y, err_x, self.goto_error,
                      curses.color_pair(COLOR_DIM) | curses.A_DIM)
            cursor_x = len(prefix) + self.goto_editor.cursor
            if cursor_x < w:
                try:
                    self.stdscr.move(y, cursor_x)
                    curses.curs_set(1)
                except curses.error:
                    pass
        else:
            curses.curs_set(0)
            if self.state.search_text:
                _safe(self.stdscr, y, 0, "/", curses.A_BOLD)
                _safe(self.stdscr, y, 1, self.state.search_text)
            else:
                hint = "/ to search, g to go to date, ? for help"
                _safe(self.stdscr, y, 0, hint,
                      curses.color_pair(COLOR_DIM) | curses.A_DIM)

    def _draw_title(self, w: int) -> None:
        title = self.state.title()
        if self.mode == MODE_DAY_DETAIL:
            title = self.state.cursor_date.strftime("%A, %B %-d, %Y")
        if self.state.scale == TimeScale.MONTH and self.mode != MODE_DAY_DETAIL:
            mt = self.state.month_total(self.state.anchor.year,
                                        self.state.anchor.month)
            if mt != _ZERO:
                title += f"  (${mt:,.2f})"
        if self.state.scale == TimeScale.MONTH and self.mode != MODE_DAY_DETAIL:
            x = 1
        else:
            x = max(0, (w - len(title)) // 2)
        _safe(self.stdscr, 2, x, title, curses.A_BOLD)

    # ── Day view ─────────────────────────────────────────────────────

    def _draw_day(self, y: int, h: int, w: int) -> None:
        txns = self.state.txns_for_date(self.state.anchor)
        total = self.state.day_total(self.state.anchor)

        _safe(self.stdscr, y, 1,
              f"{'Description':<{w//2-10}}  {'Category':<20}  {'Amount':>10}",
              curses.A_DIM)
        if total != _ZERO:
            total_str = f"${total:,.2f}"
            _safe(self.stdscr, y, w // 2 - 10 + 25, f"{total_str:>10}",
                  curses.A_DIM)
        y += 1
        _safe(self.stdscr, y, 1, "─" * min(w - 2, 78), curses.A_DIM)
        y += 1

        scroll = self.state.detail_scroll
        visible = txns[scroll:scroll + h - 4]
        for idx, t in enumerate(visible):
            if y >= h + 3 - 1:
                break
            cat = t.category or "uncategorized"
            desc_w = max(10, w // 2 - 10)
            desc = t.description[:desc_w]
            cat_short = cat.split(":")[-1][:18] if cat else ""
            amt = t.amount or ""
            attr = self.state.color_map.attr_for(cat)
            row_attr = curses.A_NORMAL
            if idx + scroll == self.state.day_cursor:
                row_attr = curses.A_REVERSE
            _safe(self.stdscr, y, 1, f"{desc:<{desc_w}}", row_attr)
            _safe(self.stdscr, y, desc_w + 3, f"{cat_short:<20}",
                  attr | (curses.A_REVERSE if idx + scroll == self.state.day_cursor else 0))
            amt_str = f"{amt:>10}" if amt else ""
            if amt_str.lstrip().startswith("-") or amt_str.lstrip().startswith("$-"):
                a = curses.color_pair(COLOR_RED)
            else:
                a = curses.color_pair(COLOR_GREEN)
            if idx + scroll == self.state.day_cursor:
                a |= curses.A_REVERSE
            _safe(self.stdscr, y, desc_w + 25, amt_str, a)
            y += 1

        if not txns:
            _safe(self.stdscr, y, 3, "No transactions", curses.A_DIM)
            y += 1

        y += 1
        if y < h + 3:
            total_str = f"${total:,.2f}" if total != _ZERO else "$0.00"
            _safe(self.stdscr, y, 1, f"Day total: {total_str}", curses.A_BOLD)

    # ── Day detail view (entered via Enter on a cursor_date) ─────────

    def _draw_day_detail(self, y: int, h: int, w: int) -> None:
        txns = self.state.txns_for_date(self.state.cursor_date)
        total = self.state.day_total(self.state.cursor_date)

        _safe(self.stdscr, y, 1,
              f"{'Description':<{w//2-10}}  {'Category':<20}  {'Amount':>10}",
              curses.A_DIM)
        if total != _ZERO:
            total_str = f"${total:,.2f}"
            _safe(self.stdscr, y, w // 2 - 10 + 25, f"{total_str:>10}",
                  curses.A_DIM)
        y += 1
        _safe(self.stdscr, y, 1, "─" * min(w - 2, 78), curses.A_DIM)
        y += 1

        scroll = self.state.detail_scroll
        visible = txns[scroll:scroll + h - 4]
        for idx, t in enumerate(visible):
            if y >= h + 3 - 1:
                break
            cat = t.category or "uncategorized"
            desc_w = max(10, w // 2 - 10)
            desc = t.description[:desc_w]
            cat_short = cat.split(":")[-1][:18] if cat else ""
            amt = t.amount or ""
            attr = self.state.color_map.attr_for(cat)

            is_selected = (idx + scroll == self.state.day_cursor)
            row_attr = curses.A_REVERSE if is_selected else curses.A_NORMAL
            _safe(self.stdscr, y, 1, f"{desc:<{desc_w}}", row_attr)
            cat_attr = attr | (curses.A_REVERSE if is_selected else 0)
            _safe(self.stdscr, y, desc_w + 3, f"{cat_short:<20}", cat_attr)
            amt_str = f"{amt:>10}" if amt else ""
            if amt_str.lstrip().startswith("-") or amt_str.lstrip().startswith("$-"):
                a = curses.color_pair(COLOR_RED)
            else:
                a = curses.color_pair(COLOR_GREEN)
            if is_selected:
                a |= curses.A_REVERSE
            _safe(self.stdscr, y, desc_w + 25, amt_str, a)
            y += 1

        if not txns:
            _safe(self.stdscr, y, 3, "No transactions", curses.A_DIM)
            y += 1

        y += 1
        if y < h + 3:
            total_str = f"${total:,.2f}" if total != _ZERO else "$0.00"
            _safe(self.stdscr, y, 1, f"Day total: {total_str}", curses.A_BOLD)
            hint = "  (Enter to open selected in hl cat)"
            _safe(self.stdscr, y, 1 + len(f"Day total: {total_str}"), hint,
                  curses.A_DIM)

    # ── List view ──────────────────────────────────────────────────────

    def _draw_list_view(self, y: int, h: int, w: int) -> None:

        rows = self.state.build_list_rows()
        if not rows:
            _safe(self.stdscr, y, 3, "No transactions in this period",
                  curses.A_DIM)
            return

        # Clamp list_cursor to valid txn rows only
        txn_indices = [i for i, r in enumerate(rows) if r[0] == "txn"]
        if not txn_indices:
            _safe(self.stdscr, y, 3, "No transactions in this period",
                  curses.A_DIM)
            return

        if self.state.list_cursor >= len(txn_indices):
            self.state.list_cursor = len(txn_indices) - 1
        if self.state.list_cursor < 0:
            self.state.list_cursor = 0

        selected_row_idx = txn_indices[self.state.list_cursor]

        # Ensure selected row is visible
        if selected_row_idx < self.state.list_scroll:
            self.state.list_scroll = selected_row_idx
        if selected_row_idx >= self.state.list_scroll + h - 1:
            self.state.list_scroll = selected_row_idx - h + 2

        if self.state.list_scroll < 0:
            self.state.list_scroll = 0

        # Draw column header
        desc_w = max(10, w // 2 - 10)
        _safe(self.stdscr, y, 1,
              f"{'Date':<12}{'Description':<{desc_w}}  {'Category':<20}  {'Amount':>10}",
              curses.A_DIM)
        start, end = self.state.period_bounds()
        period_total = self.state.range_total(start, end)
        if period_total != _ZERO:
            total_str = f"${period_total:,.2f}"
            _safe(self.stdscr, y, desc_w + 35, f"{total_str:>10}",
                  curses.A_DIM)
        y += 1
        max_y = y + h - 2

        visible = rows[self.state.list_scroll:]
        for offset, row in enumerate(visible):
            if y >= max_y:
                break
            global_idx = self.state.list_scroll + offset
            kind, d, t = row

            if kind == "header":
                assert d is not None
                label = d.strftime("%a %b %-d")
                day_total = self.state.day_total(d)
                total_str = f"${day_total:,.2f}" if day_total != _ZERO else ""
                hdr = f"── {label} {'─' * max(0, w - len(label) - len(total_str) - 10)}"
                if total_str:
                    hdr = hdr[:max(0, w - len(total_str) - 3)] + f"  {total_str}"
                _safe(self.stdscr, y, 1, hdr[:w - 2],
                      curses.color_pair(COLOR_DIM) | curses.A_BOLD)
                y += 1
            else:
                assert t is not None and d is not None
                is_selected = (global_idx == selected_row_idx)

                cat = t.category or "uncategorized"
                desc = t.description[:desc_w]
                cat_short = cat.split(":")[-1][:18] if cat else ""
                amt = t.amount or ""

                row_attr = curses.A_REVERSE if is_selected else curses.A_NORMAL
                cat_attr = self.state.color_map.attr_for(cat)
                if is_selected:
                    cat_attr |= curses.A_REVERSE

                _safe(self.stdscr, y, 1, f"{'':<12}{desc:<{desc_w}}", row_attr)
                _safe(self.stdscr, y, desc_w + 13, f"{cat_short:<20}", cat_attr)

                amt_str = f"{amt:>10}" if amt else ""
                if amt_str.lstrip().startswith("-") or amt_str.lstrip().startswith("$-"):
                    a = curses.color_pair(COLOR_RED)
                else:
                    a = curses.color_pair(COLOR_GREEN)
                if is_selected:
                    a |= curses.A_REVERSE
                _safe(self.stdscr, y, desc_w + 35, amt_str, a)
                y += 1

    # ── Week view ────────────────────────────────────────────────────

    def _draw_week(self, y: int, h: int, w: int) -> None:
        mon, sun = week_bounds(self.state.anchor)
        col_w = max(10, (w - 2) // 7)

        for i, hdr in enumerate(_WEEKDAY_HEADERS):
            x = 1 + i * col_w
            _safe(self.stdscr, y, x, hdr.center(col_w), curses.A_BOLD | curses.A_UNDERLINE)
        y += 1

        for i in range(7):
            d = mon + timedelta(days=i)
            x = 1 + i * col_w
            day_label = d.strftime("%-d %b")
            is_today = (d == date.today())
            is_cursor = (d == self.state.cursor_date)
            attr = curses.A_NORMAL
            if is_cursor:
                attr = curses.A_REVERSE | curses.A_BOLD
                for cy in range(y, min(y + 1 + h - 4, y + h)):
                    _safe(self.stdscr, cy, x, " " * (col_w - 1),
                          curses.A_REVERSE)
            elif is_today:
                attr = curses.A_BOLD | curses.color_pair(COLOR_CYAN)
            else:
                attr = curses.A_DIM
            _safe(self.stdscr, y, x, day_label[:col_w].ljust(col_w - 1), attr)
        y += 1

        max_rows = h - 4
        for row_idx in range(max_rows):
            for i in range(7):
                d = mon + timedelta(days=i)
                txns = self.state.txns_for_date(d)
                x = 1 + i * col_w
                is_cursor = (d == self.state.cursor_date)
                if row_idx < len(txns):
                    t = txns[row_idx]
                    cat = t.category or ""
                    attr = self.state.color_map.attr_for(cat)
                    if is_cursor:
                        attr = (attr & ~curses.A_COLOR) | curses.A_REVERSE | curses.A_BOLD
                    amt = t.amount or ""
                    cat_short = _short_category(cat)
                    avail = col_w - 1
                    if col_w >= 20 and cat_short:
                        gap = avail - len(amt) - len(cat_short)
                        if gap >= 1:
                            label = amt + " " * gap + cat_short
                        else:
                            label = amt
                    else:
                        label = amt if amt else t.description[:avail]
                    _safe(self.stdscr, y + row_idx, x, label[:avail], attr)
                elif row_idx == len(txns) and len(txns) > 0:
                    total = self.state.day_total(d)
                    if total != _ZERO:
                        s = f"${total:,.2f}"
                        tattr = curses.A_DIM
                        if is_cursor:
                            tattr = curses.A_REVERSE
                        _safe(self.stdscr, y + row_idx, x, s[:col_w - 1],
                              tattr)

    # ── Month view ───────────────────────────────────────────────────

    def _draw_month(self, y: int, h: int, w: int) -> None:
        anchor = self.state.anchor
        cal_dates = dates_in_month(anchor.year, anchor.month)
        first_weekday = cal_dates[0].weekday()

        col_w = max(10, (w - 2) // 7)

        for i, hdr in enumerate(_WEEKDAY_HEADERS):
            x = 1 + i * col_w
            _safe(self.stdscr, y, x, hdr.center(col_w),
                  curses.A_BOLD | curses.A_UNDERLINE)
        y += 1

        row_y = y
        cell_h = max(2, (h - 3) // 6)
        grid_w = 7 * col_w

        col = first_weekday
        prev_row_y = row_y
        for d in cal_dates:
            x = 1 + col * col_w
            is_today = (d == date.today())
            is_cursor = (d == self.state.cursor_date)
            txns = self.state.txns_for_date(d)
            day_attr = curses.A_NORMAL
            if is_cursor:
                day_attr = curses.A_REVERSE | curses.A_BOLD
                for cy in range(row_y, min(row_y + cell_h, y + h - 4)):
                    _safe(self.stdscr, cy, x, " " * (col_w - 1),
                          curses.A_REVERSE)
            elif is_today:
                day_attr = curses.A_BOLD | curses.color_pair(COLOR_CYAN)
            elif txns:
                cats = Counter(t.category for t in txns if t.category)
                if cats:
                    top_cat = cats.most_common(1)[0][0]
                    day_attr = self.state.color_map.attr_for(top_cat) | curses.A_BOLD

            _safe(self.stdscr, row_y, x, str(d.day).rjust(2), day_attr)
            ty = row_y + 1
            shown = 0
            for t in txns:
                if ty >= row_y + cell_h or ty >= y + h - 4:
                    break
                cat = t.category or ""
                attr = self.state.color_map.attr_for(cat)
                if is_cursor:
                    attr = (attr & ~curses.A_COLOR) | curses.A_REVERSE | curses.A_BOLD
                amt = t.amount or t.description
                cat_short = _short_category(cat)
                avail = col_w - 1
                if col_w >= 20 and cat_short:
                    gap = avail - len(amt) - len(cat_short)
                    if gap >= 1:
                        label = amt + " " * gap + cat_short
                    else:
                        label = amt
                else:
                    label = amt
                _safe(self.stdscr, ty, x, label[:avail], attr)
                ty += 1
                shown += 1
            remaining = len(txns) - shown
            if remaining > 0 and ty < row_y + cell_h:
                rmattr = curses.A_DIM
                if is_cursor:
                    rmattr = curses.A_REVERSE
                _safe(self.stdscr, ty, x, f"+{remaining} more", rmattr)

            col += 1
            if col > 6:
                col = 0
                prev_row_y = row_y
                row_y += cell_h
                sep_y = row_y - 1
                if sep_y > prev_row_y and sep_y < y + h - 4:
                    _safe(self.stdscr, sep_y, 1,
                          ("─" * grid_w)[:w - 2], curses.A_DIM)

    # ── Quarter view ─────────────────────────────────────────────────

    def _draw_quarter(self, y: int, h: int, w: int) -> None:
        anchor = self.state.anchor
        q = quarter_of(anchor)
        start_month = (q - 1) * 3 + 1

        mini_w = max(24, (w - 4) // 3)
        for mi in range(3):
            month_num = start_month + mi
            x_off = 1 + mi * mini_w
            self._draw_mini_month(y, h, mini_w - 1, x_off, anchor.year, month_num)

    def _draw_mini_month(self, y: int, h: int, w: int, x_off: int,
                         year: int, month: int) -> None:
        cursor_in_month = (self.state.cursor_date.year == year
                           and self.state.cursor_date.month == month)
        name = _MONTH_ABBRS[month - 1]
        mt = self.state.month_total(year, month)
        if mt != _ZERO:
            total_tag = f"(${mt:,.2f})"
            full_name = calendar.month_name[month]
            candidate_full = f"{full_name}  {total_tag}"
            candidate_abbr = f"{name}  {total_tag}"
            if len(candidate_full) <= w:
                name = candidate_full
            elif len(candidate_abbr) <= w:
                name = candidate_abbr
        hdr_attr = curses.A_BOLD
        if cursor_in_month:
            hdr_attr = curses.A_REVERSE | curses.A_BOLD
            _safe(self.stdscr, y, x_off, " " * w, curses.A_REVERSE)
        _safe(self.stdscr, y, x_off, name.center(w), hdr_attr)
        y += 1

        col_w = max(2, w // 7)
        for i, hdr in enumerate("MTWTFSS"):
            _safe(self.stdscr, y, x_off + i * col_w, hdr, curses.A_DIM)
        y += 1

        days = dates_in_month(year, month)
        col = days[0].weekday()
        row_y = y
        for d in days:
            cx = x_off + col * col_w
            if row_y >= y + h - 5:
                break
            txns = self.state.txns_for_date(d)
            is_today = (d == date.today())
            is_cursor = (d == self.state.cursor_date)
            if is_cursor:
                _safe(self.stdscr, row_y, cx, str(d.day).rjust(2),
                      curses.A_REVERSE | curses.A_BOLD)
            elif txns:
                top_cat = txns[0].category or ""
                attr = self.state.color_map.attr_for(top_cat)
                if is_today:
                    attr |= curses.A_BOLD
                _safe(self.stdscr, row_y, cx, str(d.day).rjust(2), attr)
            elif is_today:
                _safe(self.stdscr, row_y, cx, str(d.day).rjust(2),
                      curses.A_BOLD | curses.color_pair(COLOR_CYAN))
            else:
                _safe(self.stdscr, row_y, cx, str(d.day).rjust(2), curses.A_DIM)

            col += 1
            if col > 6:
                col = 0
                row_y += 1

    # ── Year view ────────────────────────────────────────────────────

    def _draw_year(self, y: int, h: int, w: int) -> None:
        year = self.state.anchor.year
        cols = 4
        rows = 3
        mini_w = max(24, (w - 2) // cols)
        mini_h = max(8, (h - 1) // rows)
        for mi in range(12):
            r, c = divmod(mi, cols)
            x_off = 1 + c * mini_w
            y_off = y + r * mini_h
            self._draw_mini_month(y_off, mini_h, mini_w - 1, x_off,
                                  year, mi + 1)

    # ── Detail pane (responsive side/bottom panel) ───────────────────

    def _draw_detail_pane(self, y: int, h: int, w: int, x_off: int) -> None:
        if h < 3 or w < 20:
            return
        scale = self.state.scale
        if scale in (TimeScale.WEEK, TimeScale.MONTH):
            self._draw_detail_day_txns(y, h, w, x_off)
        elif scale in (TimeScale.QUARTER, TimeScale.YEAR):
            self._draw_detail_month_cal(y, h, w, x_off)

    def _draw_detail_day_txns(self, y: int, h: int, w: int, x_off: int) -> None:
        d = self.state.cursor_date
        txns = self.state.txns_for_date(d)
        total = self.state.day_total(d)
        end_y = y + h

        hdr = d.strftime("%a %b %-d, %Y")
        _safe(self.stdscr, y, x_off + 1, hdr, curses.A_BOLD)
        y += 1
        if y >= end_y:
            return

        desc_w = max(10, w - 26)
        _safe(self.stdscr, y, x_off + 1,
              f"{'Description':<{desc_w}}  {'Cat':<10}  {'Amount':>10}",
              curses.A_DIM)
        if total != _ZERO:
            total_str = f"${total:,.2f}"
            _safe(self.stdscr, y, x_off + 1 + desc_w + 14, f"{total_str:>10}",
                  curses.A_DIM)
        y += 1
        _safe(self.stdscr, y, x_off + 1, "─" * min(w - 2, w), curses.A_DIM)
        y += 1

        for t in txns:
            if y >= end_y - 2:
                break
            desc = t.description[:desc_w]
            cat = (t.category or "uncategorized").split(":")[-1][:10]
            amt = t.amount or ""
            cat_attr = self.state.color_map.attr_for(t.category or "")
            _safe(self.stdscr, y, x_off + 1, f"{desc:<{desc_w}}", curses.A_NORMAL)
            _safe(self.stdscr, y, x_off + 1 + desc_w + 2, f"{cat:<10}", cat_attr)
            amt_str = f"{amt:>10}" if amt else ""
            if amt_str.lstrip().startswith("-") or amt_str.lstrip().startswith("$-"):
                a = curses.color_pair(COLOR_RED)
            else:
                a = curses.color_pair(COLOR_GREEN)
            _safe(self.stdscr, y, x_off + 1 + desc_w + 14, amt_str, a)
            y += 1

        if not txns:
            _safe(self.stdscr, y, x_off + 2, "No transactions", curses.A_DIM)
            y += 1

        y += 1
        if y < end_y:
            total_str = f"${total:,.2f}" if total != _ZERO else "$0.00"
            _safe(self.stdscr, y, x_off + 1, f"Total: {total_str}", curses.A_BOLD)

    def _draw_detail_month_cal(self, y: int, h: int, w: int, x_off: int) -> None:
        d = self.state.cursor_date
        self._draw_mini_month(y, h, min(w - 1, 28), x_off + 1, d.year, d.month)
        used = min(10, h // 2) + 3
        if y + used < y + h:
            txns = self.state.txns_for_date(d)
            day_total = self.state.day_total(d)
            ty = y + used
            hdr = d.strftime("%a %b %-d")
            _safe(self.stdscr, ty, x_off + 1, hdr, curses.A_BOLD)
            if day_total != _ZERO:
                total_str = f"${day_total:,.2f}"
                _safe(self.stdscr, ty, x_off + w - 11, f"{total_str:>10}",
                      curses.A_DIM)
            ty += 1
            max_ty = y + h
            for t in txns:
                if ty >= max_ty:
                    break
                desc = t.description[:w - 14]
                amt = t.amount or ""
                cat_attr = self.state.color_map.attr_for(t.category or "")
                _safe(self.stdscr, ty, x_off + 2, desc, cat_attr)
                if amt:
                    _safe(self.stdscr, ty, x_off + w - 11, f"{amt:>10}",
                          curses.A_NORMAL)
                ty += 1
            if not txns:
                _safe(self.stdscr, ty, x_off + 2, "No transactions",
                      curses.A_DIM)

    # ── Legend panel ──────────────────────────────────────────────────

    def _draw_legend(self, h: int, w: int) -> None:
        panel_w = 30
        x = w - panel_w
        border_attr = curses.color_pair(COLOR_POPUP_BORDER)
        bg_attr = curses.color_pair(COLOR_POPUP)

        for row in range(1, h - 1):
            _safe(self.stdscr, row, x, " " * panel_w, bg_attr)

        _safe(self.stdscr, 1, x, "│", border_attr)
        _safe(self.stdscr, 1, x + 1, " Category Legend".ljust(panel_w - 2),
              bg_attr | curses.A_BOLD)
        _safe(self.stdscr, 2, x, "│", border_attr)
        _safe(self.stdscr, 2, x + 1, "─" * (panel_w - 2), border_attr)

        items = self.state.color_map.items()
        row = 3
        for cat_key, pair_id in items:
            if row >= h - 2:
                break
            _safe(self.stdscr, row, x, "│", border_attr)
            attr = curses.color_pair(pair_id)
            _safe(self.stdscr, row, x + 2, "██", attr)
            label = cat_key[:panel_w - 7]
            _safe(self.stdscr, row, x + 5, label, bg_attr)
            row += 1

        for remaining_row in range(row, h - 1):
            _safe(self.stdscr, remaining_row, x, "│", border_attr)

    # ── Stats sidebar ─────────────────────────────────────────────────

    def _draw_stats_sidebar(self, h: int, w: int, content_w: int) -> None:
        from hl.hl_stats import compute_stats, format_stats_lines, SIDEBAR_WIDTH
        panel_w = SIDEBAR_WIDTH
        x = content_w
        border_attr = curses.color_pair(COLOR_POPUP_BORDER)
        bg_attr = curses.color_pair(COLOR_POPUP)

        for row in range(1, h - 1):
            _safe(self.stdscr, row, x, " " * panel_w, bg_attr)
            _safe(self.stdscr, row, x, "│", border_attr)

        _safe(self.stdscr, 1, x + 1,
              " Statistics".ljust(panel_w - 2), bg_attr | curses.A_BOLD)
        _safe(self.stdscr, 2, x + 1, "─" * (panel_w - 2), border_attr)

        txns = self.state.filtered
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
            _safe(self.stdscr, row, x + 1,
                  text[:panel_w - 2].ljust(panel_w - 2), attr)
            row += 1

    # ── Help overlay ─────────────────────────────────────────────────

    def _draw_help(self, h: int, w: int) -> None:
        sections = help_lines_to_sections(_HELP_LINES)
        draw_help_overlay(self.stdscr, "Keyboard Reference", sections)

    # ── Input handling ───────────────────────────────────────────────

    def _handle_input(self) -> None:
        try:
            key = self.stdscr.get_wch()
        except curses.error:
            return

        if isinstance(key, str):
            ch = ord(key)
        else:
            ch = key

        if ch == curses.KEY_RESIZE:
            self.stdscr.clear()
            return

        if ch == curses.KEY_MOUSE:
            try:
                _, mx, my, _, bstate = curses.getmouse()
            except curses.error:
                return
            self._handle_mouse(bstate, mx, my)
            return

        if self.mode == MODE_SEARCH:
            self._handle_search_key(ch, key)
        elif self.mode == MODE_GOTO:
            self._handle_goto_key(ch, key)
        elif self.mode == MODE_DAY_DETAIL:
            self._handle_day_detail_key(ch, key)
        else:
            self._handle_normal_key(ch, key)

    def _handle_search_key(self, ch: int, key) -> None:
        if ch == 7:  # Ctrl+G
            self.mode = MODE_GOTO
            self.goto_editor.text = ""
            self.goto_editor.cursor = 0
            self.goto_error = ""
            return
        if ch == 27:  # Escape
            self.mode = MODE_NORMAL
            self.editor.text = ""
            self.editor.cursor = 0
            self.state.refilter("")
            return

        result = self.editor.handle_key(ch)
        if result == "submit":
            self.mode = MODE_NORMAL
            self.state.refilter(self.editor.text)
        elif result == "cancel":
            self.mode = MODE_NORMAL
            self.editor.text = ""
            self.editor.cursor = 0
            self.state.refilter("")
        else:
            self.state.refilter(self.editor.text)

    def _handle_goto_key(self, ch: int, key) -> None:
        if ch == 27:  # Escape
            self.mode = MODE_NORMAL
            self.goto_editor.text = ""
            self.goto_editor.cursor = 0
            self.goto_error = ""
            return

        self.goto_error = ""
        result = self.goto_editor.handle_key(ch)
        if result == "submit":
            target_date, target_scale = parse_goto_input(self.goto_editor.text)
            if target_date is None:
                self.goto_error = "Invalid format (try: 2026-03-15, Mar 2026, Q1 2026)"
                return
            self.state.anchor = target_date
            self.state.cursor_date = target_date
            self.state.scale = target_scale
            self.state.snap_cursor()
            self.state.detail_scroll = 0
            self.state.day_cursor = 0
            self.state.list_cursor = 0
            self.state.list_scroll = 0
            self.goto_editor.text = ""
            self.goto_editor.cursor = 0
            self.mode = MODE_NORMAL
        elif result == "cancel":
            self.mode = MODE_NORMAL
            self.goto_editor.text = ""
            self.goto_editor.cursor = 0
            self.goto_error = ""

    def _handle_day_detail_key(self, ch: int, key) -> None:
        txns = self.state.txns_for_date(self.state.cursor_date)
        max_idx = max(0, len(txns) - 1)

        if isinstance(key, str) and key.lower() == "q":
            self.mode = MODE_NORMAL
            self.state.day_cursor = 0
            self.state.detail_scroll = 0
            return

        if ch == 27:  # Escape
            self.mode = MODE_NORMAL
            self.state.day_cursor = 0
            self.state.detail_scroll = 0
            return

        if ch in (curses.KEY_BACKSPACE, 127, 8):
            self.mode = MODE_NORMAL
            self.state.day_cursor = 0
            self.state.detail_scroll = 0
            return

        if isinstance(key, str) and key == "h":
            self.mode = MODE_NORMAL
            self.state.day_cursor = 0
            self.state.detail_scroll = 0
            return

        if isinstance(key, str) and key == "?":
            self.state.help_visible = not self.state.help_visible
            return

        if ch == 29:  # Ctrl+]
            self.state.legend_visible = not self.state.legend_visible
            return

        if ch == 19:  # Ctrl+S
            self.state.stats_visible = not self.state.stats_visible
            return

        if ch == curses.KEY_UP or (isinstance(key, str) and key == "k"):
            if self.state.day_cursor > 0:
                self.state.day_cursor -= 1
                if self.state.day_cursor < self.state.detail_scroll:
                    self.state.detail_scroll = self.state.day_cursor
            return

        if ch == curses.KEY_DOWN or (isinstance(key, str) and key == "j"):
            if self.state.day_cursor < max_idx:
                self.state.day_cursor += 1
            return

        # Tab: next transaction
        if ch == 9:
            if self.state.day_cursor < max_idx:
                self.state.day_cursor += 1
            return

        # Shift+Tab: previous transaction
        if ch == curses.KEY_BTAB:
            if self.state.day_cursor > 0:
                self.state.day_cursor -= 1
                if self.state.day_cursor < self.state.detail_scroll:
                    self.state.detail_scroll = self.state.day_cursor
            return

        if ch in (curses.KEY_ENTER, 10, 13):
            self._launch_categories_ui()
            return

        if isinstance(key, str) and key == "/":
            self.mode = MODE_SEARCH
            self.editor.text = self.state.search_text
            self.editor.cursor = len(self.editor.text)
            return

    def _handle_normal_key(self, ch: int, key) -> None:
        if isinstance(key, str) and key == "a":
            self._open_entry_modal(batch=False)
            return
        if isinstance(key, str) and key == "A":
            self._open_entry_modal(batch=True)
            return
        if isinstance(key, str) and key == "u":
            self._undo_last_entry()
            return

        if isinstance(key, str) and key == "/":
            self.mode = MODE_SEARCH
            self.editor.text = self.state.search_text
            self.editor.cursor = len(self.editor.text)
            return

        if isinstance(key, str) and key.lower() == "q":
            self._go_back()
            return

        if ch == 29:  # Ctrl+]
            self.state.legend_visible = not self.state.legend_visible
            return

        if ch == 19:  # Ctrl+S
            self.state.stats_visible = not self.state.stats_visible
            return

        if isinstance(key, str) and key == "?":
            self.state.help_visible = not self.state.help_visible
            return

        if isinstance(key, str) and key == "g":
            self.mode = MODE_GOTO
            self.goto_editor.text = ""
            self.goto_editor.cursor = 0
            self.goto_error = ""
            return

        if isinstance(key, str) and key == "t":
            self.state.anchor = date.today()
            self.state.cursor_date = date.today()
            self.state.detail_scroll = 0
            self.state.day_cursor = 0
            self.state.list_cursor = 0
            self.state.list_scroll = 0
            self.state.snap_cursor()
            return

        if isinstance(key, str) and key == "v":
            if self.state.scale != TimeScale.DAY:
                self.state.list_mode = not self.state.list_mode
                self.state.list_cursor = 0
                self.state.list_scroll = 0
            return

        # Shift+Left/Right (or H/L) = navigate period
        if ch == curses.KEY_SLEFT or (isinstance(key, str) and key == "H"):
            self.state.navigate(-1)
            self.state.list_cursor = 0
            self.state.list_scroll = 0
            return
        if ch == curses.KEY_SRIGHT or (isinstance(key, str) and key == "L"):
            self.state.navigate(1)
            self.state.list_cursor = 0
            self.state.list_scroll = 0
            return

        # Shift+Up (or K) = zoom out, Shift+Down (or J) = zoom in
        if ch == 337 or ch == curses.KEY_SR or (isinstance(key, str) and key == "K"):
            self.state.zoom_out()
            self.state.list_cursor = 0
            self.state.list_scroll = 0
            return
        if ch == 336 or ch == curses.KEY_SF or (isinstance(key, str) and key == "J"):
            self.state.zoom_in()
            self.state.list_cursor = 0
            self.state.list_scroll = 0
            return

        # Ctrl+H = first day of previous month
        if ch == 8:
            anchor = self.state.anchor
            if anchor.month == 1:
                new_anchor = date(anchor.year - 1, 12, 1)
            else:
                new_anchor = date(anchor.year, anchor.month - 1, 1)
            self.state.anchor = new_anchor
            self.state.cursor_date = new_anchor
            self.state.day_cursor = 0
            self.state.snap_cursor()
            return

        # Ctrl+L = first day of next month
        if ch == 12:
            anchor = self.state.anchor
            if anchor.month == 12:
                new_anchor = date(anchor.year + 1, 1, 1)
            else:
                new_anchor = date(anchor.year, anchor.month + 1, 1)
            self.state.anchor = new_anchor
            self.state.cursor_date = new_anchor
            self.state.day_cursor = 0
            self.state.snap_cursor()
            return

        # Ctrl+K = jump up (week back in month, period back in others)
        if ch == 11:
            if self.state.scale == TimeScale.MONTH:
                self.state.move_cursor(-7)
            else:
                self.state.navigate(-1)
                self.state.list_cursor = 0
                self.state.list_scroll = 0
            return

        # Ctrl+D = jump down (week forward in month, period forward in others)
        if ch == 4:
            if self.state.scale == TimeScale.MONTH:
                self.state.move_cursor(7)
            else:
                self.state.navigate(1)
                self.state.list_cursor = 0
                self.state.list_scroll = 0
            return

        # Enter: drill into day detail for current cursor_date
        if ch in (curses.KEY_ENTER, 10, 13):
            if self.state.list_mode and self.state.scale != TimeScale.DAY:
                rows = self.state.build_list_rows()
                txn_indices = [i for i, r in enumerate(rows) if r[0] == "txn"]
                if txn_indices and 0 <= self.state.list_cursor < len(txn_indices):
                    _, d, t = rows[txn_indices[self.state.list_cursor]]
                    if d is not None:
                        self.state.cursor_date = d
                    self.mode = MODE_DAY_DETAIL
                    self.state.day_cursor = 0
                    self.state.detail_scroll = 0
                return
            if self.state.scale in (TimeScale.MONTH, TimeScale.WEEK,
                                     TimeScale.QUARTER, TimeScale.YEAR):
                self.mode = MODE_DAY_DETAIL
                self.state.day_cursor = 0
                self.state.detail_scroll = 0
                return
            elif self.state.scale == TimeScale.DAY:
                self.mode = MODE_DAY_DETAIL
                self.state.cursor_date = self.state.anchor
                self.state.day_cursor = 0
                self.state.detail_scroll = 0
                return

        # List mode arrow navigation
        if self.state.list_mode and self.state.scale != TimeScale.DAY:
            rows = self.state.build_list_rows()
            txn_indices = [i for i, r in enumerate(rows) if r[0] == "txn"]
            n_txns = len(txn_indices)
            if ch == curses.KEY_UP or (isinstance(key, str) and key == "k"):
                if self.state.list_cursor > 0:
                    self.state.list_cursor -= 1
                return
            if ch == curses.KEY_DOWN or (isinstance(key, str) and key == "j"):
                if self.state.list_cursor < n_txns - 1:
                    self.state.list_cursor += 1
                return
            if ch == curses.KEY_LEFT or (isinstance(key, str) and key == "h"):
                self.state.navigate(-1)
                self.state.list_cursor = 0
                self.state.list_scroll = 0
                return
            if ch == curses.KEY_RIGHT or (isinstance(key, str) and key == "l"):
                self.state.navigate(1)
                self.state.list_cursor = 0
                self.state.list_scroll = 0
                return

        # Arrow / vim navigation
        if self.state.scale == TimeScale.DAY:
            if ch == curses.KEY_UP or (isinstance(key, str) and key == "k"):
                self.state.detail_scroll = max(0, self.state.detail_scroll - 1)
                return
            if ch == curses.KEY_DOWN or (isinstance(key, str) and key == "j"):
                self.state.detail_scroll += 1
                return
            if ch == curses.KEY_LEFT or (isinstance(key, str) and key == "h"):
                self.state.navigate(-1)
                return
            if ch == curses.KEY_RIGHT or (isinstance(key, str) and key == "l"):
                self.state.navigate(1)
                return
        elif self.state.scale == TimeScale.MONTH:
            if ch == curses.KEY_LEFT or (isinstance(key, str) and key == "h"):
                self.state.move_cursor(-1)
                return
            if ch == curses.KEY_RIGHT or (isinstance(key, str) and key == "l"):
                self.state.move_cursor(1)
                return
            if ch == curses.KEY_UP or (isinstance(key, str) and key == "k"):
                self.state.move_cursor(-7)
                return
            if ch == curses.KEY_DOWN or (isinstance(key, str) and key == "j"):
                self.state.move_cursor(7)
                return
        elif self.state.scale == TimeScale.WEEK:
            if ch == curses.KEY_LEFT or (isinstance(key, str) and key == "h"):
                self.state.move_cursor(-1)
                return
            if ch == curses.KEY_RIGHT or (isinstance(key, str) and key == "l"):
                self.state.move_cursor(1)
                return
            if ch == curses.KEY_UP or (isinstance(key, str) and key == "k"):
                self.state.navigate(-1)
                return
            if ch == curses.KEY_DOWN or (isinstance(key, str) and key == "j"):
                self.state.navigate(1)
                return
        elif self.state.scale == TimeScale.QUARTER:
            if ch == curses.KEY_LEFT or (isinstance(key, str) and key == "h"):
                self.state.move_cursor(-1)
                return
            if ch == curses.KEY_RIGHT or (isinstance(key, str) and key == "l"):
                self.state.move_cursor(1)
                return
            if ch == curses.KEY_UP or (isinstance(key, str) and key == "k"):
                self.state.move_cursor(-7)
                return
            if ch == curses.KEY_DOWN or (isinstance(key, str) and key == "j"):
                self.state.move_cursor(7)
                return
        elif self.state.scale == TimeScale.YEAR:
            if ch == curses.KEY_LEFT or (isinstance(key, str) and key == "h"):
                self.state.move_cursor(-1)
                return
            if ch == curses.KEY_RIGHT or (isinstance(key, str) and key == "l"):
                self.state.move_cursor(1)
                return
            if ch == curses.KEY_UP or (isinstance(key, str) and key == "k"):
                self.state.move_cursor(-7)
                return
            if ch == curses.KEY_DOWN or (isinstance(key, str) and key == "j"):
                self.state.move_cursor(7)
                return

        # Tab / Shift+Tab: jump to next/prev day with transactions
        if ch == 9:  # Tab
            if self.state.list_mode and self.state.scale != TimeScale.DAY:
                rows = self.state.build_list_rows()
                txn_indices = [i for i, r in enumerate(rows) if r[0] == "txn"]
                if txn_indices and self.state.list_cursor < len(txn_indices):
                    cur_row = txn_indices[self.state.list_cursor]
                    cur_date = rows[cur_row][1]
                    for ti in range(self.state.list_cursor + 1, len(txn_indices)):
                        ri = txn_indices[ti]
                        if rows[ri][1] != cur_date:
                            self.state.list_cursor = ti
                            break
            else:
                nxt = self.state.next_date_with_txns(1)
                if nxt:
                    self.state.cursor_date = nxt
                    self.state.day_cursor = 0
            return
        if ch == curses.KEY_BTAB:  # Shift+Tab
            if self.state.list_mode and self.state.scale != TimeScale.DAY:
                rows = self.state.build_list_rows()
                txn_indices = [i for i, r in enumerate(rows) if r[0] == "txn"]
                if txn_indices and self.state.list_cursor > 0:
                    cur_row = txn_indices[self.state.list_cursor]
                    cur_date = rows[cur_row][1]
                    for ti in range(self.state.list_cursor - 1, -1, -1):
                        ri = txn_indices[ti]
                        if rows[ri][1] != cur_date:
                            self.state.list_cursor = ti
                            break
                    else:
                        self.state.list_cursor = 0
            else:
                prev = self.state.next_date_with_txns(-1)
                if prev:
                    self.state.cursor_date = prev
                    self.state.day_cursor = 0
            return

        # Page navigation
        if ch == curses.KEY_PPAGE:
            self.state.navigate(-1)
            self.state.list_cursor = 0
            self.state.list_scroll = 0
            return
        if ch == curses.KEY_NPAGE:
            self.state.navigate(1)
            self.state.list_cursor = 0
            self.state.list_scroll = 0
            return

        # Ctrl-Y -- copy transaction to clipboard
        if ch == 25:
            txns = self.state.txns_for_date(self.state.cursor_date)
            if txns:
                idx = min(self.state.day_cursor, len(txns) - 1)
                txn = txns[idx]
                lines = [f'{txn.date} {txn.description}']
                for p in txn.postings:
                    lines.append(f'    {p.account:<40s} {p.amount}')
                copy_to_clipboard('\n'.join(lines))
            return

        # Ctrl-E -- export current view to CSV
        if ch == 5:
            txns = self.state.filtered
            if txns:
                try:
                    export_transactions_csv(txns, label='calendar')
                except OSError:
                    pass
            return

        # Backspace at top level = go back
        if ch in (curses.KEY_BACKSPACE, 127):
            self._go_back()
            return

        # Escape = go back
        if ch == 27:
            self._go_back()
            return

    # ── Mouse ────────────────────────────────────────────────────────

    def _handle_mouse(self, bstate: int, mx: int, my: int) -> None:
        h, w = self.stdscr.getmaxyx()
        body_y = 3
        body_h = h - 4

        if self.mode == MODE_DAY_DETAIL:
            self._handle_day_detail_mouse(bstate, mx, my, body_y, body_h)
        elif self.state.list_mode and self.state.scale != TimeScale.DAY:
            self._handle_list_view_mouse(bstate, mx, my, body_y, body_h)
        else:
            self._handle_normal_mouse(bstate, mx, my)

    def _handle_day_detail_mouse(
        self, bstate: int, mx: int, my: int, body_y: int, body_h: int,
    ) -> None:
        txns = self.state.txns_for_date(self.state.cursor_date)
        max_idx = max(0, len(txns) - 1)
        txn_top = body_y + 2
        visible = body_h - 4

        if bstate & curses.BUTTON4_PRESSED:
            self.state.day_cursor = max(0, self.state.day_cursor - 3)
            if self.state.day_cursor < self.state.detail_scroll:
                self.state.detail_scroll = self.state.day_cursor
            return
        if bstate & curses.BUTTON5_PRESSED:
            self.state.day_cursor = min(max_idx, self.state.day_cursor + 3)
            if self.state.day_cursor >= self.state.detail_scroll + visible:
                self.state.detail_scroll = self.state.day_cursor - visible + 1
            return

        if bstate & (curses.BUTTON1_CLICKED | curses.BUTTON1_DOUBLE_CLICKED):
            if txn_top <= my < txn_top + visible and txns:
                idx = self.state.detail_scroll + (my - txn_top)
                if 0 <= idx <= max_idx:
                    self.state.day_cursor = idx
                if bstate & curses.BUTTON1_DOUBLE_CLICKED:
                    self._launch_categories_ui()

    def _handle_list_view_mouse(
        self, bstate: int, mx: int, my: int, body_y: int, body_h: int,
    ) -> None:
        rows = self.state.build_list_rows()
        txn_indices = [i for i, r in enumerate(rows) if r[0] == "txn"]
        n_txns = len(txn_indices)
        list_top = body_y + 1
        max_y = body_y + body_h - 2

        if bstate & curses.BUTTON4_PRESSED:
            if self.state.list_cursor > 0:
                self.state.list_cursor = max(0, self.state.list_cursor - 3)
            return
        if bstate & curses.BUTTON5_PRESSED:
            if self.state.list_cursor < n_txns - 1:
                self.state.list_cursor = min(
                    n_txns - 1, self.state.list_cursor + 3)
            return

        if bstate & (curses.BUTTON1_CLICKED | curses.BUTTON1_DOUBLE_CLICKED):
            if list_top <= my <= max_y:
                idx = self.state.list_scroll + (my - list_top)
                vis_rows = rows[self.state.list_scroll:]
                txn_count = 0
                for ri, row in enumerate(vis_rows):
                    if ri == (my - list_top):
                        break
                    if row[0] == "txn":
                        txn_count += 1
                else:
                    return
                if vis_rows[my - list_top][0] == "txn":
                    abs_txn = 0
                    for i in range(self.state.list_scroll + (my - list_top)):
                        if rows[i][0] == "txn":
                            abs_txn += 1
                    if 0 <= abs_txn < n_txns:
                        self.state.list_cursor = abs_txn
                if bstate & curses.BUTTON1_DOUBLE_CLICKED:
                    if txn_indices and 0 <= self.state.list_cursor < n_txns:
                        _, d, t = rows[txn_indices[self.state.list_cursor]]
                        if d is not None:
                            self.state.cursor_date = d
                        self.mode = MODE_DAY_DETAIL
                        self.state.day_cursor = 0
                        self.state.detail_scroll = 0

    def _handle_normal_mouse(
        self, bstate: int, mx: int, my: int,
    ) -> None:
        if bstate & curses.BUTTON4_PRESSED:
            if self.state.scale == TimeScale.DAY:
                self.state.detail_scroll = max(
                    0, self.state.detail_scroll - 3)
            elif self.state.scale == TimeScale.MONTH:
                self.state.move_cursor(-7)
            else:
                self.state.navigate(-1)
            return
        if bstate & curses.BUTTON5_PRESSED:
            if self.state.scale == TimeScale.DAY:
                self.state.detail_scroll += 3
            elif self.state.scale == TimeScale.MONTH:
                self.state.move_cursor(7)
            else:
                self.state.navigate(1)
            return

        if bstate & curses.BUTTON1_DOUBLE_CLICKED:
            self.mode = MODE_DAY_DETAIL
            self.state.day_cursor = 0
            self.state.detail_scroll = 0

    # ── Launch hl cat ────────────────────────────────────────────────

    def _launch_categories_ui(self) -> None:
        txns = self.state.txns_for_date(self.state.cursor_date)
        if not txns:
            return
        idx = self.state.day_cursor
        if idx >= len(txns):
            idx = 0
        selected_txn = txns[idx]
        cat = selected_txn.category or ""

        d = self.state.cursor_date
        begin = d.isoformat()
        end = (d + timedelta(days=1)).isoformat()

        argv = ["--view", "list", "-b", begin, "-e", end]
        if self.state.journal_file:
            argv.extend(["-f", self.state.journal_file])
        if cat:
            argv.append(f"#{cat}")
        if self.state.search_text:
            for term in self.state.search_text.split():
                if not term.startswith("#"):
                    argv.append(term)

        curses.endwin()
        try:
            from hl.hl_categories_ui import main as cat_main
            cat_main(argv)
        except (SystemExit, Exception):
            logger.debug("Categories UI exited", exc_info=True)
        self.stdscr.clear()
        self.stdscr.refresh()
        curses.curs_set(0)
        self.stdscr.keypad(True)
        self.state.color_map.init_pairs()
        init_colors()


# ── Helpers ──────────────────────────────────────────────────────────────


def _short_category(cat: str) -> str:
    """Extract short display name from category like 'expenses:food:grocery' -> 'grocery'."""
    if not cat:
        return ""
    parts = cat.split(":")
    return parts[-1] if parts else ""


def _safe(stdscr, y: int, x: int, text: str, attr: int = curses.A_NORMAL) -> None:
    """Clip-safe addstr wrapper."""
    h, w = stdscr.getmaxyx()
    if y < 0 or y >= h or x >= w:
        return
    avail = w - x
    if avail <= 0:
        return
    try:
        stdscr.addnstr(y, x, text, avail, attr)
    except curses.error:
        pass


# ── Entry point ──────────────────────────────────────────────────────────

def _build_parser() -> argparse.ArgumentParser:
    return argparse.ArgumentParser(
        prog="hl-calendar",
        description="Searchable calendar TUI for hledger transactions.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            keys:
              /              search (text terms, #category filters)
              Shift+Up       zoom out (day -> week -> month -> quarter -> year)
              Shift+Down     zoom in  (year -> quarter -> month -> week -> day)
              Arrow keys     navigate days within view (month/week/quarter/year)
              h/j/k/l        vim-style navigation
              Enter          drill into day detail; Enter again opens hl cat
              Backspace      back (close overlay / clear search / exit)
              Ctrl+]         toggle category legend panel
              ?              keyboard reference overlay
              t              jump to today
              ESC / q        back (close overlay / clear search / exit)
              Ctrl+C         quit

            examples:
              hl calendar
              hl cal -f main.journal
              hl calendar --scale week
              hl cal --date 2025-06-15
        """),
    )


def _add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("-f", "--file", default="",
                        help="path to hledger journal file")
    parser.add_argument("--scale", choices=["day", "week", "month", "quarter", "year"],
                        default="month", help="initial time scale (default: month)")
    parser.add_argument("--date", default="",
                        help="initial date to focus on (YYYY-MM-DD)")
    parser.add_argument("--search", default="",
                        help="initial search filter (#cat $amt text)")
    parser.add_argument("-v", "--verbose", action="store_true",
                        help="enable verbose logging")
    parser.add_argument("--dry-run", action="store_true",
                        help="read-only mode (default behavior)")


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    _add_arguments(parser)
    args = parser.parse_args(argv)

    level = logging.DEBUG if args.verbose else logging.WARNING
    logging.basicConfig(level=level, format="%(levelname)s: %(message)s",
                        stream=sys.stderr)

    try:
        from hl.hl_journal import resolve_journal, collect_all_transactions
    except ImportError:
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
        from hl.hl_journal import resolve_journal, collect_all_transactions

    journal_file = resolve_journal(args.file)
    if not os.path.isfile(journal_file):
        print(f"Error: File not found: {journal_file}", file=sys.stderr)
        return 1

    txns = collect_all_transactions(journal_file)
    state = CalendarState(txns, journal_file)

    if args.search:
        state.refilter(args.search)

    scale_map = {
        "day": TimeScale.DAY,
        "week": TimeScale.WEEK,
        "month": TimeScale.MONTH,
        "quarter": TimeScale.QUARTER,
        "year": TimeScale.YEAR,
    }
    state.scale = scale_map.get(args.scale, TimeScale.MONTH)
    state.initial_scale = state.scale

    if args.date:
        try:
            state.anchor = _parse_date(args.date)
            state.cursor_date = state.anchor
        except (ValueError, IndexError):
            print(f"Error: Invalid date: {args.date}", file=sys.stderr)
            return 1

    exit_reason = "quit"

    def _run(stdscr):
        nonlocal exit_reason
        ui = CalendarUI(stdscr, state)
        ui.run()
        exit_reason = ui.exit_reason

    try:
        curses.wrapper(_run)
    except (EOFError, KeyboardInterrupt):
        pass

    return 2 if exit_reason == "back" else 0


if __name__ == "__main__":
    sys.exit(main())
