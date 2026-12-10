"""Tests for TUI pure-logic modules — hl_stats, hl_tui helpers."""
from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock, patch, call

import pytest

from hl.hl_stats import (
    _parse_date,
    _quarter,
    _normalize_description,
    _decimal_sqrt,
    compute_stats,
    format_stats_lines,
)


# ── Helper to build mock transactions ─────────────────────


def _txn(date='2026-01-15', description='Test', amount='$10.00',
         category='expenses:food:grocery'):
    return SimpleNamespace(
        date=date,
        description=description,
        amount=amount,
        numeric_amount=Decimal(amount.replace('$', '').replace(',', '')),
        category=category,
    )


# ── _parse_date ───────────────────────────────────────────


class TestParseDate:

    def test_valid_date(self):
        d = _parse_date('2026-03-15')
        assert d is not None
        assert d.year == 2026 and d.month == 3 and d.day == 15

    def test_invalid_date(self):
        assert _parse_date('not-a-date') is None

    def test_empty_string(self):
        assert _parse_date('') is None

    def test_incomplete_date(self):
        assert _parse_date('2026-01') is None


# ── _quarter ──────────────────────────────────────────────


class TestQuarter:

    def test_q1(self):
        from datetime import date
        assert _quarter(date(2026, 1, 1)) == '2026-Q1'
        assert _quarter(date(2026, 3, 31)) == '2026-Q1'

    def test_q2(self):
        from datetime import date
        assert _quarter(date(2026, 4, 1)) == '2026-Q2'

    def test_q3(self):
        from datetime import date
        assert _quarter(date(2026, 7, 15)) == '2026-Q3'

    def test_q4(self):
        from datetime import date
        assert _quarter(date(2026, 12, 31)) == '2026-Q4'


# ── _normalize_description ────────────────────────────────


class TestNormalizeDescription:

    def test_strips_numbers(self):
        assert _normalize_description('Walmart #1234') == 'walmart'

    def test_strips_special_chars(self):
        assert _normalize_description('CHICK-FIL-A') == 'chickfila'

    def test_lowercases(self):
        assert _normalize_description('TARGET') == 'target'

    def test_empty_string(self):
        assert _normalize_description('') == ''

    def test_numbers_only(self):
        assert _normalize_description('12345') == ''


# ── _decimal_sqrt ─────────────────────────────────────────


class TestDecimalSqrt:

    def test_perfect_square(self):
        result = _decimal_sqrt(Decimal('100'))
        assert abs(result - Decimal('10')) < Decimal('0.1')

    def test_non_perfect(self):
        result = _decimal_sqrt(Decimal('2'))
        assert abs(result - Decimal('1.41')) < Decimal('0.1')

    def test_zero(self):
        assert _decimal_sqrt(Decimal('0')) == Decimal('0')

    def test_negative(self):
        assert _decimal_sqrt(Decimal('-4')) == Decimal('0')


# ── compute_stats ─────────────────────────────────────────


class TestComputeStats:

    def test_empty_list(self):
        stats = compute_stats([])
        assert stats['count'] == 0
        assert stats['amounts'] == {}

    def test_single_transaction(self):
        stats = compute_stats([_txn()])
        assert stats['count'] == 1
        assert stats['amounts']['total'] == Decimal('10.00')

    def test_multiple_transactions(self):
        txns = [
            _txn(amount='$50.00', category='expenses:food:grocery'),
            _txn(amount='$30.00', category='expenses:food:dining'),
            _txn(amount='$20.00', category='expenses:food:grocery'),
        ]
        stats = compute_stats(txns)
        assert stats['count'] == 3
        assert stats['amounts']['total'] == Decimal('100.00')
        assert stats['amounts']['largest'] == Decimal('50.00')
        assert stats['amounts']['smallest'] == Decimal('20.00')

    def test_category_stats(self):
        txns = [
            _txn(category='expenses:food'),
            _txn(category='expenses:food'),
            _txn(category='expenses:housing', amount='$500.00'),
        ]
        stats = compute_stats(txns)
        cats = stats['categories']
        assert cats['unique_count'] == 2
        assert cats['most_common'][0] == 'expenses:food'
        assert cats['most_expensive'][0] == 'expenses:housing'

    def test_date_stats(self):
        txns = [
            _txn(date='2026-01-15'),
            _txn(date='2026-01-15'),
            _txn(date='2026-02-10'),
        ]
        stats = compute_stats(txns)
        assert stats['dates']['most_txns_day'] == ('2026-01-15', 2)

    def test_description_stats(self):
        txns = [
            _txn(description='Walmart'),
            _txn(description='Walmart'),
            _txn(description='Target'),
        ]
        stats = compute_stats(txns)
        top = stats['descriptions']['top_10']
        assert top[0][0] == 'Walmart'
        assert top[0][1] == 2

    def test_stddev_computed(self):
        txns = [
            _txn(amount='$10.00'),
            _txn(amount='$20.00'),
            _txn(amount='$30.00'),
        ]
        stats = compute_stats(txns)
        assert stats['amounts']['stddev'] > Decimal('0')


