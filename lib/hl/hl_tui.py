"""Curses-based TUI launcher for hl subcommands.

When ``hl`` is launched with no arguments (and curses is available), this
module presents an interactive menu of available subcommands with
descriptions, availability status, and the ability to launch any tool
by pressing Enter.

Usage as CLI:
    python -m hl.hl_tui --help
    python -m hl.hl_tui --check-curses

Usage as library:
    from hl.hl_tui import main
    main()
"""
from __future__ import annotations

import argparse
import curses
import importlib
import logging
import os
import subprocess
import sys

from hl.hl_curses_ui import (
    check_term_size, draw_size_warning, enable_mouse,
    draw_status_bar, draw_footer, draw_help_overlay,
    LineEditor,
    COLOR_STATUS_BAR,
)
from hl.hl_themes import (
    apply_shared_theme,
    CP_SH_STATUS_BAR, CP_SH_CURSOR,
)

__all__ = [
    'LauncherTUI',
    'run_launcher',
    'main',
]

logger = logging.getLogger(__name__)

# ── Command registry ────────────────────────────────────────────────────

from hl.hl_commands import COMMANDS as _ALL_COMMANDS
COMMANDS: list[dict] = list(_ALL_COMMANDS)

# ── Color constants ─────────────────────────────────────────────────────

_C_NORMAL = 0
_C_GREEN = 1
_C_RED = 2
_C_YELLOW = 3
_C_CYAN = 4
_C_BLUE = 5
_C_DIM = 7
_C_STATUS = CP_SH_STATUS_BAR
_C_CURSOR = CP_SH_CURSOR


def _init_colors() -> None:
    curses.use_default_colors()
    curses.init_pair(_C_GREEN, curses.COLOR_GREEN, -1)
    curses.init_pair(_C_RED, curses.COLOR_RED, -1)
    curses.init_pair(_C_YELLOW, curses.COLOR_YELLOW, -1)
    curses.init_pair(_C_CYAN, curses.COLOR_CYAN, -1)
    curses.init_pair(_C_BLUE, curses.COLOR_BLUE, -1)
    curses.init_pair(_C_DIM, curses.COLOR_WHITE, -1)
    apply_shared_theme()


def _safe_addstr(win, y: int, x: int, text: str,
                 attr: int = curses.A_NORMAL) -> None:
    h, w = win.getmaxyx()
    if y < 0 or y >= h or x >= w:
        return
    avail = w - x
    if avail <= 0:
        return
    try:
        win.addnstr(y, x, text, avail, attr)
    except curses.error:
        pass


# ── Availability probing ────────────────────────────────────────────────

def _probe_commands() -> list[tuple[dict, bool]]:
    results = []
    for cmd in COMMANDS:
        try:
            importlib.import_module(cmd['module'])
            available = True
        except ImportError:
            available = False
        results.append((cmd, available))
    return results


# ── Display row types ───────────────────────────────────────────────────

_ROW_TUI = 'tui'
_ROW_PROC = 'processing'
_ROW_WEB = 'web'
_ROW_SVC = 'service'
_ROW_UTIL = 'utility'
_ROW_HEADER = 'header'

_WEB_ITEMS: list[dict] = [
    {'name': 'open',    'action': 'web_open',
     'summary': 'Open in browser',
     'detail': 'Start hl web if needed and open in the default browser.'},
    {'name': 'status',  'action': 'web_status',
     'summary': 'Show server status',
     'detail': 'Show whether hl web is running, its PID, and URL.'},
    {'name': 'start',   'action': 'web_start',
     'summary': 'Start web server',
     'detail': 'Start the hl web server as a background daemon.'},
    {'name': 'stop',    'action': 'web_stop',
     'summary': 'Stop web server',
     'detail': 'Stop the running hl web server.'},
    {'name': 'restart', 'action': 'web_restart',
     'summary': 'Restart web server',
     'detail': 'Stop and restart the hl web server.'},
    {'name': 'logs',    'action': 'web_logs',
     'summary': 'View server logs',
     'detail': 'Open the hl web log file in $EDITOR (or vim/vi).'},
]


