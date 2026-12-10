"""hl_workflow -- manage and run automated workflows.

Create, edit, schedule, and run ordered lists of tasks including AI
commands, hledger operations, and shell commands.

    hl workflow list             # list all workflows
    hl workflow show <name>      # show workflow details
    hl workflow create <name>    # create a new workflow
    hl workflow run <name>       # execute a workflow
    hl workflow export <name>    # export to YAML

Usage as library::

    from hl.hl_workflow import WorkflowStore, WorkflowRunner
    store = WorkflowStore()
    wf = store.get('daily-review')
    runner = WorkflowRunner(wf)
    result = runner.run()
"""
from __future__ import annotations

import argparse
import copy
import json
import logging
import os
import re
import subprocess
import sys
import textwrap
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable

import shutil

import yaml

__all__ = [
    'Workflow',
    'WorkflowStep',
    'WorkflowStore',
    'WorkflowRunner',
    'RunResult',
    'StepResult',
    'WorkflowError',
    'ON_ERROR_CHOICES',
    'detect_step_type',
    'find_editor',
    'main',
]

logger = logging.getLogger(__name__)

VERSION = '1.0.0'

# ── Constants ─────────────────────────────────────────────────────────

ON_ERROR_CHOICES = ('stop', 'continue', 'retry')

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

DEFAULT_STORE_DIR = str(_PROJECT_ROOT / 'etc' / 'workflows')

DEFAULT_LOG_DIR = str(_PROJECT_ROOT / 'logs' / 'workflows')

AI_COMMANDS = [
    '/help', '/session', '/mcp', '/export', '/model', '/set',
    '/workflow', '/clear', '/think', '/verbose', '/ping',
    '/settings', '/quit',
]

BUILTIN_ACTIONS = ['notify', 'log', 'wait', 'checkpoint']


# ── Exceptions ────────────────────────────────────────────────────────

class WorkflowError(Exception):
    pass


# ── Utility functions ─────────────────────────────────────────────────

def detect_step_type(command: str, store: WorkflowStore | None = None) -> str:
    """Interpret command string to determine step type.

    Returns one of: 'hledger', 'ai_command', 'workflow', 'builtin', 'shell'.
    """
    cmd = command.strip()
    if not cmd:
        return 'shell'

    first_word = cmd.split()[0]

    if first_word == 'hledger' or cmd.startswith('hledger '):
        return 'hledger'

    if cmd.startswith('/') and first_word in AI_COMMANDS:
        return 'ai_command'

    if first_word in BUILTIN_ACTIONS:
        return 'builtin'

    if store is not None:
        wf = store.get(cmd)
        if wf is not None:
            return 'workflow'

    return 'shell'


def find_editor(cli_editor: str | None = None) -> str:
    """Find the best available editor.

    Priority: cli_editor arg > $EDITOR env > vim > vi.
    Returns the path to the editor, or 'vi' as final fallback.
    """
    if cli_editor:
        found = shutil.which(cli_editor)
        if found:
            return found
        return cli_editor

    env_editor = os.environ.get('EDITOR', '')
    if env_editor:
        found = shutil.which(env_editor)
        if found:
            return found

    for candidate in ('vim', 'vi'):
        found = shutil.which(candidate)
        if found:
            return found

    return 'vi'


def _sanitize_name(name: str) -> str:
    """Convert workflow name to safe filename slug."""
    slug = re.sub(r'[^a-zA-Z0-9_-]', '_', name.strip().lower())
    slug = re.sub(r'_+', '_', slug).strip('_')
    return slug or 'unnamed'


# ── Data model ────────────────────────────────────────────────────────

@dataclass
class WorkflowStep:
    command: str = ''
    on_error: str = 'stop'
    timeout: int = 300
    description: str = ''

    def validate(self) -> list[str]:
        errors = []
        if not self.command:
            errors.append('Step command is required')
        if self.on_error not in ON_ERROR_CHOICES:
            errors.append(f'Invalid on_error: {self.on_error!r}')
        if self.timeout < 0:
            errors.append(f'Timeout must be non-negative: {self.timeout}')
        return errors

    def display_label(self) -> str:
        return self.command or '(empty)'

    @classmethod
    def from_dict(cls, d: dict) -> WorkflowStep:
        command = d.get('command', '')
        if 'type' in d and 'args' in d:
            old_type = d.get('type', '')
            old_args = d.get('args', '')
            if old_type == 'hledger':
                parts = ['hledger']
                if command:
                    parts.append(command)
                if old_args:
                    parts.append(old_args)
                command = ' '.join(parts)
            elif old_type in ('shell', 'builtin', 'ai_command'):
                parts = [command] if command else []
                if old_args:
                    parts.append(old_args)
                command = ' '.join(parts)
        elif 'type' in d and d.get('type') == 'hledger' and command:
            if not command.startswith('hledger'):
                command = f'hledger {command}'

        return cls(
            command=command,
            on_error=d.get('on_error', 'stop'),
            timeout=d.get('timeout', 300),
            description=d.get('description', ''),
        )


