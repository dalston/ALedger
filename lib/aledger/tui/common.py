"""tui.common — shared curses helpers. No journal logic here.

Purpose: curses setup, safe drawing, status/help lines, prompts.
If curses is unavailable (or stdin is not a TTY), callers raise a
one-line AledgerError naming the headless flag instead.
"""
from __future__ import annotations

import sys

from ..core.errors import AledgerError

__all__ = ["require_tty", "curses_or_error", "truncate", "addstr",
           "status", "help_line", "confirm", "prompt", "run",
           "toggle_in_set", "selection_attr"]


def toggle_in_set(selected: set, key) -> bool:
    """Space-toggle `key` in a selection set. Returns new state.
    Shared by every TUI multi-select list (classify today)."""
    if key in selected:
        selected.discard(key)
        return False
    selected.add(key)
    return True


def selection_attr(curses, highlighted: bool, selected: bool) -> int:
    """Row attribute: highlighted = reverse video (the TUI
    analogue of the web cursor colour), selected = bold,
    both = reverse+bold. Mirrors web highlighted/selected."""
    attr = 0
    if highlighted:
        attr |= curses.A_REVERSE
    if selected:
        attr |= curses.A_BOLD
    return attr

HELP_KEYS = "j/k move · q quit · ? help"


def require_tty(headless_hint: str) -> None:
    """Raise unless stdin is a TTY (interactive screen needs one)."""
    if not sys.stdin.isatty():
        raise AledgerError(
            "no-tty",
            f"not a TTY (hint: {headless_hint})")


def curses_or_error(headless_hint: str):
    """Import curses, or raise a one-line error with the headless
    alternative (Windows / minimal builds have no curses)."""
    try:
        import curses
        return curses
    except ImportError as exc:
        raise AledgerError(
            "no-curses",
            f"curses unavailable (hint: {headless_hint})") from exc


def truncate(text: str, width: int) -> str:
    """Clip to width, with an ellipsis when clipped."""
    if len(text) <= width:
        return text
    return text[:max(width - 1, 0)] + "…"


def addstr(stdscr, y: int, x: int, text: str, attr: int = 0) -> None:
    """addstr that never raises on the last row/column."""
    try:
        stdscr.addstr(y, x, text, attr)
    except Exception:  # noqa: BLE001 — bottom-right corner is fine
        pass


def status(stdscr, text: str) -> None:
    """Status line on the last row (inverse video)."""
    import curses
    h, w = stdscr.getmaxyx()
    addstr(stdscr, h - 1, 0, " " * (w - 1), curses.A_REVERSE)
    addstr(stdscr, h - 1, 0, truncate(text, w - 1), curses.A_REVERSE)


def help_line(stdscr, text: str) -> None:
    """Help line on the row above the status line."""
    h, w = stdscr.getmaxyx()
    addstr(stdscr, h - 2, 0, truncate(text, w - 1))


def confirm(stdscr, prompt_text: str) -> bool:
    """Yes/no prompt on the status line. Returns True for y/Y."""
    import curses
    status(stdscr, f"{prompt_text} [y/N] ")
    stdscr.refresh()
    return stdscr.getch() in (ord("y"), ord("Y"))


def prompt(stdscr, prompt_text: str, initial: str = "") -> str | None:
    """One-line text input on the status line. Esc cancels (None)."""
    import curses
    curses.echo()
    curses.curs_set(1)
    try:
        h, w = stdscr.getmaxyx()
        addstr(stdscr, h - 1, 0, " " * (w - 1), curses.A_REVERSE)
        addstr(stdscr, h - 1, 0, truncate(prompt_text, w - 1),
               curses.A_REVERSE)
        stdscr.refresh()
        stdscr.move(h - 1, min(len(prompt_text), w - 2))
        buf = list(initial)
        for ch in initial:
            stdscr.addch(ch)
        while True:
            key = stdscr.getch()
            if key in (27,):  # Esc
                return None
            if key in (10, 13):  # Enter
                return "".join(buf).strip()
            if key in (127, 263, 8):  # Backspace
                if buf:
                    buf.pop()
                    y, x = stdscr.getyx()
                    stdscr.move(y, max(x - 1, 0))
                    stdscr.delch()
                continue
            if 32 <= key < 127:
                buf.append(chr(key))
                stdscr.addch(key)
    finally:
        curses.noecho()
        curses.curs_set(0)


def run(main_fn) -> int:
    """curses.wrapper entry: returns the screen's exit code."""
    import curses
    return curses.wrapper(main_fn)