# ── format_stats_lines ────────────────────────────────────


class TestFormatStatsLines:

    def test_empty_stats(self):
        stats = compute_stats([])
        lines = format_stats_lines(stats)
        assert len(lines) == 1
        assert 'No transactions' in lines[0][0]

    def test_populated_stats(self):
        txns = [
            _txn(amount='$50.00'),
            _txn(amount='$30.00'),
        ]
        stats = compute_stats(txns)
        lines = format_stats_lines(stats)
        assert len(lines) > 5
        headers = [line for line in lines if line[1] == 'header']
        assert len(headers) >= 1


# ── _build_display_rows ───────────────────────────────────


class TestBuildDisplayRows:

    def _make_commands(self, names_and_types):
        cmds = []
        for name, ctype in names_and_types:
            cmd = {
                'name': name, 'summary': f'{name} summary',
                'module': 'hl.hl_tui', 'type': ctype,
            }
            cmds.append((cmd, True))
        return cmds

    def test_web_section_includes_logs(self):
        from hl.hl_tui import _WEB_ITEMS
        web_names = [item['name'] for item in _WEB_ITEMS]
        assert 'logs' in web_names

    def test_sections_created(self):
        from hl.hl_tui import _build_display_rows
        commands = self._make_commands([
            ('categories', 'tui'),
            ('import', None),
            ('web', None),
        ])
        rows = _build_display_rows(commands)
        headers = [r for r in rows if r['kind'] == 'header']
        assert len(headers) >= 2

    def test_selectable_flag(self):
        from hl.hl_tui import _build_display_rows
        commands = self._make_commands([('categories', 'tui')])
        rows = _build_display_rows(commands)
        tui_selectable = [r for r in rows
                          if r.get('selectable') and r['kind'] == 'tui']
        assert len(tui_selectable) == 1
        assert tui_selectable[0]['cmd']['name'] == 'categories'

    def test_web_items_all_selectable(self):
        from hl.hl_tui import _build_display_rows
        rows = _build_display_rows([])
        web_rows = [r for r in rows if r['kind'] == 'web']
        assert len(web_rows) >= 5
        assert all(r['selectable'] for r in web_rows)
        assert all(r['available'] for r in web_rows)

    def test_web_items_have_action_key(self):
        from hl.hl_tui import _WEB_ITEMS
        for item in _WEB_ITEMS:
            assert 'action' in item, f"Web item '{item['name']}' missing 'action'"
            assert 'name' in item
            assert 'summary' in item

    def test_unavailable_command_not_selectable(self):
        from hl.hl_tui import _build_display_rows
        cmd = {'name': 'broken', 'summary': 's', 'module': 'm', 'type': 'tui'}
        rows = _build_display_rows([(cmd, False)])
        tui_rows = [r for r in rows if r['kind'] == 'tui']
        assert len(tui_rows) == 1
        assert not tui_rows[0]['selectable']
        assert not tui_rows[0]['available']

    def test_service_section(self):
        from hl.hl_tui import _build_display_rows
        cmd = {'name': 'web', 'summary': 's', 'module': 'm', 'type': None}
        rows = _build_display_rows([(cmd, True)])
        svc_rows = [r for r in rows if r['kind'] == 'service']
        assert len(svc_rows) == 1
        assert svc_rows[0]['cmd']['name'] == 'web'

    def test_utility_section(self):
        from hl.hl_tui import _build_display_rows
        cmd = {'name': 'completions', 'summary': 's', 'module': 'm',
               'type': None}
        rows = _build_display_rows([(cmd, True)])
        util_rows = [r for r in rows if r['kind'] == 'utility']
        assert len(util_rows) == 1

    def test_processing_section(self):
        from hl.hl_tui import _build_display_rows
        cmd = {'name': 'import', 'summary': 's', 'module': 'm', 'type': None}
        rows = _build_display_rows([(cmd, True)])
        proc_rows = [r for r in rows if r['kind'] == 'processing']
        assert len(proc_rows) == 1


