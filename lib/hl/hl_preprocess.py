#!/usr/bin/env python3
"""hl_preprocess -- clean bank CSV files before hledger import.

Strips dollar signs from amounts, normalizes whitespace in descriptions,
detects duplicate rows within the CSV, and optionally flags records already
present in the journal.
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
from typing import IO, Optional

from hl.hl_csv import CSV_COLUMNS, csv_date_to_iso, resolve_journal, setup_logging, write_atomic

__all__ = [
    "CsvRow",
    "JournalTxn",
    "normalize_headers",
    "parse_csv",
    "parse_journal",
    "detect_intra_duplicates",
    "detect_journal_overlaps",
    "clean_row",
    "write_csv",
    "run_batch",
    "run_interactive",
    "main",
]

logger = logging.getLogger(__name__)

_ZERO = Decimal("0")

# Canonical column names → alias lists (from hl_import_detect)
# Mapping: canonical_name -> list of lowercase aliases
_CANONICAL_ALIASES: dict[str, list[str]] = {
    'Date': [
        'date', 'trans date', 'trans_date', 'transaction date',
        'transaction_date', 'posted date', 'posted_date',
        'posting date', 'posting_date', 'value date', 'value_date',
        'effective date',
    ],
    'Description': [
        'description', 'desc', 'memo', 'narrative', 'details',
        'transaction', 'transaction description',
        'transaction_description',
    ],
    'Check_Number': [
        'check number', 'check_number', 'check', 'cheque',
        'check no', 'check_no', 'cheque number', 'cheque_number',
    ],
    'Amount': [
        'amount', 'total', 'transaction amount',
        'transaction_amount', 'sum', 'value',
    ],
    'Balance': [
        'balance', 'running balance', 'running_balance',
        'available', 'available balance', 'available_balance',
        'ledger balance',
    ],
    'Order': ['order', 'sequence', 'sort order', 'sort_order'],
}

# Extra columns whose values get folded into Description.
_DESCRIPTION_FOLD_ALIASES: dict[str, list[str]] = {
    'payee': [
        'payee', 'merchant', 'vendor', 'name', 'merchant name',
        'merchant_name', 'company', 'store', 'retailer',
    ],
    'notes': [
        'notes', 'note', 'comment', 'comments', 'reference', 'ref',
        'additional info', 'additional_info',
    ],
    'category': [
        'category', 'type', 'transaction type', 'transaction_type',
        'classification', 'expense type', 'expense_type',
    ],
    'product': [
        'product name', 'product_name', 'item',
        'item description',
    ],
}

# Pre-built reverse lookup: lowercase alias -> canonical name
_ALIAS_TO_CANONICAL: dict[str, str] = {}
for _canon, _aliases in _CANONICAL_ALIASES.items():
    for _a in _aliases:
        _ALIAS_TO_CANONICAL[_a] = _canon

# Pre-built reverse lookup: lowercase alias -> fold role
_ALIAS_TO_FOLD: dict[str, str] = {}
for _role, _aliases in _DESCRIPTION_FOLD_ALIASES.items():
    for _a in _aliases:
        _ALIAS_TO_FOLD[_a] = _role


# ── Header normalization ──────────────────────────────────────────────

_FOLD_SENTINEL = "_fold_description"


def normalize_headers(
    raw_headers: list[str],
) -> tuple[dict[str, str], list[str]]:
    """Map raw CSV headers to canonical names and identify fold columns.

    Returns ``(header_map, fold_keys)`` where *header_map* maps each raw
    header string to either a canonical ``CSV_COLUMNS`` name or
    :data:`_FOLD_SENTINEL`, and *fold_keys* lists the raw header names
    whose values should be appended to Description.

    Unknown headers are logged as warnings and omitted from the map.
    """
    header_map: dict[str, str] = {}
    fold_keys: list[str] = []
    for raw in raw_headers:
        key = raw.strip().lower()
        if key in _ALIAS_TO_CANONICAL:
            header_map[raw] = _ALIAS_TO_CANONICAL[key]
        elif key in _ALIAS_TO_FOLD:
            header_map[raw] = _FOLD_SENTINEL
            fold_keys.append(raw)
        else:
            logger.warning(
                "Unknown CSV header %r — column will be dropped", raw,
            )
    return header_map, fold_keys


def _normalize_row(
    raw_row: dict,
    header_map: dict[str, str],
    fold_keys: list[str],
) -> dict:
    """Remap *raw_row* keys to canonical names, folding extras into Description."""
    out: dict[str, str] = {}
    for raw_key, canon in header_map.items():
        if canon == _FOLD_SENTINEL:
            continue
        out[canon] = (raw_row.get(raw_key) or "").strip()

    # Fold designated columns into Description
    desc_parts = [out.get("Description", "")]
    for fk in fold_keys:
        val = (raw_row.get(fk) or "").strip()
        if val and val != desc_parts[0]:
            desc_parts.append(val)
    if len(desc_parts) > 1:
        out["Description"] = " | ".join(p for p in desc_parts if p)

    # Ensure all canonical columns exist
    for col in CSV_COLUMNS:
        out.setdefault(col, "")
    return out


# ── Data models ───────────────────────────────────────────────────────


@dataclass
class CsvRow:
    """A single row from a bank CSV export, with preprocessing metadata."""

    line_number: int
    date: str
    description: str
    check_number: str
    amount: str
    balance: str
    order: str
    raw: dict
    flagged: str = ""
    duplicate_of: int = 0

    @property
    def clean_amount(self) -> str:
        return self.amount.replace("$", "").strip()

    @property
    def clean_description(self) -> str:
        return " ".join(self.description.split())

    @property
    def fingerprint(self) -> str:
        return f"{self.date}|{self.clean_amount}|{self.clean_description}"


@dataclass
class JournalTxn:
    """A minimal transaction parsed from a journal file."""

    date: str
    description: str
    amounts: list = field(default_factory=list)
    line_number: int = 0
    is_manual: bool = False
    manual_note: str = ""

    @property
    def normalized_desc(self) -> str:
        desc = self.description
        if ";" in desc:
            desc = desc.split(";", 1)[0]
        return " ".join(desc.lower().split())


# ── Parsing ───────────────────────────────────────────────────────────


def parse_csv(filepath: str) -> list[CsvRow]:
    """Read a bank CSV export and return a list of :class:`CsvRow`.

    Headers are normalized to canonical names via :func:`normalize_headers`
    so that downstream code always sees ``CSV_COLUMNS`` keys regardless of
    how the bank formats its column names.
    """
    rows: list[CsvRow] = []
    try:
        with open(filepath, "r", newline="") as f:
            reader = csv.DictReader(f)
            header_map, fold_keys = normalize_headers(
                list(reader.fieldnames or []),
            )
            for i, raw_row in enumerate(reader, 2):
                norm = _normalize_row(raw_row, header_map, fold_keys)
                rows.append(
                    CsvRow(
                        line_number=i,
                        date=norm.get("Date", ""),
                        description=norm.get("Description", ""),
                        check_number=norm.get("Check_Number", ""),
                        amount=norm.get("Amount", ""),
                        balance=norm.get("Balance", ""),
                        order=norm.get("Order", ""),
                        raw=norm,
                    )
                )
    except OSError as exc:
        logger.error("Failed to read CSV %s: %s", filepath, exc)
        print(f"Error: Cannot read {filepath}: {exc}", file=sys.stderr)
        raise SystemExit(1)
    return rows


def parse_journal(filepath: str) -> list[JournalTxn]:
    """Parse a journal file into minimal transaction records."""
    transactions: list[JournalTxn] = []
    current: Optional[JournalTxn] = None
    with open(filepath, "r") as f:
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
                    is_manual=is_manual,
                    manual_note=manual_note,
                )
            elif current and stripped and (stripped.startswith(" ") or stripped.startswith("\t")):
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
            elif current and not stripped:
                pass
            else:
                if current:
                    transactions.append(current)
                    current = None
    if current:
        transactions.append(current)
    return transactions


# ── Duplicate / overlap detection ─────────────────────────────────────


def detect_intra_duplicates(rows: list[CsvRow]) -> int:
    """Flag duplicate rows within a single CSV.  Returns count of duplicates."""
    seen: dict[str, int] = {}
    count = 0
    for row in rows:
        fp = row.fingerprint
        if fp in seen:
            row.flagged = "intra-csv-duplicate"
            row.duplicate_of = seen[fp]
            count += 1
        else:
            seen[fp] = row.line_number
    return count


def detect_journal_overlaps(
    rows: list[CsvRow], journal_path: str, threshold: float = 0.85,
    reconcile_manual: str = "prompt",
) -> int:
    """Flag CSV rows that already exist in the journal.  Returns count.

    When the matched journal transaction has ``manual:true`` tag, the
    *reconcile_manual* policy applies:
      ``"keep"``    -> flag normally (skip the imported row)
      ``"replace"`` -> do not flag; flag as 'manual-replace' instead so
                       the import keeps the new row (manual entry remains
                       in journal; user may review/delete manually).
      ``"prompt"``  -> flag as 'manual-overlap' for interactive review.
    """
    txns = parse_journal(journal_path)
    txn_index: dict[str, list[JournalTxn]] = {}
    for t in txns:
        txn_index.setdefault(t.date, []).append(t)

    count = 0
    for row in rows:
        if row.flagged:
            continue
        iso_date = csv_date_to_iso(row.date)
        candidates = txn_index.get(iso_date, [])
        row_amt = row.clean_amount.replace(",", "")
        for t in candidates:
            for ta in t.amounts:
                try:
                    negated = str(-Decimal(row_amt))
                except InvalidOperation:
                    negated = ""
                if ta == row_amt or ta == negated:
                    desc_sim = SequenceMatcher(
                        None, row.clean_description.lower(), t.normalized_desc
                    ).ratio()
                    if desc_sim >= threshold:
                        if t.is_manual:
                            if reconcile_manual == "replace":
                                row.flagged = "manual-replace"
                            elif reconcile_manual == "prompt":
                                row.flagged = "manual-overlap"
                            else:
                                row.flagged = "journal-overlap"
                        else:
                            row.flagged = "journal-overlap"
                        row.duplicate_of = t.line_number
                        count += 1
                        break
            if row.flagged:
                break
    return count


# ── Output ────────────────────────────────────────────────────────────


def clean_row(row: CsvRow) -> dict:
    """Return a cleaned copy of the row's raw dict with only canonical keys."""
    out = {k: v for k, v in row.raw.items() if k in CSV_COLUMNS}
    out["Amount"] = row.clean_amount
    out["Description"] = row.clean_description
    if "Balance" in out:
        out["Balance"] = out["Balance"].replace("$", "").strip()
    return out