@dataclass
class Workflow:
    id: str = ''
    name: str = ''
    description: str = ''
    notes: str = ''
    steps: list[WorkflowStep] = field(default_factory=list)
    schedule: str = ''
    enabled: bool = True
    created: str = ''
    modified: str = ''
    tags: list[str] = field(default_factory=list)

    def __post_init__(self):
        if not self.id:
            self.id = uuid.uuid4().hex[:12]
        now = datetime.now().isoformat(timespec='seconds')
        if not self.created:
            self.created = now
        if not self.modified:
            self.modified = now

    def touch(self):
        self.modified = datetime.now().isoformat(timespec='seconds')

    def validate(self) -> list[str]:
        errors = []
        if not self.name:
            errors.append('Workflow name is required')
        for i, step in enumerate(self.steps):
            for err in step.validate():
                errors.append(f'Step {i + 1}: {err}')
        if self.schedule:
            parts = self.schedule.split()
            if len(parts) != 5:
                errors.append(
                    f'Schedule must have 5 cron fields, got {len(parts)}')
        return errors

    def to_dict(self) -> dict:
        d = {
            'id': self.id,
            'name': self.name,
            'description': self.description,
            'notes': self.notes,
            'steps': [asdict(s) for s in self.steps],
            'schedule': self.schedule,
            'enabled': self.enabled,
            'created': self.created,
            'modified': self.modified,
            'tags': self.tags,
        }
        return d

    @classmethod
    def from_dict(cls, d: dict) -> Workflow:
        steps = [WorkflowStep.from_dict(s) for s in d.get('steps', [])]
        return cls(
            id=d.get('id', ''),
            name=d.get('name', ''),
            description=d.get('description', ''),
            notes=d.get('notes', ''),
            steps=steps,
            schedule=d.get('schedule', ''),
            enabled=d.get('enabled', True),
            created=d.get('created', ''),
            modified=d.get('modified', ''),
            tags=d.get('tags', []),
        )


# ── Step results ──────────────────────────────────────────────────────

@dataclass
class StepResult:
    step_index: int
    step: WorkflowStep
    success: bool
    output: str = ''
    error: str = ''
    duration: float = 0.0
    skipped: bool = False


@dataclass
class RunResult:
    workflow_name: str
    started: str = ''
    finished: str = ''
    success: bool = True
    step_results: list[StepResult] = field(default_factory=list)
    error: str = ''

    @property
    def duration(self) -> float:
        if self.started and self.finished:
            t0 = datetime.fromisoformat(self.started)
            t1 = datetime.fromisoformat(self.finished)
            return (t1 - t0).total_seconds()
        return 0.0

    def summary(self) -> str:
        total = len(self.step_results)
        ok = sum(1 for r in self.step_results if r.success)
        fail = sum(1 for r in self.step_results if not r.success and not r.skipped)
        skip = sum(1 for r in self.step_results if r.skipped)
        status = 'OK' if self.success else 'FAILED'
        return (f'{self.workflow_name}: {status} — '
                f'{ok}/{total} passed, {fail} failed, {skip} skipped')


# ── Workflow store (file-based, YAML) ─────────────────────────────────