# ── _draw_footer ──────────────────────────────────────────


class TestDrawFooter:

    def test_footer_shows_hints(self):
        from hl.hl_tui import LauncherTUI

        stdscr = MagicMock()
        stdscr.getmaxyx.return_value = (40, 100)
        stdscr.keypad = MagicMock()
        stdscr.timeout = MagicMock()

        with patch('hl.hl_tui._init_colors'), \
             patch('hl.hl_tui.curses') as mock_curses, \
             patch('hl.hl_tui.enable_mouse'), \
             patch('hl.hl_tui._probe_commands') as mock_probe:
            mock_curses.A_NORMAL = 0
            mock_curses.A_BOLD = 1
            mock_curses.A_DIM = 2
            mock_curses.color_pair.return_value = 0
            mock_curses.curs_set = MagicMock()
            mock_probe.return_value = [
                ({'name': 'test', 'summary': 's', 'module': 'm',
                  'type': 'tui'}, True),
            ]
            tui = LauncherTUI(stdscr)
            tui._draw_footer(40, 100)

            calls = stdscr.addnstr.call_args_list
            texts = [c[0][2] for c in calls]
            hints_found = any('navigate' in t for t in texts)
            assert hints_found, f"No hints text found in: {texts}"


# ── LauncherTUI fixture ──────────────────────────────────────


def _make_tui(extra_commands=None):
    """Build a LauncherTUI with mocked curses and probed commands."""
    from hl.hl_tui import LauncherTUI

    stdscr = MagicMock()
    stdscr.getmaxyx.return_value = (40, 100)
    stdscr.keypad = MagicMock()
    stdscr.timeout = MagicMock()

    commands = extra_commands or [
        ({'name': 'categories', 'summary': 'Interactive categorization',
          'module': 'hl.hl_categories_ui', 'type': 'tui',
          'aliases': ['cat'], 'detail': 'Categorize transactions interactively'},
         True),
        ({'name': 'import', 'summary': 'Import bank CSV',
          'module': 'hl.hl_import', 'type': None,
          'aliases': ['import-bank'], 'detail': 'Import bank CSV'},
         True),
    ]

    with patch('hl.hl_tui._init_colors'), \
         patch('hl.hl_tui.curses') as mock_curses, \
         patch('hl.hl_tui.enable_mouse'), \
         patch('hl.hl_tui._probe_commands') as mock_probe:
        mock_curses.A_NORMAL = 0
        mock_curses.A_BOLD = 1
        mock_curses.A_DIM = 2
        mock_curses.color_pair.return_value = 0
        mock_curses.curs_set = MagicMock()
        mock_curses.KEY_RESIZE = 0x19a
        mock_curses.KEY_UP = 0x103
        mock_curses.KEY_DOWN = 0x102
        mock_curses.KEY_HOME = 0x106
        mock_curses.KEY_END = 0x168
        mock_curses.KEY_ENTER = 0x157
        mock_curses.KEY_PPAGE = 0x153
        mock_curses.KEY_NPAGE = 0x152
        mock_curses.KEY_MOUSE = 0x199
        mock_curses.KEY_BACKSPACE = 0x107
        mock_curses.BUTTON1_CLICKED = 1
        mock_curses.BUTTON1_DOUBLE_CLICKED = 2
        mock_curses.BUTTON4_PRESSED = 4
        mock_curses.BUTTON5_PRESSED = 8
        mock_probe.return_value = commands
        tui = LauncherTUI(stdscr)
    return tui


# ── _handle_input key dispatch ────────────────────────────


