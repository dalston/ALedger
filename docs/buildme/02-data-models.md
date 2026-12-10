# 02 — Data Models

Core domain objects defined in `lib/hl/hl_models.py` (~448 lines). These are used by the TUI tools, shared infrastructure, and the journal parser.

---

## Module Signature

```python
"""hl_models — Core domain objects for the hledger toolkit.

Usage as library:
    from hl.hl_models import Transaction, Posting, CategoryNode

Usage from CLI:
    python -m hl.hl_models --verify    # run self-tests
    python -m hl.hl_models --stats     # show model stats
"""
from __future__ import annotations

__all__ = [
    "Posting", "Transaction", "CategoryNode",
    "UndoEntry", "UndoManager", "Spinner",
    "format_amount", "build_category_tree", "flatten_tree",
    "main",
]
```

---

## Posting

```python
@dataclass
class Posting:
    account: str
    amount: str          # Raw string like "$-90.41" or "$90.41"
    raw: str             # Full original line from journal

    @property
    def is_expense(self) -> bool:
        return self.account.startswith("expenses:")

    @property
    def is_income(self) -> bool:
        return self.account.startswith("income:")

    @property
    def is_uncategorized(self) -> bool:
        return self.account == "expenses:uncategorized"

    @property
    def numeric_amount(self) -> Decimal:
        """Parse amount string to Decimal, stripping '$' and ','."""
```

The `numeric_amount` property strips the `$` prefix and commas, returning a `Decimal`. Returns `ZERO` on parse failure.

---

## Transaction

```python
@dataclass
class Transaction:
    date: str                    # "YYYY-MM-DD"
    description: str             # Raw bank description
    status: str                  # "*" (cleared), "!" (pending), or ""
    code: str                    # Transaction code (in parens), usually ""
    postings: list[Posting]
    line_number: int             # 1-based start line in source file
    end_line: int                # 1-based end line (inclusive)
    raw_lines: list[str]         # Original text lines from journal
    file_path: str               # Source file path
    comment: str                 # Trailing comment after description
    tags: dict[str, str]         # Parsed tag:value pairs from comments

    @property
    def category(self) -> str:
        """First expense posting's account, or '' if none."""

    @property
    def amount(self) -> str:
        """Formatted absolute amount of first expense posting."""

    @property
    def numeric_amount(self) -> Decimal:
        """Absolute Decimal amount of first expense posting."""

    @property
    def is_uncategorized(self) -> bool:
        """True if any posting targets expenses:uncategorized."""

    @property
    def expense_posting_index(self) -> int | None:
        """Index of first expense posting, or None."""
```

### Key Behaviors

- `category` returns the account of the first expense posting, or empty string if no expense posting exists.
- `amount` returns the **absolute value** formatted as a string (e.g., `"$90.41"`).
- `numeric_amount` returns the **absolute value** as `Decimal`.
- `expense_posting_index` is used by the TUI to know which posting to modify during recategorization.

---

## CategoryNode

Used to build hierarchical account trees for the TUI:

```python
@dataclass
class CategoryNode:
    name: str                                # Leaf name (e.g., "grocery")
    full_path: str                           # Full path (e.g., "expenses:food:grocery")
    children: dict[str, CategoryNode]        # Child nodes keyed by name
    transaction_count: int = 0
    total_amount: Decimal = ZERO
    expanded: bool = True                    # Whether children are visible in tree view
    depth: int = 0
```

### Tree Building

```python
def build_category_tree(transactions: list[Transaction]) -> CategoryNode:
    """Build a tree of CategoryNodes from transactions.

    Creates a root node with children for each top-level account segment.
    Walks each transaction's expense category, creating intermediate nodes
    as needed. Accumulates transaction_count and total_amount at every
    level (leaf and parent).
    """
```

Algorithm:
1. Create root node with `name=""`, `full_path=""`.
2. For each transaction, split `category` by `:` to get path segments.
3. Walk the tree, creating `CategoryNode` children as needed.
4. Increment `transaction_count` and add `numeric_amount` at **every level** (not just leaves).
5. Set `depth` on each node.