_SERVICE_NAMES = {
    'web', 'mcp-server', 'workflow-scheduler', 'download', 'record',
}
_UTILITY_NAMES = {
    'completions', 'git', 'backup', 'budget', 'report',
}


def _build_display_rows(commands: list[tuple[dict, bool]]) -> list[dict]:
    """Build a flat list of display rows with section headers.

    Returns list of dicts with keys:
        kind: 'header' | 'tui' | 'processing' | 'service' | 'utility'
        cmd: command dict (absent for headers)
        available: bool (absent for headers)
        label: str (for headers)
        selectable: bool
    """
    tui = [(c, a) for c, a in commands if c.get('type') == 'tui']
    proc = [(c, a) for c, a in commands
            if c.get('type') != 'tui'
            and c['name'] not in _SERVICE_NAMES
            and c['name'] not in _UTILITY_NAMES]
    svcs = [(c, a) for c, a in commands
            if c['name'] in _SERVICE_NAMES]
    utils = [(c, a) for c, a in commands
             if c['name'] in _UTILITY_NAMES]
    rows: list[dict] = []

    if tui:
        rows.append({'kind': _ROW_HEADER, 'label': 'TUI',
                     'selectable': False})
        for cmd, avail in tui:
            rows.append({'kind': _ROW_TUI, 'cmd': cmd,
                         'available': avail, 'selectable': avail})

    rows.append({'kind': _ROW_HEADER, 'label': '', 'selectable': False})
    rows.append({'kind': _ROW_HEADER, 'label': 'WEB',
                 'selectable': False})
    for item in _WEB_ITEMS:
        rows.append({'kind': _ROW_WEB, 'cmd': item, 'available': True,
                     'selectable': True})

    if proc:
        rows.append({'kind': _ROW_HEADER, 'label': '',
                     'selectable': False})
        rows.append({'kind': _ROW_HEADER,
                     'label': 'CLI PROCESSING  (run from terminal)',
                     'selectable': False})
        for cmd, avail in proc:
            rows.append({'kind': _ROW_PROC, 'cmd': cmd,
                         'available': avail, 'selectable': avail})

    if svcs:
        rows.append({'kind': _ROW_HEADER, 'label': '',
                     'selectable': False})
        rows.append({'kind': _ROW_HEADER,
                     'label': 'SERVICES  (background / automation)',
                     'selectable': False})
        for cmd, avail in svcs:
            rows.append({'kind': _ROW_SVC, 'cmd': cmd,
                         'available': avail, 'selectable': avail})

    if utils:
        rows.append({'kind': _ROW_HEADER, 'label': '',
                     'selectable': False})
        rows.append({'kind': _ROW_HEADER,
                     'label': 'CLI UTILITIES',
                     'selectable': False})
        for cmd, avail in utils:
            rows.append({'kind': _ROW_UTIL, 'cmd': cmd,
                         'available': avail, 'selectable': avail})

    return rows


# ── TUI class ───────────────────────────────────────────────────────────