def write_csv(rows: list[CsvRow], output: IO, *, include_flagged: bool = False) -> None:
    """Write rows to *output* in standard CSV format."""
    writer = csv.DictWriter(output, fieldnames=CSV_COLUMNS, quoting=csv.QUOTE_ALL)
    writer.writeheader()
    for row in rows:
        if not include_flagged and row.flagged:
            continue
        writer.writerow(clean_row(row))


# ── Batch processing ──────────────────────────────────────────────────


def run_batch(
    csv_path: str,
    journal_path: Optional[str],
    threshold: float,
    *,
    dry_run: bool = False,
    verbose: bool = False,
    output_path: Optional[str] = None,
    keep_flagged: bool = False,
) -> int:
    """Preprocess *csv_path* in batch mode.  Returns exit code."""
    start = time.time()
    rows = parse_csv(csv_path)

    dollar_rows = sum(1 for r in rows if "$" in r.amount)
    whitespace_rows = sum(1 for r in rows if r.description != r.clean_description)
    intra_dupes = detect_intra_duplicates(rows)
    journal_overlaps = 0

    if journal_path and os.path.isfile(journal_path):
        journal_overlaps = detect_journal_overlaps(rows, journal_path, threshold)

    flagged_rows = [r for r in rows if r.flagged]
    clean_rows = [r for r in rows if not r.flagged]

    if verbose:
        print(f"Input: {csv_path} ({len(rows)} rows)")
        if journal_path:
            print(f"Journal: {journal_path}")
        print(f"Dollar signs to strip: {dollar_rows}")
        print(f"Descriptions to normalize: {whitespace_rows}")
        print(f"Intra-CSV duplicates: {intra_dupes}")
        print(f"Journal overlaps: {journal_overlaps}")
        print()

    if flagged_rows and verbose:
        print("=== FLAGGED ROWS ===")
        for r in flagged_rows:
            reason = r.flagged
            ref = f" (dup of line {r.duplicate_of})" if r.duplicate_of else ""
            print(
                f"  Line {r.line_number}: {r.date} {r.clean_description} "
                f"{r.clean_amount} [{reason}{ref}]"
            )
        print()

    if not dry_run:
        if output_path:
            try:
                write_atomic(
                    output_path,
                    lambda fh: write_csv(rows, fh, include_flagged=keep_flagged),
                )
            except OSError as exc:
                logger.error("Failed to write output %s: %s", output_path, exc)
                print(f"Error: Cannot write {output_path}: {exc}", file=sys.stderr)
                return 1
        else:
            write_csv(rows, sys.stdout, include_flagged=keep_flagged)

    elapsed = time.time() - start
    dest = output_path if output_path else "stdout"
    action = "Would write" if dry_run else "Wrote"
    out_count = len(rows) if keep_flagged else len(clean_rows)
    print(f"\n--- Summary ---", file=sys.stderr)
    print(f"Input rows: {len(rows)}", file=sys.stderr)
    print(f"Dollar signs stripped: {dollar_rows}", file=sys.stderr)
    print(f"Descriptions normalized: {whitespace_rows}", file=sys.stderr)
    print(f"Intra-CSV duplicates: {intra_dupes}", file=sys.stderr)
    print(f"Journal overlaps: {journal_overlaps}", file=sys.stderr)
    print(f"Flagged: {len(flagged_rows)}", file=sys.stderr)
    print(f"{action}: {out_count} rows to {dest}", file=sys.stderr)
    print(f"Time: {elapsed:.2f}s", file=sys.stderr)
    return 0


