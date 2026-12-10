#!/usr/bin/env python3
"""hl_dedupe -- Scan an hledger journal for duplicate transactions.

Compares transactions by date, amount, and description using exact and fuzzy
matching.  Outputs a report of likely duplicates with confidence scores.
Optionally launches an ncurses interface for interactive review and removal.
"""
from __future__ import annotations

import argparse
import curses
import logging
import os
import re
import sys
import textwrap
import time
from collections import defaultdict
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import IO

from hl.hl_csv import resolve_journal, setup_logging, write_atomic
from hl.hl_curses_ui import check_term_size, draw_size_warning

__all__ = [
    "Transaction",
    "DuplicateGroup",
    "parse_journal",
    "find_exact_duplicates",
    "find_fuzzy_duplicates",
    "remove_transactions",
    "run_batch",
    "run_interactive",
    "main",
]

logger = logging.getLogger(__name__)


# ── Include resolution ────────────────────────────────────────────────

def collect_journal_files(filepath: str) -> list[str]:
    """Return *filepath* plus all files referenced by ``include`` directives.

    Only the immediate includes in *filepath* are followed (one level deep is
    sufficient for the ``main.journal → data/*.journal`` pattern used here).
    Non-existent include paths are silently skipped.
    """
    files: list[str] = []
    base_dir = os.path.dirname(os.path.abspath(filepath))
    include_re = re.compile(r'^\s*include\s+(.+)$')
    has_transactions = False
    includes: list[str] = []
    try:
        with open(filepath, 'r') as fh:
            for line in fh:
                m = include_re.match(line.rstrip())
                if m:
                    includes.append(m.group(1).strip())
                elif re.match(r'^\d{4}-\d{2}-\d{2}\s', line):
                    has_transactions = True
    except OSError:
        return [filepath]

    if has_transactions:
        files.append(filepath)

    for inc in includes:
        inc_path = inc if os.path.isabs(inc) else os.path.join(base_dir, inc)
        if os.path.isfile(inc_path):
            files.append(inc_path)

    if not files:
        files.append(filepath)

    return files


# ── Data classes ──────────────────────────────────────────────────────

@dataclass
class Transaction:
    date: str
    description: str
    postings: list[str] = field(default_factory=list)
    line_number: int = 0
    raw_lines: list[str] = field(default_factory=list)

    @property
    def amounts(self) -> list[str]:
        amts: list[str] = []
        for p in self.postings:
            m = re.search(r'[\$€£]?\s*-?[\d,]+\.?\d*', p)
            if m:
                amts.append(m.group().replace(',', '').replace('$', '').strip())
        return amts

    @property
    def fingerprint(self) -> str:
        return f"{self.date}|{self.description}|{'|'.join(sorted(self.amounts))}"

    def similarity(self, other: Transaction) -> float:
        if self.date != other.date:
            return 0.0
        amt_match = 1.0 if sorted(self.amounts) == sorted(other.amounts) else 0.0
        desc_sim = SequenceMatcher(
            None, self.description.lower(), other.description.lower()
        ).ratio()
        return amt_match * 0.5 + desc_sim * 0.5


@dataclass
class DuplicateGroup:
    transactions: list[Transaction]
    confidence: float
    match_type: str  # 'exact' | 'fuzzy'


# ── Parsing ───────────────────────────────────────────────────────────

def parse_journal(filepath: str) -> list[Transaction]:
    """Parse *filepath* into a list of ``Transaction`` objects."""
    transactions: list[Transaction] = []
    current_txn: Transaction | None = None
    try:
        f = open(filepath, "r")
    except OSError as exc:
        logger.error("Failed to read journal %s: %s", filepath, exc)
        print(f"Error: Cannot read journal file: {filepath}: {exc}", file=sys.stderr)
        raise SystemExit(1)
    with f:
        for i, line in enumerate(f, 1):
            stripped = line.rstrip()
            date_match = re.match(r'^(\d{4}-\d{2}-\d{2})\s+(.+)$', stripped)
            if date_match:
                if current_txn:
                    transactions.append(current_txn)
                current_txn = Transaction(
                    date=date_match.group(1),
                    description=date_match.group(2),
                    line_number=i,
                    raw_lines=[line],
                )
            elif current_txn and stripped and (
                stripped.startswith(" ") or stripped.startswith("\t")
            ):
                current_txn.postings.append(stripped.strip())
                current_txn.raw_lines.append(line)
            elif current_txn and not stripped:
                current_txn.raw_lines.append(line)
            else:
                if current_txn:
                    transactions.append(current_txn)
                    current_txn = None
    if current_txn:
        transactions.append(current_txn)
    return transactions


