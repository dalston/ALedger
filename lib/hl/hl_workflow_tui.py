"""hl_workflow_tui -- curses TUI for managing workflows.

Master-detail interface showing workflow list on the left and
selected workflow details on the right. Supports:

- TAB-based panel switching between list and detail
- Search bar with fuzzy matching across all workflow fields
- YAML-style detail editor with read-only/edit modes
- Open-in-editor integration (--editor / $EDITOR / vim / vi)
- Nested workflow tree display
- Notes and Description field editing

Usage as library::

    from hl.hl_workflow_tui import WorkflowTUI
    tui = WorkflowTUI(store=store)
    curses.wrapper(tui.run)

Usage from CLI::

    python -m hl.hl_workflow_tui
    python -m hl.hl_workflow_tui --store-dir /tmp/wf
"""
from __future__ import annotations

import curses
import logging
import os
import re
import subprocess
import sys
import threading
import time
from datetime import datetime

from hl.hl_curses_ui import (
    init_colors, safe_addstr, truncate, check_term_size,
    draw_size_warning, draw_footer, draw_help_overlay,
    enable_mouse, LineEditor,
    COLOR_GREEN, COLOR_RED, COLOR_YELLOW, COLOR_CYAN,
    COLOR_BLUE, COLOR_DIM, COLOR_STATUS_BAR, COLOR_CURSOR,
    COLOR_POPUP, COLOR_POPUP_SEL, COLOR_POPUP_BORDER,
    COLOR_MAGENTA,
)
from hl.hl_workflow import (
    Workflow, WorkflowStep, WorkflowStore, WorkflowRunner,
    ON_ERROR_CHOICES, detect_step_type, find_editor,
    save_run_log, list_run_logs,
)

__all__ = ['WorkflowTUI']

logger = logging.getLogger(__name__)

# ── Mode constants ────────────────────────────────────────────────────

MODE_NORMAL = 'normal'
MODE_CREATE = 'create'
MODE_RENAME = 'rename'
MODE_ADD_STEP = 'add_step'
MODE_CONFIRM_DELETE = 'confirm_delete'
MODE_RUN_OUTPUT = 'run_output'
MODE_HELP = 'help'
MODE_EDIT_DESC = 'edit_desc'
MODE_LOGS = 'logs'
MODE_SEARCH = 'search'
MODE_EDIT_NOTES = 'edit_notes'
MODE_EDIT_SCHEDULE = 'edit_schedule'
MODE_EDIT_FIELD = 'edit_field'
MODE_LOGS_FULLSCREEN = 'logs_fullscreen'

# Panel focus
FOCUS_LIST = 'list'
FOCUS_DETAIL = 'detail'

LIST_WIDTH_RATIO = 0.35
MIN_LIST_WIDTH = 24
MAX_LIST_WIDTH = 50

# Detail panel field definitions (order matters for display)
DETAIL_FIELDS = [
    'name', 'description', 'notes', 'id', 'enabled',
    'schedule', 'tags', 'modified', 'steps',
]
PROTECTED_FIELDS = {'id', 'modified'}
TOGGLE_FIELDS = {'enabled'}

# Step type colors
STEP_TYPE_COLORS = {
    'hledger': COLOR_GREEN,
    'shell': COLOR_YELLOW,
    'ai_command': COLOR_CYAN,
    'builtin': COLOR_BLUE,
    'workflow': COLOR_MAGENTA,
}


def _fuzzy_match(query: str, text: str) -> bool:
    """Case-insensitive fuzzy match: all query chars appear in order."""
    text_lower = text.lower()
    qi = 0
    for ch in text_lower:
        if qi < len(query) and ch == query[qi]:
            qi += 1
    return qi == len(query)


def _workflow_matches(wf: Workflow, query: str) -> bool:
    """Check if workflow matches search query across all fields."""
    q = query.lower().strip()
    if not q:
        return True

    tokens = q.split()
    for token in tokens:
        if token in ('enabled=yes', 'enabled=true'):
            if not wf.enabled:
                return False
            continue
        if token in ('enabled=no', 'enabled=false'):
            if wf.enabled:
                return False
            continue
        if token in ('scheduled=yes', 'scheduled=true'):
            if not wf.schedule:
                return False
            continue
        if token in ('scheduled=no', 'scheduled=false'):
            if wf.schedule:
                return False
            continue

        blob = ' '.join([
            wf.name,
            wf.description,
            wf.notes,
            wf.schedule or '',
            'enabled' if wf.enabled else 'disabled',
            'scheduled' if wf.schedule else 'unscheduled',
            wf.modified or '',
            ' '.join(wf.tags),
            ' '.join(s.command for s in wf.steps),
            ' '.join(s.description for s in wf.steps if s.description),
        ]).lower()

        if not _fuzzy_match(token, blob):
            return False
    return True


def _build_workflow_tree(workflows: list[Workflow],
                         store: WorkflowStore) -> list[tuple[Workflow, int]]:
    """Build flat list with indentation for nested workflows.

    Returns list of (workflow, indent_level) tuples. Nested workflows
    referenced in steps are shown indented under their parent.
    """
    seen: set[str] = set()
    result: list[tuple[Workflow, int]] = []
    wf_by_name: dict[str, Workflow] = {w.name.lower(): w for w in workflows}

    def _add(wf: Workflow, level: int) -> None:
        if wf.name.lower() in seen:
            return
        seen.add(wf.name.lower())
        result.append((wf, level))
        for step in wf.steps:
            stype = detect_step_type(step.command, store)
            if stype == 'workflow':
                child_name = step.command.strip().lower()
                child = wf_by_name.get(child_name)
                if child and child.name.lower() not in seen:
                    _add(child, level + 1)

    for wf in workflows:
        if wf.name.lower() not in seen:
            _add(wf, 0)

    return result


