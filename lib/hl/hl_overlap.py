#!/usr/bin/env python3
"""hl_overlap -- compare CSV records against journal entries to find overlaps.

Provides the content-aware duplicate detection that hledger's date-based import
mechanism lacks.  Compares CSV rows to journal transactions by date, amount, and
description (with fuzzy matching) to find records that already exist.
"""
from __future__ import annotations

import argparse
import csv
import curses
import logging
import os
import re
import sys
import textwrap
import time
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from difflib import SequenceMatcher
from typing import Optional

from hl.hl_csv import csv_date_to_iso, resolve_journal, setup_logging

__all__ = [
    "CsvRecord",
    "JournalTxn",
    "OverlapMatch",
    "parse_csv",
    "parse_journal",
    "find_overlaps",
    "find_manual_overlaps",
    "run_batch",
    "run_interactive",
    "main",
]

logger = logging.getLogger(__name__)

_ZERO = Decimal("0")
_CENT = Decimal("0.01")


# ── Data models ───────────────────────────────────────────────────────


@dataclass
class CsvRecord:
    """A single CSV row with its ISO-normalized date."""

    line_number: int
    date: str
    date_iso: str
    description: str
    amount: str
    raw_line: dict

    @property
    def clean_amount(self) -> str:
        return self.amount.replace("$", "").replace(",", "").strip()

    @property
    def normalized_desc(self) -> str:
        return " ".join(self.description.lower().split())


@dataclass
class JournalTxn:
    """A journal transaction with postings and raw lines."""

    date: str
    description: str
    postings: list = field(default_factory=list)
    amounts: list = field(default_factory=list)
    line_number: int = 0
    raw_lines: list = field(default_factory=list)
    is_manual: bool = False
    manual_note: str = ""

    @property
    def normalized_desc(self) -> str:
        # Strip trailing tag comment if present
        desc = self.description
        if ";" in desc:
            desc = desc.split(";", 1)[0]
        return " ".join(desc.lower().split())


@dataclass
class OverlapMatch:
    """A matched pair of CSV record and journal transaction."""

    csv_record: CsvRecord
    journal_txn: JournalTxn
    confidence: float
    match_type: str
    action: str = "skip"


# ── Parsing ───────────────────────────────────────────────────────────


def parse_csv(filepath: str) -> list[CsvRecord]:
    """Read a bank CSV export and return a list of :class:`CsvRecord`."""
    records: list[CsvRecord] = []
    try:
        with open(filepath, "r", newline="") as f:
            reader = csv.DictReader(f)
            for i, row in enumerate(reader, 2):
                date_raw = row.get("Date", "").strip()
                records.append(
                    CsvRecord(
                        line_number=i,
                        date=date_raw,
                        date_iso=csv_date_to_iso(date_raw),
                        description=row.get("Description", "").strip(),
                        amount=row.get("Amount", "").strip(),
                        raw_line=row,
                    )
                )
    except OSError as e:
        logger.error("Failed to read CSV %s: %s", filepath, e)
        print(f"Error: Cannot read CSV file: {filepath}: {e}", file=sys.stderr)
        raise SystemExit(1)
    return records


def parse_journal(filepath: str) -> list[JournalTxn]:
    """Parse a journal file into transaction records with postings."""
    transactions: list[JournalTxn] = []
    current: Optional[JournalTxn] = None
    try:
        f = open(filepath, "r")
    except OSError as e:
        logger.error("Failed to read journal %s: %s", filepath, e)
        print(f"Error: Cannot read journal file: {filepath}: {e}", file=sys.stderr)
        raise SystemExit(1)
    with f:
        for i, line in enumerate(f, 1):
            stripped = line.rstrip()
            m = re.match(r"^(\d{4}-\d{2}-\d{2})\s+(.+)$", stripped)
            if m:
                if current:
                    transactions.append(current)
                desc_full = m.group(2)
                is_manual = False
                manual_note = ""
                if ";" in desc_full:
                    _, _, comment = desc_full.partition(";")
                    if re.search(r"\bmanual:true\b", comment):
                        is_manual = True
                    note_m = re.search(r"\bnote:([^,;]+)", comment)
                    if note_m:
                        manual_note = note_m.group(1).strip()
                current = JournalTxn(
                    date=m.group(1),
                    description=desc_full,
                    line_number=i,
                    raw_lines=[line],
                    is_manual=is_manual,
                    manual_note=manual_note,
                )
            elif current and stripped and (stripped.startswith(" ") or stripped.startswith("\t")):
                current.postings.append(stripped.strip())
                if ";" in stripped:
                    _, _, pcomment = stripped.partition(";")
                    if re.search(r"\bmanual:true\b", pcomment):
                        current.is_manual = True
                    if not current.manual_note:
                        note_m = re.search(r"\bnote:([^,;]+)", pcomment)
                        if note_m:
                            current.manual_note = note_m.group(1).strip()
                amt_match = re.search(r"[\$]?\s*-?[\d,]+\.?\d*", stripped)
                if amt_match:
                    current.amounts.append(
                        amt_match.group().replace(",", "").replace("$", "").strip()
                    )
                current.raw_lines.append(line)
            elif current and not stripped:
                current.raw_lines.append(line)
            else:
                if current:
                    transactions.append(current)
                    current = None
    if current:
        transactions.append(current)
    return transactions


