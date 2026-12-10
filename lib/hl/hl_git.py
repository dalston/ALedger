#!/usr/bin/env python3
"""hl_git -- Git integration for hledger journal files.

Stage and commit journal-related files (data/, budget/, rules/), view
commit history filtered to journal files, diff against a git ref, and
restore files from history.

    hl git commit -m "imported March transactions"
    hl git log
    hl git diff HEAD~1
    hl git restore HEAD~1 data/2026.journal --dry-run
"""
from __future__ import annotations

import argparse
import logging
import os
import subprocess
import sys
import textwrap
from dataclasses import dataclass, field
from pathlib import Path

from hl.hl_csv import setup_logging

__all__ = [
    "GitError",
    "CommitResult",
    "LogEntry",
    "commit_journal",
    "journal_log",
    "journal_diff",
    "journal_restore",
    "journal_status",
    "main",
]

logger = logging.getLogger(__name__)

# ── Constants ──────────────────────────────────────────────────────────

JOURNAL_PATHS = ["data/", "budget/", "rules/", "main.journal"]

DEFAULT_LOG_COUNT = 20


# ── Exceptions ─────────────────────────────────────────────────────────


class GitError(Exception):
    """Raised when a git operation fails."""


# ── Data Classes ───────────────────────────────────────────────────────


@dataclass
class CommitResult:
    """Result of a commit operation."""
    hash: str
    message: str
    files_changed: int


@dataclass
class LogEntry:
    """A single git log entry."""
    hash: str
    short_hash: str
    author: str
    date: str
    message: str
    files: list[str] = field(default_factory=list)


# ── Helpers ────────────────────────────────────────────────────────────


def _find_repo_root(start: str | None = None) -> str:
    """Find the git repository root directory.

    Raises ``GitError`` if not inside a git repository.
    """
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            cwd=start or os.getcwd(),
            check=False,
        )
    except FileNotFoundError:
        raise GitError("git is not installed or not on PATH")
    if result.returncode != 0:
        raise GitError("Not inside a git repository")
    return result.stdout.strip()


def _run_git(
    args: list[str],
    *,
    cwd: str | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    """Run a git command and return the result.

    Raises ``GitError`` on non-zero exit when *check* is True.
    """
    cmd = ["git"] + args
    logger.debug("Running: %s", " ".join(cmd))
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            cwd=cwd,
            check=False,
        )
    except FileNotFoundError:
        raise GitError("git is not installed or not on PATH")
    if check and result.returncode != 0:
        stderr = result.stderr.strip()
        raise GitError(f"git {args[0]} failed: {stderr}")
    return result


def _existing_journal_paths(repo_root: str) -> list[str]:
    """Return JOURNAL_PATHS that actually exist in the repo."""
    found: list[str] = []
    for p in JOURNAL_PATHS:
        full = os.path.join(repo_root, p)
        if os.path.exists(full):
            found.append(p)
    return found


def _has_commits(cwd: str | None = None) -> bool:
    """Return True if the repository has at least one commit."""
    result = _run_git(
        ["rev-parse", "HEAD"],
        cwd=cwd,
        check=False,
    )
    return result.returncode == 0


# ── Core Functions ─────────────────────────────────────────────────────


def journal_status(repo_root: str | None = None) -> str:
    """Return git status for journal-related paths.

    Returns the ``git status --short`` output filtered to JOURNAL_PATHS.
    """
    root = repo_root or _find_repo_root()
    paths = _existing_journal_paths(root)
    if not paths:
        return "No journal files found in repository."
    result = _run_git(["status", "--short", "--"] + paths, cwd=root)
    return result.stdout.strip() if result.stdout.strip() else "Clean — no changes."


