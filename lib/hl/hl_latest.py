#!/usr/bin/env python3
"""hl_latest -- Manage hledger .latest import tracking files.

Inspect, reset, and adjust the ``.latest.*`` files that hledger uses to track
the last-imported date for each CSV source, preventing re-import of
already-processed records.  Provides subcommands for batch management and an
ncurses dashboard for interactive review.
"""
from __future__ import annotations

import argparse
import curses
import fnmatch
import glob as _glob
import logging
import os
import shutil
import subprocess
import sys
import textwrap
import time
from dataclasses import dataclass, field

from hl.hl_csv import resolve_journal, setup_logging, write_atomic

__all__ = [
    "LatestFile",
    "find_latest_files",
    "cmd_status",
    "cmd_reset",
    "cmd_set",
    "cmd_catchup",
    "cmd_per_account",
    "run_batch",
    "run_interactive",
    "main",
]

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class LatestFile:
    filepath: str
    source_name: str
    dates: list[str] = field(default_factory=list)

    @property
    def filename(self) -> str:
        return os.path.basename(self.filepath)

    @property
    def latest_date(self) -> str:
        return self.dates[0] if self.dates else "(empty)"

    @property
    def count(self) -> int:
        return len(self.dates)

    @property
    def unique_dates(self) -> list[str]:
        seen: list[str] = []
        for d in self.dates:
            if d not in seen:
                seen.append(d)
        return seen


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------

def find_latest_files(search_dir: str) -> list[LatestFile]:
    results: list[LatestFile] = []
    patterns = [
        os.path.join(search_dir, ".latest.*"),
        os.path.join(search_dir, "**", ".latest.*"),
    ]
    seen: set[str] = set()
    for pattern in patterns:
        for fp in _glob.glob(pattern, recursive=True):
            if fp not in seen and os.path.isfile(fp):
                seen.add(fp)
                source = os.path.basename(fp).replace(".latest.", "", 1)
                lf = LatestFile(filepath=fp, source_name=source)
                try:
                    with open(fp, "r") as f:
                        lf.dates = [line.strip() for line in f if line.strip()]
                except OSError:
                    logger.debug("Failed to read dates from %s", fp, exc_info=True)
                results.append(lf)
    return sorted(results, key=lambda x: x.filepath)


# ---------------------------------------------------------------------------
# Subcommands
# ---------------------------------------------------------------------------

def cmd_status(search_dir: str, verbose: bool) -> None:
    files = find_latest_files(search_dir)
    if not files:
        print(f"No .latest files found in {search_dir}")
        return
    print(f"Found {len(files)} .latest file(s) in {search_dir}\n")
    for lf in files:
        print(f"  {lf.filename}")
        print(f"    Source:      {lf.source_name}")
        print(f"    Latest date: {lf.latest_date}")
        print(f"    Line count:  {lf.count}")
        if verbose and lf.unique_dates:
            print(f"    Dates:       {', '.join(lf.unique_dates)}")
        print()


def cmd_reset(
    search_dir: str, target: str, dry_run: bool, verbose: bool
) -> None:
    files = find_latest_files(search_dir)
    matched = [
        f for f in files if target in f.source_name or target in f.filename
    ]
    if not matched:
        print(f"No .latest files matching '{target}' found.")
        return
    for lf in matched:
        backup = lf.filepath + ".bak"
        if dry_run:
            print(f"Would backup {lf.filepath} -> {backup}")
            print(f"Would delete {lf.filepath}")
        else:
            shutil.copy2(lf.filepath, backup)
            os.remove(lf.filepath)
            print(f"Backed up to {backup}")
            print(f"Removed {lf.filepath}")
        if verbose:
            print(f"  Was tracking: {lf.latest_date} ({lf.count} entries)")