class LauncherTUI:
    """Curses-based navigable command launcher."""

    def __init__(self, stdscr):
        self.stdscr = stdscr
        self.commands = _probe_commands()
        self.rows = _build_display_rows(self.commands)
        self.cursor = self._first_selectable()
        self.scroll_offset = 0
        self.running = True
        self.launch_cmd: dict | None = None
        self.show_help = False
        self.search_mode = False
        self.search_editor = LineEditor()

        _init_colors()
        curses.curs_set(0)
        self.stdscr.keypad(True)
        self.stdscr.timeout(-1)
        enable_mouse()

    def _first_selectable(self) -> int:
        for i, row in enumerate(self.rows):
            if row['selectable']:
                return i
        return 0

    def _next_selectable(self, pos: int, direction: int) -> int:
        n = len(self.rows)
        candidate = pos + direction
        while 0 <= candidate < n:
            if self.rows[candidate]['selectable']:
                return candidate
            candidate += direction
        return pos

    def run(self) -> dict | None:
        while self.running:
            self._draw()
            self._handle_input()
        return self.launch_cmd

    # -- Drawing -----------------------------------------------------------

    def _draw(self):
        self.stdscr.erase()
        h, w = self.stdscr.getmaxyx()
        if not check_term_size(self.stdscr):
            draw_size_warning(self.stdscr)
            return

        self._draw_header(w)
        self._draw_list(h, w)
        self._draw_detail(h, w)
        self._draw_footer(h, w)
        if self.show_help:
            self._draw_help(h, w)

        self.stdscr.noutrefresh()
        curses.doupdate()

    def _draw_header(self, w: int):
        title = 'hl — hledger interactive tools'
        draw_status_bar(
            self.stdscr, 0,
            left=title,
            pair=COLOR_STATUS_BAR,
        )

    def _draw_list(self, h: int, w: int):
        list_top = 2
        list_h = h - 6
        if list_h < 1:
            return

        if self.cursor < self.scroll_offset:
            self.scroll_offset = self.cursor
        elif self.cursor >= self.scroll_offset + list_h:
            self.scroll_offset = self.cursor - list_h + 1

        for i in range(list_h):
            idx = self.scroll_offset + i
            if idx >= len(self.rows):
                break
            row = self.rows[idx]
            y = list_top + i

            if row['kind'] == _ROW_HEADER:
                _safe_addstr(self.stdscr, y, 2, row['label'],
                             curses.color_pair(_C_CYAN) | curses.A_BOLD)
                continue

            cmd = row['cmd']
            available = row['available']
            kind = row['kind']
            is_selected = idx == self.cursor

            dot = '●' if available else '○'
            is_web = kind == _ROW_WEB
            name = f'hl web {cmd["name"]}' if is_web else f'hl {cmd["name"]}'
            aliases = ''
            alias_list = cmd.get('aliases', [])
            if alias_list:
                aliases = f'  ({", ".join(alias_list)})'

            if is_selected:
                _safe_addstr(self.stdscr, y, 0, ' ' * w,
                             curses.color_pair(_C_CURSOR))
                sel_dot = '●' if (kind == _ROW_TUI or is_web) else '·'
                _safe_addstr(self.stdscr, y, 4, sel_dot,
                             curses.color_pair(_C_CURSOR))
                _safe_addstr(self.stdscr, y, 6, name,
                             curses.color_pair(_C_CURSOR) | curses.A_BOLD)
                col2 = 24
                summary = cmd['summary']
                if aliases:
                    summary += aliases
                _safe_addstr(self.stdscr, y, col2, summary,
                             curses.color_pair(_C_CURSOR))
            elif kind == _ROW_TUI or is_web:
                dot_attr = (curses.color_pair(_C_GREEN) if available
                            else curses.color_pair(_C_RED) | curses.A_DIM)
                _safe_addstr(self.stdscr, y, 4, dot, dot_attr)
                _safe_addstr(self.stdscr, y, 6, name,
                             curses.A_BOLD if available else curses.A_DIM)
                col2 = 24
                summary = cmd['summary']
                if aliases:
                    summary += aliases
                attr = curses.A_NORMAL if available else curses.A_DIM
                _safe_addstr(self.stdscr, y, col2, summary, attr)
            else:
                _safe_addstr(self.stdscr, y, 4, '·',
                             curses.color_pair(_C_GREEN) if available
                             else curses.A_DIM)
                _safe_addstr(self.stdscr, y, 6, name,
                             curses.A_NORMAL if available else curses.A_DIM)
                col2 = 24
                summary = cmd['summary']
                if aliases:
                    summary += aliases
                _safe_addstr(self.stdscr, y, col2, summary,
                             curses.A_NORMAL if available else curses.A_DIM)

        n_rows = len(self.rows)
        if n_rows > list_h:
            pct = (self.cursor + 1) / n_rows
            bar_y = list_top + int(pct * (list_h - 1))
            _safe_addstr(self.stdscr, bar_y, w - 1, '█',
                         curses.color_pair(_C_DIM))

    def _draw_detail(self, h: int, w: int):
        detail_y = h - 4
        if detail_y < 3:
            return

        row = self.rows[self.cursor]
        if row['kind'] == _ROW_HEADER:
            return

        cmd = row['cmd']
        available = row['available']
        kind = row['kind']
        is_web = kind == _ROW_WEB

        if is_web:
            status = 'Enter → run'
        elif kind == _ROW_TUI:
            status = 'available' if available else 'not installed'
        else:
            status = 'Enter → show help' if available else 'not installed'
        status_color = (_C_GREEN if available else _C_RED)

        label = f'hl web {cmd["name"]}' if is_web else f'hl {cmd["name"]}'
        _safe_addstr(self.stdscr, detail_y, 2, label, curses.A_BOLD)
        status_x = 2 + len(label) + 2
        _safe_addstr(self.stdscr, detail_y, status_x,
                     f'[{status}]',
                     curses.color_pair(status_color))

        detail = cmd.get('detail', cmd['summary'])
        if kind in (_ROW_PROC, _ROW_SVC, _ROW_UTIL):
            detail = f'hl {cmd["name"]} [OPTIONS]  —  {detail}'
        max_detail = w - 4
        if len(detail) > max_detail:
            detail = detail[:max_detail - 2] + '..'
        _safe_addstr(self.stdscr, detail_y + 1, 2, detail,
                     curses.color_pair(_C_DIM))

    _HELP_SECTIONS = [
        ('Navigation', [
            ('j / \u2193', 'Move down'),
            ('k / \u2191', 'Move up'),
            ('g / Home', 'First item'),
            ('G / End', 'Last item'),
            ('PgUp/PgDn', 'Page up/down'),
            ('Enter', 'Launch selected'),
        ]),
        ('General', [
            ('/', 'Search / filter'),
            ('?', 'Toggle help'),
            ('q / Esc', 'Quit'),
        ]),
    ]

    _FOOTER_ITEMS = [
        ('\u2191\u2193', 'navigate'),
        ('Enter', 'launch'),
        ('/', 'search'),
        ('?', 'help'),
        ('q', 'quit'),
    ]

    def _draw_footer(self, h: int, w: int):
        y = h - 1
        if self.search_mode:
            attr = curses.color_pair(_C_STATUS)
            _safe_addstr(self.stdscr, y, 0, ' ' * w, attr)
            _safe_addstr(self.stdscr, y, 1, '/',
                         attr | curses.A_BOLD)
            text = self.search_editor.text
            col = 2
            _safe_addstr(self.stdscr, y, col, text, attr)
            cx = col + self.search_editor.cursor
            if cx < w:
                try:
                    self.stdscr.move(y, cx)
                    curses.curs_set(1)
                except curses.error:
                    pass
        else:
            try:
                curses.curs_set(0)
            except curses.error:
                pass
            draw_footer(self.stdscr, y, self._FOOTER_ITEMS)

    def _draw_help(self, h: int, w: int):
        draw_help_overlay(
            self.stdscr, 'Keyboard Shortcuts',
            self._HELP_SECTIONS,
        )

    # -- Input handling ----------------------------------------------------

    def _handle_input(self):
        try:
            key = self.stdscr.getch()
        except KeyboardInterrupt:
            self.running = False
            return

        if self.search_mode:
            self._handle_search_key(key)
            return

        if self.show_help:
            self.show_help = False
            return

        if key == curses.KEY_RESIZE:
            self.stdscr.clear()
            if not check_term_size(self.stdscr):
                draw_size_warning(self.stdscr)
            return

        if key == curses.KEY_MOUSE:
            self._handle_mouse()
            return

        handler = self._KEY_MAP.get(key)
        if handler is not None:
            handler(self)

    _KEY_MAP: dict[int, object] = {}

    @staticmethod
    def _nav_up(self):
        self.cursor = self._next_selectable(self.cursor, -1)

    @staticmethod
    def _nav_down(self):
        self.cursor = self._next_selectable(self.cursor, 1)

    @staticmethod
    def _nav_home(self):
        self.cursor = self._first_selectable()

    @staticmethod
    def _nav_end(self):
        for i in range(len(self.rows) - 1, -1, -1):
            if self.rows[i]['selectable']:
                self.cursor = i
                break

    @staticmethod
    def _nav_pgup(self):
        h, _ = self.stdscr.getmaxyx()
        page = max(1, h - 8)
        target = max(0, self.cursor - page)
        while target >= 0 and not self.rows[target]['selectable']:
            target -= 1
        if target >= 0:
            self.cursor = target

    @staticmethod
    def _nav_pgdn(self):
        h, _ = self.stdscr.getmaxyx()
        page = max(1, h - 8)
        target = min(len(self.rows) - 1, self.cursor + page)
        while target < len(self.rows):
            if self.rows[target]['selectable']:
                break
            target += 1
        if target < len(self.rows):
            self.cursor = target

    @staticmethod
    def _do_select(self):
        row = self.rows[self.cursor]
        if row['selectable']:
            self.launch_cmd = row['cmd']
            self.running = False

    @staticmethod
    def _do_quit(self):
        self.running = False

    @staticmethod
    def _do_help(self):
        self.show_help = not self.show_help

    @staticmethod
    def _do_search(self):
        self.search_mode = True
        self.search_editor.text = ''
        self.search_editor.cursor = 0

    def _handle_mouse(self):
        try:
            _, mx, my, _, bstate = curses.getmouse()
        except curses.error:
            return
        h, _ = self.stdscr.getmaxyx()
        list_top = 2
        list_h = h - 6
        if bstate & curses.BUTTON4_PRESSED:
            self.cursor = self._next_selectable(self.cursor, -1)
        elif bstate & curses.BUTTON5_PRESSED:
            self.cursor = self._next_selectable(self.cursor, 1)
        elif bstate & (
            curses.BUTTON1_CLICKED | curses.BUTTON1_DOUBLE_CLICKED
        ):
            if list_top <= my < list_top + list_h:
                idx = self.scroll_offset + (my - list_top)
                if 0 <= idx < len(self.rows):
                    if self.rows[idx]['selectable']:
                        self.cursor = idx
                        if bstate & curses.BUTTON1_DOUBLE_CLICKED:
                            self.launch_cmd = self.rows[idx]['cmd']
                            self.running = False

    def _handle_search_key(self, key: int):
        if key in (27,):  # Escape
            self.search_mode = False
            self._apply_filter('')
            return
        if key in (ord('\n'), curses.KEY_ENTER, 10, 13):
            self.search_mode = False
            return
        self.search_editor.handle_key(key)
        self._apply_filter(self.search_editor.text)

    def _apply_filter(self, query: str):
        if not query:
            self.rows = _build_display_rows(self.commands)
        else:
            q = query.lower()
            filtered = [
                (c, a) for c, a in self.commands
                if q in c['name'].lower()
                or q in c.get('summary', '').lower()
                or any(q in alias.lower() for alias in c.get('aliases', []))
            ]
            self.rows = _build_display_rows(filtered)
        self.cursor = self._first_selectable()
        self.scroll_offset = 0


