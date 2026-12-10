#!/usr/bin/env python3
"""hl_reconcile -- Compare bank CSV running balances against journal balances.

Parses the CSV Balance column and computes the journal's running balance for
a bank account, then flags discrepancies between the two.  Supports both a
batch report and an ncurses side-by-side comparison view.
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
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from hl.hl_csv import (
    ZERO,
    csv_date_to_iso,
    parse_amount,
    resolve_journal,
    setup_logging,
)
from hl.hl_curses_ui import check_term_size, draw_size_warning

__all__ = [
    "CsvEntry",
    "JournalPosting",
    "Discrepancy",
    "parse_csv",
    "parse_journal_postings",
    "compute_running_balance",
    "find_discrepancies",
    "run_batch",
    "run_interactive",
    "main",
]

logger = logging.getLogger(__name__)

_CENT = Decimal("0.01")
_FALLBACK_ACCOUNT = "assets:bank:checking"


def _default_account() -> str:
    """Read the primary ledger account from import config, or fall back."""
    try:
        from hl.hl_import_config import load_import_config

        cfg = load_import_config()
        for inst in cfg.get("institutions", {}).values():
            for acct in inst.get("accounts", []):
                if acct.get("type") == "checking":
                    la = acct.get("ledger_account")
                    if la:
                        return la
            la = inst.get("ledger_account")
            if la:
                return la
        lf = cfg.get("ledger_account")
        if lf:
            return lf
    except (ImportError, OSError, KeyError, ValueError):
        pass
    return _FALLBACK_ACCOUNT


# ── Data classes ──────────────────────────────────────────────────────

@dataclass
class CsvEntry:
    line_number: int
    date: str
    date_iso: str
    description: str
    amount: Decimal
    balance: Decimal


@dataclass
class JournalPosting:
    date: str
    description: str
    account: str
    amount: Decimal
    line_number: int


@dataclass
class Discrepancy:
    date: str
    csv_balance: Decimal
    journal_balance: Decimal
    difference: Decimal
    csv_entry: CsvEntry | None = None
    detail: str = ""


# ── Parsing ───────────────────────────────────────────────────────────

def parse_csv(filepath: str) -> list[CsvEntry]:
    entries: list[CsvEntry] = []
    try:
        with open(filepath, "r", newline="") as f:
            reader = csv.DictReader(f)
            for i, row in enumerate(reader, 2):
                date_raw = row.get("Date", "").strip()
                entries.append(
                    CsvEntry(
                        line_number=i,
                        date=date_raw,
                        date_iso=csv_date_to_iso(date_raw),
                        description=row.get("Description", "").strip(),
                        amount=parse_amount(row.get("Amount", "0")),
                        balance=parse_amount(row.get("Balance", "0")),
                    )
                )
    except OSError as exc:
        logger.error("Failed to read CSV %s: %s", filepath, exc)
        print(f"Error: Cannot read {filepath}: {exc}", file=sys.stderr)
        raise SystemExit(1)
    entries.sort(key=lambda e: (e.date_iso, e.line_number))
    return entries


def parse_journal_postings(filepath: str, account: str) -> list[JournalPosting]:
    postings: list[JournalPosting] = []
    current_date = ""
    current_desc = ""
    current_line = 0
    try:
        with open(filepath, "r") as f:
            for i, line in enumerate(f, 1):
                stripped = line.rstrip()
                m = re.match(r"^(\d{4}-\d{2}-\d{2})\s+(.+)$", stripped)
                if m:
                    current_date = m.group(1)
                    current_desc = m.group(2)
                    current_line = i
                elif stripped and (
                    stripped.startswith(" ") or stripped.startswith("\t")
                ):
                    posting_text = stripped.strip()
                    if account in posting_text:
                        amt_match = re.search(
                            r"\$\s*(-?[\d,]+\.?\d*)", posting_text
                        )
                        if amt_match:
                            try:
                                amt = Decimal(
                                    amt_match.group(1).replace(",", "")
                                )
                            except InvalidOperation:
                                continue
                            postings.append(
                                JournalPosting(
                                    date=current_date,
                                    description=current_desc,
                                    account=account,
                                    amount=amt,
                                    line_number=current_line,
                                )
                            )
    except OSError as exc:
        logger.error("Failed to read journal %s: %s", filepath, exc)
        print(f"Error: Cannot read {filepath}: {exc}", file=sys.stderr)
        raise SystemExit(1)
    postings.sort(key=lambda p: (p.date, p.line_number))
    return postings


# ── Analysis ──────────────────────────────────────────────────────────

def compute_running_balance(postings: list[JournalPosting]) -> dict[str, Decimal]:
    balance = ZERO
    daily: dict[str, Decimal] = {}
    for p in postings:
        balance += p.amount
        daily[p.date] = balance.quantize(_CENT, rounding=ROUND_HALF_UP)
    return daily


def find_discrepancies(
    csv_entries: list[CsvEntry],
    journal_postings: list[JournalPosting],
) -> list[Discrepancy]:
    journal_daily = compute_running_balance(journal_postings)

    csv_daily: dict[str, CsvEntry] = {}
    for e in csv_entries:
        csv_daily[e.date_iso] = e

    all_dates = sorted(set(list(csv_daily.keys()) + list(journal_daily.keys())))
    discrepancies: list[Discrepancy] = []

    for date in all_dates:
        csv_bal = csv_daily[date].balance if date in csv_daily else None
        jrn_bal = journal_daily.get(date)

        if csv_bal is not None and jrn_bal is not None:
            diff = (csv_bal - jrn_bal).quantize(_CENT, rounding=ROUND_HALF_UP)
            if abs(diff) > _CENT:
                discrepancies.append(
                    Discrepancy(
                        date=date,
                        csv_balance=csv_bal,
                        journal_balance=jrn_bal,
                        difference=diff,
                        csv_entry=csv_daily.get(date),
                        detail="balance mismatch",
                    )
                )
        elif csv_bal is not None and jrn_bal is None:
            discrepancies.append(
                Discrepancy(
                    date=date,
                    csv_balance=csv_bal,
                    journal_balance=ZERO,
                    difference=csv_bal,
                    csv_entry=csv_daily.get(date),
                    detail="date only in CSV",
                )
            )
        elif jrn_bal is not None and csv_bal is None:
            discrepancies.append(
                Discrepancy(
                    date=date,
                    csv_balance=ZERO,
                    journal_balance=jrn_bal,
                    difference=-jrn_bal,
                    detail="date only in journal",
                )
            )

    return discrepancies


# ── Batch mode ────────────────────────────────────────────────────────

def run_batch(
    csv_path: str, journal_path: str, account: str, verbose: bool,
    search: str = "",
) -> int:
    """Print reconciliation report.  Returns 0 on success."""
    start = time.time()
    csv_entries = parse_csv(csv_path)
    postings = parse_journal_postings(journal_path, account)
    if search:
        search_pat = re.compile(re.escape(search), re.IGNORECASE)
        csv_entries = [e for e in csv_entries if search_pat.search(e.description)]
        postings = [p for p in postings if search_pat.search(p.description)]
    discrepancies = find_discrepancies(csv_entries, postings)

    journal_daily = compute_running_balance(postings)
    csv_daily: dict[str, Decimal] = {}
    for e in csv_entries:
        csv_daily[e.date_iso] = e.balance

    print(f"CSV: {csv_path} ({len(csv_entries)} entries)")
    print(f"Journal: {journal_path}")
    print(f"Account: {account}")
    print(f"Journal postings: {len(postings)}")
    print()

    if verbose:
        all_dates = sorted(
            set(list(csv_daily.keys()) + list(journal_daily.keys()))
        )
        print(
            f"{'Date':<12} {'CSV Balance':>14} {'Journal Balance':>16} {'Diff':>10}"
        )
        print("-" * 54)
        for date in all_dates:
            cb = csv_daily.get(date)
            jb = journal_daily.get(date)
            cb_str = f"${cb:,.2f}" if cb is not None else "-"
            jb_str = f"${jb:,.2f}" if jb is not None else "-"
            diff = (cb or ZERO) - (jb or ZERO)
            diff_str = f"${diff:,.2f}" if abs(diff) > _CENT else "OK"
            flag = " ***" if abs(diff) > _CENT else ""
            print(
                f"{date:<12} {cb_str:>14} {jb_str:>16} {diff_str:>10}{flag}"
            )
        print()

    if discrepancies:
        print(f"=== DISCREPANCIES ({len(discrepancies)}) ===")
        for d in discrepancies:
            print(
                f"  {d.date}: CSV=${d.csv_balance:,.2f}  "
                f"Journal=${d.journal_balance:,.2f}  "
                f"Diff=${d.difference:,.2f}  ({d.detail})"
            )
    else:
        print("No discrepancies found. CSV and journal balances match.")

    elapsed = time.time() - start
    print("\n--- Summary ---")
    print(f"CSV entries: {len(csv_entries)}")
    print(f"Journal postings: {len(postings)}")
    print(
        f"Dates compared: "
        f"{len(set(list(csv_daily.keys()) + list(journal_daily.keys())))}"
    )
    print(f"Discrepancies: {len(discrepancies)}")
    print(f"Time: {elapsed:.2f}s")
    return 0


# ── Interactive (ncurses) mode ────────────────────────────────────────

def run_interactive(
    csv_path: str, journal_path: str, account: str,
    search: str = "",
) -> int:
    """Launch ncurses side-by-side reconciliation.  Returns 0 on success."""
    csv_entries = parse_csv(csv_path)
    postings = parse_journal_postings(journal_path, account)
    if search:
        search_pat = re.compile(re.escape(search), re.IGNORECASE)
        csv_entries = [e for e in csv_entries if search_pat.search(e.description)]
        postings = [p for p in postings if search_pat.search(p.description)]
    journal_daily = compute_running_balance(postings)

    csv_daily: dict[str, CsvEntry] = {}
    for e in csv_entries:
        csv_daily[e.date_iso] = e

    all_dates = sorted(set(list(csv_daily.keys()) + list(journal_daily.keys())))

    rows: list[tuple[str, Decimal | None, Decimal | None, Decimal]] = []
    for date in all_dates:
        cb = csv_daily[date].balance if date in csv_daily else None
        jb = journal_daily.get(date)
        diff = ((cb or ZERO) - (jb or ZERO)).quantize(
            _CENT, rounding=ROUND_HALF_UP
        )
        rows.append((date, cb, jb, diff))

    disc_count = sum(1 for _, _, _, d in rows if abs(d) > _CENT)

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

        current = 0

        while True:
            stdscr.clear()
            h, w = stdscr.getmaxyx()
            if not check_term_size(stdscr):
                draw_size_warning(stdscr)
                key = stdscr.getch()
                continue

            title = (
                f" hl reconcile | {len(rows)} dates"
                f" | {disc_count} discrepancies "
            )
            stdscr.addstr(0, 0, title[: w - 1], curses.A_REVERSE)

            header = (
                f"{'Date':<12} {'CSV Balance':>14}"
                f" {'Journal':>14} {'Diff':>12} {'Status':>8}"
            )
            stdscr.addstr(
                2, 0, header[: w - 1], curses.A_BOLD | curses.color_pair(4)
            )
            stdscr.addstr(3, 0, "-" * min(62, w - 1), curses.A_DIM)

            row_y = 4
            visible = h - 7
            start_idx = max(0, current - visible // 2)
            end_idx = min(len(rows), start_idx + visible)

            for idx in range(start_idx, end_idx):
                if row_y >= h - 3:
                    break
                date, cb, jb, diff = rows[idx]
                is_sel = idx == current

                cb_str = f"${cb:,.2f}" if cb is not None else "-"
                jb_str = f"${jb:,.2f}" if jb is not None else "-"
                diff_str = f"${diff:,.2f}" if abs(diff) > _CENT else ""
                status = "MISMATCH" if abs(diff) > _CENT else "OK"

                line = (
                    f"{date:<12} {cb_str:>14}"
                    f" {jb_str:>14} {diff_str:>12} {status:>8}"
                )

                attr = curses.A_NORMAL
                if is_sel:
                    attr |= curses.A_REVERSE
                if abs(diff) > _CENT:
                    attr |= curses.color_pair(2)
                elif cb is not None and jb is not None:
                    attr |= curses.color_pair(1)

                stdscr.addstr(row_y, 0, line[: w - 1], attr)
                row_y += 1

                if is_sel and date in csv_daily:
                    e = csv_daily[date]
                    detail = (
                        f"  CSV L{e.line_number}:"
                        f" {e.description[:50]} amt={e.amount:,.2f}"
                    )
                    if row_y < h - 3:
                        stdscr.addstr(
                            row_y, 0, detail[: w - 1], curses.color_pair(3)
                        )
                        row_y += 1

            help_text = (
                " \u2191\u2193/jk:navigate"
                "  n:next-mismatch  p:prev-mismatch  q:quit "
            )
            if h > 3:
                stdscr.addstr(h - 1, 0, help_text[: w - 1], curses.A_REVERSE)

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
                if bstate & curses.BUTTON4_PRESSED:
                    current = max(current - 3, 0)
                elif bstate & curses.BUTTON5_PRESSED:
                    current = min(current + 3, len(rows) - 1)
                elif bstate & curses.BUTTON1_CLICKED:
                    row_y_start = 4
                    if row_y_start <= my < h - 3:
                        idx = start_idx + (my - row_y_start)
                        if 0 <= idx < len(rows):
                            current = idx
            elif key == curses.KEY_DOWN or key == ord("j"):
                current = min(current + 1, len(rows) - 1)
            elif key == curses.KEY_UP or key == ord("k"):
                current = max(current - 1, 0)
            elif key == curses.KEY_NPAGE:
                current = min(current + 20, len(rows) - 1)
            elif key == curses.KEY_PPAGE:
                current = max(current - 20, 0)
            elif key == ord("n"):
                for i in range(current + 1, len(rows)):
                    if abs(rows[i][3]) > _CENT:
                        current = i
                        break
            elif key == ord("p"):
                for i in range(current - 1, -1, -1):
                    if abs(rows[i][3]) > _CENT:
                        current = i
                        break

    curses.wrapper(draw)
    print(f"\n{disc_count} discrepancies across {len(rows)} dates")
    return 0


# ── CLI ───────────────────────────────────────────────────────────────

def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hl_reconcile",
        description="Reconcile bank CSV balances against journal balances.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            examples:
              hl reconcile export.csv -f main.journal                 # batch report
              hl reconcile export.csv -f main.journal --verbose       # detailed table
              hl reconcile export.csv --interactive                   # ncurses view
              hl reconcile export.csv -a assets:bank:checking         # different account
        """),
    )
    parser.add_argument("csv_file", help="bank CSV file with balance column")
    parser.add_argument("-f", "--file", help="path to hledger journal file")
    parser.add_argument(
        "-a",
        "--account",
        default=None,
        help="account to reconcile (default: from import config)",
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
        help="no-op (report only, files are never modified)",
    )
    parser.add_argument(
        "--verbose", "-v", action="store_true", help="enable debug logging"
    )
    parser.add_argument("--search", default="",
                        help="filter transactions by description text")
    return parser


def main(argv: list[str] | None = None) -> int:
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

    account = args.account or _default_account()

    try:
        if args.interactive:
            return run_interactive(args.csv_file, journal, account,
                                   search=args.search)
        return run_batch(args.csv_file, journal, account, args.verbose,
                         search=args.search)
    except KeyboardInterrupt:
        print("\nAborted.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
