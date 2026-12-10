"""Tests for hl_workflow -- workflow management and execution."""
from __future__ import annotations

import json
import os
import textwrap
import time
from unittest.mock import patch

import pytest
import yaml

from hl.hl_workflow import (
    Workflow,
    WorkflowStep,
    WorkflowStore,
    WorkflowRunner,
    WorkflowError,
    RunResult,
    StepResult,
    cron_matches,
    save_run_log,
    list_run_logs,
    ON_ERROR_CHOICES,
    detect_step_type,
    find_editor,
    _sanitize_name,
    _format_workflow_list,
    _format_workflow_detail,
    _match_cron_field,
    main,
)

from datetime import datetime


# ── Fixtures ──────────────────────────────────────────────────────────


@pytest.fixture()
def store(tmp_path):
    """WorkflowStore backed by a temporary directory."""
    return WorkflowStore(store_dir=str(tmp_path / "workflows"))


@pytest.fixture()
def log_dir(tmp_path):
    """Temporary log directory."""
    d = tmp_path / "logs"
    d.mkdir()
    return str(d)


@pytest.fixture()
def sample_step():
    return WorkflowStep(
        command='hledger bal expenses',
        on_error='stop', timeout=60, description='Check balances')


@pytest.fixture()
def sample_workflow(sample_step):
    return Workflow(
        name='daily-review',
        description='Morning financial review',
        steps=[sample_step],
        tags=['daily', 'finance'],
    )


@pytest.fixture()
def multi_step_workflow():
    return Workflow(
        name='multi-step',
        description='Workflow with multiple steps',
        steps=[
            WorkflowStep(command='hledger bal expenses'),
            WorkflowStep(command='echo hello'),
            WorkflowStep(command='log done'),
        ],
    )


# ── WorkflowStep ─────────────────────────────────────────────────────


class TestWorkflowStep:
    def test_defaults(self):
        s = WorkflowStep()
        assert s.command == ''
        assert s.on_error == 'stop'
        assert s.timeout == 300
        assert s.description == ''

    def test_validate_valid(self, sample_step):
        assert sample_step.validate() == []

    def test_validate_empty_command(self):
        s = WorkflowStep(command='')
        errors = s.validate()
        assert any('command is required' in e for e in errors)

    def test_validate_bad_on_error(self):
        s = WorkflowStep(command='hledger bal', on_error='explode')
        errors = s.validate()
        assert any('Invalid on_error' in e for e in errors)

    def test_validate_negative_timeout(self):
        s = WorkflowStep(command='hledger bal', timeout=-1)
        errors = s.validate()
        assert any('Timeout must be non-negative' in e for e in errors)

    def test_display_label(self, sample_step):
        label = sample_step.display_label()
        assert 'hledger' in label
        assert 'bal' in label
        assert 'expenses' in label

    def test_display_label_empty(self):
        s = WorkflowStep(command='')
        label = s.display_label()
        assert label == '(empty)'

    def test_display_label_shell(self):
        s = WorkflowStep(command='echo hello')
        label = s.display_label()
        assert label == 'echo hello'

    def test_from_dict_full(self):
        d = {
            'command': 'echo hello world',
            'on_error': 'continue',
            'timeout': 120,
            'description': 'Say hello',
        }
        s = WorkflowStep.from_dict(d)
        assert s.command == 'echo hello world'
        assert s.on_error == 'continue'
        assert s.timeout == 120
        assert s.description == 'Say hello'

    def test_from_dict_defaults(self):
        s = WorkflowStep.from_dict({})
        assert s.command == ''
        assert s.on_error == 'stop'
        assert s.timeout == 300

    def test_from_dict_partial(self):
        s = WorkflowStep.from_dict({'command': 'hledger is'})
        assert s.command == 'hledger is'

    def test_from_dict_backward_compat_hledger(self):
        """Old-format dict with type/args is migrated to single command."""
        d = {
            'type': 'hledger',
            'command': 'bal',
            'args': 'expenses',
        }
        s = WorkflowStep.from_dict(d)
        assert s.command == 'hledger bal expenses'

    def test_from_dict_backward_compat_shell(self):
        d = {
            'type': 'shell',
            'command': 'echo',
            'args': 'hello world',
        }
        s = WorkflowStep.from_dict(d)
        assert s.command == 'echo hello world'

    def test_from_dict_backward_compat_builtin(self):
        d = {
            'type': 'builtin',
            'command': 'log',
            'args': 'done',
        }
        s = WorkflowStep.from_dict(d)
        assert s.command == 'log done'

    def test_from_dict_backward_compat_hledger_no_args(self):
        d = {
            'type': 'hledger',
            'command': 'bal',
        }
        s = WorkflowStep.from_dict(d)
        assert s.command == 'hledger bal'


# ── Workflow ──────────────────────────────────────────────────────────