# ── Key map (populated after class body so method refs resolve) ──────────

LauncherTUI._KEY_MAP = {
    curses.KEY_UP: LauncherTUI._nav_up,
    ord('k'): LauncherTUI._nav_up,
    curses.KEY_DOWN: LauncherTUI._nav_down,
    ord('j'): LauncherTUI._nav_down,
    curses.KEY_HOME: LauncherTUI._nav_home,
    ord('g'): LauncherTUI._nav_home,
    curses.KEY_END: LauncherTUI._nav_end,
    ord('G'): LauncherTUI._nav_end,
    curses.KEY_PPAGE: LauncherTUI._nav_pgup,
    curses.KEY_NPAGE: LauncherTUI._nav_pgdn,
    ord('\n'): LauncherTUI._do_select,
    curses.KEY_ENTER: LauncherTUI._do_select,
    10: LauncherTUI._do_select,
    13: LauncherTUI._do_select,
    ord('q'): LauncherTUI._do_quit,
    27: LauncherTUI._do_quit,
    curses.KEY_BACKSPACE: LauncherTUI._do_quit,
    127: LauncherTUI._do_quit,
    8: LauncherTUI._do_quit,
    ord('?'): LauncherTUI._do_help,
    ord('/'): LauncherTUI._do_search,
}


