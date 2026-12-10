# 07 — Import Pipeline

The import pipeline is a set of tools that move bank transactions from CSV exports into the hledger journal. Each tool handles one step of the pipeline, and each can be used independently.

---

## Pipeline Overview

```
┌─────────────────┐
│  Bank CSV export │  Downloaded to ~/Downloads/
└────────┬────────┘
         │
┌────────▼────────┐
│  hl preprocess   │  Clean, validate, flag duplicates within CSV
└────────┬────────┘
         │
┌────────▼────────┐
│  hl merge        │  (Optional) Combine multiple CSV files
└────────┬────────┘
         │
┌────────▼────────┐
│  hl overlap      │  Check for transactions already in journal
└────────┬────────┘
         │
┌────────▼────────┐
│  hl import       │  Run hledger import with rules file
└────────┬────────┘
         │
┌────────▼────────┐
│  hl dedupe       │  Find/remove duplicates in journal
└────────┬────────┘
         │
┌────────▼────────┐
│  hl reconcile    │  Verify journal matches bank statement
└────────┬────────┘
         │
┌────────▼────────┐
│  hl latest       │  Manage .latest.* import markers
└─────────────────┘
```

---

## Module Inventory

| Module | Lines | Type | Purpose |
|--------|-------|------|---------|
| `hl_import.py` | ~414 | CLI | Orchestrate full import: find CSV, match rules, preview, import, archive |
| `hl_preprocess.py` | ~800+ | Dual (batch + curses) | Clean CSV, detect intra-CSV duplicates, flag issues |
| `hl_merge.py` | ~300+ | Batch | Combine multiple CSV files with fingerprint dedup |
| `hl_overlap.py` | ~500+ | Dual (batch + curses) | Detect CSV records already present in journal |
| `hl_dedupe.py` | ~600+ | Dual (batch + curses) | Find exact and fuzzy duplicates within journal |
| `hl_reconcile.py` | ~600+ | Dual (batch + curses) | Compare bank statement balances with journal |
| `hl_latest.py` | ~400+ | Dual (batch + curses) | Manage hledger's `.latest.*` import marker files |

---

## hl_import — Import Orchestrator

The central import tool that ties everything together.

### Module Signature

```python
__all__ = [
    "load_config", "validate_config", "find_csv", "list_banks",
    "get_rules_file", "do_import", "main",
]
```

### Import Workflow (do_import)

1. `load_config()` — Read `etc/import.yaml`.
2. `validate_config()` — Check paths exist.
3. `find_csv()` — Scan `DOWNLOADS_DIR` for files matching `CSV_PATTERNS`, return most recent by mtime.
4. `get_rules_file()` — Match CSV filename against `BANK_MAPPINGS` config, or scan `rules/` for matching `.rules` files.
5. Optionally run preprocessor (`bin/csv-preprocess.py`) on the CSV.
6. Run `hledger import --dry-run -f {LEDGER_FILE} --rules-file {rules} {csv}` — show preview.
7. Prompt user for confirmation (TTY only).
8. Run actual `hledger import -f {LEDGER_FILE} --rules-file {rules} {csv}`.
9. Archive CSV to `ARCHIVE_DIR` (move file).

### Key Functions

```python
def find_csv(downloads_dir: str, patterns: str) -> str | None:
    """Find most recent CSV matching glob pattern(s).
    Patterns are comma-separated. Returns path to newest file by mtime."""

def list_banks(rules_dir: str = "rules") -> list[dict]:
    """Scan rules/ for .rules files (excluding .template).
    Returns list of dicts with name, path, display_name."""

def get_rules_file(csv_path: str, config: dict) -> str | None:
    """Match CSV filename against BANK_MAPPINGS or rules filenames."""
```

### Color Output

Uses inline ANSI with TTY detection:

```python
_IS_TTY = sys.stdout.isatty()
GREEN = '\033[32m' if _IS_TTY else ''
YELLOW = '\033[33m' if _IS_TTY else ''
RED = '\033[31m' if _IS_TTY else ''
BOLD = '\033[1m' if _IS_TTY else ''
NC = '\033[0m' if _IS_TTY else ''
```