class TestWorkflow:
    def test_auto_id(self):
        wf = Workflow(name='test')
        assert len(wf.id) == 12
        assert wf.id.isalnum()

    def test_auto_timestamps(self):
        wf = Workflow(name='test')
        assert wf.created != ''
        assert wf.modified != ''

    def test_explicit_id_preserved(self):
        wf = Workflow(id='abc123def456', name='test')
        assert wf.id == 'abc123def456'

    def test_touch(self):
        wf = Workflow(name='test')
        old_modified = wf.modified
        time.sleep(0.01)
        wf.touch()
        assert wf.modified >= old_modified

    def test_validate_valid(self, sample_workflow):
        assert sample_workflow.validate() == []

    def test_validate_no_name(self):
        wf = Workflow()
        errors = wf.validate()
        assert any('name is required' in e for e in errors)

    def test_validate_bad_schedule(self):
        wf = Workflow(name='test', schedule='bad cron')
        errors = wf.validate()
        assert any('5 cron fields' in e for e in errors)

    def test_validate_good_schedule(self):
        wf = Workflow(name='test', schedule='0 9 * * 1-5')
        assert wf.validate() == []

    def test_validate_step_errors_propagated(self):
        wf = Workflow(name='test', steps=[
            WorkflowStep(command='')
        ])
        errors = wf.validate()
        assert len(errors) >= 1
        assert any('Step 1' in e for e in errors)

    def test_to_dict(self, sample_workflow):
        d = sample_workflow.to_dict()
        assert d['name'] == 'daily-review'
        assert d['description'] == 'Morning financial review'
        assert len(d['steps']) == 1
        assert d['steps'][0]['command'] == 'hledger bal expenses'
        assert d['tags'] == ['daily', 'finance']
        assert d['enabled'] is True
        assert 'notes' in d

    def test_notes_field(self):
        wf = Workflow(name='test', notes='Some important notes')
        assert wf.notes == 'Some important notes'
        d = wf.to_dict()
        assert d['notes'] == 'Some important notes'
        wf2 = Workflow.from_dict(d)
        assert wf2.notes == 'Some important notes'

    def test_from_dict_roundtrip(self, sample_workflow):
        d = sample_workflow.to_dict()
        wf2 = Workflow.from_dict(d)
        assert wf2.name == sample_workflow.name
        assert wf2.id == sample_workflow.id
        assert wf2.description == sample_workflow.description
        assert len(wf2.steps) == len(sample_workflow.steps)
        assert wf2.steps[0].command == 'hledger bal expenses'
        assert wf2.tags == ['daily', 'finance']
        assert wf2.enabled == sample_workflow.enabled

    def test_from_dict_empty(self):
        wf = Workflow.from_dict({})
        assert wf.name == ''
        assert wf.steps == []
        assert wf.enabled is True

    def test_from_dict_with_steps(self):
        d = {
            'name': 'test',
            'steps': [
                {'command': 'hledger bal'},
                {'command': 'echo hello'},
            ],
        }
        wf = Workflow.from_dict(d)
        assert len(wf.steps) == 2
        assert wf.steps[0].command == 'hledger bal'
        assert wf.steps[1].command == 'echo hello'


# ── RunResult ─────────────────────────────────────────────────────────


class TestRunResult:
    def test_summary_all_ok(self):
        result = RunResult(
            workflow_name='test',
            success=True,
            step_results=[
                StepResult(step_index=0,
                           step=WorkflowStep(command='bal'), success=True),
                StepResult(step_index=1,
                           step=WorkflowStep(command='is'), success=True),
            ],
        )
        s = result.summary()
        assert 'OK' in s
        assert '2/2 passed' in s

    def test_summary_with_failure(self):
        result = RunResult(
            workflow_name='test',
            success=False,
            step_results=[
                StepResult(step_index=0,
                           step=WorkflowStep(command='bal'), success=True),
                StepResult(step_index=1,
                           step=WorkflowStep(command='bad'), success=False),
            ],
        )
        s = result.summary()
        assert 'FAILED' in s
        assert '1/2 passed' in s

    def test_summary_with_skipped(self):
        result = RunResult(
            workflow_name='test',
            success=False,
            step_results=[
                StepResult(step_index=0,
                           step=WorkflowStep(command='bad'), success=False),
                StepResult(step_index=1,
                           step=WorkflowStep(command='skip'),
                           success=False, skipped=True),
            ],
        )
        s = result.summary()
        assert '1 skipped' in s


# ── WorkflowStore ─────────────────────────────────────────────────────


