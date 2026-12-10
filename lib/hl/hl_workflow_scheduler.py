"""hl_workflow_scheduler -- daemon for scheduled workflow execution.

Runs as a background service, checking enabled workflows with cron
schedules and executing them at the configured times.

    hl workflow-scheduler start        # start the daemon
    hl workflow-scheduler stop         # stop the daemon
    hl workflow-scheduler status       # show daemon status
    hl workflow-scheduler install      # generate systemd unit file

Usage as library::

    from hl.hl_workflow_scheduler import SchedulerDaemon
    daemon = SchedulerDaemon()
    daemon.start()
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import signal
import sys
import textwrap
import time
from datetime import datetime
from pathlib import Path

from hl.hl_workflow import (
    WorkflowRunner, WorkflowStore, RunResult, cron_matches,
    save_run_log, DEFAULT_LOG_DIR,
)

__all__ = [
    'SchedulerDaemon',
    'main',
]

logger = logging.getLogger(__name__)

VERSION = '1.0.0'

DEFAULT_PID_DIR = os.path.join(
    os.environ.get('XDG_RUNTIME_DIR', '/tmp'),
    'hledger-ai',
)

DEFAULT_PID_FILE = os.path.join(DEFAULT_PID_DIR, 'workflow-scheduler.pid')

POLL_INTERVAL = 60

SYSTEMD_UNIT = """\
[Unit]
Description=hledger-ai Workflow Scheduler
After=network.target

[Service]
Type=simple
ExecStart={hl_path} workflow-scheduler start --foreground
Restart=on-failure
RestartSec=30
User={user}
Environment=HOME={home}