class TestHandleInput:

    def test_q_quits(self):
        tui = _make_tui()
        tui.stdscr.getch.return_value = ord('q')
        tui._handle_input()
        assert tui.running is False

    def test_escape_quits(self):
        tui = _make_tui()
        tui.stdscr.getch.return_value = 27
        tui._handle_input()
        assert tui.running is False

    def test_h_does_not_quit(self):
        tui = _make_tui()
        tui.stdscr.getch.return_value = ord('h')
        tui._handle_input()
        assert tui.running is True

    def test_backspace_quits(self):
        tui = _make_tui()
        tui.stdscr.getch.return_value = 127
        tui._handle_input()
        assert tui.running is False

    def test_enter_launches(self):
        tui = _make_tui()
        for i, row in enumerate(tui.rows):
            if row.get('selectable'):
                tui.cursor = i
                break
        tui.stdscr.getch.return_value = ord('\n')
        tui._handle_input()
        assert tui.running is False
        assert tui.launch_cmd is not None

    def test_enter_on_web_item_launches(self):
        tui = _make_tui()
        for i, row in enumerate(tui.rows):
            if row.get('selectable') and row['kind'] == 'web':
                tui.cursor = i
                break
        tui.stdscr.getch.return_value = ord('\n')
        tui._handle_input()
        assert tui.running is False
        assert tui.launch_cmd is not None
        assert 'action' in tui.launch_cmd

    def test_keyboard_interrupt_quits(self):
        tui = _make_tui()
        tui.stdscr.getch.side_effect = KeyboardInterrupt
        tui._handle_input()
        assert tui.running is False


# ── Navigation ────────────────────────────────────────────


class TestNavigation:

    def test_j_moves_down(self):
        tui = _make_tui()
        initial = tui.cursor
        tui.stdscr.getch.return_value = ord('j')
        tui._handle_input()
        assert tui.cursor >= initial

    def test_k_moves_up(self):
        tui = _make_tui()
        for i, row in enumerate(tui.rows):
            if row.get('selectable'):
                last_sel = i
        tui.cursor = last_sel
        tui.stdscr.getch.return_value = ord('k')
        tui._handle_input()
        assert tui.cursor <= last_sel

    def test_g_goes_home(self):
        tui = _make_tui()
        for i, row in enumerate(tui.rows):
            if row.get('selectable'):
                last_sel = i
        tui.cursor = last_sel
        tui.stdscr.getch.return_value = ord('g')
        tui._handle_input()
        assert tui.cursor == tui._first_selectable()

    def test_G_goes_end(self):
        tui = _make_tui()
        tui.stdscr.getch.return_value = ord('G')
        tui._handle_input()
        last = 0
        for i, row in enumerate(tui.rows):
            if row.get('selectable'):
                last = i
        assert tui.cursor == last

    def test_next_selectable_skips_headers(self):
        tui = _make_tui()
        first = tui._first_selectable()
        assert tui.rows[first]['selectable']
        assert tui.rows[first]['kind'] != 'header'

    def test_next_selectable_stays_at_boundary(self):
        tui = _make_tui()
        first = tui._first_selectable()
        result = tui._next_selectable(first, -1)
        assert result == first

    def test_page_down(self):
        tui = _make_tui()
        tui.stdscr.getmaxyx.return_value = (40, 100)
        initial = tui.cursor
        tui.stdscr.getch.return_value = 0x152  # KEY_NPAGE
        tui._handle_input()
        assert tui.cursor >= initial

    def test_page_up(self):
        tui = _make_tui()
        tui.stdscr.getmaxyx.return_value = (40, 100)
        for i, row in enumerate(tui.rows):
            if row.get('selectable'):
                last_sel = i
        tui.cursor = last_sel
        tui.stdscr.getch.return_value = 0x153  # KEY_PPAGE
        tui._handle_input()
        assert tui.cursor <= last_sel

    def test_resize_clears_screen(self):
        tui = _make_tui()
        tui.stdscr.getch.return_value = 0x19a  # KEY_RESIZE
        tui._handle_input()
        tui.stdscr.clear.assert_called_once()
        assert tui.running is True


# ── Mouse handling ────────────────────────────────────────


class TestMouseHandling:

    def test_scroll_wheel_up(self):
        import curses as real_curses
        tui = _make_tui()
        for i, row in enumerate(tui.rows):
            if row.get('selectable'):
                last_sel = i
        tui.cursor = last_sel
        tui.stdscr.getch.return_value = 0x199  # KEY_MOUSE
        with patch('hl.hl_tui.curses') as mc:
            mc.getmouse.return_value = (0, 0, 0, 0, 4)  # BUTTON4_PRESSED
            mc.BUTTON4_PRESSED = 4
            mc.BUTTON5_PRESSED = 8
            mc.BUTTON1_CLICKED = 1
            mc.BUTTON1_DOUBLE_CLICKED = 2
            mc.KEY_MOUSE = 0x199
            tui._handle_input()

    def test_scroll_wheel_down(self):
        tui = _make_tui()
        initial = tui.cursor
        tui.stdscr.getch.return_value = 0x199
        with patch('hl.hl_tui.curses') as mc:
            mc.getmouse.return_value = (0, 0, 0, 0, 8)  # BUTTON5_PRESSED
            mc.BUTTON4_PRESSED = 4
            mc.BUTTON5_PRESSED = 8
            mc.BUTTON1_CLICKED = 1
            mc.BUTTON1_DOUBLE_CLICKED = 2
            mc.KEY_MOUSE = 0x199
            tui._handle_input()