class TestWorkflowStore:
    def test_creates_directory(self, tmp_path):
        d = str(tmp_path / "new_dir" / "workflows")
        store = WorkflowStore(store_dir=d)
        assert os.path.isdir(d)

    def test_list_empty(self, store):
        assert store.list_workflows() == []

    def test_save_and_list(self, store, sample_workflow):
        store.save(sample_workflow)
        workflows = store.list_workflows()
        assert len(workflows) == 1
        assert workflows[0].name == 'daily-review'

    def test_save_creates_yaml(self, store, sample_workflow):
        store.save(sample_workflow)
        slug = _sanitize_name(sample_workflow.name)
        fpath = os.path.join(store.store_dir, f'{slug}.yaml')
        assert os.path.exists(fpath)
        with open(fpath) as fh:
            data = yaml.safe_load(fh)
        assert data['name'] == 'daily-review'

    def test_save_validation_error(self, store):
        wf = Workflow(name='')
        with pytest.raises(WorkflowError, match='Validation failed'):
            store.save(wf)

    def test_get_by_name(self, store, sample_workflow):
        store.save(sample_workflow)
        found = store.get('daily-review')
        assert found is not None
        assert found.name == 'daily-review'

    def test_get_by_id(self, store, sample_workflow):
        store.save(sample_workflow)
        found = store.get(sample_workflow.id)
        assert found is not None
        assert found.id == sample_workflow.id

    def test_get_not_found(self, store):
        assert store.get('nonexistent') is None

    def test_delete_by_name(self, store, sample_workflow):
        store.save(sample_workflow)
        assert store.delete('daily-review') is True
        assert store.get('daily-review') is None

    def test_delete_by_id(self, store, sample_workflow):
        store.save(sample_workflow)
        assert store.delete(sample_workflow.id) is True
        assert store.list_workflows() == []

    def test_delete_not_found(self, store):
        assert store.delete('nonexistent') is False

    def test_rename(self, store, sample_workflow):
        store.save(sample_workflow)
        wf = store.rename('daily-review', 'morning-review')
        assert wf is not None
        assert wf.name == 'morning-review'
        assert store.get('daily-review') is None
        assert store.get('morning-review') is not None

    def test_rename_not_found(self, store):
        assert store.rename('nonexistent', 'new-name') is None

    def test_rename_conflict(self, store):
        wf1 = Workflow(name='first')
        wf2 = Workflow(name='second')
        store.save(wf1)
        store.save(wf2)
        with pytest.raises(WorkflowError, match='already exists'):
            store.rename('first', 'second')

    def test_multiple_workflows(self, store):
        for i in range(5):
            wf = Workflow(name=f'workflow-{i}',
                          steps=[WorkflowStep(command='hledger bal')])
            store.save(wf)
        assert len(store.list_workflows()) == 5

    def test_import_json(self, store, tmp_path, sample_workflow):
        export_path = str(tmp_path / "export.json")
        data = sample_workflow.to_dict()
        with open(export_path, 'w') as fh:
            json.dump(data, fh)
        imported = store.import_workflow(export_path)
        assert imported.name == 'daily-review'
        assert imported.id != sample_workflow.id  # new ID assigned
        assert store.get(imported.id) is not None

    def test_import_yaml(self, store, tmp_path, sample_workflow):
        export_path = str(tmp_path / "export.yaml")
        data = sample_workflow.to_dict()
        with open(export_path, 'w') as fh:
            yaml.dump(data, fh)
        imported = store.import_workflow(export_path)
        assert imported.name == 'daily-review'
        assert imported.id != sample_workflow.id

    def test_export_yaml(self, store, tmp_path, sample_workflow):
        store.save(sample_workflow)
        export_path = str(tmp_path / "out.yaml")
        store.export_workflow('daily-review', export_path)
        with open(export_path) as fh:
            data = yaml.safe_load(fh)
        assert data['name'] == 'daily-review'
        assert len(data['steps']) == 1

    def test_export_json(self, store, tmp_path, sample_workflow):
        store.save(sample_workflow)
        export_path = str(tmp_path / "out.json")
        store.export_workflow('daily-review', export_path, fmt='json')
        with open(export_path) as fh:
            data = json.load(fh)
        assert data['name'] == 'daily-review'
        assert len(data['steps']) == 1

    def test_export_not_found(self, store, tmp_path):
        with pytest.raises(WorkflowError, match='not found'):
            store.export_workflow('nonexistent', str(tmp_path / "x.yaml"))

    def test_corrupt_file_skipped(self, store, tmp_path):
        store_dir = store.store_dir
        bad_file = os.path.join(store_dir, 'corrupt.yaml')
        with open(bad_file, 'w') as fh:
            fh.write('{{{{not valid yaml:::')
        wf = Workflow(name='good')
        store.save(wf)
        workflows = store.list_workflows()
        assert len(workflows) == 1
        assert workflows[0].name == 'good'


# ── Cron matching ─────────────────────────────────────────────────────


