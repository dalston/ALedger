"""Tests for hl_workflow_tui module."""
from __future__ import annotations

import curses
import os
import sys
import types
from unittest.mock import MagicMock, patch, call

import pytest

from hl.hl_workflow import Workflow, WorkflowStep, WorkflowStore
from hl.hl_workflow_tui import (
    WorkflowTUI, MODE_NORMAL, MODE_CREATE, MODE_RENAME,
    MODE_CONFIRM_DELETE, MODE_HELP, MODE_RUN_OUTPUT,
    MODE_ADD_STEP, MODE_EDIT_DESC, MODE_LOGS, MODE_LOGS_FULLSCREEN,
    MODE_SEARCH, MODE_EDIT_NOTES, MODE_EDIT_SCHEDULE, MODE_EDIT_FIELD,
    FOCUS_LIST, FOCUS_DETAIL,
    PROTECTED_FIELDS, TOGGLE_FIELDS, DETAIL_FIELDS,
    _fuzzy_match, _workflow_matches, _build_workflow_tree,
)


@pytest.fixture
def store_dir(tmp_path):
    sd = tmp_path / 'workflows'
    sd.mkdir()
    return str(sd)


@pytest.fixture
def store(store_dir):
    return WorkflowStore(store_dir)


@pytest.fixture
def tui(store, store_dir):
    return WorkflowTUI(store=store, store_dir=store_dir)


@pytest.fixture
def sample_wf(store):
    wf = Workflow(name='test-wf', description='A test workflow')
    wf.steps.append(WorkflowStep(command='hledger bal'))
    wf.steps.append(WorkflowStep(command='echo hello'))
    store.save(wf)
    return wf


class TestWorkflowTUIInit:

    def test_init_defaults(self, tui):
        assert tui.mode == MODE_NORMAL
        assert tui.cursor == 0
        assert tui.workflows == []
        assert tui.editor is None

    def test_init_with_store(self, store, store_dir):
        t = WorkflowTUI(store=store, store_dir=store_dir)
        assert t.store is store
        assert t.log_dir.endswith(os.path.join('logs', 'workflows'))

    def test_init_creates_default_store(self):
        t = WorkflowTUI()
        assert isinstance(t.store, WorkflowStore)

    def test_reload(self, tui, sample_wf):
        assert tui.workflows == []
        tui._reload()
        assert len(tui.workflows) == 1
        assert tui.workflows[0].name == 'test-wf'

    def test_reload_adjusts_cursor(self, tui, store):
        wf1 = Workflow(name='wf1')
        wf2 = Workflow(name='wf2')
        store.save(wf1)
        store.save(wf2)
        tui._reload()
        tui.cursor = 5
        tui._reload()
        assert tui.cursor == 1

    def test_selected_empty(self, tui):
        assert tui._selected() is None

    def test_selected_valid(self, tui, sample_wf):
        tui._reload()
        assert tui._selected().name == 'test-wf'


class TestWorkflowTUIActions:

    def test_do_create(self, tui):
        tui._reload()
        tui._do_create('new-wf')
        tui._reload()
        assert len(tui.workflows) == 1
        assert tui.workflows[0].name == 'new-wf'

    def test_do_create_empty_name(self, tui):
        tui._do_create('')
        assert 'empty' in tui.status_message.lower()

    def test_do_create_duplicate(self, tui, sample_wf):
        tui._reload()
        tui._do_create('test-wf')
        assert 'exists' in tui.status_message.lower()

    def test_do_rename(self, tui, sample_wf):
        tui._reload()
        tui._do_rename('renamed-wf')
        tui._reload()
        assert tui.workflows[0].name == 'renamed-wf'

    def test_do_rename_empty(self, tui, sample_wf):
        tui._reload()
        tui._do_rename('')
        assert 'empty' in tui.status_message.lower()

    def test_do_edit_desc(self, tui, sample_wf):
        tui._reload()
        tui._do_edit_desc('new description')
        tui._reload()
        assert tui.workflows[0].description == 'new description'

    def test_toggle_enabled(self, tui, sample_wf):
        tui._reload()
        assert tui._selected().enabled is True
        tui._toggle_enabled()
        tui._reload()
        assert tui._selected().enabled is False
        tui._toggle_enabled()
        tui._reload()
        assert tui._selected().enabled is True

    def test_remove_step(self, tui, sample_wf):
        tui._reload()
        assert len(tui._selected().steps) == 2
        tui.step_cursor = 0
        tui._remove_step()
        tui._reload()
        assert len(tui._selected().steps) == 1

    def test_remove_step_adjusts_cursor(self, tui, sample_wf):
        tui._reload()
        tui.step_cursor = 1
        tui._remove_step()
        assert tui.step_cursor == 0

    def test_add_step_single_phase(self, tui, sample_wf):
        tui._reload()
        tui._do_add_step_input('hledger register expenses')
        tui._reload()
        assert len(tui._selected().steps) == 3
        assert tui._selected().steps[2].command == 'hledger register expenses'

    def test_add_step_empty_command(self, tui, sample_wf):
        tui._reload()
        tui.editor = MagicMock()
        tui._do_add_step_input('')
        assert 'empty' in tui.status_message.lower()


class TestWorkflowTUIKeyHandling:

    def test_quit_q(self, tui):
        assert tui._handle_normal(ord('q')) is False

    def test_quit_esc(self, tui):
        assert tui._handle_normal(27) is False

    def test_help(self, tui):
        tui._handle_normal(ord('?'))
        assert tui.mode == MODE_HELP

    def test_navigate_down(self, tui, store):
        wf1 = Workflow(name='a')
        wf2 = Workflow(name='b')
        store.save(wf1)
        store.save(wf2)
        tui._reload()
        tui._handle_normal(ord('j'))
        assert tui.cursor == 1

    def test_navigate_up(self, tui, store):
        wf1 = Workflow(name='a')
        wf2 = Workflow(name='b')
        store.save(wf1)
        store.save(wf2)
        tui._reload()
        tui.cursor = 1
        tui._handle_normal(ord('k'))
        assert tui.cursor == 0

    def test_navigate_step_down(self, tui, sample_wf):
        tui._reload()
        tui._handle_normal(ord('J'))
        assert tui.step_cursor == 1

    def test_navigate_step_up(self, tui, sample_wf):
        tui._reload()
        tui.step_cursor = 1
        tui._handle_normal(ord('K'))
        assert tui.step_cursor == 0

    def test_create_mode(self, tui):
        tui._handle_normal(ord('c'))
        assert tui.mode == MODE_CREATE
        assert tui.editor is not None

    def test_rename_mode(self, tui, sample_wf):
        tui._reload()
        tui._handle_normal(ord('n'))
        assert tui.mode == MODE_RENAME

    def test_edit_desc_mode(self, tui, sample_wf):
        tui._reload()
        tui._handle_normal(ord('e'))
        assert tui.mode == MODE_EDIT_DESC

    def test_delete_mode(self, tui, sample_wf):
        tui._reload()
        tui._handle_normal(ord('d'))
        assert tui.mode == MODE_CONFIRM_DELETE

    def test_add_step_mode(self, tui, sample_wf):
        tui._reload()
        tui._handle_normal(ord('a'))
        assert tui.mode == MODE_ADD_STEP

    def test_confirm_delete_yes(self, tui, sample_wf):
        tui._reload()
        tui.mode = MODE_CONFIRM_DELETE
        tui._handle_confirm_delete(ord('y'))
        tui._reload()
        assert len(tui.workflows) == 0
        assert tui.mode == MODE_NORMAL

    def test_confirm_delete_no(self, tui, sample_wf):
        tui._reload()
        tui.mode = MODE_CONFIRM_DELETE
        tui._handle_confirm_delete(ord('n'))
        assert tui.mode == MODE_NORMAL
        assert len(tui.workflows) == 1

    def test_run_output_close(self, tui):
        tui.mode = MODE_RUN_OUTPUT
        tui._handle_run_output(ord('q'))
        assert tui.mode == MODE_NORMAL

    def test_run_output_scroll(self, tui):
        tui.mode = MODE_RUN_OUTPUT
        tui.run_output_scroll = 0
        tui._handle_run_output(ord('j'))
        assert tui.run_output_scroll == 1

    def test_logs_close(self, tui):
        tui.mode = MODE_LOGS
        tui._handle_logs(27)
        assert tui.mode == MODE_NORMAL

    def test_input_cancel(self, tui):
        from hl.hl_curses_ui import LineEditor
        tui.mode = MODE_CREATE
        tui.editor = LineEditor()
        tui._handle_input(27)
        assert tui.mode == MODE_NORMAL
        assert tui.editor is None


class TestWorkflowTUIRunWorkflow:

    def test_run_no_steps(self, tui, store):
        wf = Workflow(name='empty')
        store.save(wf)
        tui._reload()
        tui._run_workflow()
        assert 'no steps' in tui.status_message.lower()

    def test_run_already_running(self, tui, sample_wf):
        tui._reload()
        tui.run_in_progress = True
        tui._run_workflow()
        assert 'already running' in tui.status_message.lower()


class TestWorkflowTUIShowLogs:

    def test_show_logs_empty(self, tui, sample_wf):
        tui._reload()
        tui._show_logs()
        assert tui.mode == MODE_LOGS
        assert tui.log_entries == []


class TestWorkflowCommandType:

    def test_workflow_is_tui_type(self):
        from hl.hl_commands import COMMANDS
        wf_cmd = None
        for cmd in COMMANDS:
            if cmd['name'] == 'workflow':
                wf_cmd = cmd
                break
        assert wf_cmd is not None
        assert wf_cmd['type'] == 'tui'


class TestMainLaunchesTUI:

    @patch('curses.wrapper')
    def test_main_no_subcommand_launches_tui(self, mock_wrapper, store_dir):
        from hl.hl_workflow import main
        result = main(['--store-dir', store_dir])
        assert result == 0
        mock_wrapper.assert_called_once()


class TestWorkflowTUIListWidth:

    def test_list_width_bounds(self, tui):
        assert tui._list_width(60) >= 24
        assert tui._list_width(200) <= 50

    def test_list_width_ratio(self, tui):
        lw = tui._list_width(100)
        assert 24 <= lw <= 50


# ── Module-level function tests ──────────────────────────────────────