# ── _draw_detail ──────────────────────────────────────────


class TestDrawDetail:

    def test_draw_detail_on_tui_command(self):
        tui = _make_tui()
        for i, row in enumerate(tui.rows):
            if row.get('selectable') and row['kind'] == 'tui':
                tui.cursor = i
                break
        with patch('hl.hl_tui.curses') as mc:
            mc.A_BOLD = 1
            mc.A_DIM = 2
            mc.A_NORMAL = 0
            mc.color_pair.return_value = 0
            tui._draw_detail(40, 100)
        calls = tui.stdscr.addnstr.call_args_list
        texts = [c[0][2] for c in calls]
        assert any('categories' in t for t in texts)
        assert any('available' in t for t in texts)

    def test_draw_detail_on_web_command(self):
        tui = _make_tui()
        for i, row in enumerate(tui.rows):
            if row.get('selectable') and row['kind'] == 'web':
                tui.cursor = i
                break
        with patch('hl.hl_tui.curses') as mc:
            mc.A_BOLD = 1
            mc.A_DIM = 2
            mc.A_NORMAL = 0
            mc.color_pair.return_value = 0
            tui._draw_detail(40, 100)
        calls = tui.stdscr.addnstr.call_args_list
        texts = [c[0][2] for c in calls]
        assert any('hl web' in t for t in texts)
        assert any('run' in t for t in texts)

    def test_draw_detail_on_processing_command(self):
        tui = _make_tui()
        for i, row in enumerate(tui.rows):
            if row.get('selectable') and row['kind'] == 'processing':
                tui.cursor = i
                break
        with patch('hl.hl_tui.curses') as mc:
            mc.A_BOLD = 1
            mc.A_DIM = 2
            mc.A_NORMAL = 0
            mc.color_pair.return_value = 0
            tui._draw_detail(40, 100)
        calls = tui.stdscr.addnstr.call_args_list
        texts = [c[0][2] for c in calls]
        assert any('import' in t for t in texts)
        assert any('help' in t for t in texts)

    def test_draw_detail_skips_header(self):
        tui = _make_tui()
        for i, row in enumerate(tui.rows):
            if row['kind'] == 'header':
                tui.cursor = i
                break
        tui.stdscr.addnstr.reset_mock()
        with patch('hl.hl_tui.curses') as mc:
            mc.A_BOLD = 1
            mc.color_pair.return_value = 0
            tui._draw_detail(40, 100)
        tui.stdscr.addnstr.assert_not_called()

    def test_draw_detail_skips_small_terminal(self):
        tui = _make_tui()
        tui.stdscr.addnstr.reset_mock()
        with patch('hl.hl_tui.curses') as mc:
            mc.A_BOLD = 1
            mc.color_pair.return_value = 0
            tui._draw_detail(5, 100)  # h=5 → detail_y = 1 < 3
        tui.stdscr.addnstr.assert_not_called()


# ── _execute_web_action ───────────────────────────────────