# ── Interactive (ncurses) mode ────────────────────────────────────────


def run_interactive(
    csv_path: str,
    journal_path: Optional[str],
    threshold: float,
    *,
    dry_run: bool = False,
    output_path: Optional[str] = None,
) -> int:
    """Launch an ncurses interface for reviewing flagged rows.  Returns exit code."""
    rows = parse_csv(csv_path)
    detect_intra_duplicates(rows)
    if journal_path and os.path.isfile(journal_path):
        detect_journal_overlaps(rows, journal_path, threshold)

    flagged = [r for r in rows if r.flagged]
    if not flagged:
        print("No flagged rows found. CSV is clean.")
        return 0

    keep = set(r.line_number for r in flagged)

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

            removed = len(flagged) - len(keep)
            title = (
                f" hl preprocess | {len(flagged)} flagged | "
                f"{removed} will be removed "
            )
            if dry_run:
                title += "| DRY RUN "
            stdscr.addstr(0, 0, title[: w - 1], curses.A_REVERSE)

            row_y = 2
            visible_start = max(0, current - (h - 6) // 2)
            for idx in range(visible_start, len(flagged)):
                if row_y >= h - 4:
                    break
                r = flagged[idx]
                is_kept = r.line_number in keep
                is_selected = idx == current

                status = "[keep] " if is_kept else "[REMOVE]"
                line = (
                    f"{status} L{r.line_number}: {r.date} "
                    f"{r.clean_description[:40]} {r.clean_amount}"
                )

                attr = curses.A_NORMAL
                if is_selected:
                    attr |= curses.A_REVERSE
                if not is_kept:
                    attr |= curses.color_pair(2)

                stdscr.addstr(row_y, 0, line[: w - 1], attr)
                row_y += 1

                if is_selected:
                    detail = f"  Reason: {r.flagged}"
                    if r.duplicate_of:
                        detail += f" (ref line {r.duplicate_of})"
                    if row_y < h - 4:
                        stdscr.addstr(row_y, 0, detail[: w - 1], curses.color_pair(3))
                        row_y += 1

            help_text = " ↑↓/jk:navigate  SPACE:toggle  a:remove-all  n:keep-all  w:write  q:quit "
            if h > 3:
                stdscr.addstr(h - 1, 0, help_text[: w - 1], curses.A_REVERSE)

            stdscr.refresh()
            key = stdscr.getch()

            if key == ord("q") or key == 27:
                return None
            elif key == curses.KEY_DOWN or key == ord("j"):
                current = min(current + 1, len(flagged) - 1)
            elif key == curses.KEY_UP or key == ord("k"):
                current = max(current - 1, 0)
            elif key == ord(" "):
                r = flagged[current]
                if r.line_number in keep:
                    keep.discard(r.line_number)
                else:
                    keep.add(r.line_number)
            elif key == ord("a"):
                keep.clear()
            elif key == ord("n"):
                for r in flagged:
                    keep.add(r.line_number)
            elif key == ord("w"):
                return keep

    result = curses.wrapper(draw)
    if result is None:
        print("Cancelled.")
        return 0

    removed_lines = set(r.line_number for r in flagged if r.line_number not in result)
    output_rows = [r for r in rows if r.line_number not in removed_lines]

    if not dry_run:
        if output_path:
            try:
                write_atomic(
                    output_path,
                    lambda fh: write_csv(output_rows, fh, include_flagged=True),
                )
            except OSError as exc:
                logger.error("Failed to write output %s: %s", output_path, exc)
                print(f"Error: Cannot write {output_path}: {exc}", file=sys.stderr)
                return 1
        else:
            write_csv(output_rows, sys.stdout, include_flagged=True)

    action = "Would write" if dry_run else "Wrote"
    print(f"\n{action}: {len(output_rows)} rows ({len(removed_lines)} removed)")
    return 0


# ── CLI ───────────────────────────────────────────────────────────────


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hl_preprocess",
        description="Clean bank CSV files before hledger import.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            Strips dollar signs, normalizes whitespace, detects duplicates,
            and optionally flags records already in the journal.

            examples:
              %(prog)s export.csv                        # clean to stdout
              %(prog)s export.csv -o cleaned.csv         # write to file
              %(prog)s export.csv -f main.journal        # check journal overlaps
              %(prog)s export.csv --interactive          # ncurses review
              %(prog)s export.csv --dry-run --verbose    # preview changes
        """),
    )
    parser.add_argument("csv_file", help="bank CSV file to preprocess")
    parser.add_argument("-f", "--file", help="path to hledger journal file")
    parser.add_argument("-o", "--output", help="output file (default: stdout)")
    parser.add_argument(
        "-t",
        "--threshold",
        type=float,
        default=0.85,
        help="fuzzy match threshold for journal comparison (default: 0.85)",
    )
    parser.add_argument(
        "--interactive",
        "-i",
        action="store_true",
        help="launch ncurses interface for reviewing flagged rows",
    )
    parser.add_argument(
        "--keep-flagged",
        action="store_true",
        help="include flagged rows in output (batch mode)",
    )
    parser.add_argument("--dry-run", action="store_true", help="preview changes without writing output")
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

        journal = resolve_journal(args.file, required=False)

        if args.interactive:
            return run_interactive(
                args.csv_file,
                journal,
                args.threshold,
                dry_run=args.dry_run,
                output_path=args.output,
            )
        else:
            return run_batch(
                args.csv_file,
                journal,
                args.threshold,
                dry_run=args.dry_run,
                verbose=args.verbose,
                output_path=args.output,
                keep_flagged=args.keep_flagged,
            )
    except KeyboardInterrupt:
        print("\nAborted.", file=sys.stderr)
        return 130
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    sys.exit(main())