class TestCronField:
    def test_wildcard(self):
        assert _match_cron_field('*', 5, 0, 59) is True

    def test_exact_match(self):
        assert _match_cron_field('5', 5, 0, 59) is True
        assert _match_cron_field('5', 6, 0, 59) is False

    def test_range(self):
        assert _match_cron_field('1-5', 3, 0, 59) is True
        assert _match_cron_field('1-5', 6, 0, 59) is False
        assert _match_cron_field('1-5', 1, 0, 59) is True
        assert _match_cron_field('1-5', 5, 0, 59) is True

    def test_step(self):
        assert _match_cron_field('*/15', 0, 0, 59) is True
        assert _match_cron_field('*/15', 15, 0, 59) is True
        assert _match_cron_field('*/15', 30, 0, 59) is True
        assert _match_cron_field('*/15', 7, 0, 59) is False

    def test_list(self):
        assert _match_cron_field('1,5,10', 5, 0, 59) is True
        assert _match_cron_field('1,5,10', 3, 0, 59) is False

    def test_step_with_base(self):
        assert _match_cron_field('5/10', 5, 0, 59) is True
        assert _match_cron_field('5/10', 15, 0, 59) is True
        assert _match_cron_field('5/10', 25, 0, 59) is True
        assert _match_cron_field('5/10', 6, 0, 59) is False


class TestCronMatches:
    def test_every_minute(self):
        dt = datetime(2026, 3, 15, 9, 30)
        assert cron_matches('* * * * *', dt) is True

    def test_specific_time(self):
        dt = datetime(2026, 3, 15, 9, 30)
        assert cron_matches('30 9 * * *', dt) is True
        assert cron_matches('0 9 * * *', dt) is False

    def test_weekday(self):
        # 2026-03-15 is a Sunday (dow=0)
        dt = datetime(2026, 3, 15, 9, 0)
        assert cron_matches('0 9 * * 0', dt) is True
        assert cron_matches('0 9 * * 1', dt) is False

    def test_day_of_month(self):
        dt = datetime(2026, 3, 15, 9, 0)
        assert cron_matches('0 9 15 * *', dt) is True
        assert cron_matches('0 9 1 * *', dt) is False

    def test_month(self):
        dt = datetime(2026, 3, 15, 9, 0)
        assert cron_matches('0 9 15 3 *', dt) is True
        assert cron_matches('0 9 15 6 *', dt) is False

    def test_empty_expression(self):
        assert cron_matches('', datetime.now()) is False
        assert cron_matches('  ', datetime.now()) is False

    def test_invalid_fields(self):
        assert cron_matches('bad cron expr here now', datetime.now()) is False

    def test_wrong_field_count(self):
        assert cron_matches('* * *', datetime.now()) is False
        assert cron_matches('* * * * * *', datetime.now()) is False

    def test_weekday_range(self):
        # Monday through Friday
        dt_mon = datetime(2026, 3, 16, 9, 0)  # Monday
        dt_sat = datetime(2026, 3, 21, 9, 0)  # Saturday
        assert cron_matches('0 9 * * 1-5', dt_mon) is True
        assert cron_matches('0 9 * * 1-5', dt_sat) is False

    def test_none_dt_uses_now(self):
        # Just verify it doesn't crash with None
        result = cron_matches('* * * * *')
        assert result is True


# ── detect_step_type ──────────────────────────────────────────────────


class TestDetectStepType:
    def test_hledger_command(self):
        assert detect_step_type('hledger bal expenses') == 'hledger'
        assert detect_step_type('hledger is') == 'hledger'
        assert detect_step_type('hledger') == 'hledger'

    def test_ai_command(self):
        assert detect_step_type('/help') == 'ai_command'
        assert detect_step_type('/session') == 'ai_command'
        assert detect_step_type('/quit') == 'ai_command'

    def test_builtin(self):
        assert detect_step_type('log hello') == 'builtin'
        assert detect_step_type('wait 5') == 'builtin'
        assert detect_step_type('notify done') == 'builtin'
        assert detect_step_type('checkpoint') == 'builtin'

    def test_shell_fallback(self):
        assert detect_step_type('echo hello') == 'shell'
        assert detect_step_type('ls -la') == 'shell'

    def test_empty_command(self):
        assert detect_step_type('') == 'shell'
        assert detect_step_type('   ') == 'shell'

    def test_workflow_with_store(self, store):
        wf = Workflow(name='sub-task',
                      steps=[WorkflowStep(command='echo hi')])
        store.save(wf)
        assert detect_step_type('sub-task', store=store) == 'workflow'

    def test_workflow_without_store(self):
        assert detect_step_type('sub-task') == 'shell'

    def test_unknown_slash_not_ai(self):
        assert detect_step_type('/nonexistent') == 'shell'


# ── find_editor ───────────────────────────────────────────────────────


class TestFindEditor:
    def test_cli_editor_takes_priority(self):
        editor = find_editor(cli_editor='nano')
        assert editor is not None

    @patch.dict(os.environ, {'EDITOR': ''})
    @patch('shutil.which', return_value=None)
    def test_fallback_to_vi(self, mock_which):
        assert find_editor() == 'vi'

    @patch.dict(os.environ, {'EDITOR': 'custom-editor'})
    @patch('shutil.which', side_effect=lambda x: x if x == 'custom-editor' else None)
    def test_env_editor(self, mock_which):
        assert find_editor() == 'custom-editor'