# ── Public API ──────────────────────────────────────────────────────────

def run_launcher() -> dict | None:
    """Run the TUI launcher, returning the selected command dict or None."""
    def _inner(stdscr):
        tui = LauncherTUI(stdscr)
        return tui.run()
    return curses.wrapper(_inner)


# ── Web action execution ─────────────────────────────────────────────


def _execute_web_action(action: str) -> int:
    """Execute a web menu action, returning exit code."""
    from hl.hl_web import (
        get_log_file_path, start_and_open,
        _action_status, _action_stop, _action_start, _action_restart,
        _load_web_config, _DEFAULT_HOST,
    )

    def _start_daemon() -> int:
        cfg = _load_web_config()
        return _action_start(
            host=_DEFAULT_HOST,
            port=cfg["port"],
            journal=None,
            whitelist_entries=cfg["whitelist_ips"],
            daemon=True,
            verbose=False,
        )

    def _restart_daemon() -> int:
        cfg = _load_web_config()
        return _action_restart(
            host=_DEFAULT_HOST,
            port=cfg["port"],
            journal=None,
            whitelist_entries=cfg["whitelist_ips"],
            daemon=True,
            verbose=False,
        )

    if action == 'web_open':
        return start_and_open()

    if action == 'web_status':
        return _action_status()

    if action == 'web_start':
        return _start_daemon()

    if action == 'web_stop':
        return _action_stop()

    if action == 'web_restart':
        return _restart_daemon()

    if action == 'web_logs':
        log_path = get_log_file_path()
        if not os.path.isfile(log_path):
            print(f"Log file not found: {log_path}", file=sys.stderr)
            return 1
        editor = os.environ.get('EDITOR') or 'vim'
        try:
            return subprocess.call([editor, log_path])
        except FileNotFoundError:
            try:
                return subprocess.call(['vi', log_path])
            except FileNotFoundError:
                print("Error: no editor found ($EDITOR, vim, vi)",
                      file=sys.stderr)
                return 1

    return 1