---

## hl_preprocess — CSV Preprocessing

Cleans and validates CSV data before import.

### Module Signature

```python
__all__ = [
    "CsvRow", "JournalTxn", "parse_csv", "parse_journal",
    "detect_intra_duplicates", "detect_journal_overlaps",
    "clean_row", "write_csv", "run_batch", "run_interactive", "main",
]
```

### CsvRow Dataclass

```python
@dataclass
class CsvRow:
    line_number: int
    date: str               # Original MM/DD/YYYY
    description: str
    check_number: str
    amount: str             # Raw like "-$90.41"
    balance: str
    order: str
    raw: dict               # Original CSV row dict
    flagged: str = ""       # Reason for flagging (e.g., "duplicate")
    duplicate_of: int = 0   # Line number of original if duplicate

    @property
    def clean_amount(self) -> str:
        """Strip $ and commas."""

    @property
    def clean_description(self) -> str:
        """Normalize whitespace."""

    @property
    def fingerprint(self) -> str:
        """date|amount|description — used for dedup."""
```

### Operations

1. **parse_csv()** — Read CSV, create CsvRow objects.
2. **clean_row()** — Normalize whitespace, validate date format, validate amount.
3. **detect_intra_duplicates()** — Find rows within the CSV that have the same fingerprint.
4. **detect_journal_overlaps()** — Compare CSV rows against existing journal transactions by fingerprint.
5. **write_csv()** — Write cleaned CSV output.

### Dual Mode

- `run_batch(args)` — Non-interactive processing with summary output.
- `run_interactive(args)` — Curses TUI showing flagged rows, allowing user to accept/reject/edit.

---

## hl_merge — CSV Merge

Combines multiple CSV files into one, deduplicating by fingerprint.

### Module Signature

```python
__all__ = ["CsvRow", "parse_csv", "merge_rows", "write_csv", "run_batch", "main"]
```

### CsvRow Dataclass

```python
@dataclass
class CsvRow:
    source_file: str        # Which CSV file this came from
    line_number: int
    date: str
    description: str
    check_number: str
    amount: str
    balance: str
    order: str

    @property
    def clean_description(self) -> str: ...
    @property
    def clean_amount(self) -> str: ...
    @property
    def fingerprint(self) -> str:
        """date|amount|description"""
    @property
    def sort_key(self) -> tuple:
        """(YYYY, MM, DD) for chronological sorting."""
```

### merge_rows()

```python
def merge_rows(all_rows: list[CsvRow]) -> list[CsvRow]:
    """Merge rows from multiple files. Dedup by fingerprint, sort chronologically."""
```

---

## hl_overlap — Overlap Detection

Detects CSV transactions that already exist in the journal.

### Module Signature

```python
__all__ = [
    "CsvRecord", "JournalTxn", "OverlapMatch",
    "parse_csv", "parse_journal", "find_overlaps",
    "run_batch", "run_interactive", "main",
]
```

### Data Structures

```python
@dataclass
class CsvRecord:
    line_number: int
    date: str               # ISO YYYY-MM-DD
    date_iso: str
    description: str
    amount: str
    raw_line: str

@dataclass
class JournalTxn:
    date: str
    description: str
    postings: list[str]
    amounts: list[str]
    line_number: int
    raw_lines: list[str]

@dataclass
class OverlapMatch:
    csv_record: CsvRecord
    journal_txn: JournalTxn
    confidence: float       # 0.0 to 1.0
    match_type: str         # "exact" or "fuzzy"
```

### Matching Logic

1. **Exact match**: Same date AND same amount.
2. **Fuzzy match**: Same date, same amount, and description similarity > threshold (using `SequenceMatcher`).

---

## hl_dedupe — Journal Deduplication

Finds and optionally removes duplicate transactions in the journal.

### Module Signature

```python
__all__ = [
    "Transaction", "DuplicateGroup",
    "parse_journal", "find_exact_duplicates", "find_fuzzy_duplicates",
    "remove_transactions", "run_batch", "run_interactive", "main",
]
```

### Transaction Dataclass (Local)

