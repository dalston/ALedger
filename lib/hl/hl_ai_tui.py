"""Curses-based TUI chat interface for hledger-ai.

Usage as CLI:
    python -m hl.hl_ai_tui --help
    python -m hl.hl_ai_tui --check-curses

Usage as library:
    from hl.hl_ai_tui import run_chat_tui
    run_chat_tui(config)
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.error

try:
    import curses
except ImportError:
    curses = None  # type: ignore[assignment]

from hl.hl_ai_config import persist_config, persist_expert_command
from hl.hl_ai_session import SessionDB
from hl.hl_ai_markdown import (
    ANSI_BOLD, ANSI_DIM, ANSI_RESET, ANSI_YELLOW, ANSI_GREEN, ANSI_CYAN,
    ANSI_BLUE, ANSI_MAGENTA,
    detect_terminal_bg, render_markdown, format_elapsed,
)
from hl.hl_ai_engine import (
    MCP_SERVERS, _mcp_state, active_tools, parse_slash_command,
    handle_mcp_command, handle_session_command,
    match_expert_command, run_expert_command,
    DEFAULT_SYSTEM_PROMPT, build_system_prompt, MAX_TOOL_ROUNDS,
    QueryCancelled,
    chat_completion, process_tool_calls, fetch_available_models,
    ping_endpoint, format_ping_result,
    expand_shorthand_flags, configure_mcp,
)
from hl.hl_mcp_hledger import build_hledger_cmd
from hl.hl_ai_sysmon import SysMonitor, format_uptime, AVAILABLE as _SYSMON_AVAILABLE
from hl.hl_themes import apply_theme, list_themes, DEFAULT_THEME
from hl.hl_ai_commands import (
    PALETTE_COMMANDS, SET_SUBCOMMANDS, MCP_SUBCOMMANDS, SESSION_SUBCOMMANDS,
    HELP_COMMANDS, HELP_TOPICS, HELP_COMPLETIONS, HELP_TOPIC_NAMES,
    HELP_COMMAND_NAMES, SHORTCUT_CATEGORIES, SLASH_COMMANDS,
    resolve_command_prefix, categorize_expert_cmd, format_shortcut_help,
    format_tool_output,
)

__all__ = [
    "ChatTUI",
    "run_chat_tui",
    "main",
]

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Curses utility functions
# ---------------------------------------------------------------------------

def _wcswidth(s: str) -> int:
    w = 0
    for ch in s:
        cw = unicodedata.east_asian_width(ch)
        w += 2 if cw in ('W', 'F') else 1
    return w


def _strip_ansi(text: str) -> str:
    return re.sub(r'\033\[[0-9;]*m', '', text)


def _parse_ansi_segments(text):
    parts = re.split(r'(\033\[[0-9;]*m)', text)
    attr = curses.A_NORMAL
    segments = []
    for part in parts:
        if not part:
            continue
        m = re.match(r'\033\[([0-9;]*)m', part)
        if m:
            attr = _ansi_codes_to_curses(m.group(1), attr)
        else:
            segments.append((part, attr))
    return segments


CP_STATUS = 1
CP_USER = 2
CP_ASSISTANT = 3
CP_SYSTEM = 4
CP_TOOL = 5
CP_INPUT_LABEL = 6
CP_RULE = 7
CP_OVERLAY_BG = 8
CP_OVERLAY_SEL = 9
CP_OVERLAY_KEY = 10
CP_OVERLAY_DIM = 11
CP_SCROLL_IND = 12
CP_DASH_LABEL = 13
CP_DASH_BAR_CPU = 14
CP_DASH_BAR_MEM = 15
CP_DASH_BAR_SWP = 16
CP_DASH_DIM = 17
_DYNAMIC_PAIR_START = 30
SIDEBAR_W = 26

_curses_color_pairs: dict[tuple[int, int], int] = {}
_next_pair_id = [_DYNAMIC_PAIR_START]


def _get_color_pair(fg: int, bg: int = -1) -> int:
    key = (fg, bg)
    if key in _curses_color_pairs:
        return curses.color_pair(_curses_color_pairs[key])
    pid = _next_pair_id[0]
    if pid >= curses.COLOR_PAIRS - 1:
        return curses.A_NORMAL
    try:
        curses.init_pair(pid, fg, bg)
        _curses_color_pairs[key] = pid
        _next_pair_id[0] = pid + 1
        return curses.color_pair(pid)
    except curses.error:
        return curses.A_NORMAL


def _256_to_curses(n: int) -> int:
    if n < 0:
        return -1
    if n < 8:
        return n
    if n < 16:
        return n
    try:
        curses.COLORS
    except (AttributeError, curses.error):
        return -1
    if curses.COLORS >= 256:
        return n
    if n >= 232:
        level = (n - 232)
        if level < 8:
            return curses.COLOR_BLACK
        if level < 16:
            return 8
        return curses.COLOR_WHITE
    basic_map = [
        curses.COLOR_BLACK, curses.COLOR_RED, curses.COLOR_GREEN,
        curses.COLOR_YELLOW, curses.COLOR_BLUE, curses.COLOR_MAGENTA,
        curses.COLOR_CYAN, curses.COLOR_WHITE,
    ]
    n -= 16
    r, g, b = n // 36, (n // 6) % 6, n % 6
    idx = (1 if r > 2 else 0) << 0 | (1 if g > 2 else 0) << 1 | (1 if b > 2 else 0) << 2
    return basic_map[idx]


def _ansi_codes_to_curses(code_str: str, current_attr: int = curses.A_NORMAL) -> int:
    if not code_str or code_str == '0':
        return curses.A_NORMAL
    codes = [int(c) for c in code_str.split(';') if c.isdigit()]
    attr = current_attr
    i = 0
    while i < len(codes):
        c = codes[i]
        if c == 0:
            attr = curses.A_NORMAL
        elif c == 1:
            attr |= curses.A_BOLD
        elif c == 2:
            attr |= curses.A_DIM
        elif c == 3:
            try:
                attr |= curses.A_ITALIC
            except AttributeError:
                pass
        elif c == 4:
            attr |= curses.A_UNDERLINE
        elif c == 7:
            attr |= curses.A_REVERSE
        elif 30 <= c <= 37:
            fg = c - 30
            attr = (attr & ~curses.A_COLOR) | _get_color_pair(fg)
        elif c == 38:
            if i + 1 < len(codes) and codes[i + 1] == 5 and i + 2 < len(codes):
                fg = _256_to_curses(codes[i + 2])
                attr = (attr & ~curses.A_COLOR) | _get_color_pair(fg)
                i += 2
        elif c == 39:
            attr = (attr & ~curses.A_COLOR)
        elif 40 <= c <= 47:
            pass
        elif c == 48:
            if i + 1 < len(codes) and codes[i + 1] == 5 and i + 2 < len(codes):
                i += 2
        elif 90 <= c <= 97:
            fg = c - 90 + 8
            attr = (attr & ~curses.A_COLOR) | _get_color_pair(fg)
        i += 1
    return attr


def _init_tui_colors(theme_name: str = DEFAULT_THEME):
    try:
        if not apply_theme(theme_name):
            apply_theme(DEFAULT_THEME)
    except (AttributeError, curses.error):
        pass


def safe_addstr(win, y: int, x: int, text: str,
                attr: int = curses.A_NORMAL):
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


def safe_add_segments(win, y: int, x: int, segments, max_w: int = -1):
    h, w = win.getmaxyx()
    if y < 0 or y >= h:
        return x
    if max_w < 0:
        max_w = w - x
    col = x
    for text, attr in segments:
        if col >= x + max_w or col >= w:
            break
        avail = min(len(text), x + max_w - col, w - col)
        if avail <= 0:
            break
        try:
            win.addnstr(y, col, text, avail, attr)
        except curses.error:
            pass
        col += avail
    return col


# ---------------------------------------------------------------------------
# ChatTUI class
# ---------------------------------------------------------------------------

class ChatTUI:

    def __init__(self, config: dict):
        self.config = config
        self.config_path = config.get('config_path', '')
        self.endpoint = config['endpoint']
        self.model = config['model']
        self.timeout = config['timeout']
        self.journal_file = config['journal_file']
        self.input_mode = config.get('input_mode', 'emacs')
        self.thinking = config.get('thinking', False)
        self.verbose = config.get('verbose', False)
        self.log_file = config.get('log_file', '')
        self.log_fh = None

        mcp_cfg = config.get('mcp', {})
        if mcp_cfg:
            configure_mcp(mcp_cfg)

        self.db = SessionDB(config.get('db_path', ''))
        self.current_session_id = None
        self.messages: list[dict] = [
            {'role': 'system', 'content': build_system_prompt()}]

        self.chat_lines: list[tuple[str, str]] = []
        self.scroll_offset = 0
        self.follow_mode = True

        self.input_buffer = ''
        self.input_cursor = 0
        self.input_history: list[str] = []
        self.history_idx = -1
        self.history_stash = ''

        self.spinner_active = False
        self.spinner_msg = ''
        self.spinner_frame = 0
        self.running = True
        self.stdscr = None

        self.overlay: str | None = None
        self.overlay_items: list = []
        self.overlay_sel = 0
        self.overlay_scroll = 0

        self.llm_thread: threading.Thread | None = None
        self.llm_done = threading.Event()
        self.llm_done.set()
        self.llm_result = None
        self.llm_error = None
        self.query_cancelled = False

        self._lock = threading.Lock()
        self._pending_output: list[tuple[str, str]] = []

        self._prompt_callback = None
        self._prompt_label = ''
        self.last_response = ''
        self.modified_files: list[str] = []
        self._status_text = ''
        self._cursor_y = 0
        self._cursor_x = 0

        self._tab_options: list[str] = []
        self._tab_index: int = -1
        self._tab_prefix: str = ''
        self._tab_common: str = ''
        self._cached_accounts: list[str] | None = None

        self.show_dashboard = False
        self.show_sidebar = False
        self.sidebar_tab = 'info'
        self._sysmon: SysMonitor | None = None
        self._last_esc_time: float = 0.0
        self._queued_inputs: list[str] = []

        self._approval_request: str | None = None
        self._approval_event = threading.Event()
        self._approval_result: bool = False
        self._approval_scroll: int = 0

    # -- Logging -----------------------------------------------------------

    def _log(self, text: str):
        if self.log_fh:
            try:
                ts = time.strftime('%H:%M:%S')
                self.log_fh.write(f'[{ts}] {text}\n')
                self.log_fh.flush()
            except OSError:
                logger.debug("Failed to write to log file", exc_info=True)

    # -- Session persistence -----------------------------------------------

    def _save_current(self):
        if self.current_session_id and self.messages:
            self.db.save_session(self.current_session_id, self.messages)

    # -- Chat line helpers -------------------------------------------------

    def _append_chat(self, text: str, role: str = 'system'):
        if role == 'user' and self.chat_lines:
            prev_role = self.chat_lines[-1][0]
            if prev_role not in ('user', 'rule', 'spacer'):
                self.chat_lines.append(('spacer', ''))
        for line in text.split('\n'):
            self.chat_lines.append((role, line))
        if self.follow_mode:
            self._scroll_to_bottom()

    def _append_rule(self, label: str = ''):
        self.chat_lines.append(('rule', label))
        if self.follow_mode:
            self._scroll_to_bottom()

    def _append_rendered(self, md_text: str, role: str = 'assistant',
                         width: int = 80):
        rendered = render_markdown(md_text, width=width)
        for line in rendered.split('\n'):
            self.chat_lines.append((role, line))
        if self.follow_mode:
            self._scroll_to_bottom()

    def _scroll_to_bottom(self):
        if self.stdscr:
            h, w = self.stdscr.getmaxyx()
            chat_h = h - 4
            total = len(self.chat_lines)
            self.scroll_offset = max(0, total - chat_h)

    def _visible_lines(self):
        if not self.stdscr:
            return []
        h, w = self.stdscr.getmaxyx()
        dash_h = self._dashboard_height()
        chat_h = h - 4 - dash_h
        start = self.scroll_offset
        return self.chat_lines[start:start + chat_h]

    # -- Drawing -----------------------------------------------------------

    def _sidebar_width(self) -> int:
        return SIDEBAR_W if self.show_sidebar else 0

    def _content_width(self, w: int) -> int:
        return w - self._sidebar_width()

    def _draw_status_bar(self, stdscr, h, w):
        cw = self._content_width(w)
        mcp_count = sum(1 for s in _mcp_state.values() if s['enabled'])
        left = f' {self.model} | MCP:{mcp_count}'
        right = self._status_text or ''
        bar = left + ' ' * max(1, cw - len(left) - len(right)) + right
        safe_addstr(stdscr, 0, 0, bar[:cw],
                    curses.color_pair(CP_STATUS) | curses.A_BOLD)

    def _draw_sidebar(self, stdscr, h, w):
        if not self.show_sidebar:
            return
        sw = SIDEBAR_W
        sx = w - sw
        attr_border = curses.A_DIM
        attr_label = curses.color_pair(CP_STATUS) | curses.A_BOLD
        attr_val = curses.A_NORMAL
        attr_dim = curses.A_DIM
        for y in range(h):
            safe_addstr(stdscr, y, sx, '│', attr_border)
        safe_addstr(stdscr, 0, sx, '┬', attr_border)
        safe_addstr(stdscr, h - 1, sx, '┴', attr_border)
        inner = sw - 2
        x = sx + 2
        y = 1
        tabs = [('info', 'I'), ('stats', 'S'), ('settings', 'C')]
        tab_x = x
        for tname, tkey in tabs:
            label = tname.upper()
            if self.sidebar_tab == tname:
                t_attr = attr_label
            else:
                t_attr = attr_dim
            safe_addstr(stdscr, y, tab_x, label[:inner], t_attr)
            tab_x += len(label) + 1
        y += 2
        if self.sidebar_tab == 'info':
            self._draw_sidebar_info(stdscr, y, x, inner, h,
                                    sx, attr_label, attr_val, attr_dim,
                                    attr_border)
        elif self.sidebar_tab == 'stats':
            self._draw_sidebar_stats(stdscr, y, x, inner, h,
                                     attr_label, attr_val, attr_dim)
        elif self.sidebar_tab == 'settings':
            self._draw_sidebar_settings(stdscr, y, x, inner, h,
                                        attr_label, attr_val, attr_dim)
        sep_y = h - 3
        if sep_y > 0 and sep_y < h:
            safe_addstr(stdscr, sep_y, sx, '┤', attr_border)
        bottom_y = h - 1
        if bottom_y > 0:
            hint = ' Ctrl+S hide  Tab cycle'[:inner]
            safe_addstr(stdscr, bottom_y, x, hint, attr_dim)

    def _draw_sidebar_info(self, stdscr, y, x, inner, h,
                           sx, attr_label, attr_val, attr_dim, attr_border):
        safe_addstr(stdscr, y, x, 'MODEL'[:inner], attr_label)
        y += 1
        model_short = self.model[:inner] if len(self.model) > inner else self.model
        safe_addstr(stdscr, y, x, model_short, attr_val)
        y += 2
        mcp_count = sum(1 for s in _mcp_state.values() if s['enabled'])
        mcp_total = len(_mcp_state)
        safe_addstr(stdscr, y, x, 'MCP SERVERS'[:inner], attr_label)
        y += 1
        safe_addstr(stdscr, y, x, f'{mcp_count}/{mcp_total} active'[:inner], attr_val)
        y += 2
        safe_addstr(stdscr, y, x, 'MESSAGES'[:inner], attr_label)
        y += 1
        n_msgs = len(self.messages) - 1
        safe_addstr(stdscr, y, x, f'{n_msgs} in session'[:inner], attr_val)
        y += 2
        if self._status_text:
            safe_addstr(stdscr, y, x, 'STATUS'[:inner], attr_label)
            y += 1
            status = self._status_text[:inner]
            safe_addstr(stdscr, y, x, status, attr_dim)
            y += 2
        safe_addstr(stdscr, y, x, 'SESSION'[:inner], attr_label)
        y += 1
        sid = self.current_session_id or '(none)'
        safe_addstr(stdscr, y, x, sid[:inner], attr_dim)

    def _draw_sidebar_stats(self, stdscr, y, x, inner, h,
                            attr_label, attr_val, attr_dim):
        safe_addstr(stdscr, y, x, 'JOURNAL'[:inner], attr_label)
        y += 1
        safe_addstr(stdscr, y, x, self.journal_file[:inner], attr_dim)
        y += 2
        safe_addstr(stdscr, y, x, 'CONVERSATION'[:inner], attr_label)
        y += 1
        n_msgs = len(self.messages) - 1
        n_user = sum(1 for m in self.messages if m['role'] == 'user')
        n_asst = sum(1 for m in self.messages if m['role'] == 'assistant')
        safe_addstr(stdscr, y, x, f'{n_msgs} messages'[:inner], attr_val)
        y += 1
        safe_addstr(stdscr, y, x, f'  {n_user} user'[:inner], attr_dim)
        y += 1
        safe_addstr(stdscr, y, x, f'  {n_asst} assistant'[:inner], attr_dim)
        y += 2
        safe_addstr(stdscr, y, x, 'MCP TOOLS'[:inner], attr_label)
        y += 1
        mcp_on = sum(1 for s in _mcp_state.values() if s['enabled'])
        mcp_total = len(_mcp_state)
        safe_addstr(stdscr, y, x, f'{mcp_on}/{mcp_total} servers'[:inner], attr_val)
        y += 1
        tool_count = sum(
            len(s.get('tools', []))
            for s in _mcp_state.values() if s['enabled'])
        safe_addstr(stdscr, y, x, f'{tool_count} tools loaded'[:inner], attr_dim)
        y += 2
        if self.modified_files:
            safe_addstr(stdscr, y, x, 'MODIFIED FILES'[:inner], attr_label)
            y += 1
            for f in self.modified_files[:min(5, h - y - 4)]:
                safe_addstr(stdscr, y, x,
                            f[:inner], attr_dim)
                y += 1

    def _draw_sidebar_settings(self, stdscr, y, x, inner, h,
                               attr_label, attr_val, attr_dim):
        settings = [
            ('MODEL', self.model),
            ('ENDPOINT', self.endpoint),
            ('INPUT MODE', self.input_mode),
            ('THINKING', 'on' if self.thinking else 'off'),
            ('VERBOSE', 'on' if self.verbose else 'off'),
            ('TIMEOUT', f'{self.timeout}s'),
            ('LOG FILE', self.log_file or '(none)'),
        ]
        for label, val in settings:
            if y >= h - 4:
                break
            safe_addstr(stdscr, y, x, label[:inner], attr_label)
            y += 1
            safe_addstr(stdscr, y, x, str(val)[:inner], attr_dim)
            y += 2

    def _dashboard_height(self) -> int:
        if not self.show_dashboard or not _SYSMON_AVAILABLE:
            return 0
        if self._sysmon is None:
            return 0
        ncpu = self._sysmon.cpu_count
        rows_for_cpu = max((ncpu + 1) // 2, 1)
        extra = 1
        stats = self._sysmon.snapshot()
        if stats.get("ollama_models"):
            extra += 1
        return rows_for_cpu + 3 + extra

    def _draw_dashboard(self, stdscr, h, w):
        if not self.show_dashboard or self._sysmon is None:
            return
        cw = self._content_width(w)
        stats = self._sysmon.snapshot()
        if not stats["cpu_pcts"]:
            return
        y = 1
        cpus = stats["cpu_pcts"]
        ncpu = len(cpus)
        col_w = (cw - 2) // 2
        bar_w = col_w - 7
        if bar_w < 4:
            bar_w = 4

        label_attr = curses.color_pair(CP_DASH_LABEL) | curses.A_BOLD
        dim_attr = curses.color_pair(CP_DASH_DIM) | curses.A_BOLD

        for i in range(0, ncpu, 2):
            if y >= h - 4:
                break
            for col in range(2):
                ci = i + col
                if ci >= ncpu:
                    break
                x0 = 1 + col * col_w
                pct = cpus[ci]
                filled = int(pct / 100.0 * bar_w)
                lbl = f"{ci:>2}"
                safe_addstr(stdscr, y, x0, lbl, label_attr)
                safe_addstr(stdscr, y, x0 + 2, "[", dim_attr)
                bar_str = "|" * filled + " " * (bar_w - filled)
                if pct > 80:
                    bar_attr = curses.color_pair(CP_DASH_BAR_CPU) | curses.A_BOLD
                elif pct > 50:
                    bar_attr = curses.color_pair(CP_DASH_BAR_MEM)
                else:
                    bar_attr = curses.color_pair(CP_DASH_BAR_CPU)
                safe_addstr(stdscr, y, x0 + 3, bar_str[:bar_w], bar_attr)
                pct_str = f"{pct:5.1f}%"
                safe_addstr(stdscr, y, x0 + 3 + bar_w, "]", dim_attr)
                if x0 + 4 + bar_w + len(pct_str) < cw:
                    safe_addstr(stdscr, y, x0 + 4 + bar_w,
                                pct_str, curses.A_NORMAL)
            y += 1

        if y < h - 4:
            mem_total = stats["mem_total"]
            mem_used = stats["mem_used"]
            mem_bc = stats["mem_bufcache"]
            if mem_total > 0:
                mem_pct = mem_used / mem_total
                bc_pct = mem_bc / mem_total
            else:
                mem_pct = bc_pct = 0.0
            mem_bar_w = cw - 18
            if mem_bar_w < 10:
                mem_bar_w = 10
            filled_used = int(mem_pct * mem_bar_w)
            filled_bc = int(bc_pct * mem_bar_w)
            if filled_used + filled_bc > mem_bar_w:
                filled_bc = mem_bar_w - filled_used
            empty = mem_bar_w - filled_used - filled_bc
            safe_addstr(stdscr, y, 1, "Mem", label_attr)
            safe_addstr(stdscr, y, 4, "[", dim_attr)
            safe_addstr(stdscr, y, 5, "|" * filled_used,
                        curses.color_pair(CP_DASH_BAR_MEM))
            safe_addstr(stdscr, y, 5 + filled_used,
                        "|" * filled_bc,
                        curses.color_pair(CP_DASH_BAR_CPU) | curses.A_DIM)
            safe_addstr(stdscr, y, 5 + filled_used + filled_bc,
                        " " * empty, curses.A_NORMAL)
            safe_addstr(stdscr, y, 5 + mem_bar_w, "]", dim_attr)
            mem_gb = mem_used / (1024 * 1024)
            tot_gb = mem_total / (1024 * 1024)
            mem_lbl = f" {mem_gb:.1f}/{tot_gb:.1f}G"
            safe_addstr(stdscr, y, 6 + mem_bar_w, mem_lbl, curses.A_NORMAL)
            y += 1

        if y < h - 4:
            swp_total = stats["swap_total"]
            swp_used = stats["swap_used"]
            if swp_total > 0:
                swp_pct = swp_used / swp_total
            else:
                swp_pct = 0.0
            swp_bar_w = cw - 18
            if swp_bar_w < 10:
                swp_bar_w = 10
            filled = int(swp_pct * swp_bar_w)
            safe_addstr(stdscr, y, 1, "Swp", label_attr)
            safe_addstr(stdscr, y, 4, "[", dim_attr)
            safe_addstr(stdscr, y, 5, "|" * filled,
                        curses.color_pair(CP_DASH_BAR_SWP))
            safe_addstr(stdscr, y, 5 + filled,
                        " " * (swp_bar_w - filled), curses.A_NORMAL)
            safe_addstr(stdscr, y, 5 + swp_bar_w, "]", dim_attr)
            swp_gb = swp_used / (1024 * 1024)
            tot_gb = swp_total / (1024 * 1024)
            swp_lbl = f" {swp_gb:.1f}/{tot_gb:.1f}G"
            safe_addstr(stdscr, y, 6 + swp_bar_w, swp_lbl, curses.A_NORMAL)
            y += 1

        if y < h - 4:
            load_str = (f"Load average: {stats['load_1']:.2f} "
                        f"{stats['load_5']:.2f} {stats['load_15']:.2f}")
            tasks_str = f"Tasks: {stats['tasks_total']}"
            up_str = f"Uptime: {format_uptime(stats['uptime'])}"
            info = f"  {load_str}   {tasks_str}   {up_str}"
            safe_addstr(stdscr, y, 1, info[:cw - 2], curses.A_DIM)
            y += 1

        if y < h - 4:
            dk_r = stats.get("disk_read_kb", 0.0)
            dk_w = stats.get("disk_write_kb", 0.0)
            n_rx = stats.get("net_rx_kb", 0.0)
            n_tx = stats.get("net_tx_kb", 0.0)
            io_str = (f"  Disk R: {dk_r:>8.1f} KiB/s  W: {dk_w:>8.1f} KiB/s"
                      f"   Net Rx: {n_rx:>8.1f} KiB/s  Tx: {n_tx:>8.1f} KiB/s")
            safe_addstr(stdscr, y, 1, io_str[:cw - 2], curses.A_DIM)
            y += 1

        ollama_models = stats.get("ollama_models", [])
        if ollama_models and y < h - 4:
            parts = []
            for mdl in ollama_models[:3]:
                name = mdl.get("name", "?")
                sz = mdl.get("size_gb", 0.0)
                vram = mdl.get("vram_pct", 0.0)
                proc = f"{vram:.0f}% GPU" if vram > 0 else "CPU"
                parts.append(f"{name} ({sz:.0f}G {proc})")
            oll_str = "  Ollama: " + "  ".join(parts)
            safe_addstr(stdscr, y, 1, oll_str[:cw - 2],
                        curses.color_pair(CP_DASH_LABEL))
            y += 1

    def _draw_chat(self, stdscr, h, w):
        cw = self._content_width(w)
        dash_h = self._dashboard_height()
        chat_h = h - 4 - dash_h
        chat_top = 1 + dash_h
        visible = self._visible_lines()
        role_attr = {
            'user': curses.color_pair(CP_USER) | curses.A_BOLD,
            'assistant': curses.color_pair(CP_ASSISTANT),
            'system': curses.color_pair(CP_SYSTEM),
            'tool': curses.color_pair(CP_TOOL),
            'rule': curses.color_pair(CP_RULE) | curses.A_DIM,
        }
        use_256 = curses.COLORS >= 256
        if use_256:
            _edge_assistant = _get_color_pair(curses.COLOR_WHITE, 236)
            _edge_tool = _get_color_pair(curses.COLOR_CYAN, 236)
            _edge_system = _get_color_pair(curses.COLOR_YELLOW, 236)
        else:
            _edge_assistant = curses.A_NORMAL
            _edge_tool = curses.color_pair(CP_TOOL) | curses.A_REVERSE
            _edge_system = curses.color_pair(CP_SYSTEM) | curses.A_REVERSE
        edge_attr = {
            'assistant': _edge_assistant,
            'tool': _edge_tool,
            'system': _edge_system,
        }
        for i, (role, line) in enumerate(visible):
            y = chat_top + i
            if y >= h - 3:
                break
            if role == 'rule':
                rule_text = f'── {line} ' if line else ''
                rule_text += '─' * max(0, cw - len(rule_text) - 2)
                safe_addstr(stdscr, y, 1, rule_text[:cw - 2],
                            role_attr.get('rule', curses.A_DIM))
                continue
            if role == 'spacer':
                continue
            attr = role_attr.get(role, curses.A_NORMAL)
            e_attr = edge_attr.get(role)
            if e_attr is not None:
                safe_addstr(stdscr, y, 0, ' ', e_attr)
                text_x = 2
                max_text = cw - 3
            elif role == 'user':
                safe_addstr(stdscr, y, 1, '❯ ', attr)
                text_x = 1 + _wcswidth('❯ ')
                max_text = cw - 2 - _wcswidth('❯ ')
            else:
                text_x = 1
                max_text = cw - 2
            segments = _parse_ansi_segments(line)
            if segments:
                safe_add_segments(stdscr, y, text_x, segments, max_text)
            else:
                safe_addstr(stdscr, y, text_x, line[:max_text], attr)

    def _draw_scroll_indicator(self, stdscr, h, w):
        cw = self._content_width(w)
        total = len(self.chat_lines)
        dash_h = self._dashboard_height()
        chat_h = h - 4 - dash_h
        if total <= chat_h:
            return
        max_off = max(1, total - chat_h)
        pct = int(self.scroll_offset / max_off * 100)
        ind = f' {pct}% '
        if not self.follow_mode:
            ind += '(scroll) '
        safe_addstr(stdscr, h - 3, cw - len(ind) - 1, ind,
                    curses.color_pair(CP_SCROLL_IND) | curses.A_DIM)

    def _draw_input(self, stdscr, h, w):
        cw = self._content_width(w)
        y_sep = h - 3
        safe_addstr(stdscr, y_sep, 0, '─' * cw, curses.A_DIM)
        y_inp = h - 2
        if self._prompt_label:
            label = self._prompt_label
        elif self.spinner_active:
            frames = '⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏'
            ch = frames[self.spinner_frame % len(frames)]
            label = f'{ch} {self.spinner_msg} '
        else:
            label = '❯ '
        safe_addstr(stdscr, y_inp, 1, label,
                    curses.color_pair(CP_INPUT_LABEL) | curses.A_BOLD)
        lw = _wcswidth(label)
        avail = cw - lw - 2
        buf = self.input_buffer
        cursor = self.input_cursor
        if cursor > avail - 1:
            scroll = cursor - avail + 1
            buf = buf[scroll:]
            cursor -= scroll
        safe_addstr(stdscr, y_inp, 1 + lw, buf[:avail], curses.A_NORMAL)
        self._cursor_y = y_inp
        self._cursor_x = 1 + lw + cursor
        y_hint = h - 1
        hints = 'Ctrl+P:palette  Ctrl+S:sidebar  Ctrl+N:sessions  Ctrl+T:sysmon  Ctrl+D:quit'
        if self._queued_inputs:
            hints += f'  [{len(self._queued_inputs)} queued]'
        safe_addstr(stdscr, y_hint, 1, hints[:cw - 2], curses.A_DIM)

    def _draw_overlay(self, stdscr, h, w):
        ow = min(76, w - 4)
        oh = min(20, h - 4)
        ox = (w - ow) // 2
        oy = (h - oh) // 2
        bg = curses.color_pair(CP_OVERLAY_BG)
        sel_attr = curses.color_pair(CP_OVERLAY_SEL) | curses.A_BOLD

        for r in range(oh):
            safe_addstr(stdscr, oy + r, ox, ' ' * ow, bg)

        title = ''
        if self.overlay == 'palette':
            title = ' Command Palette '
        elif self.overlay == 'sessions':
            title = ' Sessions '
        elif self.overlay == 'mcp':
            title = ' MCP Servers '
        elif self.overlay == 'files':
            title = ' Modified Files '

        safe_addstr(stdscr, oy, ox + (ow - len(title)) // 2, title,
                    bg | curses.A_BOLD)

        items = self.overlay_items
        vis_h = oh - 3
        scroll = self.overlay_scroll
        for i, item in enumerate(items[scroll:scroll + vis_h]):
            row = oy + 2 + i
            idx = scroll + i
            attr = sel_attr if idx == self.overlay_sel else bg
            line = f' {item["label"][:ow - 4]:<{ow - 4}} '
            safe_addstr(stdscr, row, ox, line[:ow], attr)
            if 'hint' in item:
                hint = item['hint']
                hx = ox + ow - len(hint) - 2
                if hx > ox + 2:
                    h_attr = curses.color_pair(
                        CP_OVERLAY_DIM) if idx != self.overlay_sel else sel_attr
                    safe_addstr(stdscr, row, hx, hint, h_attr)

        footer = ' ↑↓ navigate  Enter select  Esc close '
        safe_addstr(stdscr, oy + oh - 1, ox + (ow - len(footer)) // 2,
                    footer, curses.color_pair(CP_OVERLAY_DIM))

    def _draw_approval_overlay(self, stdscr, h, w):
        with self._lock:
            text = self._approval_request
        if not text:
            return
        lines = text.splitlines()
        ow = min(78, w - 4)
        oh = min(len(lines) + 5, h - 2)
        ox = (w - ow) // 2
        oy = (h - oh) // 2
        bg = curses.color_pair(CP_OVERLAY_BG)
        dim_attr = curses.color_pair(CP_OVERLAY_DIM)

        for r in range(oh):
            safe_addstr(stdscr, oy + r, ox, ' ' * ow, bg)

        title = ' Approve Changes? '
        safe_addstr(stdscr, oy, ox + (ow - len(title)) // 2, title,
                    bg | curses.A_BOLD)

        content_h = oh - 4
        scroll = self._approval_scroll
        visible = lines[scroll:scroll + content_h]
        for i, line in enumerate(visible):
            safe_addstr(stdscr, oy + 2 + i, ox + 1, line[:ow - 2], bg)

        if len(lines) > content_h:
            pct = scroll / max(1, len(lines) - content_h)
            bar_y = oy + 2 + int(pct * (content_h - 1))
            safe_addstr(stdscr, bar_y, ox + ow - 1, '█', dim_attr)

        footer = ' Y/Enter approve   N/Esc cancel   ↑↓ scroll '
        safe_addstr(stdscr, oy + oh - 1, ox + (ow - len(footer)) // 2,
                    footer, dim_attr)

    def _handle_approval_key(self, key):
        with self._lock:
            text = self._approval_request
        if not text:
            return
        lines = text.splitlines()
        h, w = self.stdscr.getmaxyx()
        ow = min(78, w - 4)
        oh = min(len(lines) + 5, h - 2)
        content_h = oh - 4
        max_scroll = max(0, len(lines) - content_h)

        if key in (ord('y'), ord('Y'), 10, 13, curses.KEY_ENTER):
            with self._lock:
                self._approval_result = True
            self._approval_event.set()
        elif key in (ord('n'), ord('N'), 27):
            with self._lock:
                self._approval_result = False
            self._approval_event.set()
        elif key == curses.KEY_UP:
            self._approval_scroll = max(0, self._approval_scroll - 1)
        elif key == curses.KEY_DOWN:
            self._approval_scroll = min(max_scroll, self._approval_scroll + 1)
        elif key == curses.KEY_PPAGE:
            self._approval_scroll = max(0, self._approval_scroll - content_h)
        elif key == curses.KEY_NPAGE:
            self._approval_scroll = min(max_scroll,
                                        self._approval_scroll + content_h)

    # -- Overlay logic -----------------------------------------------------

    def _get_overlay_items(self, kind: str) -> list[dict]:
        if kind == 'palette':
            items = []
            for cmd, desc in PALETTE_COMMANDS:
                items.append({'label': cmd, 'value': cmd, 'hint': desc})
            return items
        elif kind == 'sessions':
            sessions = self.db.list_sessions(limit=20)
            items = []
            for sid, ts, preview in sessions:
                label = f'{ts}  {preview[:40]}'
                items.append({'label': label, 'value': str(sid),
                              'hint': f'#{sid}'})
            return items
        elif kind == 'mcp':
            items = []
            for name in sorted(MCP_SERVERS.keys()):
                enabled = _mcp_state[name]['enabled']
                status = '✓' if enabled else '✗'
                items.append({
                    'label': f'{status} {name}',
                    'value': name,
                    'hint': 'on' if enabled else 'off'})
            return items
        elif kind == 'files':
            items = []
            for f in self.modified_files:
                items.append({'label': f, 'value': f})
            if not items:
                items.append({'label': '(no files modified)', 'value': ''})
            return items
        return []

    def _open_overlay(self, kind: str):
        self.overlay = kind
        self.overlay_items = self._get_overlay_items(kind)
        self.overlay_sel = 0
        self.overlay_scroll = 0

    def _close_overlay(self):
        self.overlay = None
        self.overlay_items = []
        self.overlay_sel = 0
        self.overlay_scroll = 0

    def _handle_overlay_key(self, key):
        if key == 27:
            self._close_overlay()
            return
        items = self.overlay_items
        if not items:
            self._close_overlay()
            return

        if key == curses.KEY_UP:
            if self.overlay_sel > 0:
                self.overlay_sel -= 1
                if self.overlay_sel < self.overlay_scroll:
                    self.overlay_scroll = self.overlay_sel
        elif key == curses.KEY_DOWN:
            if self.overlay_sel < len(items) - 1:
                self.overlay_sel += 1
                h, w = self.stdscr.getmaxyx()
                vis_h = min(20, h - 4) - 3
                if self.overlay_sel >= self.overlay_scroll + vis_h:
                    self.overlay_scroll = self.overlay_sel - vis_h + 1
        elif key in (10, 13, curses.KEY_ENTER):
            self._overlay_select()
        elif key == 9:
            if self.overlay_sel < len(items) - 1:
                self.overlay_sel += 1
        elif 32 <= key < 127:
            ch = chr(key).lower()
            for i, item in enumerate(items):
                if item.get('label', '').lstrip().lower().startswith(ch):
                    self.overlay_sel = i
                    break

    def _overlay_select(self):
        if not self.overlay_items:
            self._close_overlay()
            return
        item = self.overlay_items[self.overlay_sel]
        kind = self.overlay

        if kind == 'palette':
            self._close_overlay()
            val = item['value']
            if val.startswith('/'):
                self._execute_command(val)
            else:
                self.input_buffer = val
                self.input_cursor = len(val)
        elif kind == 'sessions':
            sid = item['value']
            self._close_overlay()
            if sid:
                self._load_session(sid)
        elif kind == 'mcp':
            name = item['value']
            if name in _mcp_state:
                _mcp_state[name]['enabled'] = not _mcp_state[name]['enabled']
                state = 'ON' if _mcp_state[name]['enabled'] else 'OFF'
                self._set_status(f'MCP server {name}: {state}')
            self.overlay_items = self._get_overlay_items('mcp')
        elif kind == 'files':
            self._close_overlay()

    # -- Session loading ---------------------------------------------------

    def _load_session(self, session_id: str):
        session = self.db.load_session(session_id)
        if session:
            msgs = session.get('messages', [])
        else:
            msgs = []
        if msgs:
            self._save_current()
            self.messages = msgs
            self.current_session_id = session_id
            self.chat_lines.clear()
            self.scroll_offset = 0
            self.follow_mode = True
            for msg in msgs:
                role = msg.get('role', 'system')
                content = msg.get('content', '')
                if role == 'system' and content.startswith(DEFAULT_SYSTEM_PROMPT):
                    continue
                if role == 'tool':
                    continue
                if content:
                    self._append_chat(content, role=role)
            self._set_status(f'Loaded session #{session_id}')
        else:
            self._set_status(f'Session #{session_id} is empty')

    def _set_status(self, text: str):
        self._status_text = text

    # -- Command dispatch --------------------------------------------------

    def _execute_command(self, text: str):
        parts = parse_slash_command(text)
        cmd = parts[0] if parts else ''
        arg = ' '.join(parts[1:]) if len(parts) > 1 else ''
        if not cmd:
            return
        full, ambiguous = resolve_command_prefix(cmd)
        if ambiguous:
            self._set_status(
                f'Ambiguous command /{cmd}: '
                f'{", ".join("/" + m for m in ambiguous)}')
            return
        if not full:
            self._set_status(f'Unknown command: /{cmd}')
            return
        cmd = full.lstrip('/')

        if cmd == 'help':
            text = self._get_help_text(arg)
            self._append_chat(text, role='system')
        elif cmd == 'quit':
            self._save_current()
            self.running = False
            self._approval_event.set()
        elif cmd == 'clear':
            self._save_current()
            self.messages = [
                {'role': 'system', 'content': build_system_prompt()}]
            self.chat_lines.clear()
            self.scroll_offset = 0
            self.follow_mode = True
            self.current_session_id = self.db.create_session()
            self._set_status('New session started')
        elif cmd == 'export':
            if self.last_response:
                fn = f'hledger-ai-export-{int(time.time())}.md'
                try:
                    with open(fn, 'w') as f:
                        f.write(self.last_response)
                    self._set_status(f'Exported to {fn}')
                except OSError as e:
                    self._set_status(f'Export failed: {e}')
            else:
                self._set_status('Nothing to export')
        elif cmd == 'think':
            if arg:
                self.thinking = arg.lower() in ('on', 'true', 'yes', '1')
            else:
                self.thinking = not self.thinking
            label = 'on' if self.thinking else 'off'
            self._set_status(f'Thinking: {label}')
            self.config['thinking'] = self.thinking
            persist_config(self.config_path, 'thinking',
                           str(self.thinking).lower())
        elif cmd == 'verbose':
            if arg:
                self.verbose = arg.lower() in ('on', 'true', 'yes', '1')
            else:
                self.verbose = not self.verbose
            label = 'on' if self.verbose else 'off'
            self._set_status(f'Verbose: {label}')
            self.config['verbose'] = self.verbose
        elif cmd == 'ping':
            info = ping_endpoint(self.endpoint, self.model)
            self._append_chat(format_ping_result(info), role='system')
        elif cmd == 'set':
            self._handle_set(arg)
        elif cmd == 'model':
            self._handle_set('model ' + arg if arg else 'model')
        elif cmd == 'mcp':
            result = handle_mcp_command(['/mcp'] + (arg.split() if arg else []))
            self._append_chat(result, role='system')
        elif cmd == 'session':
            parts = ['/session'] + (arg.split() if arg else [])
            result, self.current_session_id, self.messages, self.last_response = \
                handle_session_command(
                    parts, self.db, self.current_session_id,
                    self.messages, build_system_prompt(),
                    self.last_response)
            if result.startswith('Loaded session'):
                try:
                    sid = result.split('#')[1].split()[0]
                    self._load_session(sid)
                    return
                except (IndexError, ValueError):
                    pass
            self._append_chat(result, role='system')
        elif cmd == 'settings':
            self._handle_settings(arg)

    # -- /settings command -------------------------------------------------

    def _handle_settings(self, arg: str):
        from hl.hl_config import (
            EDITABLE_KEYS, load_config, sanitize_config,
            persist_config as persist_project_config,
        )
        parts = arg.split(None, 1) if arg else []
        key = parts[0] if parts else ''
        value = parts[1] if len(parts) > 1 else ''

        if not key:
            try:
                cfg = sanitize_config(load_config())
            except Exception as exc:
                self._set_status(f'Config error: {exc}')
                return
            lines = ['**Project settings** (etc/ai.yaml)\n']
            for k, path in sorted(EDITABLE_KEYS.items()):
                val = cfg.get(k, cfg.get(path[-1], '(not set)'))
                lines.append(f'  {k:12s}  {val}')
            lines.append('\nUse `/settings <key> <value>` to update.')
            self._append_chat('\n'.join(lines), role='system')
            return

        if key not in EDITABLE_KEYS:
            self._set_status(
                f'Unknown key: {key}  '
                f'(valid: {", ".join(sorted(EDITABLE_KEYS))})')
            return

        if not value:
            try:
                cfg = sanitize_config(load_config())
            except Exception as exc:
                self._set_status(f'Config error: {exc}')
                return
            val = cfg.get(key, cfg.get(EDITABLE_KEYS[key][-1], '(not set)'))
            self._set_status(f'{key} = {val}')
            return

        if key == 'timeout':
            try:
                value = int(value)
            except ValueError:
                self._set_status('timeout must be an integer')
                return
        elif key == 'web_port':
            try:
                value = int(value)
            except ValueError:
                self._set_status('web_port must be an integer')
                return

        ok = persist_project_config({key: value})
        if ok:
            self._set_status(f'Updated {key} = {value}')
            if key == 'model':
                self.model = value
                self.config['model'] = value
            elif key == 'endpoint':
                self.endpoint = value
                self.config['endpoint'] = value
            elif key == 'timeout':
                self.timeout = value
                self.config['timeout'] = value
        else:
            self._set_status(f'Failed to update {key}')

    # -- /set command ------------------------------------------------------

    def _handle_set(self, arg: str):
        parts = arg.split(None, 1)
        sub = parts[0] if parts else ''
        arg2 = parts[1] if len(parts) > 1 else ''

        if sub == 'model':
            if arg2:
                self.model = arg2
                self.config['model'] = arg2
                persist_config(self.config_path, 'model', arg2)
                self._set_status(f'Model: {self.model}')
            else:
                models = fetch_available_models(self.endpoint)
                if models:
                    self._append_chat(
                        'Available models:\n' +
                        '\n'.join(f'  {m}' for m in models),
                        role='system')
                else:
                    self._set_status('Could not fetch models')
        elif sub == 'endpoint':
            if arg2:
                self.endpoint = arg2
                self.config['endpoint'] = arg2
                persist_config(self.config_path, 'endpoint', arg2)
                self._set_status(f'Endpoint: {self.endpoint}')
            else:
                self._set_status(f'Current endpoint: {self.endpoint}')
        elif sub == 'timeout':
            try:
                self.timeout = int(arg2)
                self.config['timeout'] = self.timeout
                persist_config(self.config_path, 'timeout',
                               str(self.timeout))
                self._set_status(f'Timeout: {self.timeout}s')
            except ValueError:
                self._set_status(f'Current timeout: {self.timeout}s')
        elif sub == 'input':
            if arg2 in ('emacs', 'vi'):
                self.input_mode = arg2
                self.config['input_mode'] = arg2
                persist_config(self.config_path, 'input_mode', arg2)
                self._set_status(f'Input mode: {self.input_mode}')
            else:
                self._set_status(
                    f'Input mode: {self.input_mode} (options: emacs, vi)')
        elif sub == 'log':
            if arg2:
                self.log_file = arg2
                self.config['log_file'] = arg2
                if self.log_fh:
                    self.log_fh.close()
                try:
                    self.log_fh = open(self.log_file, 'a', encoding='utf-8')
                except OSError as e:
                    self._set_status(f'Log error: {e}')
                    return
                self._set_status(f'Log file: {self.log_file}')
            else:
                self._set_status(
                    f'Log file: {self.log_file or "off"}')
        elif sub == 'thinking':
            self.thinking = arg2.lower() in ('on', 'true', 'yes', '1') if arg2 else not self.thinking
            label = 'on' if self.thinking else 'off'
            self.config['thinking'] = self.thinking
            persist_config(self.config_path, 'thinking',
                           str(self.thinking).lower())
            self._set_status(f'Thinking: {label}')
        elif sub == 'verbose':
            self.verbose = arg2.lower() in ('on', 'true', 'yes', '1') if arg2 else not self.verbose
            self.config['verbose'] = self.verbose
            self._set_status(
                f'Verbose: {"on" if self.verbose else "off"}')
        elif sub == 'shortcut':
            if not arg2:
                self._set_status(
                    'Usage: /set shortcut <trigger phrase>')
                return
            trigger = arg2
            self._set_status(
                f'Enter hledger command for "{trigger}":')
            self._prompt_label = f'command for "{trigger}": '

            def _finish_shortcut(command_text):
                if not command_text.strip():
                    self._set_status('Shortcut cancelled.')
                    return
                new_cmd = {
                    'prompt': trigger,
                    'command': command_text.strip(),
                    'description': f'User shortcut: {trigger}',
                }
                cmds = self.config.get('expert_commands', [])
                cmds.append(new_cmd)
                self.config['expert_commands'] = cmds
                persist_expert_command(self.config_path, new_cmd)
                self._set_status(
                    f'Shortcut added: "{trigger}" → '
                    f'{command_text.strip()}')

            self._prompt_callback = _finish_shortcut
        elif not sub:
            think_label = 'on' if self.thinking else 'off'
            verbose_label = 'on' if self.verbose else 'off'
            log_label = self.log_file or 'off'
            self._append_chat(
                f'model:    {self.model}\n'
                f'endpoint: {self.endpoint}\n'
                f'input:    {self.input_mode}\n'
                f'timeout:  {self.timeout}s\n'
                f'thinking: {think_label}\n'
                f'verbose:  {verbose_label}\n'
                f'log:      {log_label}',
                role='system')
        else:
            self._set_status(
                f'Unknown setting: {sub}. Options: '
                f'{", ".join(SET_SUBCOMMANDS)}')

    # -- Help --------------------------------------------------------------

    def _get_help_text(self, topic=''):
        key = topic.lower().lstrip('/')
        if key in ('shortcut', 'shortcuts'):
            return self._get_shortcut_help()
        if key in SHORTCUT_CATEGORIES:
            return self._get_shortcut_category_help(key)
        if key and key in HELP_TOPICS:
            entry = HELP_TOPICS[key]
            if entry.get('body') is None:
                return self._get_shortcut_help()
            return f'{entry["title"]}\n\n{entry["body"]}'
        if key and key in HELP_COMMANDS:
            entry = HELP_COMMANDS[key]
            return (f'Usage: {entry["usage"]}\n'
                    f'{entry["summary"]}\n\n{entry["body"]}')
        lines = ['hledger-ai — AI-powered accounting assistant', '']
        lines.append('Commands:')
        for cmd, desc in PALETTE_COMMANDS:
            lines.append(f'  {cmd:14s} {desc}')
        lines.append('')
        lines.append('Help topics:')
        for tname in HELP_TOPIC_NAMES:
            t = HELP_TOPICS[tname]
            lines.append(f'  {tname:16s} {t["title"]}')
        lines.append('')
        lines.append('Direct commands:')
        lines.append('  hledger <args>  Run any hledger command directly')
        lines.append('')
        lines.append('Keyboard shortcuts:')
        lines.append('  Ctrl+P          Command palette')
        lines.append('  Ctrl+S          Toggle sidebar')
        lines.append('  Ctrl+N          MCP servers')
        lines.append('  Ctrl+L          Clear screen')
        lines.append('  Ctrl+D          Quit')
        lines.append('  PgUp/PgDn       Scroll chat')
        lines.append('  Ctrl+F          Toggle follow mode')
        lines.append('  Tab             Cycle sidebar tabs (when sidebar open)')
        return '\n'.join(lines)

    def _get_shortcut_help(self):
        return format_shortcut_help(
            self.config.get('expert_commands', []))

    def _get_shortcut_category_help(self, cat_key):
        cat = SHORTCUT_CATEGORIES[cat_key]
        lines = [cat['title'], '']
        for example, desc in cat['examples']:
            lines.append(f'  {example:26s} {desc}')
        lines.append('')
        lines.append('Shorthand flags:')
        lines.append(
            '  -M monthly  -W weekly  -Y yearly  -D daily')
        lines.append(
            '  -t tree  -S sort by amount  depth:N  -b/-e/-p date')
        return '\n'.join(lines)

    # -- Query submission --------------------------------------------------

    def _submit_query(self, text):
        if text.lower() in ('quit', 'exit', 'q'):
            self._save_current()
            self.running = False
            self._approval_event.set()
            return
        if text.lower() == 'clear':
            self._execute_command('/clear')
            return

        words = text.split()
        if words and words[0] == 'h' and len(words) > 1:
            text = 'hledger ' + ' '.join(words[1:])
            words[0] = 'hledger'
        if words and words[0] == 'hledger':
            t0 = time.time()
            try:
                proc = subprocess.run(text, shell=True, capture_output=True,
                                      text=True, timeout=30)
                output = (proc.stdout or '') + (proc.stderr or '')
                output = output.strip() or '(no output)'
                self._append_chat(output, role='tool')
            except subprocess.TimeoutExpired:
                self._append_chat('(command timed out)', role='system')
            except (subprocess.SubprocessError, OSError) as e:
                self._append_chat(f'Error: {e}', role='system')
            self._append_rule(format_elapsed(time.time() - t0))
            return

        expert_cmd, extra_args = match_expert_command(
            text, self.config.get('expert_commands', []))
        if expert_cmd:
            t0 = time.time()
            try:
                result = self._run_expert_sync(expert_cmd, extra_args)
                self._append_chat(result, role='tool')
            except (subprocess.SubprocessError, OSError, ValueError) as e:
                logger.debug('Expert command error', exc_info=True)
                self._append_chat(f'Error: {e}', role='system')
            self._append_rule(format_elapsed(time.time() - t0))
            return

        self.messages.append({'role': 'user', 'content': text})
        self._log(f'prompt: {text}')
        self.spinner_active = True
        self.spinner_msg = 'Thinking'
        self.spinner_frame = 0
        self.query_cancelled = False
        self.llm_done.clear()
        self.llm_result = None
        self.llm_error = None

        self.llm_thread = threading.Thread(target=self._llm_worker,
                                           daemon=True)
        self.llm_thread.start()

    def _run_expert_sync(self, cmd_dict, extra_args):
        cmd_template = cmd_dict.get('command', '')
        expanded = expand_shorthand_flags(extra_args)
        extra_str = ' '.join(expanded) if expanded else ''
        if extra_str:
            cmd_str = f'{cmd_template} {extra_str}'
        else:
            cmd_str = cmd_template
        try:
            proc = subprocess.run(
                cmd_str, shell=True, capture_output=True, text=True,
                timeout=30)
            output = proc.stdout or proc.stderr or '(no output)'
            return output.strip()
        except subprocess.TimeoutExpired:
            return '(command timed out)'
        except (subprocess.SubprocessError, OSError) as e:
            return f'Error: {e}'

    # -- LLM worker thread -------------------------------------------------

    def _make_approval_callback(self):
        """Return a callback for write-tool approval in the worker thread.

        The callback blocks the worker until the main (curses) thread
        signals approval or denial.
        """
        def _callback(preview_text: str) -> bool:
            with self._lock:
                self._approval_request = preview_text
                self._approval_scroll = 0
            self._approval_event.clear()
            while not self._approval_event.is_set():
                if self.query_cancelled or not self.running:
                    with self._lock:
                        self._approval_request = None
                    return False
                self._approval_event.wait(timeout=0.2)
            with self._lock:
                self._approval_request = None
                return self._approval_result
        return _callback

    def _llm_worker(self):
        msg_snapshot_len = len(self.messages)
        tool_call_count = 0
        tool_rounds = 0
        t0 = time.time()
        try:
            while True:
                if self.query_cancelled:
                    raise QueryCancelled()

                if self.verbose:
                    n_msgs = len(self.messages)
                    with self._lock:
                        self._pending_output.append(
                            ('system',
                             f'[verbose] Requesting completion from '
                             f'{self.model} ({n_msgs} messages)'))

                response = chat_completion(
                    self.endpoint, self.model, self.messages,
                    active_tools(), self.timeout,
                    thinking=self.thinking,
                    model_params=self.config.get('model_params'))

                if self.query_cancelled:
                    raise QueryCancelled()

                message = response['choices'][0]['message']
                tool_calls = message.get('tool_calls', [])

                if tool_calls:
                    self.messages.append(message)
                    for tc in tool_calls:
                        func = tc['function']
                        with self._lock:
                            self.spinner_msg = f'Calling {func["name"]}'

                    if self.verbose:
                        with self._lock:
                            self._pending_output.append(
                                ('system',
                                 f'[verbose] AI requested '
                                 f'{len(tool_calls)} tool call(s)'))

                    tool_results = process_tool_calls(
                        response, self.journal_file,
                        approval_callback=self._make_approval_callback())

                    for tc, result in zip(tool_calls, tool_results):
                        func = tc['function']
                        try:
                            args = json.loads(
                                func.get('arguments', '{}'))
                        except (json.JSONDecodeError, TypeError):
                            args = {}
                        output = result.get('content', '')
                        tool_call_count += 1

                        if func['name'].startswith('file_'):
                            fname = args.get('path', args.get('file', ''))
                            if fname and func['name'] in (
                                    'file_write', 'file_append'):
                                with self._lock:
                                    if fname not in self.modified_files:
                                        self.modified_files.append(fname)

                        max_l = 999999 if self.verbose else 3
                        formatted = format_tool_output(
                            func['name'], args, output,
                            self.journal_file, max_lines=max_l)
                        self._log(formatted)
                        with self._lock:
                            self._pending_output.append(
                                ('tool', _strip_ansi(formatted)))

                    self.messages.extend(tool_results)
                    tool_rounds += 1
                    if tool_rounds >= MAX_TOOL_ROUNDS:
                        limit_msg = (
                            'I reached the tool-call limit for this '
                            'question. Here is what I found so far — '
                            'please try a more specific question if '
                            'you need more detail.')
                        self.messages.append({
                            'role': 'assistant', 'content': limit_msg})
                        with self._lock:
                            self._pending_output.append(
                                ('assistant', limit_msg))
                        break
                    with self._lock:
                        self.spinner_msg = 'Thinking'
                    continue

                reasoning = message.get('reasoning_content', '')
                if not reasoning:
                    reasoning = message.get('thinking', '')

                content = message.get('content', '')
                elapsed = format_elapsed(time.time() - t0)

                with self._lock:
                    if reasoning:
                        self._pending_output.append(
                            ('system', f'[thinking] {reasoning}'))
                    if content:
                        self.messages.append(
                            {'role': 'assistant', 'content': content})
                        self.last_response = content
                        self._pending_output.append(
                            ('assistant_md', content))
                        self._log(content)
                    if self.verbose and tool_call_count > 0:
                        s = 's' if tool_call_count != 1 else ''
                        self._pending_output.append(
                            ('status',
                             f'{elapsed} · {tool_call_count} tool call{s}'))
                    else:
                        self._pending_output.append(
                            ('status', elapsed))
                break

        except QueryCancelled:
            with self._lock:
                self.messages[:] = self.messages[:msg_snapshot_len - 1]
                self._pending_output.append(
                    ('system', 'Query cancelled.'))
        except (urllib.error.URLError, OSError) as e:
            with self._lock:
                self.messages[:] = self.messages[:msg_snapshot_len - 1]
                self._pending_output.append(
                    ('system',
                     f'Connection error: {e}\n'
                     f'Is the AI endpoint running at {self.endpoint}?'))
        except (KeyError, ValueError, json.JSONDecodeError) as e:
            with self._lock:
                self.messages[:] = self.messages[:msg_snapshot_len - 1]
                self._pending_output.append(
                    ('system', f'Error parsing AI response: {e}'))
                logger.exception('Error parsing response')
        except Exception as e:
            with self._lock:
                self.messages[:] = self.messages[:msg_snapshot_len - 1]
                self._pending_output.append(
                    ('system', f'Unexpected error: {e}'))
                logger.exception('Unexpected error in LLM worker')
        finally:
            with self._lock:
                self.spinner_active = False
            try:
                self._save_current()
            except OSError:
                logger.exception('Error saving session')
            self.llm_done.set()

    def _process_pending_output(self):
        with self._lock:
            pending = list(self._pending_output)
            self._pending_output.clear()
        if not pending or not self.stdscr:
            return
        h, w = self.stdscr.getmaxyx()
        render_w = max(40, w - 6)
        for kind, text in pending:
            if kind == 'assistant_md':
                self._append_rendered(text, role='assistant',
                                      width=render_w)
            elif kind == 'status':
                self._append_rule(text)
                self._set_status(text)
            else:
                self._append_chat(text, role=kind)
        if not self.spinner_active and self._queued_inputs:
            text = self._queued_inputs.pop(0)
            self._append_chat(text, role='user')
            if text.startswith('/'):
                self._execute_command(text)
            else:
                self._submit_query(text)

    # -- Input handling ----------------------------------------------------

    def _handle_input_key(self, key):
        self._tab_options = []
        self._tab_index = -1
        if key == curses.KEY_BACKSPACE or key == 127 or key == 8:
            if self.input_cursor > 0:
                self.input_buffer = (self.input_buffer[:self.input_cursor - 1] +
                                     self.input_buffer[self.input_cursor:])
                self.input_cursor -= 1
        elif key == curses.KEY_DC or key == 4 and self.input_buffer:
            if self.input_cursor < len(self.input_buffer):
                self.input_buffer = (self.input_buffer[:self.input_cursor] +
                                     self.input_buffer[self.input_cursor + 1:])
        elif key == curses.KEY_LEFT:
            if self.input_cursor > 0:
                self.input_cursor -= 1
        elif key == curses.KEY_RIGHT:
            if self.input_cursor < len(self.input_buffer):
                self.input_cursor += 1
        elif key == curses.KEY_HOME or key == 1:
            self.input_cursor = 0
        elif key == curses.KEY_END or key == 5:
            self.input_cursor = len(self.input_buffer)
        elif key == curses.KEY_UP:
            if self.input_history:
                if self.history_idx == -1:
                    self.history_stash = self.input_buffer
                    self.history_idx = len(self.input_history) - 1
                elif self.history_idx > 0:
                    self.history_idx -= 1
                self.input_buffer = self.input_history[self.history_idx]
                self.input_cursor = len(self.input_buffer)
        elif key == curses.KEY_DOWN:
            if self.history_idx >= 0:
                if self.history_idx < len(self.input_history) - 1:
                    self.history_idx += 1
                    self.input_buffer = self.input_history[self.history_idx]
                else:
                    self.history_idx = -1
                    self.input_buffer = self.history_stash
                self.input_cursor = len(self.input_buffer)
        elif key == 11:
            self.input_buffer = self.input_buffer[:self.input_cursor]
        elif key == 21:
            self.input_buffer = self.input_buffer[self.input_cursor:]
            self.input_cursor = 0
        elif key == 23:
            before = self.input_buffer[:self.input_cursor]
            after = self.input_buffer[self.input_cursor:]
            stripped = before.rstrip()
            if stripped:
                last_space = stripped.rfind(' ')
                before = before[:last_space + 1]
            else:
                before = ''
            self.input_buffer = before + after
            self.input_cursor = len(before)
        elif 32 <= key < 127:
            ch = chr(key)
            self.input_buffer = (self.input_buffer[:self.input_cursor] +
                                 ch +
                                 self.input_buffer[self.input_cursor:])
            self.input_cursor += 1
        elif key >= 128 and key < 0x110000:
            try:
                ch = chr(key)
                self.input_buffer = (self.input_buffer[:self.input_cursor] +
                                     ch +
                                     self.input_buffer[self.input_cursor:])
                self.input_cursor += 1
            except (ValueError, OverflowError):
                pass

    def _submit_input(self):
        text = self.input_buffer.strip()
        if not text:
            return
        self.input_history.append(text)
        self.history_idx = -1
        self.history_stash = ''
        self.input_buffer = ''
        self.input_cursor = 0

        if self._prompt_callback:
            cb = self._prompt_callback
            self._prompt_callback = None
            self._prompt_label = ''
            cb(text)
            return

        if self.spinner_active:
            self._queued_inputs.append(text)
            n = len(self._queued_inputs)
            self._set_status(f'Queued ({n} pending)')
            return

        self._append_chat(text, role='user')

        if text.startswith('/'):
            self._execute_command(text)
        else:
            self._submit_query(text)

    def _copy_to_clipboard(self, text):
        from hl.hl_curses_ui import copy_to_clipboard
        return copy_to_clipboard(text)

    # -- Tab completion ----------------------------------------------------

    _HL_SUBS = [
        'accounts', 'activity', 'balance', 'balancesheet',
        'balancesheetequity', 'cashflow', 'check', 'close',
        'commodities', 'descriptions', 'diff', 'files',
        'import', 'incomestatement', 'notes', 'payees',
        'prices', 'print', 'register', 'rewrite', 'roi',
        'stats', 'tags',
        'bal', 'bs', 'bse', 'cf', 'is', 'reg',
    ]
    _HL_FLAGS = [
        '--begin', '--end', '--period', '--daily', '--weekly',
        '--monthly', '--quarterly', '--yearly', '--depth', '--tree',
        '--flat', '--sort-amount', '--budget', '--cost', '--market',
        '--exchange', '--real', '--empty', '--unmarked', '--pending',
        '--cleared', '--pretty', '--pivot', '--file', '--alias',
        '--auto', '--forecast', '--strict', '--infer-costs',
        '--infer-equity', '--output-format', '--average', '--percent',
        '--row-total', '--no-total', '--transpose', '--color',
        '--help', '--value', '--commodity-style',
    ]

    def _get_accounts(self) -> list[str]:
        if self._cached_accounts is not None:
            return self._cached_accounts
        try:
            result = subprocess.run(
                ['hledger', 'accounts', '--flat', '-f', self.journal_file],
                capture_output=True, text=True, timeout=5,
            )
            self._cached_accounts = result.stdout.strip().splitlines()
        except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
            self._cached_accounts = []
        return self._cached_accounts

    def _get_tab_options(self, text: str) -> list[str]:
        if text.startswith('/'):
            if text.startswith('/help '):
                sub = text[6:]
                return [f'/help {s}' for s in HELP_COMPLETIONS
                        if s.startswith(sub)]
            if text.startswith('/model '):
                sub = text[7:]
                models = fetch_available_models(self.endpoint)
                return [f'/model {m}' for m in models
                        if m.startswith(sub)]
            if text.startswith('/set model '):
                sub = text[11:]
                models = fetch_available_models(self.endpoint)
                return [f'/set model {m}' for m in models
                        if m.startswith(sub)]
            if text.startswith('/set '):
                sub = text[5:]
                return [f'/set {s}' for s in SET_SUBCOMMANDS
                        if s.startswith(sub)]
            if text.startswith('/mcp '):
                rest = text[5:]
                parts = rest.split()
                if len(parts) <= 1:
                    sub = parts[0] if parts else ''
                    return [f'/mcp {s}' for s in MCP_SUBCOMMANDS
                            if s.startswith(sub)]
                if parts[0] in ('on', 'off', 'set'):
                    srv = parts[1] if len(parts) > 1 else ''
                    pfx = f'/mcp {parts[0]} '
                    return [f'{pfx}{s}' for s in MCP_SERVERS
                            if s.startswith(srv)]
            if text.startswith('/session '):
                sub = text[9:]
                return [f'/session {s}' for s in SESSION_SUBCOMMANDS
                        if s.startswith(sub)]
            if text.startswith('/think '):
                sub = text[7:]
                return [f'/think {s}' for s in ('on', 'off')
                        if s.startswith(sub)]
            if text.startswith('/verbose '):
                sub = text[9:]
                return [f'/verbose {s}' for s in ('on', 'off')
                        if s.startswith(sub)]
            if text.startswith('/shortcut '):
                sub = text[10:]
                return [f'/shortcut {s}' for s in SHORTCUT_CATEGORIES
                        if s.startswith(sub)]
            return [c[0] for c in PALETTE_COMMANDS
                    if c[0].startswith(text)]

        is_h_alias = False
        hl_text = text
        if text == 'h ' or (text.startswith('h ') and len(text) > 2):
            is_h_alias = True
            hl_text = 'hledger ' + text[2:]

        if hl_text.startswith('hledger'):
            words = hl_text.split()
            pfx = 'h' if is_h_alias else 'hledger'
            if len(words) == 1 and not hl_text.endswith(' '):
                return [f'{pfx} ']
            if len(words) == 1 and hl_text.endswith(' '):
                return sorted(f'{pfx} {s}' for s in self._HL_SUBS)
            if len(words) == 2 and not hl_text.endswith(' '):
                sub = words[1]
                return sorted(f'{pfx} {s}' for s in self._HL_SUBS
                              if s.startswith(sub))
            if len(words) >= 2:
                last = words[-1]
                base = ' '.join([pfx] + words[1:-1])
                if hl_text.endswith(' '):
                    base = ' '.join([pfx] + words[1:])
                    last = ''
                if last.startswith('--'):
                    return sorted(f'{base} {f}'
                                  for f in self._HL_FLAGS
                                  if f.startswith(last))
                if last.startswith('-') and not last.startswith('--'):
                    return []
                accounts = self._get_accounts()
                if accounts:
                    if hl_text.endswith(' '):
                        return sorted(f'{base} {a}' for a in accounts)[:20]
                    return sorted(f'{base} {a}' for a in accounts
                                  if a.startswith(last))[:20]
            return []

        options: list[str] = []
        expert_cmds = self.config.get('expert_commands', [])
        for cmd in expert_cmds:
            prompts = cmd.get('prompt', [])
            if isinstance(prompts, str):
                prompts = [prompts]
            for p in prompts:
                if p.lower().startswith(text.lower()):
                    options.append(p)
        return options

    def _tab_complete(self):
        text = self.input_buffer

        if self._tab_options:
            filled = [o + (' ' if not o.endswith(' ') else '')
                      for o in self._tab_options]
            if text == self._tab_common or text in filled:
                self._tab_index = (self._tab_index + 1) % len(self._tab_options)
                choice = self._tab_options[self._tab_index]
                self.input_buffer = choice + (' ' if not choice.endswith(' ') else '')
                self.input_cursor = len(self.input_buffer)
                self._set_status(
                    f'({self._tab_index + 1}/{len(self._tab_options)})  '
                    + '  '.join(self._tab_options[:12]))
                return

        options = self._get_tab_options(text)
        if not options:
            return

        if len(options) == 1:
            self.input_buffer = options[0] + (' ' if not options[0].endswith(' ') else '')
            self.input_cursor = len(self.input_buffer)
            self._tab_options = []
            return

        common = os.path.commonprefix(options)
        if len(common) > len(text):
            self.input_buffer = common
            self.input_cursor = len(self.input_buffer)

        self._tab_options = options
        self._tab_index = -1
        self._tab_prefix = text
        self._tab_common = self.input_buffer
        self._set_status('  '.join(o for o in options[:12]))

    # -- Main run loop -----------------------------------------------------

    def run(self):
        detect_terminal_bg()
        if self.log_file:
            try:
                self.log_fh = open(self.log_file, 'a', encoding='utf-8')
            except OSError:
                logger.debug("Failed to open log file", exc_info=True)

        self.current_session_id = self.db.create_session()

        self._append_chat(
            f'hledger-ai — AI accounting assistant ({self.model})',
            role='system')
        self._append_chat(f'Journal: {self.journal_file}', role='system')
        self._append_chat(
            f'Sessions: {self.db.session_count()} · '
            f'Type /help or Ctrl+P for commands',
            role='system')
        self._append_chat('', role='system')

        try:
            curses.wrapper(self._curses_main)
        except KeyboardInterrupt:
            pass

        if self.log_fh:
            self.log_fh.close()
        self.db.close()

    def _curses_main(self, stdscr):
        self.stdscr = stdscr
        curses.use_default_colors()
        curses.start_color()
        _init_tui_colors()
        curses.curs_set(0)
        stdscr.timeout(50)
        stdscr.keypad(True)

        try:
            curses.mousemask(curses.ALL_MOUSE_EVENTS |
                             curses.REPORT_MOUSE_POSITION)
        except (AttributeError, curses.error):
            pass

        while self.running:
            try:
                self._process_pending_output()
            except (curses.error, ValueError, RuntimeError):
                logger.exception('Error processing pending output')

            if self.spinner_active:
                self.spinner_frame += 1

            try:
                stdscr.erase()
                h, w = stdscr.getmaxyx()
                if h < 5 or w < 40:
                    safe_addstr(stdscr, 0, 0, 'Terminal too small',
                                curses.A_BOLD)
                else:
                    self._draw_status_bar(stdscr, h, w)
                    self._draw_dashboard(stdscr, h, w)
                    self._draw_chat(stdscr, h, w)
                    self._draw_scroll_indicator(stdscr, h, w)
                    self._draw_input(stdscr, h, w)
                    self._draw_sidebar(stdscr, h, w)
                    if self.overlay:
                        self._draw_overlay(stdscr, h, w)
                    if self._approval_request:
                        self._draw_approval_overlay(stdscr, h, w)
                    if self.overlay or self._approval_request:
                        curses.curs_set(0)
                    else:
                        try:
                            curses.curs_set(1)
                            stdscr.move(self._cursor_y, self._cursor_x)
                        except curses.error:
                            pass
                stdscr.refresh()
            except KeyboardInterrupt:
                self._save_current()
                self.running = False
                self._approval_event.set()
                break
            except curses.error:
                pass

            try:
                key = stdscr.getch()
            except KeyboardInterrupt:
                self._save_current()
                self.running = False
                self._approval_event.set()
                break
            except curses.error:
                continue

            if key == -1:
                continue

            if key == curses.KEY_RESIZE:
                try:
                    curses.update_lines_cols()
                except AttributeError:
                    pass
                stdscr.clear()
                stdscr.refresh()
                continue

            if self.overlay:
                self._handle_overlay_key(key)
                continue

            if self._approval_request is not None:
                self._handle_approval_key(key)
                continue

            if key == curses.KEY_MOUSE:
                try:
                    _, mx, my, _, bstate = curses.getmouse()
                    h, w = stdscr.getmaxyx()
                    dash_h = self._dashboard_height()
                    chat_h = h - 4 - dash_h
                    chat_top = 1 + dash_h
                    if chat_top <= my <= chat_top + chat_h - 1:
                        if bstate & curses.BUTTON4_PRESSED:
                            self.scroll_offset = max(
                                0, self.scroll_offset - 3)
                            self.follow_mode = False
                        elif bstate & curses.BUTTON5_PRESSED:
                            total = len(self.chat_lines)
                            max_off = max(0, total - chat_h)
                            self.scroll_offset = min(
                                max_off, self.scroll_offset + 3)
                            if self.scroll_offset >= max_off:
                                self.follow_mode = True
                except curses.error:
                    pass
                continue

            if key == 16:
                self._open_overlay('palette')
                continue
            elif key == 19:
                self.show_sidebar = not self.show_sidebar
                continue
            elif key == 12:
                self.chat_lines.clear()
                self.scroll_offset = 0
                self.follow_mode = True
                continue
            elif key == 4:
                if not self.input_buffer:
                    self._save_current()
                    self.running = False
                    self._approval_event.set()
                    continue
            elif key == 6:
                self.follow_mode = not self.follow_mode
                if self.follow_mode:
                    self._scroll_to_bottom()
                continue
            elif key == 20:
                if _SYSMON_AVAILABLE:
                    self.show_dashboard = not self.show_dashboard
                    if self.show_dashboard and self._sysmon is None:
                        self._sysmon = SysMonitor()
                    if self.follow_mode:
                        self._scroll_to_bottom()
                else:
                    self._set_status('System monitor not available (Linux only)')
                continue
            elif key == 29:
                self._open_overlay('sessions')
                continue

            if key == 27:
                now = time.monotonic()
                if self.spinner_active:
                    if now - self._last_esc_time < 0.5:
                        self.query_cancelled = True
                        self._set_status('Cancelling query...')
                        self._last_esc_time = 0.0
                    else:
                        self._last_esc_time = now
                        self._set_status('Press ESC again to cancel')
                continue
            elif key == 3:
                if self.spinner_active:
                    self.query_cancelled = True
                    self._set_status('Cancelling query...')
                    continue
                else:
                    self._save_current()
                    self.running = False
                    self._approval_event.set()
                    continue

            if key == curses.KEY_PPAGE:
                h, w = stdscr.getmaxyx()
                dash_h = self._dashboard_height()
                chat_h = h - 4 - dash_h
                self.scroll_offset = max(0, self.scroll_offset - chat_h)
                self.follow_mode = False
                continue
            elif key == curses.KEY_NPAGE:
                h, w = stdscr.getmaxyx()
                dash_h = self._dashboard_height()
                chat_h = h - 4 - dash_h
                total = len(self.chat_lines)
                max_off = max(0, total - chat_h)
                self.scroll_offset = min(max_off,
                                         self.scroll_offset + chat_h)
                if self.scroll_offset >= max_off:
                    self.follow_mode = True
                continue

            if key in (10, 13, curses.KEY_ENTER):
                self._submit_input()
                continue

            if key == 9:
                if self.show_sidebar and not self.input_buffer:
                    _tabs = ['info', 'stats', 'settings']
                    _idx = _tabs.index(self.sidebar_tab) if self.sidebar_tab in _tabs else 0
                    self.sidebar_tab = _tabs[(_idx + 1) % len(_tabs)]
                else:
                    self._tab_complete()
                continue

            if key == 25:
                last_text = ''
                for role, line in reversed(self.chat_lines):
                    if role == 'assistant':
                        plain = _strip_ansi(line)
                        if plain.strip():
                            last_text = plain
                            break
                if last_text and self._copy_to_clipboard(last_text):
                    self._set_status('Copied to clipboard')
                else:
                    self._set_status('No text to copy / clipboard unavailable')
                continue

            if key == 14:
                self._open_overlay('mcp')
                continue

            if key == 7:
                self._open_overlay('files')
                continue

            self._handle_input_key(key)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def run_chat_tui(config: dict):
    """Launch the curses TUI chat interface."""
    if curses is None:
        print('Error: curses module not available', file=sys.stderr)
        return
    tui = ChatTUI(config)
    tui.run()


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog='hl ai-tui',
        description='Curses TUI chat interface for hledger-ai',
    )
    p.add_argument('--check-curses', action='store_true',
                   help='Check if curses is available and exit')
    return p


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.check_curses:
        if curses is not None:
            print('curses: available')
            return 0
        else:
            print('curses: not available')
            return 1

    parser.print_help()
    return 0


if __name__ == '__main__':
    sys.exit(main())