# ── _sanitize_name ────────────────────────────────────────────────────


class TestSanitizeName:
    def test_simple(self):
        assert _sanitize_name('daily-review') == 'daily-review'

    def test_spaces(self):
        assert _sanitize_name('my workflow') == 'my_workflow'

    def test_special_chars(self):
        assert _sanitize_name('a/b@c!d') == 'a_b_c_d'

    def test_empty(self):
        assert _sanitize_name('') == 'unnamed'

    def test_consecutive_underscores(self):
        assert _sanitize_name('a   b') == 'a_b'

    def test_uppercase(self):
        assert _sanitize_name('MyWorkflow') == 'myworkflow'


# ── WorkflowRunner ────────────────────────────────────────────────────


class TestWorkflowRunner:
    def test_empty_workflow(self):
        wf = Workflow(name='empty')
        runner = WorkflowRunner(wf)
        result = runner.run()
        assert result.success is True
        assert result.step_results == []

    def test_dry_run(self, multi_step_workflow):
        runner = WorkflowRunner(multi_step_workflow, dry_run=True)
        result = runner.run()
        assert all(sr.skipped for sr in result.step_results)
        assert all('[dry-run]' in sr.output for sr in result.step_results)

    def test_builtin_log(self):
        wf = Workflow(name='log-test', steps=[
            WorkflowStep(command='log hello'),
        ])
        output = []
        runner = WorkflowRunner(wf, output_callback=output.append)
        result = runner.run()
        assert result.success is True
        assert result.step_results[0].success is True
        assert 'hello' in result.step_results[0].output

    def test_builtin_wait(self):
        wf = Workflow(name='wait-test', steps=[
            WorkflowStep(command='wait 0'),
        ])
        runner = WorkflowRunner(wf)
        result = runner.run()
        assert result.success is True
        assert result.step_results[0].success is True

    def test_builtin_notify(self):
        wf = Workflow(name='notify-test', steps=[
            WorkflowStep(command='notify Workflow done'),
        ])
        runner = WorkflowRunner(wf)
        result = runner.run()
        assert result.success is True
        assert 'Workflow done' in result.step_results[0].output

    def test_builtin_checkpoint(self):
        wf = Workflow(name='cp-test', steps=[
            WorkflowStep(command='checkpoint'),
        ])
        runner = WorkflowRunner(wf)
        result = runner.run()
        assert result.success is True

    def test_builtin_unknown_action(self):
        wf = Workflow(name='bad-builtin', steps=[
            WorkflowStep(command='explode'),
        ])
        runner = WorkflowRunner(wf)
        result = runner.run()
        # 'explode' is not a builtin, so it falls through to shell
        # which will fail (no such command)
        assert result.success is False

    def test_shell_echo(self):
        wf = Workflow(name='echo-test', steps=[
            WorkflowStep(command='echo hello world'),
        ])
        runner = WorkflowRunner(wf)
        result = runner.run()
        assert result.success is True
        assert 'hello world' in result.step_results[0].output

    def test_shell_failure(self):
        wf = Workflow(name='fail-test', steps=[
            WorkflowStep(command='false'),
        ])
        runner = WorkflowRunner(wf)
        result = runner.run()
        assert result.success is False

    def test_on_error_stop(self):
        wf = Workflow(name='stop-test', steps=[
            WorkflowStep(command='false', on_error='stop'),
            WorkflowStep(command='echo should not run'),
        ])
        runner = WorkflowRunner(wf)
        result = runner.run()
        assert result.success is False
        assert result.step_results[1].skipped is True

    def test_on_error_continue(self):
        wf = Workflow(name='continue-test', steps=[
            WorkflowStep(command='false', on_error='continue'),
            WorkflowStep(command='echo continued'),
        ])
        runner = WorkflowRunner(wf)
        result = runner.run()
        assert result.step_results[0].success is False
        assert result.step_results[1].success is True
        assert 'continued' in result.step_results[1].output

    def test_on_error_retry(self):
        wf = Workflow(name='retry-test', steps=[
            WorkflowStep(command='false', on_error='retry'),
        ])
        runner = WorkflowRunner(wf)
        result = runner.run()
        assert result.success is False  # still fails after retry

    def test_cancel(self):
        wf = Workflow(name='cancel-test', steps=[
            WorkflowStep(command='log first'),
            WorkflowStep(command='log second'),
        ])
        runner = WorkflowRunner(wf)
        runner.cancel()
        result = runner.run()
        assert all(sr.skipped for sr in result.step_results)

    def test_output_callback(self):
        wf = Workflow(name='callback-test', steps=[
            WorkflowStep(command='log test msg'),
        ])
        messages = []
        runner = WorkflowRunner(wf, output_callback=messages.append)
        runner.run()
        assert any('callback-test' in m for m in messages)

    def test_ai_command_placeholder(self):
        wf = Workflow(name='ai-test', steps=[
            WorkflowStep(command='/help'),
        ])
        runner = WorkflowRunner(wf)
        result = runner.run()
        assert result.success is True
        assert '/help' in result.step_results[0].output

    def test_hledger_step(self):
        wf = Workflow(name='hl-test', steps=[
            WorkflowStep(command='hledger --version'),
        ])
        runner = WorkflowRunner(wf)
        result = runner.run()
        # hledger may or may not be installed; just check it ran
        assert len(result.step_results) == 1
        assert result.step_results[0].duration >= 0

    def test_summary_in_output(self, multi_step_workflow):
        messages = []
        runner = WorkflowRunner(multi_step_workflow,
                                output_callback=messages.append)
        runner.run()
        assert any('===' in m for m in messages)