class WorkflowStore:

    def __init__(self, store_dir: str = ''):
        self.store_dir = store_dir or DEFAULT_STORE_DIR
        os.makedirs(self.store_dir, exist_ok=True)

    def _path(self, wf_name: str) -> str:
        return os.path.join(self.store_dir,
                            f'{_sanitize_name(wf_name)}.yaml')

    def list_workflows(self) -> list[Workflow]:
        workflows = []
        if not os.path.isdir(self.store_dir):
            return workflows
        for fname in sorted(os.listdir(self.store_dir)):
            if not fname.endswith(('.yaml', '.yml')):
                continue
            try:
                fpath = os.path.join(self.store_dir, fname)
                with open(fpath, encoding='utf-8') as fh:
                    data = yaml.safe_load(fh)
                if data is None:
                    continue
                workflows.append(Workflow.from_dict(data))
            except (yaml.YAMLError, OSError) as exc:
                logger.warning('Skipping %s: %s', fname, exc)
        return workflows

    def get(self, name_or_id: str) -> Workflow | None:
        for wf in self.list_workflows():
            if wf.id == name_or_id or wf.name == name_or_id:
                return wf
        return None

    def save(self, wf: Workflow) -> str:
        errors = wf.validate()
        if errors:
            raise WorkflowError(
                'Validation failed:\n' + '\n'.join(f'  - {e}' for e in errors))
        wf.touch()
        fpath = self._path(wf.name)
        data = wf.to_dict()
        text = yaml.dump(data, default_flow_style=False, sort_keys=False,
                         allow_unicode=True)
        tmp = fpath + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as fh:
            fh.write(text)
        os.replace(tmp, fpath)
        logger.info('Saved workflow %s to %s', wf.name, fpath)
        return fpath

    def delete(self, name_or_id: str) -> bool:
        wf = self.get(name_or_id)
        if wf is None:
            return False
        fpath = self._path(wf.name)
        if os.path.exists(fpath):
            os.remove(fpath)
            logger.info('Deleted workflow %s', wf.name)
            return True
        return False

    def rename(self, name_or_id: str, new_name: str) -> Workflow | None:
        wf = self.get(name_or_id)
        if wf is None:
            return None
        existing = self.get(new_name)
        if existing and existing.id != wf.id:
            raise WorkflowError(f'Workflow named {new_name!r} already exists')
        old_path = self._path(wf.name)
        wf.name = new_name
        self.save(wf)
        new_path = self._path(new_name)
        if old_path != new_path and os.path.exists(old_path):
            os.remove(old_path)
        return wf

    def import_workflow(self, path: str) -> Workflow:
        with open(path, encoding='utf-8') as fh:
            text = fh.read()
        if path.endswith(('.yaml', '.yml')):
            data = yaml.safe_load(text)
        else:
            data = json.loads(text)
        wf = Workflow.from_dict(data)
        wf.id = uuid.uuid4().hex[:12]
        now = datetime.now().isoformat(timespec='seconds')
        wf.created = now
        wf.modified = now
        self.save(wf)
        return wf

    def export_workflow(self, name_or_id: str, path: str,
                        fmt: str = 'yaml') -> str:
        wf = self.get(name_or_id)
        if wf is None:
            raise WorkflowError(f'Workflow not found: {name_or_id!r}')
        data = wf.to_dict()
        if fmt == 'json':
            text = json.dumps(data, indent=2, ensure_ascii=False)
        else:
            text = yaml.dump(data, default_flow_style=False, sort_keys=False,
                             allow_unicode=True)
        with open(path, 'w', encoding='utf-8') as fh:
            fh.write(text)
        return path


# ── Cron matching ─────────────────────────────────────────────────────

def _match_cron_field(field_str: str, value: int,
                      min_val: int, max_val: int) -> bool:
    if field_str == '*':
        return True
    for part in field_str.split(','):
        if '/' in part:
            base, step_str = part.split('/', 1)
            step = int(step_str)
            start = min_val if base == '*' else int(base)
            if (value - start) % step == 0 and value >= start:
                return True
        elif '-' in part:
            lo, hi = part.split('-', 1)
            if int(lo) <= value <= int(hi):
                return True
        else:
            if int(part) == value:
                return True
    return False


def cron_matches(expr: str, dt: datetime | None = None) -> bool:
    if not expr or not expr.strip():
        return False
    parts = expr.split()
    if len(parts) != 5:
        return False
    if dt is None:
        dt = datetime.now()
    minute, hour, dom, month, dow = parts
    try:
        return (
            _match_cron_field(minute, dt.minute, 0, 59)
            and _match_cron_field(hour, dt.hour, 0, 23)
            and _match_cron_field(dom, dt.day, 1, 31)
            and _match_cron_field(month, dt.month, 1, 12)
            and _match_cron_field(dow, dt.isoweekday() % 7, 0, 6)
        )
    except (ValueError, TypeError):
        return False


# ── Workflow runner ───────────────────────────────────────────────────

