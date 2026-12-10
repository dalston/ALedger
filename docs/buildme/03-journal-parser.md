# 03 — Journal Parser

The journal parser (`lib/hl/hl_journal.py`, ~661 lines) is the foundation for all tools that read or modify hledger journal files. It parses transactions, follows `include` directives, collects accounts, and performs atomic transaction mutations.

---

## Module Signature

```python
"""hl_journal — Journal parsing, file resolution, and transaction mutation.

Usage as library:
    from hl.hl_journal import parse_journal, collect_all_transactions

Usage from CLI:
    python -m hl.hl_journal --help
"""
from __future__ import annotations

__all__ = [
    "parse_journal",
    "find_all_journal_files",
    "collect_accounts",
    "collect_all_transactions",
    "recategorize_transaction",
    "update_transaction",
    "open_editor",
    "main",
]
```

Dependencies: `hl_models` (Transaction, Posting).

---

## Three Core Regexes

These regexes define the journal grammar. They must be reproduced exactly.

### Transaction Header

```python
_HEADER_RE = re.compile(
    r'^(\d{4}-\d{2}-\d{2})'          # Group 1: date (YYYY-MM-DD)
    r'(?:=\d{4}-\d{2}-\d{2})?'       # Optional secondary date (ignored)
    r'\s+'                             # Whitespace separator
    r'([*!])?'                         # Group 2: status (* or ! or None)
    r'\s*'
    r'(?:\(([^)]*)\)\s*)?'            # Group 3: code in parens (optional)
    r'(.+?)'                           # Group 4: description
    r'(?:\s*;\s*(.*))?$'              # Group 5: trailing comment (optional)
)
```

Matches lines like:
- `2026-01-15 Debit Card - Sig Walmart BENTONVILLE AR`
- `2026-01-15 * (1234) Payment received  ; tag:value`
- `2025-01-01=2025-01-02 Starting Balance`

### Posting With Amount

```python
_POSTING_RE = re.compile(
    r'^\s+'                            # Leading whitespace (indentation)
    r'(\S.*?)'                         # Group 1: account name
    r'\s{2,}'                          # Two or more spaces (separator)
    r'(.+)$'                           # Group 2: amount (e.g., "$-90.41")
)
```

Matches lines like:
- `    assets:bank:prosperity:YMaximum-x0697         $-90.41`
- `    expenses:food:grocery                          $90.41`

The **two-or-more-spaces** separator is critical — it distinguishes account name from amount. Account names with single spaces are valid in hledger.

### Posting Without Amount

```python
_POSTING_NO_AMOUNT_RE = re.compile(
    r'^\s+'                            # Leading whitespace
    r'(\S.*?)'                         # Group 1: account name
    r'\s*$'                            # Optional trailing whitespace
)
```

Matches posting lines where hledger infers the amount (the "balancing" posting).

---

## parse_journal()

```python
def parse_journal(filepath: str) -> list[Transaction]:
    """Parse a single journal file into Transaction objects.

    Reads the file line by line. Uses _HEADER_RE to detect transaction
    starts, then collects subsequent posting lines until the next blank
    line or header.

    Does NOT follow include directives — parses only the given file.

    Returns a list of Transaction objects with:
    - line_number: 1-based line where the header appears
    - end_line: 1-based line of the last posting
    - raw_lines: the exact original lines (for round-tripping)
    - file_path: set to the given filepath
    """
```

### Parsing Algorithm

1. Read all lines from file.
2. Iterate with index. For each line:
   - If `_HEADER_RE` matches → start a new transaction. Extract date, status, code, description, comment.
   - If currently inside a transaction and line matches `_POSTING_RE` → create `Posting(account, amount, raw_line)`.
   - If currently inside a transaction and line matches `_POSTING_NO_AMOUNT_RE` → create `Posting(account, "", raw_line)`.
   - If line is blank or next header → finalize current transaction.
3. Skip lines starting with `;` (comments), `#` (comments), `include` (directives), `~` (periodic transactions), `P` (price directives), and account/commodity declarations.
4. Parse tags from comments: look for `key:value` patterns in the trailing comment.

---

## find_all_journal_files()

```python
def find_all_journal_files(root_file: str) -> list[str]:
    """Follow include directives recursively, return all journal file paths.

    Detects cycles (a file including itself directly or transitively).
    Resolves relative paths relative to the including file's directory.
    Returns paths in the order they are first encountered.
    """
```

