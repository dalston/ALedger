#!/usr/bin/env python3
"""hl_backup -- Backup and rotate hledger journal files.

Create timestamped backups of journal and rules files, list available
backups, and rotate old copies beyond a retention limit.

    hl backup                         backup the active journal
    hl backup --list                  show available backups
    hl backup --rotate --max-count 10 remove oldest beyond limit
    hl backup --all                   backup journal + rules + budget
"""
from __future__ import annotations

import argparse
import logging
import os
import shutil
import sys
import textwrap
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from hl.hl_csv import resolve_journal, setup_logging

__all__ = [
    "BackupError",
    "BackupInfo",
    "backup_file",
    "backup_journal",
    "list_backups",
    "rotate_backups",
    "main",
]

logger = logging.getLogger(__name__)

# ── Constants ──────────────────────────────────────────────────────────

DEFAULT_BACKUP_DIR = "data/backups"
DEFAULT_MAX_COUNT = 10
BACKUP_SUFFIX = ".bak"
BACKUP_TARGETS_ALL = ["data/", "budget/", "rules/", "main.journal"]


# ── Exceptions ─────────────────────────────────────────────────────────


class BackupError(Exception):
    """Raised when a backup operation fails."""


# ── Data Classes ───────────────────────────────────────────────────────


@dataclass
class BackupInfo:
    """Metadata about a backup file."""
    path: str
    original_name: str
    timestamp: str
    size_bytes: int

    @property
    def size_human(self) -> str:
        """Format size in human-readable units."""
        size = Decimal(self.size_bytes)
        for unit in ("B", "KB", "MB", "GB"):
            if size < 1024:
                return f"{size:.1f} {unit}" if unit != "B" else f"{size} {unit}"
            size = size / 1024
        return f"{size:.1f} TB"


# ── Core Functions ─────────────────────────────────────────────────────


def backup_file(
    source: str,
    backup_dir: str = DEFAULT_BACKUP_DIR,
    *,
    dry_run: bool = False,
) -> str:
    """Create a timestamped backup of a single file.

    Returns the backup destination path.
    Raises ``BackupError`` if the source doesn't exist.
    """
    src = Path(source)
    if not src.exists():
        raise BackupError(f"Source file not found: {source}")
    if not src.is_file():
        raise BackupError(f"Source is not a file: {source}")

    now = datetime.now(timezone.utc)
    timestamp = now.strftime("%Y%m%d-%H%M%S%f")
    dest_name = f"{src.stem}.{timestamp}{BACKUP_SUFFIX}"
    dest_dir = Path(backup_dir)
    dest = dest_dir / dest_name

    if dry_run:
        logger.info("Would backup %s -> %s", src, dest)
        return str(dest)

    dest_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(str(src), str(dest))
    logger.info("Backed up %s -> %s", src, dest)
    return str(dest)


def backup_journal(
    journal_path: str | None = None,
    backup_dir: str = DEFAULT_BACKUP_DIR,
    *,
    include_all: bool = False,
    dry_run: bool = False,
) -> list[str]:
    """Backup journal files.

    When *include_all* is True, also backs up budget/ and rules/ files.
    Returns a list of backup destination paths.
    """
    jpath = journal_path or resolve_journal(required=False) or "main.journal"

    targets: list[str] = []
    base_dir = str(Path(jpath).parent) if Path(jpath).parent != Path(".") else "."

    if Path(jpath).is_file():
        targets.append(jpath)

    if include_all:
        for pattern_dir in ("data", "budget", "rules"):
            d = Path(base_dir) / pattern_dir if base_dir != "." else Path(pattern_dir)
            if d.is_dir():
                for f in sorted(d.rglob("*")):
                    if f.is_file() and not f.name.endswith(BACKUP_SUFFIX):
                        targets.append(str(f))
    else:
        data_dir = Path(base_dir) / "data" if base_dir != "." else Path("data")
        if data_dir.is_dir():
            for f in sorted(data_dir.glob("*.journal")):
                if not f.name.endswith(BACKUP_SUFFIX):
                    targets.append(str(f))

    if not targets:
        raise BackupError("No files found to backup")

    results: list[str] = []
    for t in targets:
        dest = backup_file(t, backup_dir, dry_run=dry_run)
        results.append(dest)
    return results