class WorkflowRunner:

    def __init__(self, workflow: Workflow,
                 output_callback: Callable[[str], None] | None = None,
                 dry_run: bool = False,
                 store: WorkflowStore | None = None):
        self.workflow = workflow
        self.output_callback = output_callback or (lambda s: None)
        self.dry_run = dry_run
        self.store = store
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self, _visited: set[str] | None = None) -> RunResult:
        if _visited is None:
            _visited = set()

        if self.workflow.name in _visited:
            return RunResult(
                workflow_name=self.workflow.name,
                started=datetime.now().isoformat(timespec='seconds'),
                finished=datetime.now().isoformat(timespec='seconds'),
                success=False,
                error=f'Cycle detected: {self.workflow.name}',
            )
        _visited.add(self.workflow.name)

        result = RunResult(
            workflow_name=self.workflow.name,
            started=datetime.now().isoformat(timespec='seconds'),
        )
        self.output_callback(f'=== Running workflow: {self.workflow.name} ===')

        for i, step in enumerate(self.workflow.steps):
            if self._cancelled:
                sr = StepResult(step_index=i, step=step, success=False,
                                error='Cancelled', skipped=True)
                result.step_results.append(sr)
                continue

            self.output_callback(
                f'\n--- Step {i + 1}/{len(self.workflow.steps)}: '
                f'{step.display_label()} ---')

            if self.dry_run:
                sr = StepResult(step_index=i, step=step, success=True,
                                output='[dry-run] Would execute',
                                skipped=True)
                result.step_results.append(sr)
                continue

            sr = self._run_step(i, step, _visited)
            result.step_results.append(sr)

            if not sr.success:
                if step.on_error == 'stop':
                    result.success = False
                    result.error = f'Step {i + 1} failed: {sr.error}'
                    for j in range(i + 1, len(self.workflow.steps)):
                        remaining = StepResult(
                            step_index=j,
                            step=self.workflow.steps[j],
                            success=False, skipped=True)
                        result.step_results.append(remaining)
                    break
                elif step.on_error == 'retry':
                    self.output_callback('  Retrying...')
                    sr2 = self._run_step(i, step, _visited)
                    result.step_results[-1] = sr2
                    if not sr2.success and step.on_error != 'continue':
                        result.success = False
                        result.error = f'Step {i + 1} failed after retry'
                        break

        result.finished = datetime.now().isoformat(timespec='seconds')
        if result.success:
            all_ok = all(
                r.success or r.skipped for r in result.step_results)
            result.success = all_ok
        self.output_callback(f'\n=== {result.summary()} ===')
        return result

    def _run_step(self, index: int, step: WorkflowStep,
                  _visited: set[str] | None = None) -> StepResult:
        t0 = time.monotonic()
        try:
            step_type = detect_step_type(step.command, self.store)

            if step_type == 'hledger':
                return self._run_hledger(index, step, t0)
            elif step_type == 'shell':
                return self._run_shell(index, step, t0)
            elif step_type == 'ai_command':
                return self._run_ai_command(index, step, t0)
            elif step_type == 'builtin':
                return self._run_builtin(index, step, t0)
            elif step_type == 'workflow':
                return self._run_nested_workflow(
                    index, step, t0, _visited or set())
            else:
                return self._run_shell(index, step, t0)
        except Exception as exc:
            return StepResult(
                step_index=index, step=step, success=False,
                error=str(exc), duration=time.monotonic() - t0)

    def _run_hledger(self, index: int, step: WorkflowStep,
                     t0: float) -> StepResult:
        cmd_str = step.command.strip()
        if cmd_str.startswith('hledger '):
            cmd_parts = cmd_str.split()
        elif cmd_str == 'hledger':
            cmd_parts = ['hledger']
        else:
            cmd_parts = ['hledger'] + cmd_str.split()
        self.output_callback(f'  $ {" ".join(cmd_parts)}')
        try:
            proc = subprocess.run(
                cmd_parts, capture_output=True, text=True,
                timeout=step.timeout)
            output = proc.stdout
            if proc.stderr:
                output += '\n' + proc.stderr
            self.output_callback(output.rstrip())
            return StepResult(
                step_index=index, step=step,
                success=proc.returncode == 0,
                output=output, error=proc.stderr if proc.returncode else '',
                duration=time.monotonic() - t0)
        except subprocess.TimeoutExpired:
            return StepResult(
                step_index=index, step=step, success=False,
                error=f'Timeout after {step.timeout}s',
                duration=time.monotonic() - t0)

    def _run_shell(self, index: int, step: WorkflowStep,
                   t0: float) -> StepResult:
        cmd_str = step.command.strip()
        self.output_callback(f'  $ {cmd_str}')
        try:
            proc = subprocess.run(
                cmd_str, shell=True, capture_output=True, text=True,
                timeout=step.timeout)
            output = proc.stdout
            if proc.stderr:
                output += '\n' + proc.stderr
            self.output_callback(output.rstrip())
            return StepResult(
                step_index=index, step=step,
                success=proc.returncode == 0,
                output=output, error=proc.stderr if proc.returncode else '',
                duration=time.monotonic() - t0)
        except subprocess.TimeoutExpired:
            return StepResult(
                step_index=index, step=step, success=False,
                error=f'Timeout after {step.timeout}s',
                duration=time.monotonic() - t0)

    def _run_ai_command(self, index: int, step: WorkflowStep,
                        t0: float) -> StepResult:
        output = f'AI command: {step.command}'.strip()
        self.output_callback(f'  {output}')
        return StepResult(
            step_index=index, step=step, success=True,
            output=output, duration=time.monotonic() - t0)

    def _run_builtin(self, index: int, step: WorkflowStep,
                     t0: float) -> StepResult:
        parts = step.command.strip().split(None, 1)
        action = parts[0] if parts else ''
        args = parts[1] if len(parts) > 1 else ''

        if action == 'log':
            msg = args or 'checkpoint'
            self.output_callback(f'  [LOG] {msg}')
            return StepResult(
                step_index=index, step=step, success=True,
                output=msg, duration=time.monotonic() - t0)
        elif action == 'wait':
            try:
                secs = int(args) if args else 1
            except ValueError:
                secs = 1
            self.output_callback(f'  Waiting {secs}s...')
            time.sleep(secs)
            return StepResult(
                step_index=index, step=step, success=True,
                output=f'Waited {secs}s', duration=time.monotonic() - t0)
        elif action == 'notify':
            msg = args or 'Workflow notification'
            self.output_callback(f'  [NOTIFY] {msg}')
            return StepResult(
                step_index=index, step=step, success=True,
                output=msg, duration=time.monotonic() - t0)
        elif action == 'checkpoint':
            self.output_callback('  [CHECKPOINT]')
            return StepResult(
                step_index=index, step=step, success=True,
                output='checkpoint', duration=time.monotonic() - t0)
        else:
            return StepResult(
                step_index=index, step=step, success=False,
                error=f'Unknown builtin action: {action}',
                duration=time.monotonic() - t0)

    def _run_nested_workflow(self, index: int, step: WorkflowStep,
                             t0: float,
                             visited: set[str]) -> StepResult:
        if self.store is None:
            return StepResult(
                step_index=index, step=step, success=False,
                error='No store available for nested workflow lookup',
                duration=time.monotonic() - t0)
        wf_name = step.command.strip()
        sub_wf = self.store.get(wf_name)
        if sub_wf is None:
            return StepResult(
                step_index=index, step=step, success=False,
                error=f'Nested workflow not found: {wf_name}',
                duration=time.monotonic() - t0)
        self.output_callback(f'  >> Entering nested workflow: {wf_name}')
        sub_runner = WorkflowRunner(
            sub_wf, output_callback=self.output_callback,
            dry_run=self.dry_run, store=self.store)
        sub_result = sub_runner.run(_visited=visited)
        output = sub_result.summary()
        return StepResult(
            step_index=index, step=step,
            success=sub_result.success,
            output=output, error=sub_result.error,
            duration=time.monotonic() - t0)