[Install]
WantedBy=default.target
"""


# ── Daemon ────────────────────────────────────────────────────────────

class SchedulerDaemon:

    def __init__(self, store_dir: str = '', log_dir: str = '',
                 pid_file: str = ''):
        self.store = WorkflowStore(store_dir)
        self.log_dir = log_dir or DEFAULT_LOG_DIR
        self.pid_file = pid_file or DEFAULT_PID_FILE
        self._running = False
        self._last_check: dict[str, str] = {}

    def start(self, foreground: bool = False):
        if not foreground:
            self._daemonize()
        self._write_pid()
        self._setup_signals()
        self._running = True
        logger.info('Scheduler started (pid=%d)', os.getpid())
        try:
            self._loop()
        except KeyboardInterrupt:
            pass
        finally:
            self._cleanup()

    def stop(self) -> bool:
        pid = self._read_pid()
        if pid is None:
            return False
        try:
            os.kill(pid, signal.SIGTERM)
            for _ in range(30):
                try:
                    os.kill(pid, 0)
                    time.sleep(0.1)
                except ProcessLookupError:
                    break
            return True
        except ProcessLookupError:
            self._remove_pid()
            return True
        except PermissionError:
            return False

    def status(self) -> dict:
        pid = self._read_pid()
        if pid is None:
            return {'running': False, 'pid': None}
        try:
            os.kill(pid, 0)
            return {'running': True, 'pid': pid}
        except (ProcessLookupError, PermissionError):
            return {'running': False, 'pid': pid, 'stale': True}

    def _loop(self):
        while self._running:
            try:
                self._check_workflows()
            except Exception as exc:
                logger.error('Scheduler check failed: %s', exc)
            time.sleep(POLL_INTERVAL)

    def _check_workflows(self):
        now = datetime.now()
        minute_key = now.strftime('%Y%m%d%H%M')

        for wf in self.store.list_workflows():
            if not wf.enabled or not wf.schedule:
                continue

            check_key = f'{wf.id}:{minute_key}'
            if check_key in self._last_check:
                continue

            if cron_matches(wf.schedule, now):
                self._last_check[check_key] = minute_key
                logger.info('Triggering workflow: %s', wf.name)
                try:
                    runner = WorkflowRunner(
                        wf, output_callback=lambda s: logger.info(s))
                    result = runner.run()
                    save_run_log(result, self.log_dir)
                    if result.success:
                        logger.info('Workflow %s completed successfully',
                                    wf.name)
                    else:
                        logger.warning('Workflow %s failed: %s',
                                       wf.name, result.error)
                except Exception as exc:
                    logger.error('Workflow %s error: %s', wf.name, exc)

        old_keys = [
            k for k in self._last_check
            if self._last_check[k] < (
                datetime.now().strftime('%Y%m%d%H') + '00')
        ]
        for k in old_keys:
            del self._last_check[k]

    def _daemonize(self):
        if os.fork() > 0:
            sys.exit(0)
        os.setsid()
        if os.fork() > 0:
            sys.exit(0)
        sys.stdin = open(os.devnull)
        sys.stdout = open(os.devnull, 'w')
        sys.stderr = open(os.devnull, 'w')

    def _write_pid(self):
        os.makedirs(os.path.dirname(self.pid_file), exist_ok=True)
        with open(self.pid_file, 'w') as fh:
            fh.write(str(os.getpid()))

    def _read_pid(self) -> int | None:
        try:
            with open(self.pid_file) as fh:
                return int(fh.read().strip())
        except (OSError, ValueError):
            return None

    def _remove_pid(self):
        try:
            os.remove(self.pid_file)
        except OSError:
            pass

    def _cleanup(self):
        self._running = False
        self._remove_pid()
        logger.info('Scheduler stopped')

    def _setup_signals(self):
        signal.signal(signal.SIGTERM, self._handle_sigterm)
        signal.signal(signal.SIGHUP, self._handle_sighup)

    def _handle_sigterm(self, signum, frame):
        logger.info('Received SIGTERM, shutting down')
        self._running = False

    def _handle_sighup(self, signum, frame):
        logger.info('Received SIGHUP, reloading workflows')


# ── Systemd unit generation ──────────────────────────────────────────

def generate_systemd_unit() -> str:
    hl_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__)))),
        'bin', 'hl')
    return SYSTEMD_UNIT.format(
        hl_path=hl_path,
        user=os.environ.get('USER', 'nobody'),
        home=os.path.expanduser('~'),
    )


def install_systemd_unit(user_mode: bool = True) -> str:
    unit_content = generate_systemd_unit()
    if user_mode:
        unit_dir = os.path.expanduser('~/.config/systemd/user')
    else:
        unit_dir = '/etc/systemd/system'
    os.makedirs(unit_dir, exist_ok=True)
    unit_path = os.path.join(unit_dir, 'hledger-workflow-scheduler.service')
    with open(unit_path, 'w') as fh:
        fh.write(unit_content)
    return unit_path


# ── CLI ───────────────────────────────────────────────────────────────

def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog='hl workflow-scheduler',
        description='Workflow scheduler daemon.',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            examples:
              hl workflow-scheduler start           # start daemon
              hl workflow-scheduler start --foreground  # run in foreground
              hl workflow-scheduler stop            # stop daemon
              hl workflow-scheduler status          # check if running
              hl workflow-scheduler install         # install systemd unit
              hl workflow-scheduler install --system  # system-level unit
        """),
    )
    sub = p.add_subparsers(dest='action', help='Scheduler action')

    start_p = sub.add_parser('start', help='Start the scheduler daemon')
    start_p.add_argument('--foreground', '-f', action='store_true',
                         help='Run in foreground (don\'t daemonize)')

    sub.add_parser('stop', help='Stop the scheduler daemon')
    sub.add_parser('status', help='Show scheduler status')
    sub.add_parser('reload', help='Reload workflow configurations')

    install_p = sub.add_parser('install',
                               help='Install systemd service unit')
    install_p.add_argument('--system', action='store_true',
                           help='Install as system service '
                                '(default: user service)')

    p.add_argument('-v', '--verbose', action='store_true',
                   help='Enable verbose logging')
    p.add_argument('--store-dir', default='',
                   help='Workflow store directory')
    p.add_argument('--pid-file', default='',
                   help='PID file path')
    p.add_argument('--version', action='version',
                   version=f'hl workflow-scheduler v{VERSION}')
    return p


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    log_level = logging.DEBUG if args.verbose else logging.INFO
    logging.basicConfig(
        level=log_level,
        format='%(asctime)s [%(levelname)s] %(message)s',
        stream=sys.stderr,
    )

    if not args.action:
        parser.print_help()
        return 0

    daemon = SchedulerDaemon(
        store_dir=args.store_dir, pid_file=args.pid_file)

    try:
        if args.action == 'start':
            daemon.start(foreground=args.foreground)
            return 0
        elif args.action == 'stop':
            if daemon.stop():
                print('Scheduler stopped.')
            else:
                print('Scheduler is not running.', file=sys.stderr)
            return 0
        elif args.action == 'status':
            st = daemon.status()
            if st['running']:
                print(f'Scheduler running (pid={st["pid"]})')
            elif st.get('stale'):
                print(f'Scheduler not running (stale pid={st["pid"]})')
            else:
                print('Scheduler not running.')
            return 0
        elif args.action == 'reload':
            pid = daemon._read_pid()
            if pid:
                os.kill(pid, signal.SIGHUP)
                print('Reload signal sent.')
            else:
                print('Scheduler is not running.', file=sys.stderr)
            return 0
        elif args.action == 'install':
            path = install_systemd_unit(user_mode=not args.system)
            print(f'Installed: {path}')
            mode = 'system' if args.system else 'user'
            flag = '' if args.system else ' --user'
            print(f'\nTo enable:\n  systemctl{flag} daemon-reload')
            print(f'  systemctl{flag} enable hledger-workflow-scheduler')
            print(f'  systemctl{flag} start hledger-workflow-scheduler')
            return 0
    except KeyboardInterrupt:
        print('\nAborted.', file=sys.stderr)
        return 130

    return 0


if __name__ == '__main__':
    sys.exit(main())
