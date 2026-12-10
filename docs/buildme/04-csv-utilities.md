# 04 — CSV Utilities

Shared CSV and file utilities (`lib/hl/hl_csv.py`, ~272 lines). This module provides the common foundation used by all import pipeline tools.

---

## Module Signature

```python
"""hl_csv — Shared CSV/file utilities for the hledger toolkit.

Usage as library:
    from hl.hl_csv import parse_amount, csv_date_to_iso, resolve_journal

Usage from CLI:
    python -m hl.hl_csv --verify    # run self-tests on conversion functions
"""
from __future__ import annotations

__all__ = [
    "csv_date_to_iso",
    "parse_amount",
    "write_atomic",
    "setup_logging",
    "resolve_journal",
    "main",
]
```

No dependencies on other `hl` modules.

---

## Prosperity Bank CSV Format

The CSV format is specific to Prosperity Bank. All import pipeline tools expect these columns:

| Column | Index | Example |
|--------|-------|---------|
| Date | 0 | `01/15/2026` |
| Description | 1 | `Debit Card - Sig Walmart.com BENTONVILLE AR #1919 #0` |
| Check_Number | 2 | `` (usually empty) |
| Amount | 3 | `"-$90.41"` or `"$3,500.00"` |
| Balance | 4 | `"$1,234.56"` |
| Order | 5 | `1` |

### Column Constants

```python
Date = "Date"
Description = "Description"
Check_Number = "Check Number"
Amount = "Amount"
Balance = "Balance"
Order = "Order"
```

### Important: The CSV has a header row that must be skipped (`skip 1` in rules file).

---

## Date Conversion

```python
def csv_date_to_iso(date_str: str) -> str:
    """Convert MM/DD/YYYY to YYYY-MM-DD.

    Examples:
        csv_date_to_iso("01/15/2026") → "2026-01-15"
        csv_date_to_iso("3/9/2026")   → "2026-03-09"
    """
```

Handles both zero-padded (`01/15/2026`) and non-padded (`1/15/2026`) months and days. Always outputs zero-padded ISO format.

---

## Amount Parsing

```python
from decimal import Decimal

ZERO = Decimal("0")

def parse_amount(amount_str: str) -> Decimal:
    """Parse dollar amount string to Decimal.

    Strips '$', commas, and whitespace. Handles negative amounts
    in multiple formats:
    - "-$90.41" → Decimal("-90.41")
    - "$-90.41" → Decimal("-90.41")
    - "($90.41)" → Decimal("-90.41")  # accounting notation
    - "$3,500.00" → Decimal("3500.00")

    Returns ZERO if parsing fails.
    """
```

---

## Atomic File Writing

```python
def write_atomic(filepath: str, writer_fn) -> None:
    """Write a file atomically using tempfile + rename.

    Args:
        filepath: Target file path.
        writer_fn: Callable that receives an open file handle and writes content.

    The writer_fn is called with a temporary file. On success, the temp
    file is atomically renamed to the target path. On failure, the
    original file is untouched.
    """
```

Implementation:
```python
import os
import tempfile

def write_atomic(filepath, writer_fn):
    dirname = os.path.dirname(filepath) or "."
    with tempfile.NamedTemporaryFile(
        mode="w", dir=dirname, delete=False, suffix=".tmp"
    ) as tmp:
        writer_fn(tmp)
        tmp_path = tmp.name
    os.rename(tmp_path, filepath)
```

---

## Logging Setup

```python
def setup_logging(verbose: bool = False) -> None:
    """Configure dual-channel logging.

    File logging:
        - Path: logs/ledger.log
        - Level: INFO always
        - Format: YYYY-MM-DD HH:MM:SS LEVEL [module] message
        - Directory created on first log write (deferred creation)

    Console logging:
        - Channel: stderr
        - Level: WARNING (normal) or DEBUG (verbose)
        - Format: LEVEL: message
    """
```

The `logs/` directory is created lazily — not at import time, only when the first log message is emitted. This avoids side effects during library imports.

---

## Journal File Resolution

```python
def resolve_journal(filepath: str | None = None, *, required: bool = True) -> str | None:
    """Resolve the journal file path.

    Resolution order:
    1. Explicit filepath argument (if provided)
    2. $LEDGER_FILE environment variable
    3. Walk up from cwd looking for 'main.journal'

    If required=True and no file is found, prints an error to stderr
    and raises SystemExit(1).

    If required=False and no file is found, returns None.
    """
```

The walk-up-from-cwd behavior allows the tools to be run from any subdirectory of the project.

---

## CLI Mode

The module's `main()` function supports `--verify` which runs self-tests on all conversion functions:

```bash
$ python -m hl.hl_csv --verify
Testing csv_date_to_iso... OK
Testing parse_amount... OK
All checks passed.
```