# ── Run logging ───────────────────────────────────────────────────────

def save_run_log(result: RunResult, log_dir: str = '') -> str:
    log_dir = log_dir or DEFAULT_LOG_DIR
    os.makedirs(log_dir, exist_ok=True)
    name_slug = _sanitize_name(result.workflow_name)
    fpath = os.path.join(log_dir, f'{name_slug}.log')
    entry_lines = [
        f'--- {result.started} ---',
        f'workflow: {result.workflow_name}',
        f'status: {"OK" if result.success else "FAILED"}',
        f'finished: {result.finished}',
    ]
    if result.error:
        entry_lines.append(f'error: {result.error}')
    for sr in result.step_results:
        status = 'ok' if sr.success else ('skip' if sr.skipped else 'FAIL')
        entry_lines.append(
            f'  step {sr.step_index + 1}: [{status}] '
            f'{sr.step.command} ({sr.duration:.3f}s)')
        if sr.error:
            entry_lines.append(f'    error: {sr.error}')
    entry_lines.append('')
    with open(fpath, 'a', encoding='utf-8') as fh:
        fh.write('\n'.join(entry_lines) + '\n')
    return fpath


def list_run_logs(workflow_name: str = '', log_dir: str = '',
                  limit: int = 20) -> list[dict]:
    log_dir = log_dir or DEFAULT_LOG_DIR
    if not os.path.isdir(log_dir):
        return []
    logs: list[dict] = []

    if workflow_name:
        log_files = [f'{_sanitize_name(workflow_name)}.log']
    else:
        log_files = sorted(
            (f for f in os.listdir(log_dir) if f.endswith('.log')),
            reverse=True)

    for fname in log_files:
        fpath = os.path.join(log_dir, fname)
        if not os.path.isfile(fpath):
            continue
        try:
            with open(fpath, encoding='utf-8') as fh:
                content = fh.read()
        except OSError:
            continue

        for block in reversed(content.split('--- ')):
            if not block.strip():
                continue
            lines = block.strip().splitlines()
            entry: dict[str, Any] = {'_file': fname}
            for line in lines:
                line = line.strip()
                if line.endswith(' ---'):
                    entry['started'] = line.rstrip(' -').strip()
                    continue
                if ':' in line and not line.startswith('step '):
                    key, _, val = line.partition(':')
                    key = key.strip()
                    val = val.strip()
                    if key == 'workflow':
                        entry['workflow'] = val
                    elif key == 'status':
                        entry['success'] = val == 'OK'
                    elif key == 'finished':
                        entry['finished'] = val
                    elif key == 'error':
                        entry['error'] = val
            if 'workflow' in entry:
                if workflow_name and entry.get('workflow') != workflow_name:
                    continue
                logs.append(entry)
                if len(logs) >= limit:
                    return logs
    return logs