class TestExecuteWebAction:

    def test_web_open(self):
        from hl.hl_tui import _execute_web_action
        with patch('hl.hl_tui.importlib') as _:
            with patch.dict('sys.modules', {'hl.hl_web': MagicMock()}) as _:
                from hl import hl_tui
                with patch.object(hl_tui, '_execute_web_action',
                                  wraps=hl_tui._execute_web_action):
                    pass
        with patch('hl.hl_web.start_and_open', return_value=0) as mock_sao:
            result = _execute_web_action('web_open')
            mock_sao.assert_called_once()
            assert result == 0

    def test_web_status(self):
        from hl.hl_tui import _execute_web_action
        with patch('hl.hl_web._action_status', return_value=0) as mock_st:
            result = _execute_web_action('web_status')
            mock_st.assert_called_once()
            assert result == 0

    def test_web_stop(self):
        from hl.hl_tui import _execute_web_action
        with patch('hl.hl_web._action_stop', return_value=0) as mock_stop:
            result = _execute_web_action('web_stop')
            mock_stop.assert_called_once()
            assert result == 0

    def test_web_start(self):
        from hl.hl_tui import _execute_web_action
        with patch('hl.hl_web._load_web_config',
                   return_value={'port': 5000, 'whitelist_ips': []}) as _, \
             patch('hl.hl_web._action_start', return_value=0) as mock_start:
            result = _execute_web_action('web_start')
            mock_start.assert_called_once()
            assert result == 0

    def test_web_restart(self):
        from hl.hl_tui import _execute_web_action
        with patch('hl.hl_web._load_web_config',
                   return_value={'port': 5000, 'whitelist_ips': []}) as _, \
             patch('hl.hl_web._action_restart', return_value=0) as mock_restart:
            result = _execute_web_action('web_restart')
            mock_restart.assert_called_once()
            assert result == 0

    def test_web_logs_file_not_found(self):
        from hl.hl_tui import _execute_web_action
        with patch('hl.hl_web.get_log_file_path',
                   return_value='/nonexistent/log.txt'):
            result = _execute_web_action('web_logs')
            assert result == 1

    def test_web_logs_opens_editor(self, tmp_path):
        from hl.hl_tui import _execute_web_action
        log_file = tmp_path / 'web.log'
        log_file.write_text('some log data\n')
        with patch('hl.hl_web.get_log_file_path',
                   return_value=str(log_file)), \
             patch.dict('os.environ', {'EDITOR': 'cat'}), \
             patch('subprocess.call', return_value=0) as mock_call:
            result = _execute_web_action('web_logs')
            mock_call.assert_called_once_with(['cat', str(log_file)])
            assert result == 0

    def test_web_logs_fallback_to_vi(self, tmp_path):
        from hl.hl_tui import _execute_web_action
        log_file = tmp_path / 'web.log'
        log_file.write_text('some log data\n')
        with patch('hl.hl_web.get_log_file_path',
                   return_value=str(log_file)), \
             patch.dict('os.environ', {}, clear=True), \
             patch('subprocess.call') as mock_call:
            mock_call.side_effect = [FileNotFoundError, 0]
            result = _execute_web_action('web_logs')
            assert mock_call.call_count == 2
            assert result == 0

    def test_unknown_action_returns_1(self):
        from hl.hl_tui import _execute_web_action
        result = _execute_web_action('web_nonexistent')
        assert result == 1


# ── main() ────────────────────────────────────────────────