def commit_journal(
    message: str,
    *,
    repo_root: str | None = None,
    paths: list[str] | None = None,
    dry_run: bool = False,
) -> CommitResult | None:
    """Stage and commit journal-related files.

    Stages files under *paths* (defaults to ``JOURNAL_PATHS``), then
    commits with *message*.  Returns ``CommitResult`` or ``None`` if
    nothing to commit.  In *dry_run* mode, stages but does not commit.
    """
    root = repo_root or _find_repo_root()
    stage_paths = paths or _existing_journal_paths(root)
    if not stage_paths:
        raise GitError("No journal files found to commit")

    _run_git(["add", "--"] + stage_paths, cwd=root)

    diff_result = _run_git(["diff", "--cached", "--stat"], cwd=root)
    if not diff_result.stdout.strip():
        logger.info("Nothing to commit — journal files are clean")
        return None

    stat_lines = [
        ln for ln in diff_result.stdout.strip().splitlines()
        if ln.strip() and not ln.strip().startswith("...")
    ]
    files_changed = max(len(stat_lines) - 1, 1)

    if dry_run:
        logger.info("Dry run — would commit %d file(s): %s", files_changed, message)
        _run_git(["reset", "HEAD", "--"] + stage_paths, cwd=root, check=False)
        return CommitResult(hash="(dry-run)", message=message, files_changed=files_changed)

    _run_git(["commit", "-m", message], cwd=root)

    head = _run_git(["rev-parse", "--short", "HEAD"], cwd=root)
    commit_hash = head.stdout.strip()
    logger.info("Committed %s: %s", commit_hash, message)
    return CommitResult(hash=commit_hash, message=message, files_changed=files_changed)


def journal_log(
    n: int = DEFAULT_LOG_COUNT,
    *,
    repo_root: str | None = None,
) -> list[LogEntry]:
    """Show recent commits affecting journal files.

    Returns up to *n* ``LogEntry`` objects in reverse chronological order.
    """
    root = repo_root or _find_repo_root()
    if not _has_commits(cwd=root):
        return []

    paths = _existing_journal_paths(root)
    if not paths:
        return []

    fmt = "%H%x00%h%x00%an%x00%ai%x00%s"
    result = _run_git(
        ["log", f"--max-count={n}", f"--pretty=format:{fmt}",
         "--name-only", "--"] + paths,
        cwd=root,
        check=False,
    )
    if result.returncode != 0 or not result.stdout.strip():
        return []

    entries: list[LogEntry] = []
    current: LogEntry | None = None
    for line in result.stdout.splitlines():
        if "\x00" in line:
            if current is not None:
                entries.append(current)
            parts = line.split("\x00")
            current = LogEntry(
                hash=parts[0],
                short_hash=parts[1],
                author=parts[2],
                date=parts[3],
                message=parts[4],
            )
        elif line.strip() and current is not None:
            current.files.append(line.strip())
    if current is not None:
        entries.append(current)
    return entries


def journal_diff(
    ref: str = "HEAD",
    *,
    repo_root: str | None = None,
) -> str:
    """Diff journal files against a git ref.

    Returns the unified diff output as a string.
    """
    root = repo_root or _find_repo_root()
    paths = _existing_journal_paths(root)
    if not paths:
        return "No journal files found in repository."

    if not _has_commits(cwd=root):
        result = _run_git(
            ["diff", "--"] + paths,
            cwd=root,
            check=False,
        )
    else:
        result = _run_git(
            ["diff", ref, "--"] + paths,
            cwd=root,
            check=False,
        )
    return result.stdout.strip() if result.stdout.strip() else "No differences."


def journal_restore(
    ref: str,
    filepath: str,
    *,
    repo_root: str | None = None,
    dry_run: bool = False,
) -> str:
    """Restore a journal file from a git ref.

    Returns a status message.  In *dry_run* mode, shows what the file
    looked like at *ref* without overwriting.
    """
    root = repo_root or _find_repo_root()
    full_path = os.path.join(root, filepath)

    result = _run_git(
        ["show", f"{ref}:{filepath}"],
        cwd=root,
        check=False,
    )
    if result.returncode != 0:
        raise GitError(f"Cannot find {filepath} at ref {ref}: {result.stderr.strip()}")

    if dry_run:
        line_count = len(result.stdout.splitlines())
        return f"Would restore {filepath} from {ref} ({line_count} lines)"

    Path(full_path).parent.mkdir(parents=True, exist_ok=True)
    with open(full_path, "w") as fh:
        fh.write(result.stdout)
    logger.info("Restored %s from %s", filepath, ref)
    return f"Restored {filepath} from {ref}"