# ── CLI formatting ────────────────────────────────────────────────────

def _format_workflow_list(workflows: list[Workflow]) -> str:
    if not workflows:
        return 'No workflows found.'
    lines = []
    lines.append(f'{"NAME":<24s} {"STEPS":>5s}  {"SCHEDULE":<20s}  {"ENABLED"}')
    lines.append('-' * 65)
    for wf in workflows:
        sched = wf.schedule or '-'
        enabled = 'yes' if wf.enabled else 'no'
        lines.append(
            f'{wf.name:<24s} {len(wf.steps):>5d}  {sched:<20s}  {enabled}')
    return '\n'.join(lines)


def _format_workflow_detail(wf: Workflow) -> str:
    lines = []
    lines.append(f'Name:        {wf.name}')
    lines.append(f'ID:          {wf.id}')
    lines.append(f'Description: {wf.description or "(none)"}')
    lines.append(f'Notes:       {wf.notes or "(none)"}')
    lines.append(f'Schedule:    {wf.schedule or "(none)"}')
    lines.append(f'Enabled:     {"yes" if wf.enabled else "no"}')
    lines.append(f'Created:     {wf.created}')
    lines.append(f'Modified:    {wf.modified}')
    if wf.tags:
        lines.append(f'Tags:        {", ".join(wf.tags)}')
    lines.append('')
    if wf.steps:
        lines.append(f'Steps ({len(wf.steps)}):')
        for i, step in enumerate(wf.steps):
            desc = step.description or step.display_label()
            err = f' [on_error={step.on_error}]' if step.on_error != 'stop' else ''
            lines.append(f'  {i + 1:2d}. {desc}{err}')
    else:
        lines.append('Steps: (none)')
    return '\n'.join(lines)


# ── CLI argument parser ───────────────────────────────────────────────