class TestFuzzyMatch:

    def test_exact_match(self):
        assert _fuzzy_match('hello', 'hello')

    def test_subsequence(self):
        assert _fuzzy_match('hlo', 'hello')

    def test_no_match(self):
        assert not _fuzzy_match('xyz', 'hello')

    def test_empty_query(self):
        assert _fuzzy_match('', 'anything')

    def test_case_insensitive(self):
        assert _fuzzy_match('hlo', 'HELLO')

    def test_query_longer_than_text(self):
        assert not _fuzzy_match('abcdef', 'abc')

    def test_single_char(self):
        assert _fuzzy_match('e', 'hello')
        assert not _fuzzy_match('z', 'hello')


class TestWorkflowMatches:

    def test_empty_query_matches_all(self):
        wf = Workflow(name='test')
        assert _workflow_matches(wf, '')
        assert _workflow_matches(wf, '  ')

    def test_matches_name(self):
        wf = Workflow(name='daily-backup')
        assert _workflow_matches(wf, 'daily')
        assert _workflow_matches(wf, 'backup')

    def test_matches_description(self):
        wf = Workflow(name='wf1', description='run quarterly reports')
        assert _workflow_matches(wf, 'quarterly')

    def test_matches_notes(self):
        wf = Workflow(name='wf1', notes='important context here')
        assert _workflow_matches(wf, 'context')

    def test_matches_step_commands(self):
        wf = Workflow(name='wf1')
        wf.steps.append(WorkflowStep(command='hledger bal expenses'))
        assert _workflow_matches(wf, 'hledger')

    def test_matches_step_description(self):
        wf = Workflow(name='wf1')
        wf.steps.append(WorkflowStep(command='echo', description='greet user'))
        assert _workflow_matches(wf, 'greet')

    def test_matches_tags(self):
        wf = Workflow(name='wf1', tags=['finance', 'monthly'])
        assert _workflow_matches(wf, 'finance')

    def test_enabled_yes_filter(self):
        wf_on = Workflow(name='a', enabled=True)
        wf_off = Workflow(name='b', enabled=False)
        assert _workflow_matches(wf_on, 'enabled=yes')
        assert not _workflow_matches(wf_off, 'enabled=yes')

    def test_enabled_no_filter(self):
        wf_on = Workflow(name='a', enabled=True)
        wf_off = Workflow(name='b', enabled=False)
        assert not _workflow_matches(wf_on, 'enabled=no')
        assert _workflow_matches(wf_off, 'enabled=no')

    def test_enabled_true_false_aliases(self):
        wf = Workflow(name='a', enabled=True)
        assert _workflow_matches(wf, 'enabled=true')
        assert not _workflow_matches(wf, 'enabled=false')

    def test_scheduled_yes_filter(self):
        wf_sched = Workflow(name='a', schedule='0 * * * *')
        wf_no = Workflow(name='b', schedule='')
        assert _workflow_matches(wf_sched, 'scheduled=yes')
        assert not _workflow_matches(wf_no, 'scheduled=yes')

    def test_scheduled_no_filter(self):
        wf_sched = Workflow(name='a', schedule='0 * * * *')
        wf_no = Workflow(name='b', schedule='')
        assert not _workflow_matches(wf_sched, 'scheduled=no')
        assert _workflow_matches(wf_no, 'scheduled=no')

    def test_multi_token_all_must_match(self):
        wf = Workflow(name='daily-backup', description='important')
        assert _workflow_matches(wf, 'daily important')
        assert not _workflow_matches(wf, 'daily xyz')

    def test_filter_plus_text(self):
        wf = Workflow(name='report', enabled=True, schedule='daily')
        assert _workflow_matches(wf, 'enabled=yes report')
        assert not _workflow_matches(wf, 'enabled=no report')

    def test_fuzzy_text_match(self):
        wf = Workflow(name='daily-backup')
        assert _workflow_matches(wf, 'dbkp')

    def test_no_match(self):
        wf = Workflow(name='test', description='desc')
        assert not _workflow_matches(wf, 'zzzznothere')


class TestBuildWorkflowTree:

    def test_simple_flat_list(self):
        wf1 = Workflow(name='alpha')
        wf2 = Workflow(name='beta')
        store = MagicMock(spec=WorkflowStore)
        result = _build_workflow_tree([wf1, wf2], store)
        assert len(result) == 2
        assert result[0] == (wf1, 0)
        assert result[1] == (wf2, 0)

    def test_nested_workflow_step(self):
        child = Workflow(name='child-wf')
        parent = Workflow(name='parent-wf')
        parent.steps.append(WorkflowStep(command='child-wf'))
        store = MagicMock(spec=WorkflowStore)
        store.list_workflows.return_value = [parent, child]

        with patch('hl.hl_workflow_tui.detect_step_type') as mock_detect:
            def side_effect(cmd, s=None):
                if cmd.strip().lower() == 'child-wf':
                    return 'workflow'
                return 'shell'
            mock_detect.side_effect = side_effect
            result = _build_workflow_tree([parent, child], store)

        assert len(result) == 2
        assert result[0] == (parent, 0)
        assert result[1] == (child, 1)

    def test_deduplication(self):
        child = Workflow(name='shared')
        p1 = Workflow(name='parent1')
        p1.steps.append(WorkflowStep(command='shared'))
        p2 = Workflow(name='parent2')
        p2.steps.append(WorkflowStep(command='shared'))
        store = MagicMock(spec=WorkflowStore)

        with patch('hl.hl_workflow_tui.detect_step_type') as mock_detect:
            mock_detect.return_value = 'workflow'
            result = _build_workflow_tree([p1, p2, child], store)

        names = [w.name for w, _ in result]
        assert names.count('shared') == 1

    def test_cycle_prevention(self):
        wf1 = Workflow(name='a')
        wf1.steps.append(WorkflowStep(command='b'))
        wf2 = Workflow(name='b')
        wf2.steps.append(WorkflowStep(command='a'))
        store = MagicMock(spec=WorkflowStore)

        with patch('hl.hl_workflow_tui.detect_step_type') as mock_detect:
            mock_detect.return_value = 'workflow'
            result = _build_workflow_tree([wf1, wf2], store)

        names = [w.name for w, _ in result]
        assert 'a' in names
        assert 'b' in names
        assert len(result) == 2

    def test_empty_list(self):
        store = MagicMock(spec=WorkflowStore)
        result = _build_workflow_tree([], store)
        assert result == []


# ── Focus & TAB switching tests ──────────────────────────────────────