def list_backups(
    backup_dir: str = DEFAULT_BACKUP_DIR,
) -> list[BackupInfo]:
    """List available backups sorted by timestamp (newest first).

    Returns a list of ``BackupInfo`` objects.
    """
    d = Path(backup_dir)
    if not d.is_dir():
        return []

    backups: list[BackupInfo] = []
    for f in sorted(d.iterdir(), reverse=True):
        if f.is_file() and f.name.endswith(BACKUP_SUFFIX):
            parts = f.stem.rsplit(".", 1)
            original = parts[0] if len(parts) == 2 else f.stem
            timestamp = parts[1] if len(parts) == 2 else ""
            backups.append(BackupInfo(
                path=str(f),
                original_name=original,
                timestamp=timestamp,
                size_bytes=f.stat().st_size,
            ))
    return backups


def rotate_backups(
    backup_dir: str = DEFAULT_BACKUP_DIR,
    max_count: int = DEFAULT_MAX_COUNT,
    *,
    dry_run: bool = False,
) -> list[str]:
    """Remove oldest backups beyond *max_count*.

    Groups by original filename and keeps only *max_count* most recent
    per group.  Returns list of removed file paths.
    """
    d = Path(backup_dir)
    if not d.is_dir():
        return []

    groups: dict[str, list[Path]] = {}
    for f in d.iterdir():
        if f.is_file() and f.name.endswith(BACKUP_SUFFIX):
            parts = f.stem.rsplit(".", 1)
            original = parts[0] if len(parts) == 2 else f.stem
            groups.setdefault(original, []).append(f)

    removed: list[str] = []
    for original, files in groups.items():
        files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        for old in files[max_count:]:
            if dry_run:
                logger.info("Would remove %s", old)
            else:
                old.unlink()
                logger.info("Removed %s", old)
            removed.append(str(old))
    return removed


# ── CLI ────────────────────────────────────────────────────────────────


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hl backup",
        description="Backup and rotate hledger journal files.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            examples:
              hl backup                           backup journal data files
              hl backup --all                     backup journal + rules + budget
              hl backup --list                    show available backups
              hl backup --rotate                  remove backups beyond limit
              hl backup --rotate --max-count 5    keep only 5 per file
              hl backup --dry-run                 preview without changes
        """),
    )
    parser.add_argument(
        "-f", "--file", default=None,
        help="journal file (default: auto-detect)",
    )
    parser.add_argument(
        "--dir", dest="backup_dir", default=DEFAULT_BACKUP_DIR,
        help=f"backup directory (default: {DEFAULT_BACKUP_DIR})",
    )
    parser.add_argument(
        "--all", action="store_true",
        help="backup journal + rules + budget files",
    )
    parser.add_argument(
        "--list", action="store_true", dest="list_backups",
        help="list available backups",
    )
    parser.add_argument(
        "--rotate", action="store_true",
        help="remove oldest backups beyond --max-count",
    )
    parser.add_argument(
        "--max-count", type=int, default=DEFAULT_MAX_COUNT,
        help=f"max backups to keep per file (default: {DEFAULT_MAX_COUNT})",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="preview changes without modifying files",
    )
    parser.add_argument(
        "--verbose", "-v", action="store_true",
        help="enable debug logging",
    )
    return parser


def _format_backup_list(backups: list[BackupInfo]) -> str:
    """Format backup list for terminal display."""
    if not backups:
        return "No backups found."
    lines = [f"{'Timestamp':<20} {'Original':<30} {'Size':>10}"]
    lines.append("-" * 62)
    for b in backups:
        lines.append(f"{b.timestamp:<20} {b.original_name:<30} {b.size_human:>10}")
    lines.append(f"\n{len(backups)} backup(s) total")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    setup_logging(__name__, verbose=args.verbose)

    try:
        if args.list_backups:
            backups = list_backups(args.backup_dir)
            print(_format_backup_list(backups))
            return 0

        if args.rotate:
            removed = rotate_backups(
                args.backup_dir, args.max_count, dry_run=args.dry_run,
            )
            if not removed:
                print("Nothing to rotate.")
            else:
                prefix = "[DRY RUN] " if args.dry_run else ""
                print(f"{prefix}Removed {len(removed)} backup(s).")
            return 0

        results = backup_journal(
            args.file,
            args.backup_dir,
            include_all=args.all,
            dry_run=args.dry_run,
        )
        prefix = "[DRY RUN] " if args.dry_run else ""
        print(f"{prefix}[OK] Backed up {len(results)} file(s) to {args.backup_dir}/")
        return 0

    except BackupError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nAborted.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
