"""Meta-tests for the TUI harness itself.

Boots a tiny dummy curses program, sends a keystroke, asserts the
captured screen contains the painted text and that the program exited
cleanly.
"""

from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from _tui_harness import (  # noqa: E402
    HarnessUnavailable,
    harness_available,
    run_tui,
)

pytestmark = [
    pytest.mark.tui,
    pytest.mark.skipif(not harness_available(),
                       reason="no working pty available"),
]


def _dummy_app(stdscr):
    """5-line dummy curses program: paints lines, waits for 'q'."""
    import curses
    curses.curs_set(0)
    stdscr.clear()
    stdscr.addstr(0, 0, "HELLO HARNESS")
    stdscr.addstr(1, 0, "line two")
    stdscr.addstr(2, 0, "line three")
    stdscr.addstr(3, 0, "line four")
    stdscr.addstr(4, 0, "press q to quit")
    stdscr.refresh()
    while True:
        ch = stdscr.getch()
        if ch in (ord('q'), ord('Q'), 27):
            return
        if ch == -1:
            continue


def test_harness_captures_paint_and_quits():
    result = run_tui(_dummy_app, [b"q"], rows=10, cols=40)
    assert result.exception is None, f"target raised: {result.exception!r}"
    assert "HELLO HARNESS" in result.screen
    assert "press q to quit" in result.screen


def test_harness_handles_multiple_keys():
    captured = {"keys": []}

    def app(stdscr):
        import curses
        curses.curs_set(0)
        stdscr.clear()
        stdscr.addstr(0, 0, "READY")
        stdscr.refresh()
        while True:
            ch = stdscr.getch()
            if ch == -1:
                continue
            captured["keys"].append(ch)
            if ch in (ord('q'), 27):
                return
            stdscr.addstr(1, 0, f"got {ch}      ")
            stdscr.refresh()

    result = run_tui(app, [b"a", b"b", b"q"], rows=10, cols=40)
    assert result.exception is None
    assert "READY" in result.screen


def test_harness_unavailable_class_exists():
    # Smoke-check that the exception class is exported.
    assert issubclass(HarnessUnavailable, RuntimeError)