class TestFocusSwitching:

    @pytest.fixture
    def store_dir(self, tmp_path):
        sd = tmp_path / 'workflows'
        sd.mkdir()
        return str(sd)

    @pytest.fixture
    def store(self, store_dir):
        return WorkflowStore(store_dir)

    @pytest.fixture
    def tui(self, store, store_dir):
        return WorkflowTUI(store=store, store_dir=store_dir)

    @pytest.fixture
    def sample_wf(self, store):
        wf = Workflow(name='test-wf', description='A test workflow')
        wf.steps.append(WorkflowStep(command='hledger bal'))
        store.save(wf)
        return wf

    def test_initial_focus_is_list(self, tui):
        assert tui.focus == FOCUS_LIST

    def test_tab_to_detail_with_selection(self, tui, sample_wf):
        tui._reload()
        tui._handle_normal(9)  # TAB
        assert tui.focus == FOCUS_DETAIL
        assert tui.detail_field_index == 0

    def test_tab_to_list_from_detail(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui.edit_mode = True
        tui._handle_normal(9)  # TAB
        assert tui.focus == FOCUS_LIST
        assert tui.edit_mode is False

    def test_tab_no_selection_stays_on_list(self, tui):
        tui._reload()
        assert len(tui.filtered) == 0
        tui._handle_normal(9)  # TAB
        assert tui.focus == FOCUS_LIST

    def test_enter_from_list_opens_detail(self, tui, sample_wf):
        tui._reload()
        tui._handle_normal(10)  # Enter
        assert tui.focus == FOCUS_DETAIL
        assert tui.detail_field_index == 0

    def test_enter_from_list_no_selection(self, tui):
        tui._reload()
        result = tui._handle_normal(10)
        assert tui.focus == FOCUS_LIST
        assert result is True

    def test_esc_from_detail_returns_to_list(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui.edit_mode = True
        result = tui._handle_normal(27)  # ESC
        assert result is True
        assert tui.focus == FOCUS_LIST
        assert tui.edit_mode is False

    def test_esc_from_list_quits(self, tui):
        result = tui._handle_normal(27)
        assert result is False

    def test_q_from_detail_returns_to_list(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        result = tui._handle_normal(ord('q'))
        assert result is True
        assert tui.focus == FOCUS_LIST

    def test_q_from_list_quits(self, tui):
        result = tui._handle_normal(ord('q'))
        assert result is False


# ── Search tests ──────────────────────────────────────────────────────


class TestSearch:

    @pytest.fixture
    def store_dir(self, tmp_path):
        sd = tmp_path / 'workflows'
        sd.mkdir()
        return str(sd)

    @pytest.fixture
    def store(self, store_dir):
        return WorkflowStore(store_dir)

    @pytest.fixture
    def tui(self, store, store_dir):
        return WorkflowTUI(store=store, store_dir=store_dir)

    def test_slash_activates_search(self, tui):
        tui._reload()
        tui._handle_list_keys(ord('/'))
        assert tui.mode == MODE_SEARCH

    def test_f_activates_search(self, tui):
        tui._reload()
        tui._handle_list_keys(ord('f'))
        assert tui.mode == MODE_SEARCH

    def test_search_submit_exits_search(self, tui):
        tui.mode = MODE_SEARCH
        tui.search_text = 'test'
        with patch.object(tui.search_editor, 'handle_key', return_value='submit'):
            tui._handle_search_key(ord('\n'))
        assert tui.mode == MODE_NORMAL
        assert tui.search_text == 'test'

    def test_search_cancel_clears_and_exits(self, tui):
        tui.mode = MODE_SEARCH
        tui.search_text = 'test'
        with patch.object(tui.search_editor, 'handle_key', return_value='cancel'):
            tui._handle_search_key(27)
        assert tui.mode == MODE_NORMAL
        assert tui.search_text == ''

    def test_backspace_on_empty_exits_search(self, tui):
        tui.mode = MODE_SEARCH
        tui.search_text = ''
        tui._handle_search_key(127)  # backspace
        assert tui.mode == MODE_NORMAL

    def test_backspace_on_nonempty_stays(self, tui):
        tui.mode = MODE_SEARCH
        tui.search_text = 'ab'
        with patch.object(tui.search_editor, 'handle_key', return_value=None):
            tui._handle_search_key(127)
        assert tui.mode == MODE_SEARCH

    def test_search_text_property(self, tui):
        tui.search_text = 'hello'
        assert tui.search_text == 'hello'
        assert tui.search_editor.text == 'hello'
        assert tui.search_editor.cursor == 5

    def test_up_down_ignored_in_search(self, tui):
        tui.mode = MODE_SEARCH
        tui.search_text = 'test'
        tui._handle_search_key(curses.KEY_UP)
        assert tui.mode == MODE_SEARCH
        tui._handle_search_key(curses.KEY_DOWN)
        assert tui.mode == MODE_SEARCH

    def test_refilter_filters_workflows(self, tui, store):
        store.save(Workflow(name='alpha'))
        store.save(Workflow(name='beta'))
        store.save(Workflow(name='gamma'))
        tui._reload()
        assert len(tui.filtered) == 3

        tui.search_text = 'alpha'
        tui._refilter()
        assert len(tui.filtered) == 1
        assert tui.filtered[0][0].name == 'alpha'

    def test_refilter_adjusts_cursor(self, tui, store):
        store.save(Workflow(name='a'))
        store.save(Workflow(name='b'))
        tui._reload()
        tui.cursor = 1
        tui.search_text = 'a'
        tui._refilter()
        assert tui.cursor <= len(tui.filtered) - 1

    def test_refilter_empty_query_shows_all(self, tui, store):
        store.save(Workflow(name='alpha'))
        store.save(Workflow(name='zeta'))
        tui._reload()
        tui.search_text = 'alpha'
        tui._refilter()
        assert len(tui.filtered) == 1
        tui.search_text = ''
        tui._refilter()
        assert len(tui.filtered) == 2


# ── Detail panel tests ───────────────────────────────────────────────


class TestDetailPanel:

    @pytest.fixture
    def store_dir(self, tmp_path):
        sd = tmp_path / 'workflows'
        sd.mkdir()
        return str(sd)

    @pytest.fixture
    def store(self, store_dir):
        return WorkflowStore(store_dir)

    @pytest.fixture
    def tui(self, store, store_dir):
        return WorkflowTUI(store=store, store_dir=store_dir)

    @pytest.fixture
    def sample_wf(self, store):
        wf = Workflow(name='test-wf', description='desc', notes='my notes',
                      tags=['finance', 'monthly'])
        wf.steps.append(WorkflowStep(command='hledger bal'))
        store.save(wf)
        return wf

    def test_get_field_map_basic(self, tui, sample_wf):
        tui._reload()
        wf = tui._selected()
        fm = tui._get_field_map(wf)
        names = [name for name, _ in fm]
        assert 'name' in names
        assert 'description' in names
        assert 'notes' in names
        assert 'id' in names
        assert 'enabled' in names
        assert 'schedule' in names
        assert 'modified' in names

    def test_get_field_map_includes_tags_when_present(self, tui, sample_wf):
        tui._reload()
        wf = tui._selected()
        fm = tui._get_field_map(wf)
        names = [name for name, _ in fm]
        assert 'tags' in names
        tag_val = [v for n, v in fm if n == 'tags'][0]
        assert 'finance' in tag_val

    def test_get_field_map_no_tags_when_empty(self, tui, store):
        wf = Workflow(name='no-tags')
        store.save(wf)
        tui._reload()
        fm = tui._get_field_map(tui._selected())
        names = [name for name, _ in fm]
        assert 'tags' not in names

    def test_get_field_map_values(self, tui, sample_wf):
        tui._reload()
        wf = tui._selected()
        fm = tui._get_field_map(wf)
        d = dict(fm)
        assert d['name'] == 'test-wf'
        assert d['description'] == 'desc'
        assert d['notes'] == 'my notes'
        assert d['enabled'] == 'yes'

    def test_edit_mode_toggle(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        assert tui.edit_mode is False
        tui._handle_detail_keys(ord('i'))
        assert tui.edit_mode is True
        assert 'EDIT' in tui.status_message.upper()
        tui._handle_detail_keys(ord('i'))
        assert tui.edit_mode is False
        assert 'READ' in tui.status_message.upper()

    def test_detail_field_navigation_down(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui.detail_field_index = 0
        tui._handle_detail_keys(ord('j'))
        assert tui.detail_field_index == 1

    def test_detail_field_navigation_up(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui.detail_field_index = 2
        tui._handle_detail_keys(ord('k'))
        assert tui.detail_field_index == 1

    def test_detail_field_navigation_floor(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui.detail_field_index = 0
        tui._handle_detail_keys(ord('k'))
        assert tui.detail_field_index == 0

    def test_detail_field_navigation_ceiling(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui._max_detail_fields = 5
        tui.detail_field_index = 4
        tui._handle_detail_keys(ord('j'))
        assert tui.detail_field_index == 4

    def test_detail_step_navigation_J(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        sample_wf.steps.append(WorkflowStep(command='echo world'))
        tui.store.save(sample_wf)
        tui._reload()
        tui.step_cursor = 0
        tui._handle_detail_keys(ord('J'))
        assert tui.step_cursor == 1

    def test_detail_step_navigation_K(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui.step_cursor = 1
        tui._handle_detail_keys(ord('K'))
        assert tui.step_cursor == 0


# ── Field editing tests ──────────────────────────────────────────────


class TestFieldEditing:

    @pytest.fixture
    def store_dir(self, tmp_path):
        sd = tmp_path / 'workflows'
        sd.mkdir()
        return str(sd)

    @pytest.fixture
    def store(self, store_dir):
        return WorkflowStore(store_dir)

    @pytest.fixture
    def tui(self, store, store_dir):
        return WorkflowTUI(store=store, store_dir=store_dir)

    @pytest.fixture
    def sample_wf(self, store):
        wf = Workflow(name='test-wf', description='desc', notes='notes',
                      tags=['tag1'])
        wf.steps.append(WorkflowStep(command='hledger bal'))
        store.save(wf)
        return wf

    def test_edit_protected_field_blocked(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui.edit_mode = True
        fm = tui._get_field_map(tui._selected())
        id_idx = next(i for i, (n, _) in enumerate(fm) if n == 'id')
        tui.detail_field_index = id_idx
        tui._edit_current_field()
        assert tui.mode == MODE_NORMAL
        assert 'protected' in tui.status_message.lower()

    def test_edit_modified_field_blocked(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui.edit_mode = True
        fm = tui._get_field_map(tui._selected())
        mod_idx = next(i for i, (n, _) in enumerate(fm) if n == 'modified')
        tui.detail_field_index = mod_idx
        tui._edit_current_field()
        assert 'protected' in tui.status_message.lower()

    def test_edit_toggle_field_toggles(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui.edit_mode = True
        fm = tui._get_field_map(tui._selected())
        en_idx = next(i for i, (n, _) in enumerate(fm) if n == 'enabled')
        tui.detail_field_index = en_idx
        assert tui._selected().enabled is True
        tui._edit_current_field()
        tui._reload()
        assert tui._selected().enabled is False

    def test_edit_name_opens_rename(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui.edit_mode = True
        tui.detail_field_index = 0  # name
        tui._edit_current_field()
        assert tui.mode == MODE_RENAME
        assert tui.editor is not None
        assert tui.editor.text == 'test-wf'

    def test_edit_description_opens_edit_desc(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui.edit_mode = True
        tui.detail_field_index = 1  # description
        tui._edit_current_field()
        assert tui.mode == MODE_EDIT_DESC

    def test_edit_notes_opens_notes_mode(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui.edit_mode = True
        tui.detail_field_index = 2  # notes
        tui._edit_current_field()
        assert tui.mode == MODE_EDIT_NOTES

    def test_edit_schedule_opens_schedule_mode(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui.edit_mode = True
        fm = tui._get_field_map(tui._selected())
        sched_idx = next(i for i, (n, _) in enumerate(fm) if n == 'schedule')
        tui.detail_field_index = sched_idx
        tui._edit_current_field()
        assert tui.mode == MODE_EDIT_SCHEDULE

    def test_edit_tags_opens_field_mode(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui.edit_mode = True
        fm = tui._get_field_map(tui._selected())
        tags_idx = next(i for i, (n, _) in enumerate(fm) if n == 'tags')
        tui.detail_field_index = tags_idx
        tui._edit_current_field()
        assert tui.mode == MODE_EDIT_FIELD
        assert tui._edit_field_name == 'tags'

    def test_enter_in_edit_mode_triggers_edit(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui.edit_mode = True
        tui.detail_field_index = 0  # name
        tui._handle_normal(10)  # Enter
        assert tui.mode == MODE_RENAME

    def test_enter_in_read_only_does_not_edit(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui.edit_mode = False
        tui.detail_field_index = 0
        tui._handle_normal(10)  # Enter
        assert tui.mode == MODE_NORMAL

    def test_edit_field_out_of_range(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui.edit_mode = True
        tui.detail_field_index = 99
        tui._edit_current_field()
        assert tui.mode == MODE_NORMAL

    def test_edit_field_no_selection(self, tui):
        tui._reload()
        tui._edit_current_field()
        assert tui.mode == MODE_NORMAL


# ── Notes/Schedule/Generic editing tests ─────────────────────────────


class TestEditActions:

    @pytest.fixture
    def store_dir(self, tmp_path):
        sd = tmp_path / 'workflows'
        sd.mkdir()
        return str(sd)

    @pytest.fixture
    def store(self, store_dir):
        return WorkflowStore(store_dir)

    @pytest.fixture
    def tui(self, store, store_dir):
        return WorkflowTUI(store=store, store_dir=store_dir)

    @pytest.fixture
    def sample_wf(self, store):
        wf = Workflow(name='test-wf', description='desc')
        wf.steps.append(WorkflowStep(command='echo hi'))
        store.save(wf)
        return wf

    def test_do_edit_notes(self, tui, sample_wf):
        tui._reload()
        tui._do_edit_notes('new notes')
        tui._reload()
        assert tui._selected().notes == 'new notes'
        assert 'notes' in tui.status_message.lower()

    def test_do_edit_notes_no_selection(self, tui):
        tui._reload()
        tui._do_edit_notes('notes')
        # should not crash

    def test_do_edit_schedule(self, tui, sample_wf):
        tui._reload()
        tui._do_edit_schedule('0 9 * * 1')
        tui._reload()
        assert tui._selected().schedule == '0 9 * * 1'
        assert 'schedule' in tui.status_message.lower()

    def test_do_edit_schedule_no_selection(self, tui):
        tui._reload()
        tui._do_edit_schedule('daily')

    def test_do_edit_generic_field_tags(self, tui, sample_wf):
        tui._reload()
        tui._edit_field_name = 'tags'
        tui._do_edit_generic_field('finance, monthly, test')
        tui._reload()
        assert tui._selected().tags == ['finance', 'monthly', 'test']

    def test_do_edit_generic_field_tags_empty(self, tui, sample_wf):
        tui._reload()
        tui._edit_field_name = 'tags'
        tui._do_edit_generic_field('')
        tui._reload()
        assert tui._selected().tags == []

    def test_do_edit_generic_field_arbitrary(self, tui, sample_wf):
        tui._reload()
        tui._edit_field_name = 'description'
        tui._do_edit_generic_field('new desc')
        tui._reload()
        assert tui._selected().description == 'new desc'

    def test_do_edit_generic_no_selection(self, tui):
        tui._reload()
        tui._edit_field_name = 'tags'
        tui._do_edit_generic_field('val')

    def test_handle_input_notes_submit(self, tui, sample_wf):
        from hl.hl_curses_ui import LineEditor
        tui._reload()
        tui.mode = MODE_EDIT_NOTES
        tui.editor = LineEditor('my note')
        with patch.object(tui.editor, 'handle_key', return_value='submit'):
            tui._handle_input(10)
        assert tui.mode == MODE_NORMAL
        assert tui.editor is None
        tui._reload()
        assert tui._selected().notes == 'my note'

    def test_handle_input_schedule_submit(self, tui, sample_wf):
        from hl.hl_curses_ui import LineEditor
        tui._reload()
        tui.mode = MODE_EDIT_SCHEDULE
        tui.editor = LineEditor('0 9 * * 1')
        with patch.object(tui.editor, 'handle_key', return_value='submit'):
            tui._handle_input(10)
        assert tui.mode == MODE_NORMAL
        tui._reload()
        assert tui._selected().schedule == '0 9 * * 1'

    def test_handle_input_field_submit(self, tui, sample_wf):
        from hl.hl_curses_ui import LineEditor
        tui._reload()
        tui.mode = MODE_EDIT_FIELD
        tui._edit_field_name = 'tags'
        tui.editor = LineEditor('a, b, c')
        with patch.object(tui.editor, 'handle_key', return_value='submit'):
            tui._handle_input(10)
        assert tui.mode == MODE_NORMAL
        assert tui._edit_field_name == ''
        tui._reload()
        assert tui._selected().tags == ['a', 'b', 'c']

    def test_handle_input_cancel_clears_field_name(self, tui, sample_wf):
        from hl.hl_curses_ui import LineEditor
        tui._reload()
        tui.mode = MODE_EDIT_FIELD
        tui._edit_field_name = 'tags'
        tui.editor = LineEditor('test')
        with patch.object(tui.editor, 'handle_key', return_value='cancel'):
            tui._handle_input(27)
        assert tui.mode == MODE_NORMAL
        assert tui._edit_field_name == ''
        assert tui.editor is None


# ── Open-in-editor tests ────────────────────────────────────────────


class TestOpenInEditor:

    @pytest.fixture
    def store_dir(self, tmp_path):
        sd = tmp_path / 'workflows'
        sd.mkdir()
        return str(sd)

    @pytest.fixture
    def store(self, store_dir):
        return WorkflowStore(store_dir)

    @pytest.fixture
    def tui(self, store, store_dir):
        return WorkflowTUI(store=store, store_dir=store_dir)

    @pytest.fixture
    def sample_wf(self, store):
        wf = Workflow(name='test-wf')
        wf.steps.append(WorkflowStep(command='echo hi'))
        store.save(wf)
        return wf

    @patch('hl.hl_workflow_tui.subprocess.run')
    @patch('hl.hl_workflow_tui.curses.endwin')
    @patch('hl.hl_workflow_tui.curses.doupdate')
    @patch('hl.hl_workflow_tui.find_editor', return_value='vim')
    def test_open_in_editor_success(self, mock_find, mock_doup, mock_endwin,
                                     mock_run, tui, sample_wf):
        tui._reload()
        tui._open_in_editor()
        mock_find.assert_called_once()
        mock_run.assert_called_once()
        args = mock_run.call_args[0][0]
        assert args[0] == 'vim'
        assert args[1].endswith('.yaml')
        assert 'reloaded' in tui.status_message.lower()

    def test_open_in_editor_no_selection(self, tui):
        tui._reload()
        tui._open_in_editor()
        # should not crash

    @patch('hl.hl_workflow_tui.find_editor', return_value='vim')
    def test_open_in_editor_file_not_found(self, mock_find, tui, store):
        wf = Workflow(name='nonexistent-file-wf')
        store.save(wf)
        tui._reload()
        yaml_path = tui.store._path(wf.name)
        os.remove(yaml_path)
        tui._open_in_editor()
        assert 'not found' in tui.status_message.lower()

    def test_o_key_in_list(self, tui, sample_wf):
        tui._reload()
        with patch.object(tui, '_open_in_editor') as mock:
            tui._handle_list_keys(ord('o'))
            mock.assert_called_once()

    def test_o_key_in_detail(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        with patch.object(tui, '_open_in_editor') as mock:
            tui._handle_detail_keys(ord('o'))
            mock.assert_called_once()


# ── Detail keys dispatch tests ───────────────────────────────────────


class TestDetailKeyDispatch:

    @pytest.fixture
    def store_dir(self, tmp_path):
        sd = tmp_path / 'workflows'
        sd.mkdir()
        return str(sd)

    @pytest.fixture
    def store(self, store_dir):
        return WorkflowStore(store_dir)

    @pytest.fixture
    def tui(self, store, store_dir):
        return WorkflowTUI(store=store, store_dir=store_dir)

    @pytest.fixture
    def sample_wf(self, store):
        wf = Workflow(name='test-wf', description='d')
        wf.steps.append(WorkflowStep(command='echo'))
        wf.steps.append(WorkflowStep(command='echo 2'))
        store.save(wf)
        return wf

    def test_a_adds_step_from_detail(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui._handle_detail_keys(ord('a'))
        assert tui.mode == MODE_ADD_STEP

    def test_x_removes_step_from_detail(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui.step_cursor = 0
        tui._handle_detail_keys(ord('x'))
        tui._reload()
        assert len(tui._selected().steps) == 1

    def test_r_runs_from_detail(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        with patch.object(tui, '_run_workflow') as mock:
            tui._handle_detail_keys(ord('r'))
            mock.assert_called_once()

    def test_L_shows_fullscreen_logs_from_detail(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui._handle_detail_keys(ord('L'))
        assert tui.mode == MODE_LOGS_FULLSCREEN
        assert tui.logs_fullscreen is True

    def test_t_toggles_from_detail(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        assert tui._selected().enabled is True
        tui._handle_detail_keys(ord('t'))
        tui._reload()
        assert tui._selected().enabled is False

    def test_n_renames_from_detail(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui._handle_detail_keys(ord('n'))
        assert tui.mode == MODE_RENAME

    def test_e_edits_desc_from_detail(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui._handle_detail_keys(ord('e'))
        assert tui.mode == MODE_EDIT_DESC

    def test_N_edits_notes_from_detail(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui._handle_detail_keys(ord('N'))
        assert tui.mode == MODE_EDIT_NOTES

    def test_d_deletes_from_detail(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui._handle_detail_keys(ord('d'))
        assert tui.mode == MODE_CONFIRM_DELETE

    def test_c_creates_from_detail(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui._handle_detail_keys(ord('c'))
        assert tui.mode == MODE_CREATE

    def test_question_mark_help_from_detail(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui._handle_detail_keys(ord('?'))
        assert tui.mode == MODE_HELP


# ── List key tests for new features ──────────────────────────────────


class TestListKeys:

    @pytest.fixture
    def store_dir(self, tmp_path):
        sd = tmp_path / 'workflows'
        sd.mkdir()
        return str(sd)

    @pytest.fixture
    def store(self, store_dir):
        return WorkflowStore(store_dir)

    @pytest.fixture
    def tui(self, store, store_dir):
        return WorkflowTUI(store=store, store_dir=store_dir)

    @pytest.fixture
    def sample_wf(self, store):
        wf = Workflow(name='test-wf', notes='note text')
        wf.steps.append(WorkflowStep(command='echo'))
        store.save(wf)
        return wf

    def test_N_opens_notes_from_list(self, tui, sample_wf):
        tui._reload()
        tui._handle_list_keys(ord('N'))
        assert tui.mode == MODE_EDIT_NOTES
        assert tui.editor.text == 'note text'

    def test_N_no_selection_stays_normal(self, tui):
        tui._reload()
        tui._handle_list_keys(ord('N'))
        assert tui.mode == MODE_NORMAL

    def test_J_step_navigation_from_list(self, tui, sample_wf):
        tui._reload()
        tui.store.save(Workflow(name='wf2'))
        tui._reload()
        wf = tui._selected()
        wf.steps.append(WorkflowStep(command='echo 2'))
        tui.store.save(wf)
        tui._reload()
        tui.step_cursor = 0
        tui._handle_list_keys(ord('J'))
        assert tui.step_cursor == 1

    def test_K_step_navigation_from_list(self, tui, sample_wf):
        tui._reload()
        tui.step_cursor = 1
        tui._handle_list_keys(ord('K'))
        assert tui.step_cursor == 0


# ── Selected / filtered tests ────────────────────────────────────────


class TestSelectedAndFiltered:

    @pytest.fixture
    def store_dir(self, tmp_path):
        sd = tmp_path / 'workflows'
        sd.mkdir()
        return str(sd)

    @pytest.fixture
    def store(self, store_dir):
        return WorkflowStore(store_dir)

    @pytest.fixture
    def tui(self, store, store_dir):
        return WorkflowTUI(store=store, store_dir=store_dir)

    def test_selected_returns_workflow_from_filtered(self, tui, store):
        wf = Workflow(name='my-wf')
        store.save(wf)
        tui._reload()
        result = tui._selected()
        assert result is not None
        assert result.name == 'my-wf'

    def test_selected_indent_returns_level(self, tui, store):
        wf = Workflow(name='my-wf')
        store.save(wf)
        tui._reload()
        assert tui._selected_indent() == 0

    def test_selected_indent_empty(self, tui):
        tui._reload()
        assert tui._selected_indent() == 0

    def test_filtered_is_tuples(self, tui, store):
        wf = Workflow(name='my-wf')
        store.save(wf)
        tui._reload()
        assert len(tui.filtered) == 1
        assert isinstance(tui.filtered[0], tuple)
        assert len(tui.filtered[0]) == 2

    def test_do_create_positions_cursor_in_filtered(self, tui, store):
        store.save(Workflow(name='alpha'))
        store.save(Workflow(name='gamma'))
        tui._reload()
        tui._do_create('beta')
        found = False
        for i, (w, _) in enumerate(tui.filtered):
            if w.name == 'beta':
                assert tui.cursor == i
                found = True
                break
        assert found


# ── Constants and module-level tests ─────────────────────────────────


class TestConstants:

    def test_protected_fields(self):
        assert 'id' in PROTECTED_FIELDS
        assert 'modified' in PROTECTED_FIELDS

    def test_toggle_fields(self):
        assert 'enabled' in TOGGLE_FIELDS

    def test_detail_fields_order(self):
        assert DETAIL_FIELDS[0] == 'name'
        assert 'steps' in DETAIL_FIELDS
        assert 'description' in DETAIL_FIELDS

    def test_mode_constants_unique(self):
        modes = [MODE_NORMAL, MODE_CREATE, MODE_RENAME,
                 MODE_CONFIRM_DELETE, MODE_HELP, MODE_RUN_OUTPUT,
                 MODE_ADD_STEP, MODE_EDIT_DESC, MODE_LOGS,
                 MODE_LOGS_FULLSCREEN,
                 MODE_SEARCH, MODE_EDIT_NOTES, MODE_EDIT_SCHEDULE,
                 MODE_EDIT_FIELD]
        assert len(modes) == len(set(modes))

    def test_focus_constants(self):
        assert FOCUS_LIST != FOCUS_DETAIL


# ── Init with new parameters ─────────────────────────────────────────


class TestInitNewParams:

    @pytest.fixture
    def store_dir(self, tmp_path):
        sd = tmp_path / 'workflows'
        sd.mkdir()
        return str(sd)

    def test_init_with_editor(self, store_dir):
        t = WorkflowTUI(store_dir=store_dir, editor='/usr/bin/nano')
        assert t.cli_editor == '/usr/bin/nano'

    def test_init_search_editor(self, store_dir):
        t = WorkflowTUI(store_dir=store_dir)
        assert t.search_editor is not None
        assert t.search_text == ''

    def test_init_filtered_empty(self, store_dir):
        t = WorkflowTUI(store_dir=store_dir)
        assert t.filtered == []

    def test_init_focus_default(self, store_dir):
        t = WorkflowTUI(store_dir=store_dir)
        assert t.focus == FOCUS_LIST

    def test_init_edit_mode_default(self, store_dir):
        t = WorkflowTUI(store_dir=store_dir)
        assert t.edit_mode is False

    def test_init_detail_field_index(self, store_dir):
        t = WorkflowTUI(store_dir=store_dir)
        assert t.detail_field_index == 0

    def test_init_edit_field_name(self, store_dir):
        t = WorkflowTUI(store_dir=store_dir)
        assert t._edit_field_name == ''


# ── Main entry point with --editor ────────────────────────────────────


class TestMainEditor:

    @patch('curses.wrapper')
    def test_main_passes_editor_arg(self, mock_wrapper, tmp_path):
        sd = str(tmp_path / 'workflows')
        from hl.hl_workflow_tui import main as tui_main
        result = tui_main(['--store-dir', sd, '--editor', '/usr/bin/nano'])
        assert result == 0
        mock_wrapper.assert_called_once()
        tui_obj = mock_wrapper.call_args[0][0].__self__
        assert tui_obj.cli_editor == '/usr/bin/nano'


# ── Boolean SPACE/ENTER toggle tests ─────────────────────────────────


class TestBooleanToggle:

    @pytest.fixture
    def store_dir(self, tmp_path):
        sd = tmp_path / 'workflows'
        sd.mkdir()
        return str(sd)

    @pytest.fixture
    def store(self, store_dir):
        return WorkflowStore(store_dir)

    @pytest.fixture
    def tui(self, store, store_dir):
        return WorkflowTUI(store=store, store_dir=store_dir)

    @pytest.fixture
    def sample_wf(self, store):
        wf = Workflow(name='toggle-test', description='d')
        wf.steps.append(WorkflowStep(command='echo'))
        store.save(wf)
        return wf

    def test_space_toggles_enabled_field(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui.detail_field_index = 4  # 'enabled' field
        assert tui._selected().enabled is True
        tui._handle_normal(ord(' '))
        tui._reload()
        assert tui._selected().enabled is False

    def test_space_toggles_enabled_back(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui.detail_field_index = 4
        tui._handle_normal(ord(' '))
        tui._reload()
        tui.detail_field_index = 4
        tui._handle_normal(ord(' '))
        tui._reload()
        assert tui._selected().enabled is True

    def test_space_on_non_toggle_field_does_nothing(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui.detail_field_index = 0  # 'name' field
        assert tui._selected().enabled is True
        tui._handle_normal(ord(' '))
        tui._reload()
        assert tui._selected().enabled is True

    def test_space_in_list_focus_does_nothing(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_LIST
        assert tui._selected().enabled is True
        tui._handle_normal(ord(' '))
        tui._reload()
        assert tui._selected().enabled is True

    def test_enter_toggles_enabled_field(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui.detail_field_index = 4  # 'enabled' field
        assert tui._selected().enabled is True
        tui._handle_normal(10)  # ENTER
        tui._reload()
        assert tui._selected().enabled is False

    def test_enter_on_non_toggle_no_toggle(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui.detail_field_index = 0  # 'name' field
        assert tui._selected().enabled is True
        tui._handle_normal(10)  # ENTER
        tui._reload()
        assert tui._selected().enabled is True

    def test_enter_from_list_opens_detail(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_LIST
        tui._handle_normal(10)  # ENTER
        assert tui.focus == FOCUS_DETAIL
        assert tui.detail_field_index == 0

    def test_space_returns_true(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui.detail_field_index = 4
        result = tui._handle_normal(ord(' '))
        assert result is True

    def test_space_no_selection_no_crash(self, tui):
        tui.focus = FOCUS_DETAIL
        tui.detail_field_index = 4
        result = tui._handle_normal(ord(' '))
        assert result is True


# ── h/l vim motion keys tests ────────────────────────────────────────


class TestHLNavigation:

    @pytest.fixture
    def store_dir(self, tmp_path):
        sd = tmp_path / 'workflows'
        sd.mkdir()
        return str(sd)

    @pytest.fixture
    def store(self, store_dir):
        return WorkflowStore(store_dir)

    @pytest.fixture
    def tui(self, store, store_dir):
        return WorkflowTUI(store=store, store_dir=store_dir)

    @pytest.fixture
    def sample_wf(self, store):
        wf = Workflow(name='nav-test', description='d')
        wf.steps.append(WorkflowStep(command='echo'))
        store.save(wf)
        return wf

    def test_h_from_detail_goes_to_list(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui._handle_normal(ord('h'))
        assert tui.focus == FOCUS_LIST

    def test_h_from_detail_clears_edit_mode(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui.edit_mode = True
        tui._handle_normal(ord('h'))
        assert tui.focus == FOCUS_LIST
        assert tui.edit_mode is False

    def test_h_from_list_stays(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_LIST
        tui._handle_normal(ord('h'))
        assert tui.focus == FOCUS_LIST

    def test_left_arrow_from_detail_goes_to_list(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui._handle_normal(curses.KEY_LEFT)
        assert tui.focus == FOCUS_LIST

    def test_l_from_list_goes_to_detail(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_LIST
        tui._handle_normal(ord('l'))
        assert tui.focus == FOCUS_DETAIL
        assert tui.detail_field_index == 0

    def test_l_from_list_no_selection_stays(self, tui):
        tui.focus = FOCUS_LIST
        tui._handle_normal(ord('l'))
        assert tui.focus == FOCUS_LIST

    def test_l_from_detail_stays(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui._handle_normal(ord('l'))
        assert tui.focus == FOCUS_DETAIL

    def test_right_arrow_from_list_goes_to_detail(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_LIST
        tui._handle_normal(curses.KEY_RIGHT)
        assert tui.focus == FOCUS_DETAIL

    def test_h_returns_true(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        result = tui._handle_normal(ord('h'))
        assert result is True

    def test_l_returns_true(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_LIST
        result = tui._handle_normal(ord('l'))
        assert result is True


# ── Log preview panel tests ──────────────────────────────────────────


class TestLogPreview:

    @pytest.fixture
    def store_dir(self, tmp_path):
        sd = tmp_path / 'workflows'
        sd.mkdir()
        return str(sd)

    @pytest.fixture
    def log_dir(self, tmp_path):
        ld = tmp_path / 'logs' / 'workflows'
        ld.mkdir(parents=True)
        return str(ld)

    @pytest.fixture
    def store(self, store_dir):
        return WorkflowStore(store_dir)

    @pytest.fixture
    def tui(self, store, store_dir, log_dir):
        t = WorkflowTUI(store=store, store_dir=store_dir)
        t.log_dir = log_dir
        return t

    @pytest.fixture
    def sample_wf(self, store):
        wf = Workflow(name='log-preview-test', description='d')
        wf.steps.append(WorkflowStep(command='echo'))
        store.save(wf)
        return wf

    def test_refresh_with_log_file(self, tui, sample_wf, log_dir):
        tui._reload()
        slug = 'log-preview-test'
        log_path = os.path.join(log_dir, f'{slug}.log')
        with open(log_path, 'w') as f:
            f.write('--- 2026-01-15T10:30:00 ---\n')
            f.write('workflow: log-preview-test\n')
            f.write('status: OK\n')
            f.write('finished: 2026-01-15T10:30:05\n')
            f.write('  step 1: [ok] echo (0.100s)\n')
        tui._refresh_log_preview()
        assert len(tui.log_preview_lines) == 4
        assert 'status: OK' in tui.log_preview_lines[1]

    def test_refresh_takes_last_4(self, tui, sample_wf, log_dir):
        tui._reload()
        slug = 'log-preview-test'
        log_path = os.path.join(log_dir, f'{slug}.log')
        lines = [f'line {i}' for i in range(10)]
        with open(log_path, 'w') as f:
            f.write('\n'.join(lines) + '\n')
        tui._refresh_log_preview()
        assert len(tui.log_preview_lines) == 4
        assert tui.log_preview_lines[0] == 'line 6'
        assert tui.log_preview_lines[-1] == 'line 9'

    def test_refresh_fewer_than_4_lines(self, tui, sample_wf, log_dir):
        tui._reload()
        slug = 'log-preview-test'
        log_path = os.path.join(log_dir, f'{slug}.log')
        with open(log_path, 'w') as f:
            f.write('line one\nline two\n')
        tui._refresh_log_preview()
        assert len(tui.log_preview_lines) == 2

    def test_refresh_no_log_file(self, tui, sample_wf):
        tui._reload()
        tui._refresh_log_preview()
        assert tui.log_preview_lines == []

    def test_refresh_no_selection(self, tui):
        tui._refresh_log_preview()
        assert tui.log_preview_lines == []

    def test_refresh_no_log_dir(self, tui, sample_wf):
        tui._reload()
        tui.log_dir = ''
        tui._refresh_log_preview()
        assert tui.log_preview_lines == []

    def test_refresh_skips_blank_lines(self, tui, sample_wf, log_dir):
        tui._reload()
        slug = 'log-preview-test'
        log_path = os.path.join(log_dir, f'{slug}.log')
        with open(log_path, 'w') as f:
            f.write('a\n\nb\n\n\nc\n')
        tui._refresh_log_preview()
        assert len(tui.log_preview_lines) == 3
        assert tui.log_preview_lines == ['a', 'b', 'c']

    @patch('curses.color_pair', return_value=0)
    def test_draw_log_preview_renders(self, mock_cp, tui, sample_wf, log_dir):
        tui._reload()
        tui.log_preview_lines = ['line 1', 'line 2']
        stdscr = MagicMock()
        stdscr.getmaxyx.return_value = (30, 80)
        tui._draw_log_preview(stdscr, 30, 80)
        assert stdscr.method_calls

    def test_draw_log_preview_empty(self, tui, sample_wf):
        tui._reload()
        tui.log_preview_lines = []
        stdscr = MagicMock()
        tui._draw_log_preview(stdscr, 30, 80)
        # should return early, no calls for lines
        for c in stdscr.method_calls:
            if c[0] == 'addstr':
                assert 'Recent Logs' not in str(c)


# ── SHIFT+L full-screen logs viewer tests ────────────────────────────


class TestLogsFullscreen:

    @pytest.fixture
    def store_dir(self, tmp_path):
        sd = tmp_path / 'workflows'
        sd.mkdir()
        return str(sd)

    @pytest.fixture
    def store(self, store_dir):
        return WorkflowStore(store_dir)

    @pytest.fixture
    def tui(self, store, store_dir):
        return WorkflowTUI(store=store, store_dir=store_dir)

    @pytest.fixture
    def sample_wf(self, store):
        wf = Workflow(name='logs-fs-test', description='d')
        wf.steps.append(WorkflowStep(command='echo'))
        store.save(wf)
        return wf

    def test_L_opens_fullscreen_from_list(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_LIST
        tui._handle_list_keys(ord('L'))
        assert tui.mode == MODE_LOGS_FULLSCREEN
        assert tui.logs_fullscreen is True

    def test_L_opens_fullscreen_from_detail(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui._handle_detail_keys(ord('L'))
        assert tui.mode == MODE_LOGS_FULLSCREEN
        assert tui.logs_fullscreen is True

    def test_q_closes_fullscreen(self, tui, sample_wf):
        tui._reload()
        tui.mode = MODE_LOGS_FULLSCREEN
        tui.logs_fullscreen = True
        tui._handle_logs_fullscreen(ord('q'))
        assert tui.mode == MODE_NORMAL
        assert tui.logs_fullscreen is False

    def test_esc_closes_fullscreen(self, tui, sample_wf):
        tui._reload()
        tui.mode = MODE_LOGS_FULLSCREEN
        tui.logs_fullscreen = True
        tui._handle_logs_fullscreen(27)
        assert tui.mode == MODE_NORMAL
        assert tui.logs_fullscreen is False

    def test_L_toggles_off(self, tui, sample_wf):
        tui._reload()
        tui.mode = MODE_LOGS_FULLSCREEN
        tui.logs_fullscreen = True
        tui._handle_logs_fullscreen(ord('L'))
        assert tui.mode == MODE_NORMAL
        assert tui.logs_fullscreen is False

    def test_j_scrolls_down(self, tui, sample_wf):
        tui._reload()
        tui.mode = MODE_LOGS_FULLSCREEN
        tui.log_scroll = 0
        tui._handle_logs_fullscreen(ord('j'))
        assert tui.log_scroll == 1

    def test_k_scrolls_up(self, tui, sample_wf):
        tui._reload()
        tui.mode = MODE_LOGS_FULLSCREEN
        tui.log_scroll = 3
        tui._handle_logs_fullscreen(ord('k'))
        assert tui.log_scroll == 2

    def test_k_no_scroll_below_zero(self, tui, sample_wf):
        tui._reload()
        tui.mode = MODE_LOGS_FULLSCREEN
        tui.log_scroll = 0
        tui._handle_logs_fullscreen(ord('k'))
        assert tui.log_scroll == 0

    def test_typing_builds_search(self, tui, sample_wf):
        tui._reload()
        tui.mode = MODE_LOGS_FULLSCREEN
        tui._handle_logs_fullscreen(ord('a'))
        assert tui.logs_search_editor.text == 'a'
        tui._handle_logs_fullscreen(ord('b'))
        assert tui.logs_search_editor.text == 'ab'

    def test_typing_resets_scroll(self, tui, sample_wf):
        tui._reload()
        tui.mode = MODE_LOGS_FULLSCREEN
        tui.log_scroll = 5
        tui._handle_logs_fullscreen(ord('x'))
        assert tui.log_scroll == 0

    def test_backspace_removes_char(self, tui, sample_wf):
        tui._reload()
        tui.mode = MODE_LOGS_FULLSCREEN
        from hl.hl_curses_ui import LineEditor
        tui.logs_search_editor = LineEditor('abc')
        tui._handle_logs_fullscreen(127)  # backspace
        assert tui.logs_search_editor.text == 'ab'

    def test_backspace_on_empty_does_nothing(self, tui, sample_wf):
        tui._reload()
        tui.mode = MODE_LOGS_FULLSCREEN
        tui._handle_logs_fullscreen(127)
        assert tui.logs_search_editor.text == ''

    def test_backspace_resets_scroll(self, tui, sample_wf):
        tui._reload()
        tui.mode = MODE_LOGS_FULLSCREEN
        from hl.hl_curses_ui import LineEditor
        tui.logs_search_editor = LineEditor('ab')
        tui.log_scroll = 3
        tui._handle_logs_fullscreen(127)
        assert tui.log_scroll == 0

    def test_slash_resets_search(self, tui, sample_wf):
        tui._reload()
        tui.mode = MODE_LOGS_FULLSCREEN
        from hl.hl_curses_ui import LineEditor
        tui.logs_search_editor = LineEditor('old query')
        tui._handle_logs_fullscreen(ord('/'))
        assert tui.logs_search_editor.text == ''

    def test_close_resets_search_editor(self, tui, sample_wf):
        tui._reload()
        tui.mode = MODE_LOGS_FULLSCREEN
        tui.logs_fullscreen = True
        from hl.hl_curses_ui import LineEditor
        tui.logs_search_editor = LineEditor('filter')
        tui._handle_logs_fullscreen(ord('q'))
        assert tui.logs_search_editor.text == ''

    @patch('curses.color_pair', return_value=0)
    def test_draw_fullscreen_no_entries(self, mock_cp, tui, sample_wf):
        tui._reload()
        tui.log_entries = []
        stdscr = MagicMock()
        stdscr.getmaxyx.return_value = (30, 80)
        tui._draw_logs_fullscreen(stdscr, 30, 80)
        assert stdscr.method_calls

    @patch('curses.color_pair', return_value=0)
    def test_draw_fullscreen_with_entries(self, mock_cp, tui, sample_wf):
        tui._reload()
        tui.log_entries = [
            {'started': '2026-01-15T10:30:00', 'workflow': 'test',
             'success': True},
            {'started': '2026-01-15T11:00:00', 'workflow': 'test',
             'success': False},
        ]
        stdscr = MagicMock()
        stdscr.getmaxyx.return_value = (30, 80)
        tui._draw_logs_fullscreen(stdscr, 30, 80)
        assert stdscr.method_calls

    @patch('curses.color_pair', return_value=0)
    def test_draw_fullscreen_with_search_filter(self, mock_cp, tui,
                                                sample_wf):
        tui._reload()
        from hl.hl_curses_ui import LineEditor
        tui.logs_search_editor = LineEditor('fail')
        tui.log_entries = [
            {'started': '2026-01-15T10:30:00', 'workflow': 'test',
             'success': True},
            {'started': '2026-01-15T11:00:00', 'workflow': 'fail-wf',
             'success': False},
        ]
        stdscr = MagicMock()
        stdscr.getmaxyx.return_value = (30, 80)
        tui._draw_logs_fullscreen(stdscr, 30, 80)
        assert stdscr.method_calls

    def test_init_has_log_preview_lines(self, tui):
        assert tui.log_preview_lines == []

    def test_init_has_logs_fullscreen(self, tui):
        assert tui.logs_fullscreen is False

    def test_init_has_logs_search_editor(self, tui):
        assert tui.logs_search_editor.text == ''


# ── h/l vim navigation keys ──────────────────────────────────────────


class TestVimNavigation:

    @pytest.fixture
    def store_dir(self, tmp_path):
        sd = tmp_path / 'workflows'
        sd.mkdir()
        return str(sd)

    @pytest.fixture
    def store(self, store_dir):
        return WorkflowStore(store_dir)

    @pytest.fixture
    def tui(self, store, store_dir):
        return WorkflowTUI(store=store, store_dir=store_dir)

    @pytest.fixture
    def sample_wf(self, store):
        wf = Workflow(name='nav-test', description='navigation test')
        wf.steps = [WorkflowStep(command='echo nav')]
        store.save(wf)
        return wf

    def test_h_from_detail_goes_to_list(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui._handle_normal(ord('h'))
        assert tui.focus == FOCUS_LIST

    def test_h_from_detail_clears_edit_mode(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui.edit_mode = True
        tui._handle_normal(ord('h'))
        assert tui.focus == FOCUS_LIST
        assert tui.edit_mode is False

    def test_h_from_list_stays(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_LIST
        tui._handle_normal(ord('h'))
        assert tui.focus == FOCUS_LIST

    def test_l_from_list_goes_to_detail(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_LIST
        tui.cursor = 0
        tui._handle_normal(ord('l'))
        assert tui.focus == FOCUS_DETAIL
        assert tui.detail_field_index == 0

    def test_l_from_list_no_selection_stays(self, tui):
        tui._reload()
        tui.focus = FOCUS_LIST
        tui._handle_normal(ord('l'))
        assert tui.focus == FOCUS_LIST

    def test_l_from_detail_stays(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui._handle_normal(ord('l'))
        assert tui.focus == FOCUS_DETAIL

    def test_left_arrow_from_detail(self, tui, sample_wf):
        import curses
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui._handle_normal(curses.KEY_LEFT)
        assert tui.focus == FOCUS_LIST

    def test_right_arrow_from_list(self, tui, sample_wf):
        import curses
        tui._reload()
        tui.focus = FOCUS_LIST
        tui.cursor = 0
        tui._handle_normal(curses.KEY_RIGHT)
        assert tui.focus == FOCUS_DETAIL


# ── SPACE / ENTER boolean toggle ─────────────────────────────────────


class TestBooleanToggle:

    @pytest.fixture
    def store_dir(self, tmp_path):
        sd = tmp_path / 'workflows'
        sd.mkdir()
        return str(sd)

    @pytest.fixture
    def store(self, store_dir):
        return WorkflowStore(store_dir)

    @pytest.fixture
    def tui(self, store, store_dir):
        return WorkflowTUI(store=store, store_dir=store_dir)

    @pytest.fixture
    def sample_wf(self, store):
        wf = Workflow(name='toggle-test', description='toggle')
        wf.steps = [WorkflowStep(command='echo toggle')]
        store.save(wf)
        return wf

    def test_space_toggles_enabled_field(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui.detail_field_index = 4
        assert tui._selected().enabled is True
        tui._handle_normal(ord(' '))
        tui._reload()
        assert tui._selected().enabled is False

    def test_space_on_non_toggle_field_does_nothing(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui.detail_field_index = 0
        old_name = tui._selected().name
        tui._handle_normal(ord(' '))
        tui._reload()
        assert tui._selected().name == old_name

    def test_space_from_list_does_nothing(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_LIST
        assert tui._selected().enabled is True
        tui._handle_normal(ord(' '))
        tui._reload()
        assert tui._selected().enabled is True

    def test_enter_toggles_enabled_field(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui.detail_field_index = 4
        assert tui._selected().enabled is True
        tui._handle_normal(10)
        tui._reload()
        assert tui._selected().enabled is False

    def test_enter_on_non_toggle_no_edit_mode(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui.detail_field_index = 0
        tui.edit_mode = False
        tui._handle_normal(10)
        tui._reload()
        assert tui._selected().name == 'toggle-test'

    def test_enter_on_toggle_field_in_edit_mode(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui.detail_field_index = 4
        tui.edit_mode = True
        assert tui._selected().enabled is True
        tui._handle_normal(10)
        tui._reload()
        assert tui._selected().enabled is False


# ── Log preview panel (refresh + draw) ───────────────────────────────


class TestLogPreviewRefresh:

    @pytest.fixture
    def store_dir(self, tmp_path):
        sd = tmp_path / 'workflows'
        sd.mkdir()
        return str(sd)

    @pytest.fixture
    def log_dir(self, tmp_path):
        ld = tmp_path / 'logs'
        ld.mkdir()
        return str(ld)

    @pytest.fixture
    def store(self, store_dir):
        return WorkflowStore(store_dir)

    @pytest.fixture
    def tui(self, store, store_dir, log_dir):
        t = WorkflowTUI(store=store, store_dir=store_dir)
        t.log_dir = log_dir
        return t

    @pytest.fixture
    def sample_wf(self, store):
        wf = Workflow(name='log-preview', description='logs')
        wf.steps = [WorkflowStep(command='echo logs')]
        store.save(wf)
        return wf

    def test_refresh_with_log_file(self, tui, sample_wf, log_dir):
        import os
        slug = 'log-preview'
        log_path = os.path.join(log_dir, f'{slug}.log')
        with open(log_path, 'w') as f:
            f.write('--- 2026-01-01T10:00:00 ---\n')
            f.write('workflow: log-preview\n')
            f.write('status: OK\n')
            f.write('finished: 2026-01-01T10:00:05\n')
            f.write('  step 1: [ok] echo logs (0.100s)\n')
        tui._reload()
        tui._refresh_log_preview()
        assert len(tui.log_preview_lines) == 4
        assert 'workflow: log-preview' in tui.log_preview_lines[0]

    def test_refresh_with_no_log_file(self, tui, sample_wf):
        tui._reload()
        tui._refresh_log_preview()
        assert tui.log_preview_lines == []

    def test_refresh_with_no_selection(self, tui):
        tui._reload()
        tui._refresh_log_preview()
        assert tui.log_preview_lines == []

    def test_refresh_short_log(self, tui, sample_wf, log_dir):
        import os
        slug = 'log-preview'
        log_path = os.path.join(log_dir, f'{slug}.log')
        with open(log_path, 'w') as f:
            f.write('line one\nline two\n')
        tui._reload()
        tui._refresh_log_preview()
        assert len(tui.log_preview_lines) == 2

    def test_refresh_strips_blank_lines(self, tui, sample_wf, log_dir):
        import os
        slug = 'log-preview'
        log_path = os.path.join(log_dir, f'{slug}.log')
        with open(log_path, 'w') as f:
            f.write('line one\n\n\nline two\n\n')
        tui._reload()
        tui._refresh_log_preview()
        assert len(tui.log_preview_lines) == 2
        assert tui.log_preview_lines == ['line one', 'line two']

    @patch('curses.color_pair', return_value=0)
    def test_draw_log_preview_renders(self, mock_cp, tui, sample_wf, log_dir):
        import os
        slug = 'log-preview'
        log_path = os.path.join(log_dir, f'{slug}.log')
        with open(log_path, 'w') as f:
            f.write('line 1\nline 2\nline 3\n')
        tui._reload()
        tui._refresh_log_preview()

        stdscr = MagicMock()
        stdscr.getmaxyx.return_value = (30, 80)
        tui._draw_log_preview(stdscr, 30, 80)
        assert stdscr.method_calls


# ── SHIFT+L fullscreen logs ──────────────────────────────────────────


class TestFullscreenLogs:

    @pytest.fixture
    def store_dir(self, tmp_path):
        sd = tmp_path / 'workflows'
        sd.mkdir()
        return str(sd)

    @pytest.fixture
    def store(self, store_dir):
        return WorkflowStore(store_dir)

    @pytest.fixture
    def tui(self, store, store_dir):
        return WorkflowTUI(store=store, store_dir=store_dir)

    @pytest.fixture
    def sample_wf(self, store):
        wf = Workflow(name='fs-logs', description='fullscreen logs')
        wf.steps = [WorkflowStep(command='echo fs')]
        store.save(wf)
        return wf

    def test_L_from_list_opens_fullscreen(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_LIST
        tui.cursor = 0
        tui._handle_list_keys(ord('L'))
        assert tui.mode == MODE_LOGS_FULLSCREEN
        assert tui.logs_fullscreen is True

    def test_L_from_detail_opens_fullscreen(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_DETAIL
        tui._handle_detail_keys(ord('L'))
        assert tui.mode == MODE_LOGS_FULLSCREEN
        assert tui.logs_fullscreen is True

    def test_q_closes_fullscreen(self, tui, sample_wf):
        tui._reload()
        tui.mode = MODE_LOGS_FULLSCREEN
        tui.logs_fullscreen = True
        tui._handle_logs_fullscreen(ord('q'))
        assert tui.mode == MODE_NORMAL
        assert tui.logs_fullscreen is False

    def test_esc_closes_fullscreen(self, tui, sample_wf):
        tui._reload()
        tui.mode = MODE_LOGS_FULLSCREEN
        tui.logs_fullscreen = True
        tui._handle_logs_fullscreen(27)
        assert tui.mode == MODE_NORMAL
        assert tui.logs_fullscreen is False

    def test_L_toggles_off_fullscreen(self, tui, sample_wf):
        tui._reload()
        tui.mode = MODE_LOGS_FULLSCREEN
        tui.logs_fullscreen = True
        tui._handle_logs_fullscreen(ord('L'))
        assert tui.mode == MODE_NORMAL
        assert tui.logs_fullscreen is False

    def test_j_scrolls_down(self, tui, sample_wf):
        tui._reload()
        tui.mode = MODE_LOGS_FULLSCREEN
        tui.log_scroll = 0
        tui._handle_logs_fullscreen(ord('j'))
        assert tui.log_scroll == 1

    def test_k_scrolls_up(self, tui, sample_wf):
        tui._reload()
        tui.mode = MODE_LOGS_FULLSCREEN
        tui.log_scroll = 3
        tui._handle_logs_fullscreen(ord('k'))
        assert tui.log_scroll == 2

    def test_k_at_top_stays(self, tui, sample_wf):
        tui._reload()
        tui.mode = MODE_LOGS_FULLSCREEN
        tui.log_scroll = 0
        tui._handle_logs_fullscreen(ord('k'))
        assert tui.log_scroll == 0

    def test_typing_adds_to_search(self, tui, sample_wf):
        tui._reload()
        tui.mode = MODE_LOGS_FULLSCREEN
        tui._handle_logs_fullscreen(ord('a'))
        tui._handle_logs_fullscreen(ord('b'))
        assert tui.logs_search_editor.text == 'ab'

    def test_typing_resets_scroll(self, tui, sample_wf):
        tui._reload()
        tui.mode = MODE_LOGS_FULLSCREEN
        tui.log_scroll = 5
        tui._handle_logs_fullscreen(ord('x'))
        assert tui.log_scroll == 0

    def test_backspace_removes_char(self, tui, sample_wf):
        from hl.hl_workflow_tui import LineEditor
        tui._reload()
        tui.mode = MODE_LOGS_FULLSCREEN
        tui.logs_search_editor = LineEditor('abc')
        tui._handle_logs_fullscreen(127)
        assert tui.logs_search_editor.text == 'ab'

    def test_backspace_empty_search(self, tui, sample_wf):
        from hl.hl_workflow_tui import LineEditor
        tui._reload()
        tui.mode = MODE_LOGS_FULLSCREEN
        tui.logs_search_editor = LineEditor('')
        tui._handle_logs_fullscreen(127)
        assert tui.logs_search_editor.text == ''

    def test_slash_resets_search(self, tui, sample_wf):
        from hl.hl_workflow_tui import LineEditor
        tui._reload()
        tui.mode = MODE_LOGS_FULLSCREEN
        tui.logs_search_editor = LineEditor('old filter')
        tui._handle_logs_fullscreen(ord('/'))
        assert tui.logs_search_editor.text == ''

    def test_l_from_list_navigates_not_logs(self, tui, sample_wf):
        tui._reload()
        tui.focus = FOCUS_LIST
        tui.cursor = 0
        tui._handle_normal(ord('l'))
        assert tui.mode == MODE_NORMAL
        assert tui.focus == FOCUS_DETAIL


# ── Init new log-related state ───────────────────────────────────────


class TestInitLogState:

    @pytest.fixture
    def store_dir(self, tmp_path):
        sd = tmp_path / 'workflows'
        sd.mkdir()
        return str(sd)

    def test_init_log_preview_lines(self, store_dir):
        t = WorkflowTUI(store_dir=store_dir)
        assert t.log_preview_lines == []

    def test_init_logs_fullscreen(self, store_dir):
        t = WorkflowTUI(store_dir=store_dir)
        assert t.logs_fullscreen is False

    def test_init_logs_search_editor(self, store_dir):
        t = WorkflowTUI(store_dir=store_dir)
        assert t.logs_search_editor is not None
        assert t.logs_search_editor.text == ''


# ── Footer drawing ───────────────────────────────────────────────────


class TestDrawFooter:

    @pytest.fixture
    def store_dir(self, tmp_path):
        sd = tmp_path / 'workflows'
        sd.mkdir()
        return str(sd)

    @pytest.fixture
    def tui(self, store_dir):
        return WorkflowTUI(store_dir=store_dir)

    @pytest.fixture
    def stdscr(self):
        m = MagicMock()
        m.getmaxyx.return_value = (30, 100)
        return m

    @pytest.fixture(autouse=True)
    def _mock_curses(self):
        with patch('curses.color_pair', return_value=0):
            yield

    def test_footer_list_mode_has_L_key(self, tui, stdscr):
        tui.focus = FOCUS_LIST
        tui.status_message = ''
        written = []
        _cap = lambda *a, **kw: written.append(a)
        with patch('hl.hl_workflow_tui.safe_addstr', side_effect=_cap), \
             patch('hl.hl_curses_ui.safe_addstr', side_effect=_cap):
            tui._draw_footer(stdscr, 30, 100)
        all_text = ''.join(a[3] if len(a) > 3 else '' for a in written)
        assert ' L' in all_text, \
            f"Expected 'L' key in footer, got: {all_text}"

    def test_footer_detail_mode_has_L_key(self, tui, stdscr):
        tui.focus = FOCUS_DETAIL
        tui.edit_mode = False
        tui.status_message = ''
        written = []
        _cap = lambda *a, **kw: written.append(a)
        with patch('hl.hl_workflow_tui.safe_addstr', side_effect=_cap), \
             patch('hl.hl_curses_ui.safe_addstr', side_effect=_cap):
            tui._draw_footer(stdscr, 30, 100)
        all_text = ''.join(a[3] if len(a) > 3 else '' for a in written)
        assert ' L' in all_text

    def test_footer_detail_mode_has_help_key(self, tui, stdscr):
        tui.focus = FOCUS_DETAIL
        tui.edit_mode = False
        tui.status_message = ''
        written = []
        _cap = lambda *a, **kw: written.append(a)
        with patch('hl.hl_workflow_tui.safe_addstr', side_effect=_cap), \
             patch('hl.hl_curses_ui.safe_addstr', side_effect=_cap):
            tui._draw_footer(stdscr, 30, 100)
        all_text = ''.join(a[3] if len(a) > 3 else '' for a in written)
        assert '?' in all_text

    def test_footer_edit_mode_has_no_L(self, tui, stdscr):
        tui.focus = FOCUS_DETAIL
        tui.edit_mode = True
        tui.status_message = ''
        written = []
        _cap = lambda *a, **kw: written.append(a)
        with patch('hl.hl_workflow_tui.safe_addstr', side_effect=_cap), \
             patch('hl.hl_curses_ui.safe_addstr', side_effect=_cap):
            tui._draw_footer(stdscr, 30, 100)
        all_text = ''.join(a[3] if len(a) > 3 else '' for a in written)
        assert ' L' not in all_text

    def test_footer_status_message_overrides(self, tui, stdscr):
        tui.status_message = 'Something happened'
        written = []
        _cap = lambda *a, **kw: written.append(a)
        with patch('hl.hl_workflow_tui.safe_addstr', side_effect=_cap), \
             patch('hl.hl_curses_ui.safe_addstr', side_effect=_cap):
            tui._draw_footer(stdscr, 30, 100)
        texts = ''.join(a[3] if len(a) > 3 else '' for a in written)
        assert 'Something happened' in texts

    def test_footer_narrow_width_truncates(self, tui, stdscr):
        tui.focus = FOCUS_LIST
        tui.status_message = ''
        wide_written = []
        narrow_written = []
        _cap_w = lambda *a, **kw: wide_written.append(a)
        with patch('hl.hl_workflow_tui.safe_addstr', side_effect=_cap_w), \
             patch('hl.hl_curses_ui.safe_addstr', side_effect=_cap_w):
            tui._draw_footer(stdscr, 30, 100)
        _cap_n = lambda *a, **kw: narrow_written.append(a)
        stdscr.getmaxyx.return_value = (30, 20)
        with patch('hl.hl_workflow_tui.safe_addstr', side_effect=_cap_n), \
             patch('hl.hl_curses_ui.safe_addstr', side_effect=_cap_n):
            tui._draw_footer(stdscr, 30, 20)
        assert len(narrow_written) < len(wide_written)


# ── Help overlay ─────────────────────────────────────────────────────


class TestDrawHelpOverlay:

    @pytest.fixture
    def store_dir(self, tmp_path):
        sd = tmp_path / 'workflows'
        sd.mkdir()
        return str(sd)

    @pytest.fixture
    def tui(self, store_dir):
        return WorkflowTUI(store_dir=store_dir)

    @pytest.fixture
    def stdscr(self):
        m = MagicMock()
        m.getmaxyx.return_value = (40, 80)
        return m

    @pytest.fixture(autouse=True)
    def _mock_curses(self):
        with patch('curses.color_pair', return_value=0):
            yield

    def test_help_overlay_renders_without_error(self, tui, stdscr):
        with patch('hl.hl_workflow_tui.safe_addstr'), \
             patch('hl.hl_curses_ui.safe_addstr'):
            tui._draw_help_overlay(stdscr, 40, 80)

    def test_help_overlay_has_title(self, tui, stdscr):
        written = []
        def capture(*a, **kw):
            written.append(a)
        with patch('hl.hl_workflow_tui.safe_addstr', side_effect=capture), \
             patch('hl.hl_curses_ui.safe_addstr', side_effect=capture):
            tui._draw_help_overlay(stdscr, 40, 80)
        texts = ' '.join(a[3] if len(a) > 3 else '' for a in written)
        assert 'Workflow Manager' in texts

    def test_help_overlay_mentions_L(self, tui, stdscr):
        written = []
        def capture(*a, **kw):
            written.append(a)
        with patch('hl.hl_workflow_tui.safe_addstr', side_effect=capture), \
             patch('hl.hl_curses_ui.safe_addstr', side_effect=capture):
            tui._draw_help_overlay(stdscr, 40, 80)
        texts = ' '.join(a[3] if len(a) > 3 else '' for a in written)
        assert 'L' in texts

    def test_help_overlay_mentions_question_mark(self, tui, stdscr):
        written = []
        def capture(*a, **kw):
            written.append(a)
        with patch('hl.hl_workflow_tui.safe_addstr', side_effect=capture), \
             patch('hl.hl_curses_ui.safe_addstr', side_effect=capture):
            tui._draw_help_overlay(stdscr, 40, 80)
        texts = ' '.join(a[3] if len(a) > 3 else '' for a in written)
        assert '?' in texts

    def test_help_overlay_small_terminal(self, tui, stdscr):
        stdscr.getmaxyx.return_value = (10, 30)
        with patch('hl.hl_workflow_tui.safe_addstr'), \
             patch('hl.hl_curses_ui.safe_addstr'):
            tui._draw_help_overlay(stdscr, 10, 30)

    def test_question_mark_toggles_help_mode(self, tui):
        tui._handle_normal(ord('?'))
        assert tui.mode == MODE_HELP