class WorkflowTUI:
    """Curses-based workflow manager with master-detail layout."""

    def __init__(self, store: WorkflowStore | None = None,
                 store_dir: str = '', editor: str = ''):
        self.store = store or WorkflowStore(store_dir or '')
        self.log_dir = ''
        if store_dir:
            self.log_dir = os.path.join(
                os.path.dirname(store_dir.rstrip('/')),
                'logs', 'workflows',
            )
        self.cli_editor = editor

        # Workflow data
        self.workflows: list[Workflow] = []
        self.filtered: list[tuple[Workflow, int]] = []
        self.cursor = 0
        self.scroll_offset = 0

        # Panel focus & mode
        self.focus = FOCUS_LIST
        self.mode = MODE_NORMAL
        self.edit_mode = False

        # Search
        self.search_editor = LineEditor()

        # Detail panel state
        self.detail_cursor = 0
        self.detail_scroll = 0
        self.step_cursor = 0
        self.detail_field_index = 0

        # Input overlay
        self.editor: LineEditor | None = None
        self._edit_field_name = ''

        # Run state
        self.run_output: list[str] = []
        self.run_output_scroll = 0
        self.run_thread: threading.Thread | None = None
        self.run_in_progress = False
        self.run_finished = False

        # Log state
        self.log_entries: list[dict] = []
        self.log_scroll = 0
        self.log_preview_lines: list[str] = []
        self.logs_fullscreen = False
        self.logs_search_editor = LineEditor()

        # Status bar
        self.status_message = ''
        self.status_time = 0.0

    # ── Data helpers ──────────────────────────────────────────────────

    def _reload(self) -> None:
        self.workflows = self.store.list_workflows()
        self._refilter()

    def _refilter(self) -> None:
        q = self.search_editor.text
        if q:
            matched = [w for w in self.workflows
                        if _workflow_matches(w, q)]
        else:
            matched = list(self.workflows)
        self.filtered = _build_workflow_tree(matched, self.store)
        if self.cursor >= len(self.filtered):
            self.cursor = max(0, len(self.filtered) - 1)

    def _set_status(self, msg: str) -> None:
        self.status_message = msg
        self.status_time = time.time()

    def _selected(self) -> Workflow | None:
        if 0 <= self.cursor < len(self.filtered):
            return self.filtered[self.cursor][0]
        return None

    def _selected_indent(self) -> int:
        if 0 <= self.cursor < len(self.filtered):
            return self.filtered[self.cursor][1]
        return 0

    def _refresh_log_preview(self) -> None:
        """Load last 4 lines of the log file for the selected workflow."""
        wf = self._selected()
        if not wf or not self.log_dir:
            self.log_preview_lines = []
            return
        from hl.hl_workflow import _sanitize_name
        slug = _sanitize_name(wf.name)
        fpath = os.path.join(self.log_dir, f'{slug}.log')
        if not os.path.isfile(fpath):
            self.log_preview_lines = []
            return
        try:
            with open(fpath, encoding='utf-8') as fh:
                all_lines = fh.read().splitlines()
            tail = [ln for ln in all_lines if ln.strip()]
            self.log_preview_lines = tail[-4:] if len(tail) > 4 else tail
        except OSError:
            self.log_preview_lines = []

    @property
    def search_text(self) -> str:
        return self.search_editor.text

    @search_text.setter
    def search_text(self, val: str) -> None:
        self.search_editor.text = val
        self.search_editor.cursor = len(val)

    # ── Main loop ─────────────────────────────────────────────────────

    def run(self, stdscr) -> None:
        init_colors()
        try:
            curses.curs_set(0)
        except curses.error:
            pass
        enable_mouse()
        stdscr.timeout(200)
        self._reload()

        while True:
            if not check_term_size(stdscr):
                draw_size_warning(stdscr)
                key = stdscr.getch()
                if key == ord('q') or key == 27:
                    break
                continue

            stdscr.erase()
            h, w = stdscr.getmaxyx()

            self._refresh_log_preview()
            self._draw_status_bar(stdscr, h, w)
            self._draw_search_bar(stdscr, h, w)
            self._draw_list(stdscr, h, w)
            self._draw_detail(stdscr, h, w)
            self._draw_log_preview(stdscr, h, w)
            self._draw_footer(stdscr, h, w)

            if self.mode == MODE_HELP:
                self._draw_help_overlay(stdscr, h, w)
            elif self.mode == MODE_CONFIRM_DELETE:
                self._draw_confirm_overlay(stdscr, h, w)
            elif self.mode == MODE_RUN_OUTPUT:
                self._draw_run_overlay(stdscr, h, w)
            elif self.mode == MODE_LOGS:
                self._draw_logs_overlay(stdscr, h, w)
            elif self.mode == MODE_LOGS_FULLSCREEN:
                self._draw_logs_fullscreen(stdscr, h, w)
            elif self.mode in (MODE_CREATE, MODE_RENAME, MODE_EDIT_DESC,
                               MODE_ADD_STEP, MODE_EDIT_NOTES,
                               MODE_EDIT_SCHEDULE, MODE_EDIT_FIELD):
                self._draw_input_overlay(stdscr, h, w)

            stdscr.refresh()
            key = stdscr.getch()

            if key == curses.KEY_RESIZE:
                continue
            if key == -1:
                if (self.status_message
                        and time.time() - self.status_time > 3.0):
                    self.status_message = ''
                if self.run_in_progress and self.run_finished:
                    self.run_in_progress = False
                    self._set_status('Workflow run complete')
                continue

            # Mode dispatch
            if self.mode == MODE_HELP:
                self.mode = MODE_NORMAL
                continue
            if self.mode == MODE_CONFIRM_DELETE:
                self._handle_confirm_delete(key)
                continue
            if self.mode == MODE_RUN_OUTPUT:
                self._handle_run_output(key)
                continue
            if self.mode == MODE_LOGS:
                self._handle_logs(key)
                continue
            if self.mode == MODE_LOGS_FULLSCREEN:
                self._handle_logs_fullscreen(key)
                continue
            if self.mode == MODE_SEARCH:
                self._handle_search_key(key)
                continue
            if self.mode in (MODE_CREATE, MODE_RENAME, MODE_EDIT_DESC,
                             MODE_ADD_STEP, MODE_EDIT_NOTES,
                             MODE_EDIT_SCHEDULE, MODE_EDIT_FIELD):
                self._handle_input(key)
                continue

            if not self._handle_normal(key):
                break

    # ── Drawing ───────────────────────────────────────────────────────

    def _list_width(self, w: int) -> int:
        lw = int(w * LIST_WIDTH_RATIO)
        return max(MIN_LIST_WIDTH, min(MAX_LIST_WIDTH, lw))

    def _draw_status_bar(self, stdscr, h: int, w: int) -> None:
        attr = curses.color_pair(COLOR_STATUS_BAR) | curses.A_BOLD
        bar = ' WORKFLOWS'.ljust(w)
        safe_addstr(stdscr, 0, 0, bar, attr)
        count = f'{len(self.filtered)} workflows '
        safe_addstr(stdscr, 0, w - len(count), count, attr)

    def _draw_search_bar(self, stdscr, h: int, w: int) -> None:
        lw = self._list_width(w)
        prefix = '/'
        if self.mode == MODE_SEARCH:
            attr = curses.A_BOLD
        else:
            attr = curses.color_pair(COLOR_DIM)

        safe_addstr(stdscr, 1, 0, prefix, attr | curses.A_BOLD)
        text = self.search_text if self.search_text else (
            '' if self.mode == MODE_SEARCH
            else 'type / to search...'
        )
        text_attr = (curses.A_NORMAL
                     if self.search_text or self.mode == MODE_SEARCH
                     else curses.A_DIM)
        safe_addstr(stdscr, 1, len(prefix),
                    text[:lw - len(prefix) - 1], text_attr)

        if self.mode == MODE_SEARCH:
            cx = len(prefix) + self.search_editor.cursor
            if cx < lw:
                try:
                    curses.curs_set(1)
                    stdscr.move(1, cx)
                except curses.error:
                    pass

    def _draw_list(self, stdscr, h: int, w: int) -> None:
        lw = self._list_width(w)
        list_start = 2
        list_h = h - list_start - 1
        if list_h <= 0:
            return

        if not self.filtered:
            safe_addstr(stdscr, list_start, 1, 'No workflows.',
                        curses.color_pair(COLOR_DIM))
            safe_addstr(stdscr, list_start + 1, 1, 'Press c to create one.',
                        curses.color_pair(COLOR_DIM))
            return

        if self.cursor < self.scroll_offset:
            self.scroll_offset = self.cursor
        if self.cursor >= self.scroll_offset + list_h:
            self.scroll_offset = self.cursor - list_h + 1

        for i in range(list_h):
            idx = self.scroll_offset + i
            if idx >= len(self.filtered):
                break
            wf, indent = self.filtered[idx]
            row = list_start + i
            is_sel = idx == self.cursor
            is_focused = self.focus == FOCUS_LIST

            if is_sel and is_focused:
                attr = curses.color_pair(COLOR_CURSOR) | curses.A_BOLD
            elif is_sel:
                attr = curses.A_REVERSE
            elif not wf.enabled:
                attr = curses.color_pair(COLOR_DIM)
            else:
                attr = curses.A_NORMAL

            indent_str = '  ' * indent
            tree_char = ''
            if indent > 0:
                tree_char = '└ '

            indicator = '>' if (is_sel and is_focused) else ' '
            enabled_ch = '+' if wf.enabled else '-'
            step_count = f'[{len(wf.steps)}]'
            prefix_part = f'{indicator} {enabled_ch} {indent_str}{tree_char}'
            name_w = lw - len(prefix_part) - len(step_count) - 1
            name = truncate(wf.name, max(4, name_w))
            line = f'{prefix_part}{name}'
            line = line.ljust(lw - len(step_count) - 1) + step_count
            safe_addstr(stdscr, row, 0, line[:lw], attr)

        # Separator
        sep_x = lw
        sep_attr = curses.color_pair(COLOR_DIM)
        for row in range(1, h - 1):
            safe_addstr(stdscr, row, sep_x, '│', sep_attr)

    def _draw_detail(self, stdscr, h: int, w: int) -> None:
        lw = self._list_width(w)
        dx = lw + 2
        dw = w - dx - 1
        if dw < 10:
            return
        wf = self._selected()
        if not wf:
            safe_addstr(stdscr, 2, dx, 'Select a workflow',
                        curses.color_pair(COLOR_DIM))
            return

        is_focused = self.focus == FOCUS_DETAIL
        row = 1
        label_attr = curses.color_pair(COLOR_CYAN)
        protected_attr = curses.color_pair(COLOR_DIM)
        field_idx = 0

        def _field_highlight(fi: int, protected: bool = False) -> int:
            if protected:
                return protected_attr
            if is_focused and fi == self.detail_field_index:
                if self.edit_mode:
                    return curses.color_pair(COLOR_GREEN) | curses.A_BOLD
                return curses.A_REVERSE
            return curses.A_NORMAL

        # Name
        safe_addstr(stdscr, row, dx, 'Name: ', label_attr)
        safe_addstr(stdscr, row, dx + 6,
                    truncate(wf.name, dw - 6),
                    _field_highlight(field_idx))
        field_idx += 1
        row += 1

        # Description
        safe_addstr(stdscr, row, dx, 'Description: ', label_attr)
        desc_text = wf.description or '(none)'
        safe_addstr(stdscr, row, dx + 13,
                    truncate(desc_text, dw - 13),
                    _field_highlight(field_idx))
        field_idx += 1
        row += 1

        # Notes
        safe_addstr(stdscr, row, dx, 'Notes: ', label_attr)
        notes_text = wf.notes or '(none)'
        safe_addstr(stdscr, row, dx + 7,
                    truncate(notes_text, dw - 7),
                    _field_highlight(field_idx))
        field_idx += 1
        row += 1

        row += 1  # blank separator

        # ID (protected)
        safe_addstr(stdscr, row, dx, 'ID: ', label_attr)
        safe_addstr(stdscr, row, dx + 4,
                    truncate(wf.id, dw - 4),
                    _field_highlight(field_idx, protected=True))
        field_idx += 1
        row += 1

        # Enabled
        safe_addstr(stdscr, row, dx, 'Enabled: ', label_attr)
        en = 'yes' if wf.enabled else 'no'
        en_attr = (curses.color_pair(COLOR_GREEN) if wf.enabled
                   else curses.color_pair(COLOR_RED))
        if is_focused and field_idx == self.detail_field_index:
            en_attr = curses.A_REVERSE | curses.A_BOLD
        safe_addstr(stdscr, row, dx + 9, en, en_attr)
        field_idx += 1
        row += 1

        # Schedule
        safe_addstr(stdscr, row, dx, 'Schedule: ', label_attr)
        safe_addstr(stdscr, row, dx + 10,
                    truncate(wf.schedule or '(none)', dw - 10),
                    _field_highlight(field_idx))
        field_idx += 1
        row += 1

        # Tags
        if wf.tags:
            safe_addstr(stdscr, row, dx, 'Tags: ', label_attr)
            safe_addstr(stdscr, row, dx + 6,
                        truncate(', '.join(wf.tags), dw - 6),
                        _field_highlight(field_idx))
            field_idx += 1
            row += 1

        # Modified (protected)
        safe_addstr(stdscr, row, dx, 'Modified: ', label_attr)
        safe_addstr(stdscr, row, dx + 10,
                    truncate(wf.modified or '(none)', dw - 10),
                    _field_highlight(field_idx, protected=True))
        field_idx += 1
        row += 2

        # Steps header
        steps_field_start = field_idx
        steps_label = f'Steps ({len(wf.steps)}):'
        safe_addstr(stdscr, row, dx, steps_label,
                    curses.A_BOLD | curses.color_pair(COLOR_CYAN))
        row += 1

        if not wf.steps:
            safe_addstr(stdscr, row, dx + 2, '(no steps - press a to add)',
                        curses.color_pair(COLOR_DIM))
        else:
            avail = h - row - 2
            for si, step in enumerate(wf.steps):
                if si >= avail:
                    safe_addstr(stdscr, row, dx,
                                f'  ... +{len(wf.steps) - si} more',
                                curses.color_pair(COLOR_DIM))
                    break
                is_step_sel = (is_focused and si == self.step_cursor
                               and self.detail_field_index >= steps_field_start)
                prefix = '▸' if is_step_sel else ' '
                stype = detect_step_type(step.command, self.store)
                type_attr = curses.color_pair(
                    STEP_TYPE_COLORS.get(stype, 0))
                if is_step_sel:
                    type_attr = type_attr | curses.A_BOLD | curses.A_REVERSE

                step_label = step.display_label()
                if stype == 'workflow':
                    step_label = f'⟳ {step_label}'
                step_label = truncate(step_label, dw - 7)
                num_str = f'{prefix} {si + 1}. '
                safe_addstr(stdscr, row, dx, num_str, curses.A_DIM)
                safe_addstr(stdscr, row, dx + len(num_str),
                            step_label, type_attr)
                if step.description:
                    desc_y = row
                    desc_x = dx + len(num_str) + len(step_label) + 1
                    if desc_x + 4 < dx + dw:
                        safe_addstr(stdscr, desc_y, desc_x,
                                    truncate(f'({step.description})',
                                             dw - (desc_x - dx)),
                                    curses.color_pair(COLOR_DIM))
                row += 1

        self._max_detail_fields = field_idx

    def _draw_log_preview(self, stdscr, h: int, w: int) -> None:
        """Draw last 4 lines of log below the detail panel (right side)."""
        if not self.log_preview_lines:
            return
        lw = self._list_width(w)
        dx = lw + 2
        dw = w - dx - 1
        if dw < 10:
            return
        preview_h = min(4, len(self.log_preview_lines))
        start_row = h - 2 - preview_h
        if start_row < 3:
            return
        sep_row = start_row - 1
        sep_label = '─ Recent Logs '
        sep_line = sep_label + '─' * max(0, dw - len(sep_label))
        safe_addstr(stdscr, sep_row, dx,
                    truncate(sep_line, dw),
                    curses.color_pair(COLOR_DIM))
        for i, line in enumerate(self.log_preview_lines):
            row = start_row + i
            if row >= h - 1:
                break
            safe_addstr(stdscr, row, dx,
                        truncate(line, dw),
                        curses.color_pair(COLOR_DIM))

    _FOOTER_EDIT = [
        ('Enter', 'edit'), ('t', 'toggle'),
        ('Esc', 'read-only'), ('a', 'add step'),
        ('x', 'del step'), ('o', 'editor'), ('q', 'quit'),
    ]
    _FOOTER_DETAIL = [
        ('h', 'list'), ('i', 'edit'),
        ('Space', 'toggle'), ('L', 'logs'),
        ('a', 'step+'), ('x', 'step-'),
        ('r', 'run'), ('?', 'help'), ('q', 'quit'),
    ]
    _FOOTER_LIST = [
        ('/', 'search'), ('l', 'detail'), ('Enter', 'detail'),
        ('c', 'create'), ('d', 'delete'), ('r', 'run'),
        ('L', 'logs'), ('?', 'help'), ('q', 'quit'),
    ]

    def _draw_footer(self, stdscr, h: int, w: int) -> None:
        row = h - 1
        if self.status_message:
            attr = curses.color_pair(COLOR_YELLOW) | curses.A_BOLD
            safe_addstr(stdscr, row, 0, ' ' * w, attr)
            safe_addstr(stdscr, row, 1, truncate(self.status_message,
                                                  w - 2), attr)
            return

        if self.focus == FOCUS_DETAIL and self.edit_mode:
            keys = self._FOOTER_EDIT
        elif self.focus == FOCUS_DETAIL:
            keys = self._FOOTER_DETAIL
        else:
            keys = self._FOOTER_LIST

        draw_footer(stdscr, row, keys,
                    bg_attr=curses.color_pair(COLOR_STATUS_BAR))

    # ── Overlays ──────────────────────────────────────────────────────

    def _draw_box(self, stdscr, sy, sx, oh, ow):
        border = curses.color_pair(COLOR_POPUP_BORDER)
        safe_addstr(stdscr, sy, sx, '┌' + '─' * (ow - 2) + '┐', border)
        for i in range(1, oh - 1):
            safe_addstr(stdscr, sy + i, sx,
                        '│' + ' ' * (ow - 2) + '│', border)
        safe_addstr(stdscr, sy + oh - 1, sx,
                    '└' + '─' * (ow - 2) + '┘', border)

    _HELP_SECTIONS: list[tuple[str, list[tuple[str, str]]]] = [
        ("Navigation", [
            ("h / ←", "Go to list panel"),
            ("l / → / Enter", "Go to detail panel"),
            ("Tab", "Switch list ↔ detail panel"),
            ("j/k / ↑/↓", "Move up/down in current panel"),
            ("J / K", "Move step cursor (detail)"),
            ("/", "Search workflows"),
        ]),
        ("List Actions", [
            ("c", "Create new workflow"),
            ("d", "Delete selected workflow"),
            ("r", "Run selected workflow"),
            ("L", "Full-screen logs viewer"),
            ("t", "Toggle enabled/disabled"),
        ]),
        ("Detail Actions", [
            ("i", "Toggle edit mode"),
            ("Space/Enter", "Toggle boolean fields"),
            ("Enter", "Edit selected field value"),
            ("t", "Toggle enabled (in edit mode)"),
            ("a", "Add step"),
            ("x", "Remove selected step"),
            ("o", "Open in external editor"),
            ("n", "Rename workflow"),
            ("e", "Edit description"),
            ("N", "Edit notes"),
            ("L", "Full-screen logs viewer"),
            ("?", "This help"),
            ("q / Esc", "Quit / back to list"),
        ]),
    ]

    def _draw_help_overlay(self, stdscr, h: int, w: int) -> None:
        draw_help_overlay(stdscr, "Workflow Manager", self._HELP_SECTIONS)

    def _draw_confirm_overlay(self, stdscr, h: int, w: int) -> None:
        wf = self._selected()
        name = wf.name if wf else '???'
        lines = [
            f'Delete workflow "{name}"?',
            '',
            'Press y to confirm, n/Esc to cancel',
        ]
        ow = min(50, w - 4)
        oh = 5
        sy = max(0, (h - oh) // 2)
        sx = max(0, (w - ow) // 2)
        attr = curses.color_pair(COLOR_POPUP)

        self._draw_box(stdscr, sy, sx, oh, ow)
        for i, line in enumerate(lines):
            safe_addstr(stdscr, sy + 1 + i, sx + 2,
                        truncate(line, ow - 4), attr)

    def _draw_run_overlay(self, stdscr, h: int, w: int) -> None:
        ow = min(80, w - 4)
        oh = min(h - 4, 30)
        sy = max(0, (h - oh) // 2)
        sx = max(0, (w - ow) // 2)
        attr = curses.color_pair(COLOR_POPUP)
        border = curses.color_pair(COLOR_POPUP_BORDER)

        self._draw_box(stdscr, sy, sx, oh, ow)

        title = ' Run Output '
        if self.run_in_progress:
            title += '(running...) '
        safe_addstr(stdscr, sy, sx + 2, title,
                    border | curses.A_BOLD)

        content_h = oh - 3
        total = len(self.run_output)
        if self.run_output_scroll > max(0, total - content_h):
            self.run_output_scroll = max(0, total - content_h)
        start = self.run_output_scroll
        for i in range(content_h):
            li = start + i
            if li >= total:
                break
            line = truncate(self.run_output[li], ow - 4)
            safe_addstr(stdscr, sy + 1 + i, sx + 2, line, attr)

        hint = 'q/Esc:close  Up/Down:scroll'
        safe_addstr(stdscr, sy + oh - 2, sx + 2,
                    truncate(hint, ow - 4),
                    curses.color_pair(COLOR_DIM))

    def _draw_logs_overlay(self, stdscr, h: int, w: int) -> None:
        ow = min(76, w - 4)
        oh = min(h - 4, 24)
        sy = max(0, (h - oh) // 2)
        sx = max(0, (w - ow) // 2)
        attr = curses.color_pair(COLOR_POPUP)
        border = curses.color_pair(COLOR_POPUP_BORDER)

        self._draw_box(stdscr, sy, sx, oh, ow)
        safe_addstr(stdscr, sy, sx + 2, ' Run Logs ',
                    border | curses.A_BOLD)

        if not self.log_entries:
            safe_addstr(stdscr, sy + 2, sx + 3, 'No logs found.',
                        curses.color_pair(COLOR_DIM))
        else:
            content_h = oh - 3
            start = self.log_scroll
            for i in range(content_h):
                li = start + i
                if li >= len(self.log_entries):
                    break
                entry = self.log_entries[li]
                ts = entry.get('start_time', '?')[:19]
                ok = entry.get('success', False)
                status = 'OK' if ok else 'FAIL'
                s_attr = (curses.color_pair(COLOR_GREEN) if ok
                          else curses.color_pair(COLOR_RED))
                dur = entry.get('duration', 0)
                line = f'{ts}  {dur:6.1f}s  '
                safe_addstr(stdscr, sy + 1 + i, sx + 2, line, attr)
                safe_addstr(stdscr, sy + 1 + i,
                            sx + 2 + len(line), status, s_attr)

        hint = 'q/Esc:close  Up/Down:scroll'
        safe_addstr(stdscr, sy + oh - 2, sx + 2,
                    truncate(hint, ow - 4),
                    curses.color_pair(COLOR_DIM))

    def _draw_logs_fullscreen(self, stdscr, h: int, w: int) -> None:
        """Draw full-screen logs viewer with search."""
        attr = curses.color_pair(COLOR_POPUP)
        title_attr = curses.color_pair(COLOR_STATUS_BAR) | curses.A_BOLD
        wf = self._selected()
        wf_name = wf.name if wf else '?'

        bar = f' LOGS: {wf_name}'.ljust(w)
        safe_addstr(stdscr, 0, 0, bar, title_attr)

        search_q = self.logs_search_editor.text
        search_prefix = '/'
        if search_q:
            safe_addstr(stdscr, 1, 0, search_prefix,
                        curses.A_BOLD)
            safe_addstr(stdscr, 1, 1,
                        truncate(search_q, w - 2),
                        curses.A_NORMAL)
        else:
            safe_addstr(stdscr, 1, 0,
                        truncate('/:search  q:close  j/k:scroll',
                                 w - 1),
                        curses.color_pair(COLOR_DIM))

        content_start = 2
        content_h = h - content_start - 1

        if not self.log_entries:
            safe_addstr(stdscr, content_start + 1, 2, 'No logs found.',
                        curses.color_pair(COLOR_DIM))
        else:
            filtered_entries = self.log_entries
            if search_q:
                q_lower = search_q.lower()
                filtered_entries = [
                    e for e in self.log_entries
                    if q_lower in str(e).lower()
                ]

            start = self.log_scroll
            for i in range(content_h):
                li = start + i
                if li >= len(filtered_entries):
                    break
                entry = filtered_entries[li]
                ts = entry.get('started', entry.get('start_time', '?'))
                if len(ts) > 19:
                    ts = ts[:19]
                ok = entry.get('success', False)
                status = 'OK' if ok else 'FAIL'
                s_attr = (curses.color_pair(COLOR_GREEN) if ok
                          else curses.color_pair(COLOR_RED))
                wf_label = entry.get('workflow', '')
                line = f'  {ts}  {wf_label:<20s}  '
                safe_addstr(stdscr, content_start + i, 0,
                            truncate(line, w - 6), attr)
                safe_addstr(stdscr, content_start + i,
                            min(len(line), w - 5), status, s_attr)

        hint_bar = f' {len(self.log_entries)} entries '
        safe_addstr(stdscr, h - 1, 0, ' ' * w,
                    curses.color_pair(COLOR_STATUS_BAR))
        safe_addstr(stdscr, h - 1, w - len(hint_bar) - 1, hint_bar,
                    curses.color_pair(COLOR_STATUS_BAR))

    def _draw_input_overlay(self, stdscr, h: int, w: int) -> None:
        title_map = {
            MODE_CREATE: ('Create Workflow', 'Name: '),
            MODE_RENAME: ('Rename Workflow', 'New name: '),
            MODE_EDIT_DESC: ('Edit Description', 'Description: '),
            MODE_ADD_STEP: ('Add Step', 'Command: '),
            MODE_EDIT_NOTES: ('Edit Notes', 'Notes: '),
            MODE_EDIT_SCHEDULE: ('Edit Schedule', 'Cron: '),
            MODE_EDIT_FIELD: (f'Edit {self._edit_field_name.title()}',
                              f'{self._edit_field_name.title()}: '),
        }
        title, prompt = title_map.get(self.mode, ('Input', '> '))

        ow = min(60, w - 4)
        oh = 5
        sy = max(0, (h - oh) // 2)
        sx = max(0, (w - ow) // 2)
        attr = curses.color_pair(COLOR_POPUP)
        border = curses.color_pair(COLOR_POPUP_BORDER)

        self._draw_box(stdscr, sy, sx, oh, ow)
        safe_addstr(stdscr, sy, sx + 2, f' {title} ',
                    border | curses.A_BOLD)
        safe_addstr(stdscr, sy + 2, sx + 2, prompt,
                    attr | curses.A_BOLD)

        if self.editor:
            text = self.editor.text
            avail = ow - len(prompt) - 4
            display = text[-avail:] if len(text) > avail else text
            safe_addstr(stdscr, sy + 2, sx + 2 + len(prompt),
                        display, attr)
            try:
                curses.curs_set(1)
            except curses.error:
                pass
            cx = sx + 2 + len(prompt) + min(len(text), avail)
            try:
                stdscr.move(sy + 2, cx)
            except curses.error:
                pass
        else:
            try:
                curses.curs_set(0)
            except curses.error:
                pass

    # ── Key handlers ──────────────────────────────────────────────────

    def _handle_normal(self, key: int) -> bool:
        """Handle keys in normal mode. Returns False to quit."""
        if key == ord('q') or key == 27:
            if self.focus == FOCUS_DETAIL:
                self.focus = FOCUS_LIST
                self.edit_mode = False
                return True
            return False

        if key == ord('?'):
            self.mode = MODE_HELP
            return True

        # TAB toggles panel focus
        if key == 9:  # TAB
            if self.focus == FOCUS_LIST:
                if self._selected():
                    self.focus = FOCUS_DETAIL
                    self.detail_field_index = 0
            else:
                self.focus = FOCUS_LIST
                self.edit_mode = False
            return True

        # h/l vim-style panel navigation
        if key == ord('h') or key == curses.KEY_LEFT:
            if self.focus == FOCUS_DETAIL:
                self.focus = FOCUS_LIST
                self.edit_mode = False
            return True
        if key == ord('l') or key == curses.KEY_RIGHT:
            if self.focus == FOCUS_LIST and self._selected():
                self.focus = FOCUS_DETAIL
                self.detail_field_index = 0
            return True

        # SPACE toggles boolean fields in detail panel
        if key == ord(' '):
            if self.focus == FOCUS_DETAIL:
                wf = self._selected()
                if wf:
                    fm = self._get_field_map(wf)
                    if self.detail_field_index < len(fm):
                        field_name = fm[self.detail_field_index][0]
                        if field_name in TOGGLE_FIELDS:
                            self._toggle_enabled()
            return True

        # ENTER from list opens detail; in detail toggles or edits
        if key in (curses.KEY_ENTER, 10, 13):
            if self.focus == FOCUS_LIST and self._selected():
                self.focus = FOCUS_DETAIL
                self.detail_field_index = 0
                return True
            elif self.focus == FOCUS_DETAIL:
                wf = self._selected()
                if wf:
                    fm = self._get_field_map(wf)
                    if self.detail_field_index < len(fm):
                        field_name = fm[self.detail_field_index][0]
                        if field_name in TOGGLE_FIELDS:
                            self._toggle_enabled()
                            return True
                if self.edit_mode:
                    self._edit_current_field()
                return True
            return True

        # Panel-specific navigation
        if self.focus == FOCUS_LIST:
            return self._handle_list_keys(key)
        else:
            return self._handle_detail_keys(key)

    def _handle_list_keys(self, key: int) -> bool:
        if key == ord('/') or key == ord('f'):
            self.mode = MODE_SEARCH
            try:
                curses.curs_set(1)
            except curses.error:
                pass
            return True

        if key == curses.KEY_UP or key == ord('k'):
            if self.cursor > 0:
                self.cursor -= 1
                self.step_cursor = 0
                self.detail_field_index = 0
        elif key == curses.KEY_DOWN or key == ord('j'):
            if self.cursor < len(self.filtered) - 1:
                self.cursor += 1
                self.step_cursor = 0
                self.detail_field_index = 0
        elif key == ord('c'):
            self.mode = MODE_CREATE
            self.editor = LineEditor()
        elif key == ord('n'):
            wf = self._selected()
            if wf:
                self.mode = MODE_RENAME
                self.editor = LineEditor(wf.name)
        elif key == ord('e'):
            wf = self._selected()
            if wf:
                self.mode = MODE_EDIT_DESC
                self.editor = LineEditor(wf.description)
        elif key == ord('d'):
            if self._selected():
                self.mode = MODE_CONFIRM_DELETE
        elif key == ord('t'):
            self._toggle_enabled()
        elif key == ord('r'):
            self._run_workflow()
        elif key == ord('a'):
            if self._selected():
                self.mode = MODE_ADD_STEP
                self.editor = LineEditor()
        elif key == ord('x'):
            self._remove_step()
        elif key == ord('L'):
            self._show_logs()
            self.mode = MODE_LOGS_FULLSCREEN
            self.logs_fullscreen = True
        elif key == ord('o'):
            self._open_in_editor()
        elif key == ord('N'):
            wf = self._selected()
            if wf:
                self.mode = MODE_EDIT_NOTES
                self.editor = LineEditor(wf.notes)
        elif key == ord('J'):
            wf = self._selected()
            if wf and self.step_cursor < len(wf.steps) - 1:
                self.step_cursor += 1
        elif key == ord('K'):
            if self.step_cursor > 0:
                self.step_cursor -= 1
        return True

    def _handle_detail_keys(self, key: int) -> bool:
        # Toggle edit mode
        if key == ord('i'):
            self.edit_mode = not self.edit_mode
            if self.edit_mode:
                self._set_status('EDIT MODE — Enter to edit field, Esc to exit')
            else:
                self._set_status('READ-ONLY MODE')
            return True

        # Navigation within detail
        if key == curses.KEY_UP or key == ord('k'):
            max_f = getattr(self, '_max_detail_fields', 8)
            if self.detail_field_index > 0:
                self.detail_field_index -= 1
            return True
        if key == curses.KEY_DOWN or key == ord('j'):
            max_f = getattr(self, '_max_detail_fields', 8)
            if self.detail_field_index < max_f - 1:
                self.detail_field_index += 1
            return True

        # Step navigation
        if key == ord('J'):
            wf = self._selected()
            if wf and self.step_cursor < len(wf.steps) - 1:
                self.step_cursor += 1
            return True
        if key == ord('K'):
            if self.step_cursor > 0:
                self.step_cursor -= 1
            return True

        # Actions available in detail
        if key == ord('a'):
            if self._selected():
                self.mode = MODE_ADD_STEP
                self.editor = LineEditor()
            return True
        if key == ord('x'):
            self._remove_step()
            return True
        if key == ord('o'):
            self._open_in_editor()
            return True
        if key == ord('r'):
            self._run_workflow()
            return True
        if key == ord('L'):
            self._show_logs()
            self.mode = MODE_LOGS_FULLSCREEN
            self.logs_fullscreen = True
            return True
        if key == ord('t'):
            self._toggle_enabled()
            return True
        if key == ord('n'):
            wf = self._selected()
            if wf:
                self.mode = MODE_RENAME
                self.editor = LineEditor(wf.name)
            return True
        if key == ord('e'):
            wf = self._selected()
            if wf:
                self.mode = MODE_EDIT_DESC
                self.editor = LineEditor(wf.description)
            return True
        if key == ord('N'):
            wf = self._selected()
            if wf:
                self.mode = MODE_EDIT_NOTES
                self.editor = LineEditor(wf.notes)
            return True
        if key == ord('d'):
            if self._selected():
                self.mode = MODE_CONFIRM_DELETE
            return True
        if key == ord('c'):
            self.mode = MODE_CREATE
            self.editor = LineEditor()
            return True
        if key == ord('?'):
            self.mode = MODE_HELP
            return True

        return True

    def _handle_search_key(self, key: int) -> None:
        if key == curses.KEY_UP or key == curses.KEY_DOWN:
            return

        if key in (curses.KEY_BACKSPACE, 127, 8) and not self.search_text:
            self.mode = MODE_NORMAL
            try:
                curses.curs_set(0)
            except curses.error:
                pass
            return

        result = self.search_editor.handle_key(key)
        if result == 'submit':
            self.mode = MODE_NORMAL
            try:
                curses.curs_set(0)
            except curses.error:
                pass
            return
        if result == 'cancel':
            self.search_text = ''
            self.mode = MODE_NORMAL
            try:
                curses.curs_set(0)
            except curses.error:
                pass
            self._refilter()
            return
        self._refilter()

    def _handle_confirm_delete(self, key: int) -> None:
        if key == ord('y'):
            wf = self._selected()
            if wf:
                self.store.delete(wf.id)
                self._reload()
                self._set_status('Deleted workflow')
            self.mode = MODE_NORMAL
        elif key == ord('n') or key == 27:
            self.mode = MODE_NORMAL

    def _handle_run_output(self, key: int) -> None:
        if key == ord('q') or key == 27:
            self.mode = MODE_NORMAL
            try:
                curses.curs_set(0)
            except curses.error:
                pass
        elif key == curses.KEY_UP or key == ord('k'):
            if self.run_output_scroll > 0:
                self.run_output_scroll -= 1
        elif key == curses.KEY_DOWN or key == ord('j'):
            self.run_output_scroll += 1

    def _handle_logs(self, key: int) -> None:
        if key == ord('q') or key == 27:
            self.mode = MODE_NORMAL
        elif key == curses.KEY_UP or key == ord('k'):
            if self.log_scroll > 0:
                self.log_scroll -= 1
        elif key == curses.KEY_DOWN or key == ord('j'):
            self.log_scroll += 1

    def _handle_logs_fullscreen(self, key: int) -> None:
        if key == ord('q') or key == 27:
            self.mode = MODE_NORMAL
            self.logs_fullscreen = False
            self.logs_search_editor = LineEditor()
            return
        if key == ord('L'):
            self.mode = MODE_NORMAL
            self.logs_fullscreen = False
            self.logs_search_editor = LineEditor()
            return
        if key == ord('/'):
            self.logs_search_editor = LineEditor()
            self._set_status('Type to filter logs, Enter to confirm')
            return
        if key == curses.KEY_UP or key == ord('k'):
            if self.log_scroll > 0:
                self.log_scroll -= 1
        elif key == curses.KEY_DOWN or key == ord('j'):
            self.log_scroll += 1
        elif key == curses.KEY_BACKSPACE or key == 127 or key == 8:
            text = self.logs_search_editor.text
            if text:
                self.logs_search_editor = LineEditor(text[:-1])
                self.log_scroll = 0
        elif 32 <= key < 127 and key != ord('q') and key != ord('L'):
            ch = chr(key)
            self.logs_search_editor = LineEditor(
                self.logs_search_editor.text + ch)
            self.log_scroll = 0

    def _handle_input(self, key: int) -> None:
        if not self.editor:
            self.mode = MODE_NORMAL
            return

        result = self.editor.handle_key(key)
        if result == 'cancel':
            self.mode = MODE_NORMAL
            self.editor = None
            self._edit_field_name = ''
            try:
                curses.curs_set(0)
            except curses.error:
                pass
            return

        if result == 'submit':
            text = self.editor.text.strip()
            try:
                curses.curs_set(0)
            except curses.error:
                pass

            if self.mode == MODE_CREATE:
                self._do_create(text)
            elif self.mode == MODE_RENAME:
                self._do_rename(text)
            elif self.mode == MODE_EDIT_DESC:
                self._do_edit_desc(text)
            elif self.mode == MODE_EDIT_NOTES:
                self._do_edit_notes(text)
            elif self.mode == MODE_ADD_STEP:
                self._do_add_step_input(text)
                return
            elif self.mode == MODE_EDIT_SCHEDULE:
                self._do_edit_schedule(text)
            elif self.mode == MODE_EDIT_FIELD:
                self._do_edit_generic_field(text)

            self.editor = None
            self._edit_field_name = ''
            self.mode = MODE_NORMAL

    # ── Actions ───────────────────────────────────────────────────────

    def _do_create(self, name: str) -> None:
        if not name:
            self._set_status('Name cannot be empty')
            return
        for wf in self.workflows:
            if wf.name.lower() == name.lower():
                self._set_status(f'Workflow "{name}" already exists')
                return
        wf = Workflow(name=name)
        self.store.save(wf)
        self._reload()
        for i, (w, _indent) in enumerate(self.filtered):
            if w.id == wf.id:
                self.cursor = i
                break
        self._set_status(f'Created "{name}"')

    def _do_rename(self, name: str) -> None:
        if not name:
            self._set_status('Name cannot be empty')
            return
        wf = self._selected()
        if not wf:
            return
        try:
            self.store.rename(wf.id, name)
            self._reload()
            self._set_status(f'Renamed to "{name}"')
        except (OSError, ValueError, KeyError) as exc:
            self._set_status(f'Error: {exc}')

    def _do_edit_desc(self, text: str) -> None:
        wf = self._selected()
        if not wf:
            return
        wf.description = text
        wf.touch()
        self.store.save(wf)
        self._reload()
        self._set_status('Description updated')

    def _do_edit_notes(self, text: str) -> None:
        wf = self._selected()
        if not wf:
            return
        wf.notes = text
        wf.touch()
        self.store.save(wf)
        self._reload()
        self._set_status('Notes updated')

    def _do_edit_schedule(self, text: str) -> None:
        wf = self._selected()
        if not wf:
            return
        wf.schedule = text
        wf.touch()
        self.store.save(wf)
        self._reload()
        self._set_status('Schedule updated')

    def _do_edit_generic_field(self, text: str) -> None:
        wf = self._selected()
        if not wf:
            return
        field = self._edit_field_name
        if field == 'tags':
            wf.tags = [t.strip() for t in text.split(',') if t.strip()]
        elif hasattr(wf, field):
            setattr(wf, field, text)
        wf.touch()
        self.store.save(wf)
        self._reload()
        self._set_status(f'{field.title()} updated')

    def _do_add_step_input(self, text: str) -> None:
        if not text:
            self._set_status('Command cannot be empty')
            self.editor = LineEditor()
            return
        wf = self._selected()
        if wf:
            step = WorkflowStep(command=text)
            wf.steps.append(step)
            wf.touch()
            self.store.save(wf)
            self._reload()
            self._set_status('Step added')
            self.editor = None
            self.mode = MODE_NORMAL

    def _toggle_enabled(self) -> None:
        wf = self._selected()
        if not wf:
            return
        wf.enabled = not wf.enabled
        wf.touch()
        self.store.save(wf)
        self._reload()
        state = 'enabled' if wf.enabled else 'disabled'
        self._set_status(f'Workflow {state}')

    def _remove_step(self) -> None:
        wf = self._selected()
        if not wf or not wf.steps:
            return
        if 0 <= self.step_cursor < len(wf.steps):
            wf.steps.pop(self.step_cursor)
            wf.touch()
            self.store.save(wf)
            if self.step_cursor >= len(wf.steps):
                self.step_cursor = max(0, len(wf.steps) - 1)
            self._reload()
            self._set_status('Step removed')

    def _run_workflow(self) -> None:
        wf = self._selected()
        if not wf:
            return
        if not wf.steps:
            self._set_status('Workflow has no steps')
            return
        if self.run_in_progress:
            self._set_status('A workflow is already running')
            return

        self.run_output = [f'Running workflow: {wf.name}', '']
        self.run_output_scroll = 0
        self.run_in_progress = True
        self.run_finished = False
        self.mode = MODE_RUN_OUTPUT

        def on_output(line: str) -> None:
            self.run_output.append(line)

        def run_thread() -> None:
            try:
                runner = WorkflowRunner(wf, output_callback=on_output)
                result = runner.run()
                self.run_output.append('')
                if result.success:
                    self.run_output.append('=== COMPLETED SUCCESSFULLY ===')
                else:
                    self.run_output.append('=== COMPLETED WITH ERRORS ===')
                self.run_output.append(
                    f'Duration: {result.duration:.1f}s')
                if self.log_dir:
                    try:
                        save_run_log(result, self.log_dir)
                    except OSError:
                        pass
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
                self.run_output.append(f'Error: {exc}')
            finally:
                self.run_finished = True

        self.run_thread = threading.Thread(target=run_thread, daemon=True)
        self.run_thread.start()

    def _show_logs(self) -> None:
        wf = self._selected()
        if not wf:
            return
        try:
            self.log_entries = list_run_logs(
                wf.name, self.log_dir or '')
        except (OSError, ValueError):
            self.log_entries = []
        self.log_scroll = 0
        self.mode = MODE_LOGS

    def _open_in_editor(self) -> None:
        wf = self._selected()
        if not wf:
            return
        editor_cmd = find_editor(self.cli_editor or None)
        yaml_path = self.store._path(wf.name)
        if not os.path.exists(yaml_path):
            self._set_status(f'File not found: {yaml_path}')
            return

        try:
            curses.endwin()
        except curses.error:
            pass

        try:
            subprocess.run([editor_cmd, yaml_path], check=False)
        except OSError as exc:
            self._set_status(f'Editor error: {exc}')
            return
        finally:
            try:
                curses.doupdate()
            except curses.error:
                pass

        self._reload()
        self._set_status(f'Reloaded from {os.path.basename(yaml_path)}')

    def _edit_current_field(self) -> None:
        """Open editor for the currently selected detail field."""
        wf = self._selected()
        if not wf:
            return

        field_map = self._get_field_map(wf)
        if self.detail_field_index >= len(field_map):
            return

        field_name, current_val = field_map[self.detail_field_index]

        if field_name in PROTECTED_FIELDS:
            self._set_status(f'{field_name} is protected and cannot be edited')
            return

        if field_name in TOGGLE_FIELDS:
            self._toggle_enabled()
            return

        if field_name == 'name':
            self.mode = MODE_RENAME
            self.editor = LineEditor(current_val)
        elif field_name == 'description':
            self.mode = MODE_EDIT_DESC
            self.editor = LineEditor(current_val)
        elif field_name == 'notes':
            self.mode = MODE_EDIT_NOTES
            self.editor = LineEditor(current_val)
        elif field_name == 'schedule':
            self.mode = MODE_EDIT_SCHEDULE
            self.editor = LineEditor(current_val)
        elif field_name == 'tags':
            self._edit_field_name = 'tags'
            self.mode = MODE_EDIT_FIELD
            self.editor = LineEditor(current_val)
        else:
            self._edit_field_name = field_name
            self.mode = MODE_EDIT_FIELD
            self.editor = LineEditor(current_val)

    def _get_field_map(self, wf: Workflow) -> list[tuple[str, str]]:
        """Return ordered list of (field_name, display_value) for detail."""
        fields: list[tuple[str, str]] = [
            ('name', wf.name),
            ('description', wf.description),
            ('notes', wf.notes),
            ('id', wf.id),
            ('enabled', 'yes' if wf.enabled else 'no'),
            ('schedule', wf.schedule or ''),
        ]
        if wf.tags:
            fields.append(('tags', ', '.join(wf.tags)))
        fields.append(('modified', wf.modified or ''))
        return fields


# ── CLI entry point ──────────────────────────────────────────────────

def _build_parser():
    import argparse
    return argparse.ArgumentParser(
        prog='hl_workflow_tui',
        description='Interactive workflow manager TUI.',
    )


def main(argv: list[str] | None = None) -> int:
    import argparse
    parser = _build_parser()
    parser.add_argument('--store-dir', default='',
                        help='Workflow store directory')
    parser.add_argument('--editor', default='',
                        help='Editor command for open-in-editor')
    parser.add_argument('--verbose', '-v', action='store_true')
    args = parser.parse_args(argv)

    if args.verbose:
        logging.basicConfig(level=logging.DEBUG,
                            format='%(message)s', stream=sys.stderr)

    store = WorkflowStore(args.store_dir)
    tui = WorkflowTUI(store=store, store_dir=args.store_dir,
                      editor=args.editor)
    try:
        curses.wrapper(tui.run)
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == '__main__':
    sys.exit(main())