def cmd_set(
    search_dir: str,
    target: str,
    date: str,
    count: int,
    dry_run: bool,
    verbose: bool,
) -> None:
    files = find_latest_files(search_dir)
    matched = [
        f for f in files if target in f.source_name or target in f.filename
    ]
    filepath = matched[0].filepath if matched else os.path.join(
        search_dir, f".latest.{target}"
    )
    content = "\n".join([date] * count) + "\n"

    if dry_run:
        print(f"Would write to {filepath}:")
        print(content.rstrip())
    else:
        if os.path.exists(filepath):
            shutil.copy2(filepath, filepath + ".bak")

        def _writer(fh):
            fh.write(content)

        try:
            write_atomic(filepath, _writer)
        except OSError as exc:
            logger.error("Failed to write %s: %s", filepath, exc)
            print(f"Error: Cannot write file: {filepath}: {exc}", file=sys.stderr)
            raise SystemExit(1)
        print(f"Wrote {filepath}: {date} x{count}")

    if verbose:
        if matched:
            lf = matched[0]
            print(f"  Was: {lf.latest_date} x{lf.count}")
        print(f"  Now: {date} x{count}")


def cmd_catchup(
    search_dir: str,
    csv_file: str,
    rules_file: str | None,
    journal_path: str,
    dry_run: bool,
    verbose: bool,
) -> None:
    cmd = ["hledger", "import", "--catchup", "-f", journal_path, csv_file]
    if rules_file:
        cmd.extend(["--rules-file", rules_file])

    if dry_run:
        print(f"Would run: {' '.join(cmd)}")
        return
    if verbose:
        print(f"Running: {' '.join(cmd)}")

    try:
        result = subprocess.run(cmd, capture_output=True, text=True)
    except OSError as exc:
        logger.error("Failed to run hledger: %s", exc)
        print(f"Error: Cannot run hledger: {exc}", file=sys.stderr)
        raise SystemExit(1)
    if result.stdout:
        print(result.stdout)
    if result.stderr:
        print(result.stderr, file=sys.stderr)
    if result.returncode != 0:
        logger.warning("hledger exited with code %d", result.returncode)
        print(
            f"Error: hledger exited with code {result.returncode}",
            file=sys.stderr,
        )
        raise SystemExit(result.returncode)


# ---------------------------------------------------------------------------
# Per-account most-recent CSV listing (Step 7.3)
# ---------------------------------------------------------------------------

def cmd_per_account(
    downloads_dir: str | None,
    config_path: str | None,
    verbose: bool = False,
) -> None:
    """Print the most-recent CSV for each registered account.

    Scans ``downloads_dir`` for files matching each account's
    ``csv_patterns`` (case-insensitive fnmatch on basenames) and prints
    the newest per account.
    """
    try:
        from hl.hl_accounts import load_accounts
        from hl.hl_import_config import ImportConfigError, load_import_config
    except ImportError as exc:
        print(f"Error: cannot load account registry: {exc}", file=sys.stderr)
        return

    try:
        icfg = load_import_config(config_path)
        accounts = load_accounts(config=icfg)
    except (ImportConfigError, OSError, ValueError) as exc:
        print(f"Error: cannot load import config: {exc}", file=sys.stderr)
        return

    dl_dir = downloads_dir or icfg.get("downloads_dir", "import")
    if not os.path.isdir(dl_dir):
        print(f"Error: downloads dir not found: {dl_dir}", file=sys.stderr)
        return

    if not accounts:
        print("No accounts configured.", file=sys.stderr)
        return

    try:
        entries = [e for e in os.scandir(dl_dir) if e.is_file()]
    except OSError as exc:
        print(f"Error: cannot scan {dl_dir}: {exc}", file=sys.stderr)
        return

    for acct in accounts:
        qual = f"{acct.institution_key}:{acct.account_id}"
        label = f"{acct.name} ({qual})"
        if not acct.csv_patterns:
            print(f"{label}: (no csv_patterns configured)")
            continue
        best = None
        best_mtime = -1.0
        for entry in entries:
            base_lower = entry.name.lower()
            for pat in acct.csv_patterns:
                if fnmatch.fnmatch(base_lower, pat.lower()):
                    try:
                        mtime = entry.stat().st_mtime
                    except OSError:
                        continue
                    if mtime > best_mtime:
                        best_mtime = mtime
                        best = entry
                    break
        if best is None:
            print(f"{label}: (no CSV found)")
        else:
            ts = time.strftime("%Y-%m-%d %H:%M", time.localtime(best_mtime))
            print(f"{label}: {best.name}  ({ts})")