# ── Overlap detection ─────────────────────────────────────────────────


def find_overlaps(
    csv_records: list[CsvRecord],
    journal_txns: list[JournalTxn],
    threshold: float = 0.80,
    reconcile_manual: str = "prompt",
) -> list[OverlapMatch]:
    """Find CSV records that already exist in the journal.

    Returns a list of :class:`OverlapMatch` for records above *threshold*.

    When the matched journal transaction has ``is_manual=True``, the resulting
    match's ``action`` field is set per *reconcile_manual*:
      ``"replace"`` -> action="replace"
      ``"keep"``    -> action="skip"
      ``"prompt"``  -> action="prompt"
    Otherwise action defaults to ``"skip"`` (the historical behaviour).
    """
    by_date: dict[str, list[JournalTxn]] = {}
    for t in journal_txns:
        by_date.setdefault(t.date, []).append(t)

    matches: list[OverlapMatch] = []
    for rec in csv_records:
        candidates = by_date.get(rec.date_iso, [])
        best_match: Optional[OverlapMatch] = None
        best_conf = 0.0

        for txn in candidates:
            try:
                csv_amt = Decimal(rec.clean_amount) if rec.clean_amount else _ZERO
            except InvalidOperation:
                csv_amt = _ZERO
            for ta in txn.amounts:
                try:
                    j_amt = Decimal(ta)
                except (InvalidOperation, ValueError):
                    continue
                if abs(csv_amt - j_amt) < _CENT or abs(csv_amt + j_amt) < _CENT:
                    desc_sim = SequenceMatcher(
                        None, rec.normalized_desc, txn.normalized_desc
                    ).ratio()
                    conf = 0.5 + desc_sim * 0.5
                    if conf > best_conf:
                        best_conf = conf
                        match_type = "exact" if desc_sim > 0.95 else "fuzzy"
                        best_match = OverlapMatch(
                            csv_record=rec,
                            journal_txn=txn,
                            confidence=conf,
                            match_type=match_type,
                        )

        if best_match and best_conf >= threshold:
            if best_match.journal_txn.is_manual:
                if reconcile_manual == "replace":
                    best_match.action = "replace"
                elif reconcile_manual == "keep":
                    best_match.action = "skip"
                else:
                    best_match.action = "prompt"
            matches.append(best_match)

    return matches


def find_manual_overlaps(
    journal,
    csv_rows,
    policy: str = "prompt",
    threshold: float = 0.80,
):
    """Find imported CSV rows that match pre-existing manual journal txns.

    Parameters
    ----------
    journal:
        Either a path to a journal file (str) or an iterable of
        :class:`JournalTxn` instances.
    csv_rows:
        Iterable of :class:`CsvRecord` (or duck-compatible objects with
        ``date``/``date_iso``/``amount``/``clean_amount``/``description``).
    policy:
        ``"replace"`` | ``"keep"`` | ``"prompt"`` — how to resolve a
        confirmed match.
    threshold:
        Minimum token-set similarity (0.0–1.0) required for a fuzzy
        match.  Defaults to 0.80.

    Returns
    -------
    list[ReconcileResult]
        One entry per CSV row that matched a manual journal txn within
        the date/amount/description window.  Best (highest-confidence)
        manual txn wins per CSV row.
    """
    # Lazy import to avoid import cycles at module load time.
    from hl.hl_reconcile_manual import (
        ReconcileAction,
        reconcile_manual_overlap,
    )

    if isinstance(journal, str):
        try:
            txns = parse_journal(journal)
        except OSError as exc:
            logger.error("cannot read journal %s: %s", journal, exc)
            raise
    else:
        txns = list(journal)

    manual_txns = [t for t in txns if getattr(t, "is_manual", False)]
    if not manual_txns:
        return []

    results = []
    matchable = {
        ReconcileAction.REPLACE,
        ReconcileAction.KEEP,
        ReconcileAction.PROMPT,
    }
    for row in csv_rows:
        best = None
        for txn in manual_txns:
            r = reconcile_manual_overlap(txn, row, policy)
            if r.action not in matchable:
                continue
            if r.confidence < threshold:
                continue
            if best is None or r.confidence > best.confidence:
                best = r
        if best is not None:
            results.append(best)
    return results