# ── CLI ────────────────────────────────────────────────────────────────


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hl git",
        description="Git integration for hledger journal files.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            examples:
              hl git status                           show journal file status
              hl git commit -m "March import"         commit journal changes
              hl git commit -m "test" --dry-run       preview without committing
              hl git log                              recent journal commits
              hl git log -n 5                         last 5 commits
              hl git diff                             diff working tree vs HEAD
              hl git diff HEAD~3                      diff against 3 commits back
              hl git restore HEAD~1 data/2026.journal restore a file from history
        """),
    )
    sub = parser.add_subparsers(dest="action", help="git action to perform")

    # status
    sub.add_parser("status", help="show journal file status")

    # commit
    p_commit = sub.add_parser("commit", help="commit journal changes")
    p_commit.add_argument("-m", "--message", required=True, help="commit message")
    p_commit.add_argument(
        "--dry-run", action="store_true", help="preview without committing"
    )

    # log
    p_log = sub.add_parser("log", help="show recent journal commits")
    p_log.add_argument(
        "-n", "--count", type=int, default=DEFAULT_LOG_COUNT,
        help=f"number of commits to show (default: {DEFAULT_LOG_COUNT})",
    )

    # diff
    p_diff = sub.add_parser("diff", help="diff journal files against a ref")
    p_diff.add_argument(
        "ref", nargs="?", default="HEAD", help="git ref to diff against (default: HEAD)"
    )

    # restore
    p_restore = sub.add_parser("restore", help="restore a file from history")
    p_restore.add_argument("ref", help="git ref to restore from")
    p_restore.add_argument("file", help="journal file path to restore")
    p_restore.add_argument(
        "--dry-run", action="store_true", help="preview without overwriting"
    )
    p_restore.add_argument(
        "--yes", "-y", action="store_true",
        help="skip confirmation prompt (required for non-TTY)",
    )

    parser.add_argument(
        "--verbose", "-v", action="store_true", help="enable debug logging"
    )
    return parser


def _format_log_entry(entry: LogEntry) -> str:
    """Format a single log entry for terminal display."""
    files = ", ".join(entry.files) if entry.files else ""
    header = f"\033[33m{entry.short_hash}\033[0m {entry.message}"
    meta = f"  {entry.author} — {entry.date}"
    if files:
        meta += f"\n  {files}"
    return f"{header}\n{meta}"


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    setup_logging(__name__, verbose=getattr(args, "verbose", False))

    if not args.action:
        parser.print_help()
        return 0

    try:
        if args.action == "status":
            print(journal_status())
            return 0

        if args.action == "commit":
            result = commit_journal(args.message, dry_run=args.dry_run)
            if result is None:
                print("Nothing to commit — journal files are clean.")
                return 0
            prefix = "[DRY RUN] " if args.dry_run else ""
            print(f"{prefix}[OK] {result.hash}: {result.message} ({result.files_changed} file(s))")
            return 0

        if args.action == "log":
            entries = journal_log(args.count)
            if not entries:
                print("No journal commits found.")
                return 0
            for entry in entries:
                print(_format_log_entry(entry))
                print()
            return 0

        if args.action == "diff":
            output = journal_diff(args.ref)
            print(output)
            return 0

        if args.action == "restore":
            if not args.yes and sys.stdin.isatty():
                answer = input(
                    f"Restore {args.file} from {args.ref}? [y/N] "
                )
                if answer.lower() not in ("y", "yes"):
                    print("Aborted.")
                    return 130
            elif not args.yes:
                print(
                    "Error: --yes required for non-interactive restore.",
                    file=sys.stderr,
                )
                return 1
            msg = journal_restore(args.ref, args.file, dry_run=args.dry_run)
            print(msg)
            return 0

    except GitError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nAborted.", file=sys.stderr)
        return 130

    return 0


if __name__ == "__main__":
    sys.exit(main())