# ---------------------------------------------------------------------------
# Batch mode
# ---------------------------------------------------------------------------

def run_batch(args) -> int:
    """Dispatch subcommands.  Returns 0 on success."""
    start = time.time()
    search_dir = args.dir

    if args.command == "status":
        cmd_status(search_dir, args.verbose)
    elif args.command == "reset":
        cmd_reset(search_dir, args.target, args.dry_run, args.verbose)
    elif args.command == "set":
        cmd_set(
            search_dir,
            args.target,
            args.date,
            args.count,
            args.dry_run,
            args.verbose,
        )
    elif args.command == "catchup":
        journal = resolve_journal(args.file)
        cmd_catchup(
            search_dir,
            args.csv_file,
            args.rules_file,
            journal,
            args.dry_run,
            args.verbose,
        )
    elif args.command == "per-account":
        cmd_per_account(
            getattr(args, "downloads_dir", None),
            getattr(args, "config", None),
            args.verbose,
        )

    elapsed = time.time() - start
    print("\n--- Summary ---")
    print(f"Command: {args.command}")
    print(f"Search directory: {search_dir}")
    print(f"Time: {elapsed:.2f}s")
    return 0


# ---------------------------------------------------------------------------
# Interactive (ncurses) mode
# ---------------------------------------------------------------------------