# ── CLI ─────────────────────────────────────────────────────────────────

def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog='hl',
        description='TUI launcher for hledger interactive tools.',
    )
    p.add_argument(
        '--check-curses', action='store_true',
        help='check whether curses is available and exit',
    )
    p.add_argument(
        '--list', action='store_true',
        help='list all commands with availability and exit',
    )
    return p


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)

    if args.check_curses:
        try:
            import curses as _curses_check  # noqa: F811
            del _curses_check
            print('curses: available')
            return 0
        except ImportError:
            print('curses: not available')
            return 1

    if args.list:
        commands = _probe_commands()
        for cmd, available in commands:
            dot = '●' if available else '○'
            aliases = ''
            if cmd['aliases']:
                aliases = f'  ({", ".join(cmd["aliases"])})'
            print(f'  {dot}  hl {cmd["name"]:<16s} {cmd["summary"]}{aliases}')
        return 0

    while True:
        selected = run_launcher()
        if selected is None:
            return 0

        action = selected.get('action')
        if action:
            _execute_web_action(action)
            input("\nPress Enter to continue...")
            continue

        mod = importlib.import_module(selected['module'])
        main_fn = getattr(mod, 'main', None)
        if main_fn is None:
            print(f"hl: module '{selected['module']}' has no main() function",
                  file=sys.stderr)
            return 1
        try:
            return main_fn([]) or 0
        except KeyboardInterrupt:
            print()
            return 130
        except SystemExit as exc:
            return exc.code if isinstance(exc.code, int) else 0


if __name__ == '__main__':
    sys.exit(main())