# ── Nested workflow ───────────────────────────────────────────────────


class TestNestedWorkflow:
    def test_nested_workflow_execution(self, store):
        sub_wf = Workflow(name='sub-task', steps=[
            WorkflowStep(command='log nested-hello'),
        ])
        store.save(sub_wf)
        parent_wf = Workflow(name='parent', steps=[
            WorkflowStep(command='sub-task'),
        ])
        runner = WorkflowRunner(parent_wf, store=store)
        result = runner.run()
        assert result.success is True

    def test_cycle_detection(self, store):
        wf = Workflow(name='self-ref', steps=[
            WorkflowStep(command='self-ref'),
        ])
        store.save(wf)
        runner = WorkflowRunner(wf, store=store)
        result = runner.run()
        assert result.success is False

    def test_nested_without_store(self):
        wf = Workflow(name='parent', steps=[
            WorkflowStep(command='nonexistent-workflow'),
        ])
        runner = WorkflowRunner(wf)
        result = runner.run()
        # Without store, 'nonexistent-workflow' is shell, which fails
        assert result.success is False


# ── Run logging ───────────────────────────────────────────────────────


class TestRunLogging:
    def test_save_run_log(self, log_dir):
        result = RunResult(
            workflow_name='test-wf',
            started='2026-03-15T09:00:00',
            finished='2026-03-15T09:01:00',
            success=True,
            step_results=[
                StepResult(step_index=0,
                           step=WorkflowStep(command='hledger bal'),
                           success=True, output='$100', duration=1.5),
            ],
        )
        path = save_run_log(result, log_dir=log_dir)
        assert os.path.exists(path)
        assert path.endswith('.log')
        with open(path) as fh:
            content = fh.read()
        assert 'test-wf' in content
        assert 'OK' in content

    def test_list_run_logs_empty(self, log_dir):
        logs = list_run_logs(log_dir=log_dir)
        assert logs == []

    def test_list_run_logs(self, log_dir):
        for i in range(3):
            result = RunResult(
                workflow_name='test-wf',
                started=f'2026-03-15T09:0{i}:00',
                finished=f'2026-03-15T09:0{i}:30',
                success=True,
            )
            save_run_log(result, log_dir=log_dir)
        logs = list_run_logs(log_dir=log_dir)
        assert len(logs) == 3

    def test_list_run_logs_filter_by_name(self, log_dir):
        r1 = RunResult(workflow_name='wf-a', success=True)
        r2 = RunResult(workflow_name='wf-b', success=True)
        save_run_log(r1, log_dir=log_dir)
        save_run_log(r2, log_dir=log_dir)
        logs = list_run_logs(workflow_name='wf-a', log_dir=log_dir)
        assert len(logs) == 1
        assert logs[0]['workflow'] == 'wf-a'

    def test_list_run_logs_limit(self, log_dir):
        for i in range(10):
            result = RunResult(workflow_name='test', success=True)
            save_run_log(result, log_dir=log_dir)
            time.sleep(0.01)
        logs = list_run_logs(log_dir=log_dir, limit=3)
        assert len(logs) == 3

    def test_list_nonexistent_dir(self, tmp_path):
        logs = list_run_logs(log_dir=str(tmp_path / "nope"))
        assert logs == []


# ── CLI formatting ────────────────────────────────────────────────────


class TestCLIFormatting:
    def test_format_workflow_list_empty(self):
        assert 'No workflows' in _format_workflow_list([])

    def test_format_workflow_list(self):
        wf = Workflow(name='test',
                      steps=[WorkflowStep(command='hledger bal')],
                      schedule='0 9 * * *')
        output = _format_workflow_list([wf])
        assert 'test' in output
        assert '1' in output  # step count
        assert '0 9 * * *' in output

    def test_format_workflow_detail(self, sample_workflow):
        output = _format_workflow_detail(sample_workflow)
        assert 'daily-review' in output
        assert 'Morning financial review' in output
        assert 'Check balances' in output
        assert 'daily' in output

    def test_format_workflow_detail_notes(self):
        wf = Workflow(name='test', notes='Important note')
        output = _format_workflow_detail(wf)
        assert 'Important note' in output

    def test_format_workflow_detail_no_steps(self):
        wf = Workflow(name='empty')
        output = _format_workflow_detail(wf)
        assert '(none)' in output

    def test_format_detail_on_error(self):
        wf = Workflow(name='test', steps=[
            WorkflowStep(command='hledger bal', on_error='continue'),
        ])
        output = _format_workflow_detail(wf)
        assert 'on_error=continue' in output