# ── Batch mode ────────────────────────────────────────────────────────


def run_batch(
    csv_path: str,
    journal_path: str,
    threshold: float,
    *,
    verbose: bool = False,
) -> int:
    """Report overlaps between CSV and journal.  Returns exit code."""
    start = time.time()
    records = parse_csv(csv_path)
    txns = parse_journal(journal_path)
    matches = find_overlaps(records, txns, threshold)

    exact = [m for m in matches if m.match_type == "exact"]
    fuzzy = [m for m in matches if m.match_type == "fuzzy"]
    new_records = len(records) - len(matches)

    print(f"CSV: {csv_path} ({len(records)} records)")
    print(f"Journal: {journal_path} ({len(txns)} transactions)")
    print()

    if exact:
        print(f"=== EXACT OVERLAPS ({len(exact)}) ===")
        for m in exact:
            print(
                f"  CSV L{m.csv_record.line_number}: {m.csv_record.date} "
                f"{m.csv_record.description[:50]} {m.csv_record.clean_amount}"
            )
            print(
                f"  JRN L{m.journal_txn.line_number}: {m.journal_txn.date} "
                f"{m.journal_txn.description[:50]}"
            )
            if verbose:
                for p in m.journal_txn.postings:
                    print(f"        {p}")
            print()

    if fuzzy:
        print(f"=== FUZZY OVERLAPS ({len(fuzzy)}) ===")
        for m in fuzzy:
            print(
                f"  CSV L{m.csv_record.line_number}: {m.csv_record.date} "
                f"{m.csv_record.description[:50]} {m.csv_record.clean_amount}"
            )
            print(
                f"  JRN L{m.journal_txn.line_number}: {m.journal_txn.date} "
                f"{m.journal_txn.description[:50]}"
            )
            print(f"  Confidence: {m.confidence:.0%}")
            if verbose:
                for p in m.journal_txn.postings:
                    print(f"        {p}")
            print()

    elapsed = time.time() - start
    print("--- Summary ---")
    print(f"CSV records: {len(records)}")
    print(f"Journal transactions: {len(txns)}")
    print(f"Exact overlaps: {len(exact)}")
    print(f"Fuzzy overlaps: {len(fuzzy)}")
    print(f"New records (safe to import): {new_records}")
    print(f"Time: {elapsed:.2f}s")
    return 0


# ── Interactive (ncurses) mode ────────────────────────────────────────


