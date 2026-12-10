#!/usr/bin/env python3
"""hl_csv -- shared CSV and file utilities for the hl toolkit.

Centralizes common patterns used across multiple hl modules:

- Date format conversion (MM/DD/YYYY → YYYY-MM-DD)
- Amount parsing (currency strings → Decimal)
- Atomic file writes (tempfile + rename)
- File logging setup (deferred directory creation)
- Standard CSV column name constants
"""
from __future__ import annotations

import argparse
import logging
import os
import re
import sys
import tempfile
import textwrap
from decimal import Decimal, InvalidOperation
from typing import IO, Callable, Optional

__all__ = [
    "COL_DATE",
    "COL_DESCRIPTION",
    "COL_CHECK_NUMBER",
    "COL_AMOUNT",
    "COL_BALANCE",
    "COL_ORDER",
    "CSV_COLUMNS",
    "ZERO",
    "csv_date_to_iso",
    "CURRENCY_SYMBOLS",
    "strip_currency",
    "parse_amount",
    "write_atomic",
    "setup_logging",
    "resolve_journal",
]

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Standard CSV column names (Prosperity Bank export format)
# ---------------------------------------------------------------------------

COL_DATE = "Date"
COL_DESCRIPTION = "Description"
COL_CHECK_NUMBER = "Check_Number"
COL_AMOUNT = "Amount"
COL_BALANCE = "Balance"
COL_ORDER = "Order"

CSV_COLUMNS = [COL_DATE, COL_DESCRIPTION, COL_CHECK_NUMBER, COL_AMOUNT, COL_BALANCE, COL_ORDER]

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

ZERO = Decimal("0")

CURRENCY_SYMBOLS = re.compile(r"[\$\u00a3\u20ac\u00a5\u20b9\u20a1-\u20cf]")  # $, £, €, ¥, ₹, etc.


def strip_currency(s: str) -> str:
    """Remove currency symbols and commas from a string."""
    return CURRENCY_SYMBOLS.sub("", s).replace(",", "").strip()

# ---------------------------------------------------------------------------
# Date conversion
# ---------------------------------------------------------------------------


def csv_date_to_iso(date_str: str) -> str:
    """Convert MM/DD/YYYY to YYYY-MM-DD.

    Returns the input unchanged if it does not match the expected format.
    """
    parts = date_str.split("/")
    if len(parts) == 3:
        return f"{parts[2]}-{parts[0].zfill(2)}-{parts[1].zfill(2)}"
    return date_str


# ---------------------------------------------------------------------------
# Amount parsing
# ---------------------------------------------------------------------------


def parse_amount(s: str) -> Decimal:
    """Parse a currency string like ``$1,234.56`` into a :class:`Decimal`.

    Strips currency symbols (``$``, ``€``, ``£``, ``¥``, ``₹``, etc.)
    and commas.  Returns :data:`ZERO` on empty or unparsable input.
    """
    cleaned = strip_currency(s)
    if not cleaned:
        return ZERO
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        logger.warning("Cannot parse amount: %r", s)
        return ZERO


# ---------------------------------------------------------------------------
# Atomic file writes
# ---------------------------------------------------------------------------


def write_atomic(filepath: str, writer_fn: Callable[[IO], None]) -> None:
    """Write to *filepath* atomically using a temporary file and rename.

    *writer_fn* receives an open file handle and should write all content.
    If anything goes wrong the original file is left untouched.
    """
    target_dir = os.path.dirname(os.path.abspath(filepath)) or "."
    tmp = tempfile.NamedTemporaryFile(
        mode="w", dir=target_dir, delete=False, suffix=".tmp", newline=""
    )
    try:
        writer_fn(tmp)
        tmp.close()
        os.rename(tmp.name, filepath)
    except BaseException:
        tmp.close()
        try:
            os.unlink(tmp.name)
        except OSError:
            logger.debug("Failed to remove temp file %s", tmp.name, exc_info=True)
        raise


# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

_LOG_CONFIGURED = False