# ── Duplicate detection ───────────────────────────────────────────────

def find_exact_duplicates(transactions: list[Transaction]) -> list[DuplicateGroup]:
    groups: dict[str, list[Transaction]] = defaultdict(list)
    for txn in transactions:
        groups[txn.fingerprint].append(txn)
    return [
        DuplicateGroup(txns, 1.0, "exact")
        for txns in groups.values()
        if len(txns) > 1
    ]


def find_fuzzy_duplicates(
    transactions: list[Transaction], threshold: float = 0.85
) -> list[DuplicateGroup]:
    groups: list[DuplicateGroup] = []
    n = len(transactions)
    for i in range(n):
        for j in range(i + 1, n):
            if transactions[i].fingerprint == transactions[j].fingerprint:
                continue
            sim = transactions[i].similarity(transactions[j])
            if sim >= threshold:
                groups.append(
                    DuplicateGroup([transactions[i], transactions[j]], sim, "fuzzy")
                )
    return groups


# ── Removal ───────────────────────────────────────────────────────────

def remove_transactions(
    filepath: str,
    line_numbers: set[int],
    dry_run: bool = False,
    verbose: bool = False,
) -> int:
    """Remove transactions starting at *line_numbers* from *filepath*.

    Returns the count of transactions targeted for removal.
    """
    try:
        with open(filepath, "r") as fh:
            lines = fh.readlines()
    except OSError as exc:
        logger.error("Failed to read %s for removal: %s", filepath, exc)
        print(f"Error: Cannot read file: {filepath}: {exc}", file=sys.stderr)
        return 0

    txns = parse_journal(filepath)
    to_remove: set[int] = set()
    for txn in txns:
        if txn.line_number in line_numbers:
            end = txn.line_number - 1 + len(txn.raw_lines)
            for ln in range(txn.line_number - 1, min(end, len(lines))):
                to_remove.add(ln)
            if end < len(lines) and lines[end].strip() == "":
                to_remove.add(end)

    if dry_run:
        if verbose:
            for ln in sorted(to_remove):
                print(f"  Would remove line {ln + 1}: {lines[ln].rstrip()}")
        return len(line_numbers)

    new_lines = [l for i, l in enumerate(lines) if i not in to_remove]

    def _writer(fh: IO) -> None:
        fh.writelines(new_lines)

    try:
        write_atomic(filepath, _writer)
    except OSError as exc:
        logger.error("Failed to write %s: %s", filepath, exc)
        print(f"Error: Cannot write file: {filepath}: {exc}", file=sys.stderr)
        return 0
    return len(line_numbers)


# ── Batch mode ────────────────────────────────────────────────────────

def run_batch(
    filepath: str,
    threshold: float,
    dry_run: bool,
    verbose: bool,
    auto_remove: bool = False,
    search: str = "",
) -> int:
    """Run duplicate scan in batch mode.  Returns 0 on success."""
    start = time.time()
    transactions = parse_journal(filepath)
    if search:
        pat = re.compile(re.escape(search), re.IGNORECASE)
        transactions = [t for t in transactions if pat.search(t.description)]
    exact = find_exact_duplicates(transactions)
    fuzzy = find_fuzzy_duplicates(transactions, threshold)

    total_exact = sum(len(g.transactions) - 1 for g in exact)
    total_fuzzy = len(fuzzy)
    removed = 0

    if verbose or not auto_remove:
        print(f"Journal: {filepath}")
        print(f"Total transactions: {len(transactions)}")
        print(f"Exact duplicate groups: {len(exact)} ({total_exact} extra copies)")
        print(f"Fuzzy matches (>={threshold:.0%}): {total_fuzzy}")
        print()

    if exact:
        print("=== EXACT DUPLICATES ===")
        for i, group in enumerate(exact, 1):
            print(f"\nGroup {i} ({len(group.transactions)} copies):")
            for txn in group.transactions:
                print(f"  Line {txn.line_number}: {txn.date} {txn.description}")
                if verbose:
                    for p in txn.postings:
                        print(f"    {p}")

    if fuzzy:
        print("\n=== FUZZY MATCHES ===")
        for i, group in enumerate(fuzzy, 1):
            print(f"\nMatch {i} (confidence: {group.confidence:.0%}):")
            for txn in group.transactions:
                print(f"  Line {txn.line_number}: {txn.date} {txn.description}")
                if verbose:
                    for p in txn.postings:
                        print(f"    {p}")

    if auto_remove and exact:
        to_remove: set[int] = set()
        for group in exact:
            for txn in group.transactions[1:]:
                to_remove.add(txn.line_number)
        removed = remove_transactions(filepath, to_remove, dry_run, verbose)

    elapsed = time.time() - start
    print("\n--- Summary ---")
    print(f"Scanned: {len(transactions)} transactions")
    print(f"Exact duplicates: {total_exact}")
    print(f"Fuzzy matches: {total_fuzzy}")
    if auto_remove:
        action = "Would remove" if dry_run else "Removed"
        print(f"{action}: {removed} duplicate transactions")
    print(f"Time: {elapsed:.2f}s")
    return 0