def run_interactive(
    csv_path: str,
    journal_path: str,
    threshold: float,
) -> int:
    """Launch ncurses side-by-side comparison of overlaps.  Returns exit code."""
    records = parse_csv(csv_path)
    txns = parse_journal(journal_path)
    matches = find_overlaps(records, txns, threshold)

    if not matches:
        print("No overlaps found. All CSV records appear new.")
        return 0

    def draw(stdscr):
        curses.use_default_colors()
        curses.init_pair(1, curses.COLOR_GREEN, -1)
        curses.init_pair(2, curses.COLOR_RED, -1)
        curses.init_pair(3, curses.COLOR_YELLOW, -1)
        curses.init_pair(4, curses.COLOR_CYAN, -1)

        current = 0

        while True:
            stdscr.clear()
            h, w = stdscr.getmaxyx()
            half_w = w // 2

            exact_count = sum(1 for m in matches if m.match_type == "exact")
            fuzzy_count = len(matches) - exact_count
            title = (
                f" hl overlap | {len(matches)} overlaps "
                f"({exact_count} exact, {fuzzy_count} fuzzy) | "
                f"{len(records)} CSV records "
            )
            stdscr.addstr(0, 0, title[: w - 1], curses.A_REVERSE)

            stdscr.addstr(
                2, 0, "CSV RECORD"[: half_w - 1], curses.A_BOLD | curses.color_pair(4)
            )
            stdscr.addstr(
                2, half_w, "JOURNAL ENTRY"[: half_w - 1], curses.A_BOLD | curses.color_pair(4)
            )

            row_y = 4
            visible = min(len(matches), (h - 8) // 6)
            start_idx = max(0, current - visible // 2)
            end_idx = min(len(matches), start_idx + visible)

            for idx in range(start_idx, end_idx):
                if row_y >= h - 3:
                    break
                m = matches[idx]
                is_sel = idx == current

                tag = "EXACT" if m.match_type == "exact" else f"FUZZY {m.confidence:.0%}"
                marker = ">>>" if is_sel else "   "
                header = f"{marker} Match {idx + 1}/{len(matches)} [{tag}]"
                attr = curses.A_BOLD if is_sel else curses.A_DIM
                color = (
                    curses.color_pair(2) if m.match_type == "exact" else curses.color_pair(3)
                )
                stdscr.addstr(row_y, 0, header[: w - 1], attr | color)
                row_y += 1

                csv_line = f"L{m.csv_record.line_number}: {m.csv_record.date}"
                jrn_line = f"L{m.journal_txn.line_number}: {m.journal_txn.date}"
                stdscr.addstr(row_y, 0, csv_line[: half_w - 1])
                stdscr.addstr(row_y, half_w, jrn_line[: half_w - 1])
                row_y += 1

                csv_desc = m.csv_record.description[: half_w - 2]
                jrn_desc = m.journal_txn.description[: half_w - 2]
                stdscr.addstr(row_y, 0, csv_desc, curses.A_NORMAL)
                stdscr.addstr(row_y, half_w, jrn_desc, curses.A_NORMAL)
                row_y += 1

                csv_amt = f"  {m.csv_record.clean_amount}"
                jrn_amts = "  " + ", ".join(m.journal_txn.amounts[:3])
                stdscr.addstr(row_y, 0, csv_amt[: half_w - 1], curses.color_pair(1))
                stdscr.addstr(row_y, half_w, jrn_amts[: half_w - 1], curses.color_pair(1))
                row_y += 1

                if is_sel:
                    for p in m.journal_txn.postings[:4]:
                        if row_y >= h - 3:
                            break
                        stdscr.addstr(
                            row_y, half_w, f"  {p}"[: half_w - 1], curses.A_DIM
                        )
                        row_y += 1

                row_y += 1

            new_count = len(records) - len(matches)
            status = f" {new_count} of {len(records)} CSV records are NEW (safe to import) "
            if h > 3:
                stdscr.addstr(
                    h - 2, 0, status[: w - 1], curses.color_pair(1) | curses.A_BOLD
                )

            help_text = " ↑↓/jk:navigate  PgUp/PgDn:page  q:quit "
            stdscr.addstr(h - 1, 0, help_text[: w - 1], curses.A_REVERSE)

            stdscr.refresh()
            key = stdscr.getch()

            if key == ord("q") or key == 27:
                break
            elif key == curses.KEY_DOWN or key == ord("j"):
                current = min(current + 1, len(matches) - 1)
            elif key == curses.KEY_UP or key == ord("k"):
                current = max(current - 1, 0)
            elif key == curses.KEY_NPAGE:
                current = min(current + 10, len(matches) - 1)
            elif key == curses.KEY_PPAGE:
                current = max(current - 10, 0)

    curses.wrapper(draw)
    new_count = len(records) - len(matches)
    print(f"\n{len(matches)} overlaps found, {new_count} new records")
    return 0


# ── CLI ───────────────────────────────────────────────────────────────


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hl_overlap",
        description="Compare CSV records against journal entries to find overlaps.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            Provides content-aware duplicate detection that hledger's date-based
            import mechanism lacks.  Compares by date, amount, and description.

            examples:
              %(prog)s export.csv -f main.journal        # report overlaps
              %(prog)s export.csv --interactive           # ncurses review
              %(prog)s export.csv -t 0.90 --verbose      # strict matching
              %(prog)s export.csv --batch                 # batch report only
        """),
    )
    parser.add_argument("csv_file", help="bank CSV file to check")
    parser.add_argument("-f", "--file", help="path to hledger journal file")
    parser.add_argument(
        "-t",
        "--threshold",
        type=float,
        default=0.80,
        help="match confidence threshold 0-1 (default: 0.80)",
    )
    parser.add_argument(
        "--interactive",
        "-i",
        action="store_true",
        help="launch ncurses side-by-side comparison",
    )
    parser.add_argument(
        "--batch",
        action="store_true",
        help="batch mode (default if not interactive)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="no-op (report only — file is never modified)",
    )
    parser.add_argument("--verbose", "-v", action="store_true", help="enable debug logging")
    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        parser = _build_parser()
        args = parser.parse_args(argv)
        setup_logging(__name__, verbose=args.verbose)

        if not os.path.isfile(args.csv_file):
            print(f"Error: CSV file not found: {args.csv_file}", file=sys.stderr)
            return 1

        journal = resolve_journal(args.file)
        if not os.path.isfile(journal):
            print(f"Error: Journal file not found: {journal}", file=sys.stderr)
            return 1

        if args.interactive:
            return run_interactive(args.csv_file, journal, args.threshold)
        else:
            return run_batch(args.csv_file, journal, args.threshold, verbose=args.verbose)
    except KeyboardInterrupt:
        print("\nAborted.", file=sys.stderr)
        return 130
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    sys.exit(main())