```python
def flatten_tree(root: CategoryNode) -> list[CategoryNode]:
    """Flatten tree to list respecting expanded/collapsed state.

    Returns nodes in depth-first order, but skips children of
    collapsed (expanded=False) nodes. The root itself is excluded.
    """
```

---

## UndoManager

```python
@dataclass
class UndoEntry:
    description: str             # Human-readable description of the action
    file_path: str               # Which file was modified
    old_content: str             # File content before the change
    new_content: str             # File content after the change
    timestamp: float             # time.time() when recorded


class UndoManager:
    def __init__(self, max_entries: int = 50):
        self._undo_stack: list[UndoEntry] = []
        self._redo_stack: list[UndoEntry] = []
        self._max_entries = max_entries

    def record(self, entry: UndoEntry) -> None:
        """Push entry onto undo stack, clear redo stack."""

    def undo(self) -> UndoEntry | None:
        """Pop from undo stack, push to redo stack, restore old_content."""

    def redo(self) -> UndoEntry | None:
        """Pop from redo stack, push to undo stack, restore new_content."""

    def can_undo(self) -> bool: ...
    def can_redo(self) -> bool: ...

    @property
    def undo_stack(self) -> list[UndoEntry]: ...

    @property
    def redo_stack(self) -> list[UndoEntry]: ...
```

When `record()` is called, the redo stack is cleared. The undo stack is capped at `max_entries` (oldest entries are discarded). Both `undo()` and `redo()` write the content back to disk atomically.

---

## Spinner

Threaded terminal spinner for long-running operations:

```python
class Spinner:
    """Braille-pattern spinner for terminal feedback.

    Usage:
        with Spinner("Processing..."):
            do_work()
    """
    FRAMES = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]
    INTERVAL = 0.08  # seconds between frames

    def __init__(self, message: str = ""):
        self._message = message
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def __enter__(self) -> Spinner: ...
    def __exit__(self, *args) -> None: ...
    def start(self) -> None: ...
    def stop(self) -> None: ...
```

The spinner writes to `stderr` and uses `\r` to overwrite the current line. It cleans up the line on stop.

---

## Utility Functions

### format_amount

```python
def format_amount(amount: Decimal | str, width: int = 0) -> str:
    """Format amount as right-aligned dollar string.

    Examples:
        format_amount(Decimal("90.41"))     → "$90.41"
        format_amount(Decimal("-90.41"))    → "$-90.41"
        format_amount("90.41", width=12)   → "      $90.41"
    """
```

Always uses `$` prefix. Negative amounts keep the minus sign after `$` (e.g., `$-90.41`). Width parameter right-aligns within the given field width.

---

## Constants

```python
from decimal import Decimal

ZERO = Decimal("0")
```

`ZERO` is the canonical zero value. Use `amount == ZERO` not `amount == 0`.

---

## CLI Mode

The module has a `main()` function with two modes:

- `--verify`: Runs internal self-tests on all model constructors and properties.
- `--stats`: Prints model statistics (field counts, etc.).

---

## Local Dataclass Pattern (Other Modules)

As documented in [01-architecture.md](01-architecture.md), many processing modules define their **own** `Transaction` and `Posting` classes with fields specific to their needs. These are **not** the same as `hl_models.Transaction`:

| Module | Local Classes | Key Differences |
|--------|--------------|-----------------|
| `hl_dedupe` | `Transaction`, `DuplicateGroup` | Has `fingerprint` property, `similarity()` method |
| `hl_overlap` | `CsvRecord`, `JournalTxn`, `OverlapMatch` | Separate CSV and journal record types |
| `hl_preprocess` | `CsvRow`, `JournalTxn` | Has `flagged`, `duplicate_of` fields |
| `hl_recategorize` | `Posting`, `Transaction`, `CategorizationRule`, `CategoryChange`, `Stats` | Has `amount_raw`, `indent` on Posting |
| `hl_journal_diff` | `Posting`, `Transaction`, `JournalStats`, `ModifiedPair`, `DiffResult` | Designed for comparison output |
| `hl_merge` | `CsvRow` | Has `source_file`, `sort_key` |
| `hl_reconcile` | `CsvEntry`, `JournalPosting`, `Discrepancy` | Decimal amounts, running balance |

This is intentional: each module is self-contained and can be used independently without importing `hl_models`.