class TestMain:

    def test_check_curses_available(self):
        from hl.hl_tui import main
        result = main(['--check-curses'])
        assert result == 0

    def test_list_commands(self, capsys):
        from hl.hl_tui import main
        with patch('hl.hl_tui._probe_commands') as mock_probe:
            mock_probe.return_value = [
                ({'name': 'test', 'summary': 's', 'module': 'm',
                  'type': 'tui', 'aliases': []}, True),
            ]
            result = main(['--list'])
        assert result == 0
        captured = capsys.readouterr()
        assert 'test' in captured.out
        assert '●' in captured.out

    def test_list_unavailable_shows_empty_dot(self, capsys):
        from hl.hl_tui import main
        with patch('hl.hl_tui._probe_commands') as mock_probe:
            mock_probe.return_value = [
                ({'name': 'broken', 'summary': 's', 'module': 'm',
                  'type': 'tui', 'aliases': []}, False),
            ]
            result = main(['--list'])
        assert result == 0
        captured = capsys.readouterr()
        assert '○' in captured.out

    def test_launcher_quit_returns_0(self):
        from hl.hl_tui import main
        with patch('hl.hl_tui.run_launcher', return_value=None):
            result = main([])
        assert result == 0

    def test_launcher_web_action_dispatch(self):
        from hl.hl_tui import main
        web_cmd = {'name': 'open', 'action': 'web_open', 'summary': 's'}
        call_count = [0]

        def mock_run_launcher():
            call_count[0] += 1
            if call_count[0] == 1:
                return web_cmd
            return None

        with patch('hl.hl_tui.run_launcher', side_effect=mock_run_launcher), \
             patch('hl.hl_tui._execute_web_action', return_value=0) as mock_exec, \
             patch('builtins.input'):
            result = main([])
        mock_exec.assert_called_once_with('web_open')
        assert result == 0

    def test_launcher_module_dispatch(self):
        from hl.hl_tui import main
        mod_cmd = {'name': 'test', 'module': 'hl.hl_tui', 'summary': 's'}
        mock_mod = MagicMock()
        mock_mod.main.return_value = 0
        with patch('hl.hl_tui.run_launcher', return_value=mod_cmd), \
             patch('importlib.import_module', return_value=mock_mod):
            result = main([])
        assert result == 0

    def test_launcher_module_no_main(self):
        from hl.hl_tui import main
        mod_cmd = {'name': 'test', 'module': 'hl.hl_tui', 'summary': 's'}
        mock_mod = MagicMock(spec=[])
        with patch('hl.hl_tui.run_launcher', return_value=mod_cmd), \
             patch('importlib.import_module', return_value=mock_mod):
            result = main([])
        assert result == 1

    def test_launcher_keyboard_interrupt(self):
        from hl.hl_tui import main
        mod_cmd = {'name': 'test', 'module': 'hl.hl_tui', 'summary': 's'}
        mock_mod = MagicMock()
        mock_mod.main.side_effect = KeyboardInterrupt
        with patch('hl.hl_tui.run_launcher', return_value=mod_cmd), \
             patch('importlib.import_module', return_value=mock_mod):
            result = main([])
        assert result == 130

    def test_launcher_system_exit(self):
        from hl.hl_tui import main
        mod_cmd = {'name': 'test', 'module': 'hl.hl_tui', 'summary': 's'}
        mock_mod = MagicMock()
        mock_mod.main.side_effect = SystemExit(42)
        with patch('hl.hl_tui.run_launcher', return_value=mod_cmd), \
             patch('importlib.import_module', return_value=mock_mod):
            result = main([])
        assert result == 42


# ── Scrolling ─────────────────────────────────────────────


class TestScrolling:

    def test_scroll_offset_adjusts_when_cursor_below_viewport(self):
        tui = _make_tui()
        tui.cursor = len(tui.rows) - 1
        tui.scroll_offset = 0
        tui.stdscr.getmaxyx.return_value = (10, 80)  # small terminal
        with patch('hl.hl_tui.curses') as mc, \
             patch('hl.hl_curses_ui.curses') as mc2, \
             patch('hl.hl_tui.check_term_size', return_value=True):
            for m in (mc, mc2):
                m.A_NORMAL = 0
                m.A_BOLD = 1
                m.A_DIM = 2
                m.color_pair.return_value = 0
                m.doupdate = MagicMock()
                m.curs_set = MagicMock()
            tui._draw()
        assert tui.scroll_offset > 0

    def test_scroll_offset_adjusts_when_cursor_above_viewport(self):
        tui = _make_tui()
        tui.cursor = 0
        tui.scroll_offset = 5
        tui.stdscr.getmaxyx.return_value = (10, 80)
        with patch('hl.hl_tui.curses') as mc, \
             patch('hl.hl_curses_ui.curses') as mc2, \
             patch('hl.hl_tui.check_term_size', return_value=True):
            for m in (mc, mc2):
                m.A_NORMAL = 0
                m.A_BOLD = 1
                m.A_DIM = 2
                m.color_pair.return_value = 0
                m.doupdate = MagicMock()
                m.curs_set = MagicMock()
            tui._draw()
        assert tui.scroll_offset == 0


# ── _first_selectable / _next_selectable ──────────────────


class TestSelectableNavigation:

    def test_first_selectable_returns_first_non_header(self):
        tui = _make_tui()
        idx = tui._first_selectable()
        assert tui.rows[idx]['selectable']

    def test_next_selectable_forward(self):
        tui = _make_tui()
        first = tui._first_selectable()
        nxt = tui._next_selectable(first, 1)
        assert nxt > first or nxt == first
        if nxt != first:
            assert tui.rows[nxt]['selectable']

    def test_next_selectable_backward_from_first(self):
        tui = _make_tui()
        first = tui._first_selectable()
        result = tui._next_selectable(first, -1)
        assert result == first

    def test_next_selectable_backward_from_end(self):
        tui = _make_tui()
        last = 0
        for i, row in enumerate(tui.rows):
            if row.get('selectable'):
                last = i
        prev = tui._next_selectable(last, -1)
        assert prev <= last
        if prev != last:
            assert tui.rows[prev]['selectable']