def setup_logging(
    name: str,
    *,
    verbose: bool = False,
    log_dir: Optional[str] = None,
) -> logging.Logger:
    """Configure logging for a CLI module.

    Sets up both file logging (to ``logs/ledger.log``) and console logging.
    The *verbose* flag controls console level (DEBUG vs WARNING).
    File logging is always at INFO level.

    Directory creation is deferred until this function is actually called,
    avoiding side effects at import time.
    """
    global _LOG_CONFIGURED

    mod_logger = logging.getLogger(name)

    if not _LOG_CONFIGURED:
        if log_dir is None:
            log_dir = os.path.join(
                os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                "logs",
            )
        os.makedirs(log_dir, exist_ok=True)

        root = logging.getLogger()
        root.setLevel(logging.DEBUG)

        fh = logging.FileHandler(os.path.join(log_dir, "ledger.log"))
        fh.setLevel(logging.INFO)
        fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s"))
        root.addHandler(fh)

        ch = logging.StreamHandler()
        ch.setLevel(logging.DEBUG if verbose else logging.WARNING)
        ch.setFormatter(logging.Formatter("%(levelname)s: %(message)s"))
        root.addHandler(ch)

        _LOG_CONFIGURED = True

    return mod_logger


# ---------------------------------------------------------------------------
# Journal resolution (thin wrapper)
# ---------------------------------------------------------------------------


def resolve_journal(args_file: Optional[str] = None, *, required: bool = True) -> Optional[str]:
    """Determine which journal file to use.

    Resolution order:
      1. Explicit *args_file* argument
      2. ``$LEDGER_FILE`` environment variable (must exist on disk)
      3. ``main.journal`` in the current directory
      4. ``main.journal`` in up to 10 parent directories
      5. ``~/.hledger.journal``

    When *required* is ``True`` (default) the process exits with an error
    if no journal is found.  When ``False``, returns ``None`` instead.
    """
    if args_file:
        return args_file
    env = os.environ.get("LEDGER_FILE")
    if env and os.path.isfile(env):
        return env
    if os.path.isfile("main.journal"):
        return "main.journal"
    d = os.getcwd()
    for _ in range(10):
        parent = os.path.dirname(d)
        if parent == d:
            break
        d = parent
        candidate = os.path.join(d, "main.journal")
        if os.path.isfile(candidate):
            return candidate
    home_journal = os.path.expanduser("~/.hledger.journal")
    if os.path.isfile(home_journal):
        return home_journal
    if required:
        print(
            "Error: No journal file specified. Use -f or set $LEDGER_FILE.",
            file=sys.stderr,
        )
        raise SystemExit(1)
    return None


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hl_csv",
        description="Shared CSV and file utilities for the hl toolkit.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            This module provides common functions used by other hl modules:

              csv_date_to_iso   Convert MM/DD/YYYY → YYYY-MM-DD
              parse_amount      Parse currency strings to Decimal
              write_atomic      Safe file writes via tempfile + rename
              setup_logging     Deferred file + console logging setup
              resolve_journal   Find the active journal file

            It is not normally run directly, but can be invoked with --verify
            to confirm the module loads correctly.

            examples:
              python3 -m hl.hl_csv --verify
              python3 -m hl.hl_csv --help
        """),
    )
    parser.add_argument("--verbose", "-v", action="store_true", help="enable debug logging")
    parser.add_argument("--verify", action="store_true", help="verify module loads and run self-tests")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s: %(message)s",
    )

    if args.verify:
        ok = True
        tests = [
            ("csv_date_to_iso('01/15/2026')", csv_date_to_iso("01/15/2026"), "2026-01-15"),
            ("csv_date_to_iso('2026-01-15')", csv_date_to_iso("2026-01-15"), "2026-01-15"),
            ("parse_amount('$1,234.56')", parse_amount("$1,234.56"), Decimal("1234.56")),
            ("parse_amount('')", parse_amount(""), ZERO),
            ("parse_amount('-42.00')", parse_amount("-42.00"), Decimal("-42.00")),
        ]
        for label, got, expected in tests:
            status = "OK" if got == expected else "FAIL"
            if status == "FAIL":
                ok = False
            print(f"  {status}: {label} => {got!r} (expected {expected!r})")

        print(f"\nhl_csv: {'all checks passed' if ok else 'SOME CHECKS FAILED'}")
        return 0 if ok else 1

    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