# ── CLI main() ────────────────────────────────────────────────────────


class TestCLIMain:
    @patch('curses.wrapper')
    def test_no_args_launches_tui(self, mock_wrapper, capsys):
        rc = main([])
        assert rc == 0
        mock_wrapper.assert_called_once()

    def test_list_empty(self, capsys, tmp_path):
        rc = main(['list', '--store-dir', str(tmp_path / 'empty')])
        assert rc == 0
        out = capsys.readouterr().out
        assert 'No workflows' in out

    def test_create_and_list(self, capsys, tmp_path):
        store_dir = str(tmp_path / 'store')
        rc = main(['create', 'my-wf', '--store-dir', store_dir])
        assert rc == 0
        out = capsys.readouterr().out
        assert 'Created' in out

        rc = main(['list', '--store-dir', store_dir])
        assert rc == 0
        out = capsys.readouterr().out
        assert 'my-wf' in out

    def test_create_duplicate(self, capsys, tmp_path):
        store_dir = str(tmp_path / 'store')
        main(['create', 'dup', '--store-dir', store_dir])
        rc = main(['create', 'dup', '--store-dir', store_dir])
        assert rc == 1

    def test_show(self, capsys, tmp_path):
        store_dir = str(tmp_path / 'store')
        main(['create', 'test-wf', '--store-dir', store_dir])
        capsys.readouterr()  # clear
        rc = main(['show', 'test-wf', '--store-dir', store_dir])
        assert rc == 0
        out = capsys.readouterr().out
        assert 'test-wf' in out

    def test_show_not_found(self, capsys, tmp_path):
        rc = main(['show', 'nope', '--store-dir', str(tmp_path / 'e')])
        assert rc == 1

    def test_delete_noninteractive_needs_yes(self, tmp_path, monkeypatch):
        store_dir = str(tmp_path / 'store')
        main(['create', 'del-me', '--store-dir', store_dir])
        monkeypatch.setattr('sys.stdin', open(os.devnull))
        rc = main(['delete', 'del-me', '--store-dir', store_dir])
        assert rc == 1

    def test_delete_with_yes(self, capsys, tmp_path):
        store_dir = str(tmp_path / 'store')
        main(['create', 'del-me', '--store-dir', store_dir])
        rc = main(['delete', 'del-me', '--yes', '--store-dir', store_dir])
        assert rc == 0
        out = capsys.readouterr().out
        assert 'Deleted' in out

    def test_delete_not_found(self, capsys, tmp_path):
        store_dir = str(tmp_path / 'store')
        rc = main(['delete', 'nope', '--yes', '--store-dir', store_dir])
        assert rc == 1

    def test_rename(self, capsys, tmp_path):
        store_dir = str(tmp_path / 'store')
        main(['create', 'old-name', '--store-dir', store_dir])
        rc = main(['rename', 'old-name', 'new-name',
                    '--store-dir', store_dir])
        assert rc == 0
        out = capsys.readouterr().out
        assert 'new-name' in out

    def test_rename_not_found(self, capsys, tmp_path):
        store_dir = str(tmp_path / 'store')
        rc = main(['rename', 'nope', 'x', '--store-dir', store_dir])
        assert rc == 1

    def test_add_step(self, capsys, tmp_path):
        store_dir = str(tmp_path / 'store')
        main(['create', 'step-wf', '--store-dir', store_dir])
        rc = main(['add-step', 'step-wf', 'hledger', 'bal',
                    '--store-dir', store_dir])
        assert rc == 0
        out = capsys.readouterr().out
        assert 'Added step' in out

    def test_add_step_not_found(self, capsys, tmp_path):
        rc = main(['add-step', 'nope', 'hledger', 'bal',
                    '--store-dir', str(tmp_path / 'e')])
        assert rc == 1

    def test_add_step_with_position(self, capsys, tmp_path):
        store_dir = str(tmp_path / 'store')
        main(['create', 'pos-wf', '--store-dir', store_dir])
        main(['add-step', 'pos-wf', 'echo', 'first',
              '--store-dir', store_dir])
        main(['add-step', 'pos-wf', 'echo', 'inserted', '-p', '1',
              '--store-dir', store_dir])
        capsys.readouterr()
        main(['show', 'pos-wf', '--store-dir', store_dir])
        out = capsys.readouterr().out
        # 'inserted' should appear before 'first'
        pos_ins = out.find('inserted')
        pos_first = out.find('first')
        assert pos_ins < pos_first

    def test_remove_step(self, capsys, tmp_path):
        store_dir = str(tmp_path / 'store')
        main(['create', 'rm-wf', '--store-dir', store_dir])
        main(['add-step', 'rm-wf', 'hledger', 'bal',
              '--store-dir', store_dir])
        rc = main(['remove-step', 'rm-wf', '1', '--store-dir', store_dir])
        assert rc == 0
        out = capsys.readouterr().out
        assert 'Removed' in out

    def test_remove_step_invalid_pos(self, capsys, tmp_path):
        store_dir = str(tmp_path / 'store')
        main(['create', 'rm-wf2', '--store-dir', store_dir])
        rc = main(['remove-step', 'rm-wf2', '5', '--store-dir', store_dir])
        assert rc == 1

    def test_schedule(self, capsys, tmp_path):
        store_dir = str(tmp_path / 'store')
        main(['create', 'sched-wf', '--store-dir', store_dir])
        rc = main(['schedule', 'sched-wf', '0 9 * * 1-5',
                    '--store-dir', store_dir])
        assert rc == 0
        out = capsys.readouterr().out
        assert '0 9 * * 1-5' in out

    def test_schedule_clear(self, capsys, tmp_path):
        store_dir = str(tmp_path / 'store')
        main(['create', 'sched-wf2', '--store-dir', store_dir])
        main(['schedule', 'sched-wf2', '0 9 * * *',
              '--store-dir', store_dir])
        rc = main(['schedule', 'sched-wf2', '--store-dir', store_dir])
        assert rc == 0
        out = capsys.readouterr().out
        assert 'cleared' in out.lower()

    def test_enable_disable(self, capsys, tmp_path):
        store_dir = str(tmp_path / 'store')
        main(['create', 'tog-wf', '--store-dir', store_dir])
        rc = main(['disable', 'tog-wf', '--store-dir', store_dir])
        assert rc == 0
        assert 'Disabled' in capsys.readouterr().out
        rc = main(['enable', 'tog-wf', '--store-dir', store_dir])
        assert rc == 0
        assert 'Enabled' in capsys.readouterr().out

    def test_import_export_roundtrip(self, capsys, tmp_path):
        store_dir = str(tmp_path / 'store')
        main(['create', 'export-wf', '--store-dir', store_dir])
        main(['add-step', 'export-wf', 'hledger', 'bal',
              '--store-dir', store_dir])

        export_path = str(tmp_path / 'export.yaml')
        rc = main(['export', 'export-wf', '-o', export_path,
                    '--store-dir', store_dir])
        assert rc == 0
        assert os.path.exists(export_path)

        store_dir2 = str(tmp_path / 'store2')
        rc = main(['import', export_path, '--store-dir', store_dir2])
        assert rc == 0
        out = capsys.readouterr().out
        assert 'Imported' in out

    def test_run_dry_run(self, capsys, tmp_path):
        store_dir = str(tmp_path / 'store')
        main(['create', 'run-wf', '--store-dir', store_dir])
        main(['add-step', 'run-wf', 'log', 'test', 'msg',
              '--store-dir', store_dir])
        rc = main(['run', 'run-wf', '--dry-run', '--store-dir', store_dir])
        assert rc == 0

    def test_run_not_found(self, capsys, tmp_path):
        rc = main(['run', 'nope', '--store-dir', str(tmp_path / 'e')])
        assert rc == 1

    def test_logs_empty(self, capsys, tmp_path):
        rc = main(['logs', '--store-dir', str(tmp_path / 'e')])
        assert rc == 0
        assert 'No run logs' in capsys.readouterr().out

    def test_status(self, capsys, tmp_path):
        store_dir = str(tmp_path / 'store')
        main(['create', 'stat-wf', '--store-dir', store_dir])
        capsys.readouterr()
        rc = main(['status', '--store-dir', store_dir])
        assert rc == 0
        out = capsys.readouterr().out
        assert 'stat-wf' in out

    def test_status_filtered(self, capsys, tmp_path):
        store_dir = str(tmp_path / 'store')
        main(['create', 'a-wf', '--store-dir', store_dir])
        main(['create', 'b-wf', '--store-dir', store_dir])
        capsys.readouterr()
        rc = main(['status', 'a-wf', '--store-dir', store_dir])
        assert rc == 0
        out = capsys.readouterr().out
        assert 'a-wf' in out
        assert 'b-wf' not in out

    def test_verbose_flag(self, capsys, tmp_path):
        store_dir = str(tmp_path / 'store')
        rc = main(['-v', 'list', '--store-dir', store_dir])
        assert rc == 0

    def test_version(self, capsys):
        with pytest.raises(SystemExit) as exc_info:
            main(['--version'])
        assert exc_info.value.code == 0


# ── Constants ─────────────────────────────────────────────────────────


class TestConstants:
    def test_on_error_choices(self):
        assert 'stop' in ON_ERROR_CHOICES
        assert 'continue' in ON_ERROR_CHOICES
        assert 'retry' in ON_ERROR_CHOICES
