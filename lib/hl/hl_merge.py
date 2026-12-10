#!/usr/bin/env python3
"""hl_merge -- merge overlapping bank CSV downloads into one deduplicated file.

Matches rows across multiple CSV files by date+description+amount fingerprint,
deduplicates, and outputs a single chronologically sorted CSV.
"""
from __future__ import annotations

import argparse
import csv
import logging
import os
import sys
import textwrap
import time
from dataclasses import dataclass
from typing import IO, Optional

from hl.hl_csv import CSV_COLUMNS, setup_logging, write_atomic

__all__ = [
    "CsvRow",
    "parse_csv",
    "merge_rows",
    "write_csv",
    "run_batch",
    "main",
]

logger = logging.getLogger(__name__)


# ── Data model ────────────────────────────────────────────────────────


@dataclass
class CsvRow:
    """A single row from a bank CSV export."""

    source_file: str
    line_number: int
    date: str
    description: str
    check_number: str
    amount: str
    balance: str
    order: str

    @property
    def clean_description(self) -> str:
        return " ".join(self.description.split())

    @property
    def clean_amount(self) -> str:
        return self.amount.replace("$", "").strip()

    @property
    def fingerprint(self) -> str:
        return f"{self.date}|{self.clean_amount}|{self.clean_description}"

    @property
    def sort_key(self) -> tuple:
        parts = self.date.split("/")
        if len(parts) == 3:
            return (parts[2], parts[0].zfill(2), parts[1].zfill(2), self.clean_description)
        return (self.date, self.clean_description)


# ── CSV parsing ───────────────────────────────────────────────────────


def parse_csv(filepath: str) -> list[CsvRow]:
    """Read a bank CSV export and return a list of :class:`CsvRow`."""
    rows: list[CsvRow] = []
    try:
        with open(filepath, "r", newline="") as f:
            reader = csv.DictReader(f)
            for i, row in enumerate(reader, 2):
                rows.append(
                    CsvRow(
                        source_file=filepath,
                        line_number=i,
                        date=row.get("Date", "").strip(),
                        description=row.get("Description", "").strip(),
                        check_number=row.get("Check_Number", "").strip(),
                        amount=row.get("Amount", "").strip(),
                        balance=row.get("Balance", "").strip(),
                        order=row.get("Order", "").strip(),
                    )
                )
    except OSError as e:
        logger.error("Failed to read CSV %s: %s", filepath, e)
        print(f"Error: Cannot read file: {filepath}: {e}", file=sys.stderr)
        raise SystemExit(1)
    return rows


# ── Merge logic ───────────────────────────────────────────────────────


def merge_rows(
    all_rows: list[CsvRow], *, verbose: bool = False
) -> tuple[list[CsvRow], int, list[tuple[CsvRow, CsvRow]]]:
    """Deduplicate rows by fingerprint and sort chronologically.

    Returns ``(merged, duplicate_count, conflicts)``.  Conflicts are pairs
    of rows with matching fingerprints but different balance values.
    """
    seen: dict[str, CsvRow] = {}
    merged: list[CsvRow] = []
    duplicates = 0
    conflicts: list[tuple[CsvRow, CsvRow]] = []

    for row in all_rows:
        fp = row.fingerprint
        if fp in seen:
            duplicates += 1
            existing = seen[fp]
            if existing.balance != row.balance and row.balance and existing.balance:
                conflicts.append((existing, row))
            if verbose:
                print(
                    f"  Duplicate: {row.source_file}:{row.line_number} "
                    f"matches {existing.source_file}:{existing.line_number}"
                )
        else:
            seen[fp] = row
            merged.append(row)

    merged.sort(key=lambda r: r.sort_key)
    return merged, duplicates, conflicts


# ── CSV output ────────────────────────────────────────────────────────