def _build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument('-v', '--verbose', action='store_true',
                        help='Enable verbose logging')
    common.add_argument('--store-dir', default='',
                        help='Workflow store directory')

    p = argparse.ArgumentParser(
        prog='hl workflow',
        description='Manage and run automated workflows.',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        parents=[common],
        epilog=textwrap.dedent("""\
            examples:
              hl workflow list                    # list all workflows
              hl workflow show daily-review       # show workflow details
              hl workflow create daily-review     # create interactively
              hl workflow run daily-review        # execute a workflow
              hl workflow run daily-review --dry-run  # preview execution
              hl workflow export daily-review -o review.yaml
              hl workflow import review.yaml
              hl workflow delete daily-review
              hl workflow schedule daily-review "0 9 * * 1-5"
              hl workflow enable daily-review
              hl workflow disable daily-review
              hl workflow logs                    # show recent run logs
              hl workflow logs daily-review       # logs for one workflow
        """),
    )
    sub = p.add_subparsers(dest='action', help='Workflow action')

    sub.add_parser('list', help='List all workflows',
                   aliases=['ls'], parents=[common])
    show_p = sub.add_parser('show', help='Show workflow details',
                            parents=[common])
    show_p.add_argument('name', help='Workflow name or ID')

    create_p = sub.add_parser('create', help='Create a new workflow',
                              aliases=['new'], parents=[common])
    create_p.add_argument('name', help='Workflow name')
    create_p.add_argument('--description', '-d', default='',
                          help='Workflow description')

    run_p = sub.add_parser('run', help='Execute a workflow',
                           aliases=['exec'], parents=[common])
    run_p.add_argument('name', help='Workflow name or ID')
    run_p.add_argument('--dry-run', action='store_true',
                       help='Preview without executing')

    del_p = sub.add_parser('delete', help='Delete a workflow',
                           aliases=['rm'], parents=[common])
    del_p.add_argument('name', help='Workflow name or ID')
    del_p.add_argument('--yes', '-y', action='store_true',
                       help='Skip confirmation')

    rename_p = sub.add_parser('rename', help='Rename a workflow',
                              aliases=['mv'], parents=[common])
    rename_p.add_argument('name', help='Current workflow name or ID')
    rename_p.add_argument('new_name', help='New workflow name')

    add_p = sub.add_parser('add-step', help='Add a step to a workflow',
                           aliases=['add'], parents=[common])
    add_p.add_argument('name', help='Workflow name or ID')
    add_p.add_argument('command', nargs='+',
                       help='Command to execute (full command line)')
    add_p.add_argument('--on-error', choices=ON_ERROR_CHOICES,
                       default='stop', help='Error handling')
    add_p.add_argument('--timeout', type=int, default=300,
                       help='Timeout in seconds')
    add_p.add_argument('--description', default='',
                       help='Step description')
    add_p.add_argument('--position', '-p', type=int, default=None,
                       help='Insert position (1-based)')

    rm_step_p = sub.add_parser('remove-step',
                               help='Remove a step from a workflow',
                               aliases=['rmstep'], parents=[common])
    rm_step_p.add_argument('name', help='Workflow name or ID')
    rm_step_p.add_argument('position', type=int,
                           help='Step position (1-based)')

    sched_p = sub.add_parser('schedule',
                             help='Set workflow schedule (cron)',
                             parents=[common])
    sched_p.add_argument('name', help='Workflow name or ID')
    sched_p.add_argument('cron', nargs='?', default='',
                         help='Cron expression (5 fields) or empty to clear')

    sub.add_parser('enable', help='Enable a workflow',
                   parents=[common]).add_argument(
        'name', help='Workflow name or ID')
    sub.add_parser('disable', help='Disable a workflow',
                   parents=[common]).add_argument(
        'name', help='Workflow name or ID')

    imp_p = sub.add_parser('import', help='Import workflow from file',
                           parents=[common])
    imp_p.add_argument('file', help='JSON or YAML file path')

    exp_p = sub.add_parser('export', help='Export workflow to file',
                           parents=[common])
    exp_p.add_argument('name', help='Workflow name or ID')
    exp_p.add_argument('-o', '--output', required=True,
                       help='Output file path')
    exp_p.add_argument('--format', '-f', choices=['json', 'yaml'],
                       default='yaml', help='Output format')

    logs_p = sub.add_parser('logs', help='Show run logs',
                            parents=[common])
    logs_p.add_argument('name', nargs='?', default='',
                        help='Filter by workflow name')
    logs_p.add_argument('-n', '--limit', type=int, default=20,
                        help='Max log entries')

    status_p = sub.add_parser('status', help='Show workflow status',
                              parents=[common])
    status_p.add_argument('name', nargs='?', default='',
                          help='Workflow name or ID')

    p.add_argument('--editor', default=None,
                   help='Editor to use for workflow editing')
    p.add_argument('--version', action='version',
                   version=f'hl workflow v{VERSION}')
    return p


# ── CLI entry point ───────────────────────────────────────────────────

