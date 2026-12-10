"""Tests for hl.hl_curses_ui — shared curses drawing utilities."""
from __future__ import annotations

from decimal import Decimal
from unittest import mock

import curses

import pytest

from hl.hl_curses_ui import (
    COLOR_POPUP,
    COLOR_POPUP_BORDER,
    COLOR_STATUS_BAR,
    draw_footer,
    draw_help_overlay,
    draw_status_bar,
    format_amount,
    help_lines_to_sections,
    safe_addstr,
    truncate,
    truncate_start,
)


# ── Fixtures ─────────────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def _mock_color_pair():
    """Patch curses.color_pair so it works without initscr."""
    with mock.patch.object(curses, "color_pair", side_effect=lambda n: n):
        yield


@pytest.fixture()
def stdscr():
    """Return a mock curses window (24 rows x 80 cols)."""
    scr = mock.MagicMock()
    scr.getmaxyx.return_value = (24, 80)
    return scr


@pytest.fixture()
def small_scr():
    """Return a mock curses window (10 rows x 30 cols)."""
    scr = mock.MagicMock()
    scr.getmaxyx.return_value = (10, 30)
    return scr


# ── Pure helpers ─────────────────────────────────────────────────────────


class TestTruncate:
    def test_short_string_unchanged(self):
        assert truncate("hello", 10) == "hello"

    def test_exact_length(self):
        assert truncate("hello", 5) == "hello"

    def test_truncated(self):
        assert truncate("hello world", 7) == "hello.."

    def test_very_short_maxlen(self):
        assert truncate("hello", 2) == "he"

    def test_maxlen_three(self):
        assert truncate("hello", 3) == "hel"

    def test_empty(self):
        assert truncate("", 5) == ""


class TestTruncateStart:
    def test_short_string_unchanged(self):
        assert truncate_start("hello", 10) == "hello"

    def test_exact_length(self):
        assert truncate_start("hello", 5) == "hello"

    def test_truncated(self):
        assert truncate_start("hello world", 7) == "..world"

    def test_very_short_maxlen(self):
        assert truncate_start("hello", 2) == "lo"

    def test_maxlen_three(self):
        assert truncate_start("hello", 3) == "llo"


class TestFormatAmount:
    def test_zero(self):
        assert format_amount(Decimal("0")) == "$0.00"

    def test_positive(self):
        assert format_amount(Decimal("1234.56")) == "$1,234.56"

    def test_negative(self):
        assert format_amount(Decimal("-42.10")) == "$-42.10"

    def test_small_cents(self):
        assert format_amount(Decimal("0.05")) == "$0.05"

    def test_thousands_separator(self):
        assert format_amount(Decimal("1000000")) == "$1,000,000.00"


# ── safe_addstr ──────────────────────────────────────────────────────────


class TestSafeAddstr:
    def test_basic_write(self, stdscr):
        safe_addstr(stdscr, 0, 0, "hello")
        stdscr.addnstr.assert_called_once()

    def test_out_of_bounds_row(self, stdscr):
        safe_addstr(stdscr, 30, 0, "hello")
        stdscr.addnstr.assert_not_called()

    def test_out_of_bounds_col(self, stdscr):
        safe_addstr(stdscr, 0, 80, "hello")
        stdscr.addnstr.assert_not_called()

    def test_negative_row(self, stdscr):
        safe_addstr(stdscr, -1, 0, "hello")
        stdscr.addnstr.assert_not_called()

    def test_clips_to_width(self, stdscr):
        safe_addstr(stdscr, 0, 75, "hello world")
        args = stdscr.addnstr.call_args[0]
        assert args[3] == 5  # 80 - 75 = 5 chars available


# ── draw_status_bar ──────────────────────────────────────────────────────


class TestDrawStatusBar:
    def test_basic(self, stdscr):
        draw_status_bar(stdscr, 0, left="Title", right="v1.0")
        stdscr.addnstr.assert_called_once()
        text = stdscr.addnstr.call_args[0][2]
        assert text.startswith(" Title")
        assert text.rstrip().endswith("v1.0")
        assert len(text) == 80

    def test_left_only(self, stdscr):
        draw_status_bar(stdscr, 5, left="Status")
        text = stdscr.addnstr.call_args[0][2]
        assert " Status" in text
        assert len(text) == 80

    def test_out_of_bounds(self, stdscr):
        draw_status_bar(stdscr, 24)
        stdscr.addnstr.assert_not_called()

    def test_negative_row(self, stdscr):
        draw_status_bar(stdscr, -1)
        stdscr.addnstr.assert_not_called()

    def test_small_terminal(self, small_scr):
        draw_status_bar(small_scr, 0, left="A" * 20, right="B" * 20)
        text = small_scr.addnstr.call_args[0][2]
        assert len(text[:30]) <= 30


# ── draw_footer ──────────────────────────────────────────────────────────