def write_csv(rows: list[CsvRow], output: IO) -> None:
    """Write merged rows to *output* in standard CSV format."""
    writer = csv.DictWriter(output, fieldnames=CSV_COLUMNS, quoting=csv.QUOTE_ALL)
    writer.writeheader()
    for i, row in enumerate(rows):
        writer.writerow(
            {
                "Date": row.date,
                "Description": row.clean_description,
                "Check_Number": row.check_number,
                "Amount": row.clean_amount,
                "Balance": row.balance.replace("$", "").strip(),
                "Order": str(i),
            }
        )


# ── Batch processing ──────────────────────────────────────────────────


def run_batch(
    csv_files: list[str],
    output_path: Optional[str],
    *,
    dry_run: bool = False,
    verbose: bool = False,
) -> int:
    """Merge *csv_files* and write the result.  Returns exit code."""
    start = time.time()

    all_rows: list[CsvRow] = []
    file_counts: dict[str, int] = {}
    for filepath in csv_files:
        rows = parse_csv(filepath)
        file_counts[filepath] = len(rows)
        all_rows.extend(rows)
        if verbose:
            print(f"Read {len(rows)} rows from {filepath}")

    merged, duplicates, conflicts = merge_rows(all_rows, verbose=verbose)

    if conflicts and verbose:
        print("\n=== BALANCE CONFLICTS ===")
        for a, b in conflicts:
            print(f"  {a.date} {a.clean_description}")
            print(f"    {a.source_file}:{a.line_number} balance={a.balance}")
            print(f"    {b.source_file}:{b.line_number} balance={b.balance}")

    if not dry_run:
        if output_path:
            try:
                write_atomic(output_path, lambda fh: write_csv(merged, fh))
            except OSError as e:
                logger.error("Failed to write %s: %s", output_path, e)
                print(f"Error: Cannot write file: {output_path}: {e}", file=sys.stderr)
                return 1
        else:
            write_csv(merged, sys.stdout)

    elapsed = time.time() - start
    action = "Would write" if dry_run else "Wrote"
    dest = output_path if output_path else "stdout"

    print(f"\n--- Summary ---", file=sys.stderr)
    for filepath, count in file_counts.items():
        print(f"  {os.path.basename(filepath)}: {count} rows", file=sys.stderr)
    print(f"Total input rows: {sum(file_counts.values())}", file=sys.stderr)
    print(f"Duplicates found: {duplicates}", file=sys.stderr)
    print(f"Balance conflicts: {len(conflicts)}", file=sys.stderr)
    print(f"{action}: {len(merged)} rows to {dest}", file=sys.stderr)
    print(f"Time: {elapsed:.2f}s", file=sys.stderr)

    return 0


# ── CLI ───────────────────────────────────────────────────────────────


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hl_merge",
        description="Merge overlapping bank CSV downloads into one deduplicated file.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            Matches rows across multiple CSV files by date+description+amount
            fingerprint, deduplicates, and outputs a single sorted CSV.

            examples:
              %(prog)s jan.csv feb.csv                      # merge to stdout
              %(prog)s jan.csv feb.csv -o merged.csv        # merge to file
              %(prog)s *.csv --dry-run --verbose            # preview merge
              %(prog)s export_0209.csv export_0215.csv -v   # verbose merge
        """),
    )
    parser.add_argument("csv_files", nargs="+", help="CSV files to merge")
    parser.add_argument("-o", "--output", help="output file (default: stdout)")
    parser.add_argument("--dry-run", action="store_true", help="preview merge without writing output")
    parser.add_argument("--verbose", "-v", action="store_true", help="enable debug logging")
    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        parser = _build_parser()
        args = parser.parse_args(argv)
        setup_logging(__name__, verbose=args.verbose)

        for f in args.csv_files:
            if not os.path.isfile(f):
                print(f"Error: File not found: {f}", file=sys.stderr)
                return 1

        return run_batch(args.csv_files, args.output, dry_run=args.dry_run, verbose=args.verbose)
    except KeyboardInterrupt:
        print("\nAborted.", file=sys.stderr)
        return 130
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    sys.exit(main())