# ── Interactive (ncurses) mode ────────────────────────────────────────

def run_interactive(filepath: str, threshold: float, dry_run: bool,
                    search: str = "") -> int:
    """Launch ncurses UI for duplicate review.  Returns 0 on success."""
    transactions = parse_journal(filepath)
    if search:
        pat = re.compile(re.escape(search), re.IGNORECASE)
        transactions = [t for t in transactions if pat.search(t.description)]
    exact = find_exact_duplicates(transactions)
    fuzzy = find_fuzzy_duplicates(transactions, threshold)
    all_groups = exact + fuzzy

    if not all_groups:
        print("No duplicates found.")
        return 0

    marked_for_removal: set[int] = set()

    def draw(stdscr):
        curses.use_default_colors()
        curses.init_pair(1, curses.COLOR_GREEN, -1)
        curses.init_pair(2, curses.COLOR_RED, -1)
        curses.init_pair(3, curses.COLOR_YELLOW, -1)
        curses.init_pair(4, curses.COLOR_CYAN, -1)

        try:
            curses.mousemask(curses.ALL_MOUSE_EVENTS)
        except (AttributeError, curses.error):
            pass

        current_group = 0
        current_item = 0

        while True:
            stdscr.clear()
            h, w = stdscr.getmaxyx()
            if not check_term_size(stdscr):
                draw_size_warning(stdscr)
                key = stdscr.getch()
                continue

            title = (
                f" hl dedupe | {len(all_groups)} groups"
                f" | {len(marked_for_removal)} marked "
            )
            if dry_run:
                title += "| DRY RUN "
            stdscr.addstr(0, 0, title[: w - 1], curses.A_REVERSE)

            group = all_groups[current_group]
            tag = (
                "EXACT"
                if group.match_type == "exact"
                else f"FUZZY {group.confidence:.0%}"
            )
            header = f" Group {current_group + 1}/{len(all_groups)} [{tag}] "
            stdscr.addstr(
                2, 0, header[: w - 1], curses.A_BOLD | curses.color_pair(4)
            )

            row = 4
            for idx, txn in enumerate(group.transactions):
                if row >= h - 3:
                    break
                is_marked = txn.line_number in marked_for_removal
                is_selected = idx == current_item
                prefix = "[-] " if is_marked else "[ ] "
                line = f"{prefix}L{txn.line_number}: {txn.date} {txn.description}"

                attr = curses.A_NORMAL
                if is_selected:
                    attr |= curses.A_REVERSE
                if is_marked:
                    attr |= curses.color_pair(2)

                stdscr.addstr(row, 0, line[: w - 1], attr)
                row += 1

                if is_selected:
                    for p in txn.postings:
                        if row >= h - 3:
                            break
                        pline = f"      {p}"
                        stdscr.addstr(
                            row,
                            0,
                            pline[: w - 1],
                            curses.color_pair(3) if is_selected else curses.A_DIM,
                        )
                        row += 1
                    row += 1

            help_line = (
                " \u2190\u2192:group  \u2191\u2193:item"
                "  SPACE:toggle  a:auto-mark  r:remove  q:quit "
            )
            if h > 3:
                stdscr.addstr(h - 1, 0, help_line[: w - 1], curses.A_REVERSE)

            stdscr.refresh()
            key = stdscr.getch()

            if key == curses.KEY_RESIZE:
                continue
            elif key == ord("q") or key == 27:
                break
            elif key == curses.KEY_MOUSE:
                try:
                    _, mx, my, _, bstate = curses.getmouse()
                except curses.error:
                    continue
                group = all_groups[current_group]
                n_items = len(group.transactions)
                if bstate & curses.BUTTON4_PRESSED:
                    current_item = max(current_item - 1, 0)
                elif bstate & curses.BUTTON5_PRESSED:
                    current_item = min(current_item + 1, n_items - 1)
                elif bstate & curses.BUTTON1_CLICKED:
                    if my >= 4:
                        row_off = 0
                        for ti, txn in enumerate(group.transactions):
                            if 4 + row_off == my:
                                current_item = ti
                                break
                            row_off += 1
                            if ti == current_item:
                                row_off += len(txn.postings) + 1
            elif key == curses.KEY_RIGHT or key == ord("l"):
                current_group = min(current_group + 1, len(all_groups) - 1)
                current_item = 0
            elif key == curses.KEY_LEFT or key == ord("h"):
                current_group = max(current_group - 1, 0)
                current_item = 0
            elif key == curses.KEY_DOWN or key == ord("j"):
                current_item = min(
                    current_item + 1,
                    len(all_groups[current_group].transactions) - 1,
                )
            elif key == curses.KEY_UP or key == ord("k"):
                current_item = max(current_item - 1, 0)
            elif key == ord(" "):
                txn = group.transactions[current_item]
                if txn.line_number in marked_for_removal:
                    marked_for_removal.discard(txn.line_number)
                else:
                    marked_for_removal.add(txn.line_number)
            elif key == ord("a"):
                for g in all_groups:
                    if g.match_type == "exact":
                        for txn in g.transactions[1:]:
                            marked_for_removal.add(txn.line_number)
            elif key == ord("r"):
                if marked_for_removal:
                    remove_transactions(filepath, marked_for_removal, dry_run)
                    break

        return marked_for_removal

    result = curses.wrapper(draw)
    n = len(result) if result else 0
    action = "Would remove" if dry_run else "Removed"
    print(f"\n{action}: {n} transactions")
    return 0