```python
@dataclass
class Transaction:
    date: str
    description: str
    postings: list[str]
    line_number: int
    raw_lines: list[str]

    @property
    def amounts(self) -> list[str]:
        """Extract amounts from posting lines via regex."""

    @property
    def fingerprint(self) -> str:
        """date|description|sorted_amounts"""

    def similarity(self, other: Transaction) -> float:
        """0.0 if different dates. Otherwise:
        0.5 * amount_match + 0.5 * description_similarity (SequenceMatcher)."""
```

### DuplicateGroup

```python
@dataclass
class DuplicateGroup:
    transactions: list[Transaction]
    confidence: float       # 0.0 to 1.0
    match_type: str         # "exact" or "fuzzy"
```

### Detection

- **find_exact_duplicates()**: Group by fingerprint. Groups with 2+ members are exact duplicates.
- **find_fuzzy_duplicates()**: Pairwise similarity check. Pairs above threshold are fuzzy duplicates.

### Removal

```python
def remove_transactions(filepath: str, transactions: list[Transaction], *, dry_run: bool = False) -> int:
    """Remove transactions from journal file by line number ranges.

    Atomic write. Returns count of removed transactions.
    In dry-run mode, returns count without modifying file.
    """
```

---

## hl_reconcile — Bank Reconciliation

Compares bank statement balances with journal running balance.

### Module Signature

```python
__all__ = [
    "CsvEntry", "JournalPosting", "Discrepancy",
    "parse_csv", "parse_journal_postings", "compute_running_balance",
    "find_discrepancies", "run_batch", "run_interactive", "main",
]
```

### Default Account

```python
DEFAULT_ACCOUNT = "assets:bank:prosperity:YMaximum-x0697"
```

### Data Structures

```python
@dataclass
class CsvEntry:
    line_number: int
    date: str               # ISO
    date_iso: str
    description: str
    amount: Decimal          # Note: Decimal, not str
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
    csv_entry: CsvEntry | None
    detail: str
```

### Reconciliation Logic

1. **parse_csv()** — Parse bank CSV into `CsvEntry` objects with `Decimal` amounts.
2. **parse_journal_postings()** — Extract postings for the target account from journal.
3. **compute_running_balance()** — Calculate journal running balance by date.
4. **find_discrepancies()** — Compare CSV balance against journal running balance at each date. Report differences.

---

## hl_latest — Import Marker Management

Manages hledger's `.latest.*` files that track what has already been imported.

### Module Signature

```python
__all__ = [
    "LatestFile", "find_latest_files",
    "cmd_status", "cmd_reset", "cmd_set", "cmd_catchup",
    "run_batch", "run_interactive", "main",
]
```

### LatestFile

```python
@dataclass
class LatestFile:
    filepath: str
    source_name: str        # Derived from filename pattern
    dates: list[str]        # Dates found in the file

    @property
    def filename(self) -> str: ...
    @property
    def latest_date(self) -> str | None: ...
    @property
    def count(self) -> int: ...
```

### Commands

- **status** — List all `.latest.*` files and their dates.
- **reset** — Delete marker files (with confirmation).
- **set** — Set a specific date in a marker file.
- **catchup** — Mark all existing transactions as imported (create/update markers).

---

## Common Patterns Across Pipeline Modules

### Fingerprint Deduplication

All modules use `date|amount|description` as the fingerprint for identifying duplicate or overlapping records.

### Dual Batch/Interactive Mode

```python
def main(argv=None) -> int:
    args = _build_parser().parse_args(argv)
    if args.batch or not sys.stdout.isatty():
        return run_batch(args)
    return run_interactive(args)
```

### Curses Interactive Mode

The interactive modes share a common pattern:
- Display records in a scrollable list
- Highlight flagged/duplicate items
- Allow selection/deselection with space/enter
- Show summary statistics
- Confirm actions before applying

### CLI Flags

All pipeline modules support:

| Flag | Description |
|------|-------------|
| `-f`, `--file` | Journal file path |
| `--csv` | CSV file path |
| `-v`, `--verbose` | Verbose output |
| `--dry-run` | Preview without modifying |
| `--batch` | Force non-interactive mode |
| `--auto` | Auto-accept (no prompts) |