def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.verbose:
        logging.basicConfig(level=logging.DEBUG, format='%(message)s',
                            stream=sys.stderr)

    store = WorkflowStore(args.store_dir)
    if args.store_dir:
        log_dir = str(Path(args.store_dir).parent / 'logs' / 'workflows')
    else:
        log_dir = DEFAULT_LOG_DIR

    if not args.action:
        import curses
        from hl.hl_workflow_tui import WorkflowTUI
        tui = WorkflowTUI(store=store, store_dir=args.store_dir or '')
        try:
            curses.wrapper(tui.run)
        except KeyboardInterrupt:
            pass
        return 0

    try:
        return _dispatch(args, store, log_dir)
    except WorkflowError as exc:
        print(f'Error: {exc}', file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print('\nAborted.', file=sys.stderr)
        return 130


def _dispatch(args: argparse.Namespace, store: WorkflowStore,
              log_dir: str = '') -> int:
    action = args.action

    if action in ('list', 'ls'):
        workflows = store.list_workflows()
        print(_format_workflow_list(workflows))
        return 0

    if action == 'show':
        wf = store.get(args.name)
        if wf is None:
            print(f'Error: Workflow not found: {args.name!r}',
                  file=sys.stderr)
            return 1
        print(_format_workflow_detail(wf))
        return 0

    if action in ('create', 'new'):
        existing = store.get(args.name)
        if existing:
            print(f'Error: Workflow {args.name!r} already exists',
                  file=sys.stderr)
            return 1
        wf = Workflow(name=args.name, description=args.description)
        store.save(wf)
        print(f'Created workflow: {wf.name} ({wf.id})')
        return 0

    if action in ('run', 'exec'):
        wf = store.get(args.name)
        if wf is None:
            print(f'Error: Workflow not found: {args.name!r}',
                  file=sys.stderr)
            return 1
        runner = WorkflowRunner(
            wf, output_callback=print, dry_run=args.dry_run, store=store)
        result = runner.run()
        log_path = save_run_log(result, log_dir=log_dir)
        print(f'\nLog saved: {log_path}')
        return 0 if result.success else 1

    if action in ('delete', 'rm'):
        if not args.yes:
            if sys.stdin.isatty():
                ans = input(f'Delete workflow {args.name!r}? [y/N] ')
                if ans.lower() not in ('y', 'yes'):
                    print('Cancelled.')
                    return 0
            else:
                print('Error: --yes required in non-interactive mode',
                      file=sys.stderr)
                return 1
        if store.delete(args.name):
            print(f'Deleted workflow: {args.name}')
            return 0
        print(f'Error: Workflow not found: {args.name!r}',
              file=sys.stderr)
        return 1

    if action in ('rename', 'mv'):
        wf = store.rename(args.name, args.new_name)
        if wf is None:
            print(f'Error: Workflow not found: {args.name!r}',
                  file=sys.stderr)
            return 1
        print(f'Renamed to: {wf.name}')
        return 0

    if action in ('add-step', 'add'):
        wf = store.get(args.name)
        if wf is None:
            print(f'Error: Workflow not found: {args.name!r}',
                  file=sys.stderr)
            return 1
        cmd_text = ' '.join(args.command)
        step = WorkflowStep(
            command=cmd_text,
            on_error=args.on_error, timeout=args.timeout,
            description=args.description)
        if args.position is not None:
            idx = max(0, min(args.position - 1, len(wf.steps)))
            wf.steps.insert(idx, step)
        else:
            wf.steps.append(step)
        store.save(wf)
        print(f'Added step to {wf.name}: {step.display_label()}')
        return 0

    if action in ('remove-step', 'rmstep'):
        wf = store.get(args.name)
        if wf is None:
            print(f'Error: Workflow not found: {args.name!r}',
                  file=sys.stderr)
            return 1
        idx = args.position - 1
        if idx < 0 or idx >= len(wf.steps):
            print(f'Error: Invalid step position: {args.position}',
                  file=sys.stderr)
            return 1
        removed = wf.steps.pop(idx)
        store.save(wf)
        print(f'Removed step {args.position}: {removed.display_label()}')
        return 0

    if action == 'schedule':
        wf = store.get(args.name)
        if wf is None:
            print(f'Error: Workflow not found: {args.name!r}',
                  file=sys.stderr)
            return 1
        wf.schedule = args.cron
        store.save(wf)
        if args.cron:
            print(f'Schedule set: {args.cron}')
        else:
            print('Schedule cleared.')
        return 0

    if action == 'enable':
        wf = store.get(args.name)
        if wf is None:
            print(f'Error: Workflow not found: {args.name!r}',
                  file=sys.stderr)
            return 1
        wf.enabled = True
        store.save(wf)
        print(f'Enabled: {wf.name}')
        return 0

    if action == 'disable':
        wf = store.get(args.name)
        if wf is None:
            print(f'Error: Workflow not found: {args.name!r}',
                  file=sys.stderr)
            return 1
        wf.enabled = False
        store.save(wf)
        print(f'Disabled: {wf.name}')
        return 0

    if action == 'import':
        wf = store.import_workflow(args.file)
        print(f'Imported: {wf.name} ({wf.id})')
        return 0

    if action == 'export':
        path = store.export_workflow(
            args.name, args.output, fmt=args.format)
        print(f'Exported to: {path}')
        return 0

    if action == 'logs':
        logs = list_run_logs(args.name, log_dir=log_dir, limit=args.limit)
        if not logs:
            print('No run logs found.')
            return 0
        print(f'{"TIMESTAMP":<22s} {"WORKFLOW":<24s} {"STATUS":>7s}')
        print('-' * 55)
        for log in logs:
            status = 'OK' if log.get('success') else 'FAILED'
            print(f'{log.get("started", "?"):<22s} '
                  f'{log.get("workflow", "?"):<24s} '
                  f'{status:>7s}')
        return 0

    if action == 'status':
        workflows = store.list_workflows()
        if args.name:
            workflows = [w for w in workflows
                         if w.name == args.name or w.id == args.name]
        if not workflows:
            print('No workflows found.')
            return 0
        for wf in workflows:
            sched = wf.schedule or 'unscheduled'
            state = 'enabled' if wf.enabled else 'disabled'
            print(f'{wf.name}: {state}, {len(wf.steps)} steps, {sched}')
        return 0

    print(f'Error: Unknown action: {action!r}', file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main())