Algorithm:
1. Start with `root_file` in a queue and an empty `visited` set.
2. For each file, scan for lines matching `^include\s+(.+)$`.
3. Resolve the included path relative to the current file's directory.
4. Support glob patterns in include directives (e.g., `include data/*.journal`).
5. Skip files already in `visited` (cycle detection).

---

## collect_accounts()

```python
def collect_accounts(root_file: str) -> list[str]:
    """Collect all unique account paths from all included journal files.

    Returns sorted list including parent paths. For example, if
    'expenses:food:grocery' exists, the list also includes 'expenses'
    and 'expenses:food'.
    """
```

This is used by the TUI's `AccountCompleter` to provide tab-completion of account names.

---

## collect_all_transactions()

```python
def collect_all_transactions(root_file: str) -> list[Transaction]:
    """Parse all included files and return all transactions sorted by date.

    Calls find_all_journal_files() then parse_journal() on each file.
    Sorts the combined list by (date, line_number) ascending.
    """
```

---

## recategorize_transaction()

```python
def recategorize_transaction(
    transaction: Transaction,
    new_account: str,
    posting_index: int | None = None,
) -> None:
    """Change the expense account of a transaction in its source file.

    1. Read the source file (transaction.file_path).
    2. Find the posting at posting_index (or the first expense posting).
    3. Replace the account name in the raw line, preserving amount
       column alignment.
    4. Write the modified file atomically (tempfile + rename).
    """
```

### Amount Column Alignment

When replacing an account name, the function preserves the column position of the amount. If the new account name is longer or shorter, it adjusts the whitespace between account and amount:

```
# Before (account is 25 chars):
    expenses:food:grocery                          $90.41
# After recategorize to expenses:food:dining (21 chars):
    expenses:food:dining                              $90.41
```

The minimum gap is 2 spaces (the hledger posting separator).

---

## update_transaction()

```python
def update_transaction(
    transaction: Transaction,
    *,
    new_date: str | None = None,
    new_description: str | None = None,
    new_amount: str | None = None,
    new_account: str | None = None,
) -> None:
    """Update one or more fields of a transaction in its source file.

    Modifies the header line (date, description) and/or posting lines
    (amount, account). Writes atomically.

    Any parameter left as None is unchanged.
    """
```

---

## open_editor()

```python
def open_editor(file_path: str, line_number: int = 1) -> None:
    """Open the file in the user's preferred editor at the given line.

    Editor detection order:
    1. $VISUAL
    2. $EDITOR
    3. 'vim' (fallback)

    Line number argument format is auto-detected:
    - vim/nvim: +{line} {file}
    - nano: +{line} {file}
    - emacs: +{line} {file}
    - code/code-insiders: -g {file}:{line}
    """
```

---

## Journal File Format Reference

For the parser to work correctly, journal files must follow this format:

```journal
; Comments start with semicolons
; Include directives pull in other files:
include budget/budget-2026-03.journal
include data/2026.journal

; Opening balance:
2025-01-01 Starting Balance
    assets:bank:prosperity:YMaximum-x0697    $5000.00
    equity:start                             $-5000.00

; Regular transaction:
2026-01-15 Debit Card - Sig Walmart.com BENTONVILLE AR #1919 #0
    assets:bank:prosperity:YMaximum-x0697         $-90.41
    expenses:food:grocery                          $90.41

; Transaction with status and code:
2026-01-20 * (1234) Direct Deposit - ACME CORP
    assets:bank:prosperity:YMaximum-x0697         $3500.00
    income:salary                                  $-3500.00

; Periodic transaction (budget):
~ monthly food
    (expenses:food:grocery)    $600
    (expenses:food:dining)     $200

; Forecast periodic transaction:
~ every month salary
    (income:salary)    $-12049.02
```

Key rules:
- Transaction header: `YYYY-MM-DD [*!] [(code)] description [; comment]`
- Postings: indented with spaces, account + 2+ spaces + amount
- Postings must sum to zero (one posting can omit its amount for auto-balancing)
- Blank lines separate transactions
- Periodic transactions start with `~` — used for budgets and forecasts
- Parenthesized accounts `(account)` are virtual postings (don't need to balance)