class TestDrawFooter:
    def test_renders_keys(self, stdscr):
        items = [("q", "Quit"), ("?", "Help")]
        draw_footer(stdscr, 23, items)
        calls = stdscr.addnstr.call_args_list
        assert len(calls) >= 4  # key + desc for each item

    def test_out_of_bounds(self, stdscr):
        draw_footer(stdscr, 30, [("q", "Quit")])
        stdscr.addnstr.assert_not_called()

    def test_truncates_to_width(self, small_scr):
        items = [("a", "Aaaa"), ("b", "Bbbb"), ("c", "Cccc"),
                 ("d", "Dddd"), ("e", "Eeee"), ("f", "Ffff")]
        draw_footer(small_scr, 5, items)
        for call in small_scr.addnstr.call_args_list:
            col = call[0][1]
            assert col < 30

    def test_empty_items(self, stdscr):
        draw_footer(stdscr, 23, [])
        stdscr.addnstr.assert_not_called()

    def test_bg_attr_fills_row(self, stdscr):
        draw_footer(stdscr, 23, [("q", "Quit")], bg_attr=curses.A_REVERSE)
        first = stdscr.addnstr.call_args_list[0]
        assert first[0][0] == 23
        assert first[0][1] == 0
        assert first[0][2] == ' ' * 80
        assert first[0][4] == curses.A_REVERSE

    def test_bg_attr_ors_into_key_desc(self, stdscr):
        draw_footer(
            stdscr, 23, [("q", "Quit")],
            key_attr=curses.A_BOLD, desc_attr=curses.A_DIM,
            bg_attr=curses.A_REVERSE,
        )
        calls = stdscr.addnstr.call_args_list
        key_call = calls[1]
        desc_call = calls[2]
        assert key_call[0][4] == curses.A_REVERSE | curses.A_BOLD
        assert desc_call[0][4] == curses.A_REVERSE | curses.A_DIM

    def test_no_bg_attr_no_row_fill(self, stdscr):
        draw_footer(stdscr, 23, [("q", "Quit")])
        first = stdscr.addnstr.call_args_list[0]
        assert first[0][2] != ' ' * 80


# ── draw_help_overlay ────────────────────────────────────────────────────


class TestDrawHelpOverlay:
    def test_renders_sections(self, stdscr):
        sections = [
            ("Navigation", [("j/k", "Up/Down"), ("g/G", "Top/Bottom")]),
            ("Actions", [("Enter", "Select"), ("q", "Close")]),
        ]
        draw_help_overlay(stdscr, "Help", sections)
        assert stdscr.addnstr.call_count > 0
        texts = [c[0][2] for c in stdscr.addnstr.call_args_list]
        assert any("Help" in t for t in texts)

    def test_small_terminal(self, small_scr):
        sections = [
            ("Nav", [("j", "Down"), ("k", "Up")]),
        ]
        draw_help_overlay(small_scr, "Help", sections)
        assert small_scr.addnstr.call_count > 0

    def test_empty_sections(self, stdscr):
        draw_help_overlay(stdscr, "Help", [])
        assert stdscr.addnstr.call_count > 0

    def test_many_bindings_clipped(self, small_scr):
        bindings = [(f"key{i}", f"desc{i}") for i in range(50)]
        sections = [("Big", bindings)]
        draw_help_overlay(small_scr, "Help", sections)
        assert small_scr.addnstr.call_count > 0


# ── help_lines_to_sections ────────────────────────────────────────────────


class TestHelpLinesToSections:
    def test_mixin_format(self):
        lines = [
            ('Navigation', ''),
            ('  j/k', 'Move up/down'),
            ('  g/G', 'Top/Bottom'),
            ('', ''),
            ('Actions', ''),
            ('  c', 'Set category'),
        ]
        sections = help_lines_to_sections(lines)
        assert len(sections) == 2
        assert sections[0][0] == 'Navigation'
        assert sections[0][1] == [('j/k', 'Move up/down'), ('g/G', 'Top/Bottom')]
        assert sections[1][0] == 'Actions'
        assert sections[1][1] == [('c', 'Set category')]

    def test_calendar_format(self):
        lines = [
            ('Navigation', None),
            ('', None),
            ('h / ←', 'Move left'),
            ('l / →', 'Move right'),
            ('', None),
            ('Search', None),
            ('', None),
            ('/', 'Open search'),
        ]
        sections = help_lines_to_sections(lines)
        assert len(sections) == 2
        assert sections[0][0] == 'Navigation'
        assert sections[0][1] == [('h / ←', 'Move left'), ('l / →', 'Move right')]
        assert sections[1][0] == 'Search'
        assert sections[1][1] == [('/', 'Open search')]

    def test_empty_input(self):
        assert help_lines_to_sections([]) == []

    def test_bindings_before_heading(self):
        lines = [
            ('  j', 'Down'),
            ('Navigation', ''),
            ('  k', 'Up'),
        ]
        sections = help_lines_to_sections(lines)
        assert len(sections) == 2
        assert sections[0] == ('', [('j', 'Down')])
        assert sections[1] == ('Navigation', [('k', 'Up')])