def run_interactive(search_dir: str, dry_run: bool) -> int:
    """Launch ncurses dashboard for .latest file management.  Returns 0."""
    files = find_latest_files(search_dir)
    if not files:
        print(f"No .latest files found in {search_dir}")
        return 0

    def draw(stdscr):
        nonlocal files
        curses.use_default_colors()
        curses.init_pair(1, curses.COLOR_GREEN, -1)
        curses.init_pair(2, curses.COLOR_RED, -1)
        curses.init_pair(3, curses.COLOR_YELLOW, -1)
        curses.init_pair(4, curses.COLOR_CYAN, -1)

        current = 0
        message = ""

        while True:
            stdscr.clear()
            h, w = stdscr.getmaxyx()

            title = f" hl latest | {len(files)} tracking files "
            if dry_run:
                title += "| DRY RUN "
            stdscr.addstr(0, 0, title[: w - 1], curses.A_REVERSE)

            headers = f"{'Source':<40} {'Latest Date':<14} {'Count':<8}"
            stdscr.addstr(
                2, 0, headers[: w - 1], curses.A_BOLD | curses.color_pair(4)
            )
            stdscr.addstr(3, 0, "-" * min(62, w - 1), curses.A_DIM)

            row_y = 4
            for idx, lf in enumerate(files):
                if row_y >= h - 5:
                    break
                is_sel = idx == current
                line = (
                    f"{lf.source_name:<40}"
                    f" {lf.latest_date:<14} {lf.count:<8}"
                )
                attr = curses.A_REVERSE if is_sel else curses.A_NORMAL
                stdscr.addstr(row_y, 0, line[: w - 1], attr)
                row_y += 1

                if is_sel:
                    detail_y = row_y
                    stdscr.addstr(
                        detail_y,
                        2,
                        f"Path: {lf.filepath}"[: w - 3],
                        curses.A_DIM,
                    )
                    detail_y += 1
                    for d in lf.unique_dates[:5]:
                        count = lf.dates.count(d)
                        stdscr.addstr(
                            detail_y,
                            4,
                            f"{d}  ({count} entries)"[: w - 5],
                            curses.color_pair(3),
                        )
                        detail_y += 1
                    row_y = detail_y + 1

            if message and h > 5:
                stdscr.addstr(
                    h - 3,
                    0,
                    f" {message} "[: w - 1],
                    curses.A_BOLD | curses.color_pair(1),
                )

            help_text = (
                " \u2191\u2193/jk:navigate  d:delete(backup)  q:quit "
            )
            if h > 3:
                stdscr.addstr(h - 1, 0, help_text[: w - 1], curses.A_REVERSE)

            stdscr.refresh()
            key = stdscr.getch()

            if key == ord("q") or key == 27:
                break
            elif key == curses.KEY_DOWN or key == ord("j"):
                current = min(current + 1, len(files) - 1)
                message = ""
            elif key == curses.KEY_UP or key == ord("k"):
                current = max(current - 1, 0)
                message = ""
            elif key == ord("d"):
                lf = files[current]
                if dry_run:
                    message = f"DRY RUN: Would delete {lf.filename}"
                else:
                    backup = lf.filepath + ".bak"
                    shutil.copy2(lf.filepath, backup)
                    os.remove(lf.filepath)
                    message = f"Deleted {lf.filename} (backed up)"
                    files = find_latest_files(search_dir)
                    if not files:
                        break
                    current = min(current, len(files) - 1)

    curses.wrapper(draw)
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hl_latest",
        description="Manage hledger .latest import tracking files.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            examples:
              hl latest status                                # show all .latest files
              hl latest status -d import/ --verbose           # detailed view
              hl latest reset export_0209-YMax.csv            # delete with backup
              hl latest set export_0209-YMax.csv -D 2026-02-09 -n 8
              hl latest catchup import/export.csv -f main.journal
              hl latest per-account                            # most-recent CSV per account
              hl latest --interactive                         # ncurses dashboard
        """),
    )
    parser.add_argument(
        "-d",
        "--dir",
        default="import",
        help="directory to search for .latest files (default: import)",
    )
    parser.add_argument("-f", "--file", help="path to hledger journal file")
    parser.add_argument(
        "--interactive",
        "-i",
        action="store_true",
        help="launch ncurses dashboard",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="preview changes without modifying files",
    )
    parser.add_argument(
        "--verbose", "-v", action="store_true", help="enable debug logging"
    )

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "-d",
        "--dir",
        default="import",
        help="directory to search for .latest files (default: import)",
    )
    common.add_argument("-f", "--file", help="path to hledger journal file")
    common.add_argument(
        "--dry-run",
        action="store_true",
        help="preview changes without modifying files",
    )
    common.add_argument(
        "--verbose", "-v", action="store_true", help="enable debug logging"
    )

    subparsers = parser.add_subparsers(dest="command")

    subparsers.add_parser(
        "status", parents=[common], help="show .latest file status"
    )

    sub_reset = subparsers.add_parser(
        "reset", parents=[common], help="delete .latest file (with backup)"
    )
    sub_reset.add_argument(
        "target", help="source file name or pattern to match"
    )

    sub_set = subparsers.add_parser(
        "set", parents=[common], help="manually set .latest file contents"
    )
    sub_set.add_argument(
        "target", help="source file name or pattern to match"
    )
    sub_set.add_argument(
        "-D", "--date", required=True, help="date to set (YYYY-MM-DD)"
    )
    sub_set.add_argument(
        "-n",
        "--count",
        type=int,
        default=1,
        help="number of entries for that date (default: 1)",
    )

    sub_catchup = subparsers.add_parser(
        "catchup", parents=[common], help="run hledger import --catchup"
    )
    sub_catchup.add_argument("csv_file", help="CSV file to catch up")
    sub_catchup.add_argument("--rules-file", help="hledger rules file")

    sub_pa = subparsers.add_parser(
        "per-account",
        parents=[common],
        help="show most-recent CSV per registered account",
    )
    sub_pa.add_argument(
        "--config", help="path to import.yaml (default: auto-detect)"
    )
    sub_pa.add_argument(
        "--downloads-dir",
        dest="downloads_dir",
        help="override downloads directory (default: from import config)",
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        parser = _build_parser()
        args = parser.parse_args(argv)
        setup_logging(__name__, verbose=args.verbose)

        if args.interactive:
            return run_interactive(args.dir, args.dry_run)
        elif args.command:
            return run_batch(args)
        else:
            cmd_status(args.dir, args.verbose)
            return 0
    except KeyboardInterrupt:
        print("\nAborted.", file=sys.stderr)
        return 130
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    sys.exit(main())