# ── CLI ───────────────────────────────────────────────────────────────

def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hl_dedupe",
        description="Scan an hledger journal for duplicate transactions.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            examples:
              hl dedupe -f main.journal                  # report duplicates
              hl dedupe -f main.journal --batch --auto   # auto-remove exact dupes
              hl dedupe -f main.journal --interactive    # ncurses review UI
              hl dedupe --dry-run --auto                 # preview removals
        """),
    )
    parser.add_argument("-f", "--file", help="path to hledger journal file")
    parser.add_argument(
        "-t",
        "--threshold",
        type=float,
        default=0.85,
        help="fuzzy match threshold 0-1 (default: 0.85)",
    )
    parser.add_argument(
        "--batch", action="store_true", help="batch mode, no interactive prompts"
    )
    parser.add_argument(
        "--interactive",
        "-i",
        action="store_true",
        help="launch ncurses interface for review",
    )
    parser.add_argument(
        "--auto",
        action="store_true",
        help="automatically remove exact duplicates (keeps first)",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="preview changes without modifying files"
    )
    parser.add_argument(
        "--verbose", "-v", action="store_true", help="enable debug logging"
    )
    parser.add_argument(
        "--search", default="",
        help="filter transactions by description text",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    setup_logging(__name__, verbose=args.verbose)

    filepath = resolve_journal(args.file)
    if not os.path.isfile(filepath):
        print(f"Error: File not found: {filepath}", file=sys.stderr)
        return 1

    journal_files = collect_journal_files(filepath)
    if len(journal_files) > 1:
        print(f"Following includes in {filepath}:")
        for jf in journal_files:
            print(f"  {jf}")
        print()

    try:
        if args.interactive:
            if len(journal_files) == 1:
                return run_interactive(journal_files[0], args.threshold,
                                       args.dry_run, search=args.search)
            # Interactive mode: process each file in turn
            for jf in journal_files:
                print(f"\n=== {jf} ===")
                rc = run_interactive(jf, args.threshold, args.dry_run,
                                     search=args.search)
                if rc not in (0, 130):
                    return rc
            return 0

        rc = 0
        for jf in journal_files:
            result = run_batch(
                jf, args.threshold, args.dry_run, args.verbose, args.auto,
                search=args.search,
            )
            if result != 0:
                rc = result
        return rc
    except KeyboardInterrupt:
        print("\nAborted.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
