# 08 — Categorization Subsystem

> **Tier 3** — Depends on: 01-architecture, 02-data-models, 03-journal-parser, 04-csv-utilities

The categorization subsystem handles the full lifecycle of mapping raw bank transaction descriptions to expense account categories. Five modules cover: rule-based and AI-assisted CSV classification, rules file generation from journal history, rules file comparison, retroactive journal recategorization, and transaction search/filtering.

---

## Module Inventory

| Module | Lines | Purpose | Key Dependencies |
|--------|-------|---------|-----------------|
| `lib/hl/hl_classify.py` | ~900 | AI-assisted CSV transaction categorization | `hl_csv`, `hl_models` (Spinner) |
| `lib/hl/hl_rules_gen.py` | ~787 | Generate hledger rules from journal history | `hl_csv` (resolve_journal, setup_logging) |
| `lib/hl/hl_rules_diff.py` | ~508 | Compare two hledger CSV rules files | None (standalone) |
| `lib/hl/hl_recategorize.py` | ~712 | Re-apply rules to journal retroactively | `hl_csv` (setup_logging) |
| `lib/hl/hl_filter.py` | ~360 | Transaction search, filtering, date parsing | None (standalone) |

---

## 1. hl_classify — AI-Assisted CSV Classification

### Purpose

Reads a bank CSV export, applies hledger rules for rule-based matching, then optionally sends unmatched transactions to a local LLM (Ollama) for AI-assisted categorization. Produces an annotated CSV with category columns.

### Public API (`__all__`)

```python
__all__ = [
    "RuleBlock", "CsvTransaction",
    "parse_rules_file", "extract_accounts_from_rules",
    "match_rules", "auto_detect_columns",
    "categorize_with_llm", "read_csv", "write_output_csv",
    "print_summary", "main",
]
```

### Data Structures

#### RuleBlock

```python
@dataclass
class RuleBlock:
    patterns: list[str]   # One or more substring patterns (from `if` blocks)
    account: str          # Target account (from `account2` action)

    def matches(self, text: str) -> bool:
        """Case-insensitive substring match. Returns True if ANY pattern matches."""
        text_lower = text.lower()
        return any(p.lower() in text_lower for p in self.patterns)
```

#### CsvTransaction

```python
@dataclass
class CsvTransaction:
    row_number: int
    raw: OrderedDict          # Original CSV row as ordered dict
    description: str          # From auto-detected description column
    payee: str                # From auto-detected payee column (may be empty)
    notes: str                # From auto-detected notes column (may be empty)
    rule_category: str = ""   # Category assigned by rule matching
    llm_category: str = ""    # Category assigned by LLM
    is_new: bool = False      # True if LLM assigned a category not in existing rules

    @property
    def category(self) -> str:
        """Rule category takes priority over LLM category."""
        return self.rule_category or self.llm_category

    @property
    def match_text(self) -> str:
        """Joined description + payee + notes for rule matching."""
        return " ".join(filter(None, [self.description, self.payee, self.notes]))
```

### Rules File Parsing

`parse_rules_file(path) -> tuple[list[RuleBlock], str]`

Parses an hledger CSV rules file. Returns a list of `RuleBlock` objects and the default account (from top-level `account2` setting, or `"expenses:uncategorized"`).

Parser behavior:
- Lines starting with `if` begin a new rule block
- Subsequent non-blank, non-`if` lines with `account2` set the block's account
- Bare patterns (indented lines after `if`) are additional match patterns
- The top-level `account2` (before any `if` block) is the default account

`extract_accounts_from_rules(rules, default_account) -> list[str]`

Collects unique account names from all rules plus the default. Used to build the LLM prompt's known-categories list.

### Column Auto-Detection

```python
DESCRIPTION_ALIASES = [...]  # e.g., "description", "desc", "memo", "narrative", ...
PAYEE_ALIASES = [...]        # e.g., "payee", "merchant", "vendor", ...
NOTES_ALIASES = [...]        # e.g., "notes", "note", "reference", "comment", ...
```

`auto_detect_columns(headers: list[str]) -> tuple[str, str, str]`

Returns `(description_col, payee_col, notes_col)` by case-insensitive matching of CSV headers against alias lists. Falls back to empty string if no match found for payee/notes. Raises error if no description column found.

CLI overrides (`--desc-col`, `--payee-col`, `--notes-col`) bypass auto-detection.

### Rule Matching

`match_rules(transaction: CsvTransaction, rules: list[RuleBlock]) -> str`

Iterates rules in order, returns the first matching rule's account. Returns empty string if no rule matches. Uses `RuleBlock.matches()` which does case-insensitive substring matching against `transaction.match_text`.

### LLM Integration

#### Connectivity Check

`check_ollama_connectivity(api_url: str, model: str) -> tuple[bool, str]`

Hits `{api_url}/api/tags` to verify Ollama is reachable and the specified model is available. Returns `(success, message)`.

#### Batch Query

`query_llm_batch(descriptions, categories, model, api_url, timeout, batch_size) -> list[str]`

Sends to Ollama's **generate** endpoint (NOT the chat API):

```python
url = f"{api_url}/api/generate"
payload = {
    "model": model,
    "prompt": prompt,        # Includes list of known categories + descriptions
    "stream": False,
    "options": {
        "temperature": 0.1,
        "num_predict": max(len(descriptions) * 60, 512),
    },
}
```

The prompt asks the LLM to return a JSON array of category strings, one per input description. The known categories list is built from `extract_accounts_from_rules()`.

#### Response Parsing

`parse_llm_response(response_text, expected_count) -> list[str]`

Two-stage parsing:
1. **JSON extraction**: Regex searches for a JSON array in the response text, parses it
2. **Fallback**: Line-by-line parsing if JSON extraction fails — strips quotes, bullets, numbering

Returns a list of category strings. Pads or truncates to match `expected_count`.

#### Batch Orchestration

`categorize_with_llm(transactions, rules, model, api_url, timeout, batch_size) -> None`

Processes only transactions where `rule_category` is empty (unmatched by rules). Batches them by `batch_size` (default 20). Uses the `Spinner` context manager for progress display with:
- Progress bar using `_BAR_CHAR`
- Timeout detection: warning at 1× expected time, hard timeout at 2× expected time
- Marks `is_new = True` on transactions where the LLM assigns a category not in the existing rules

### CSV I/O

`read_csv(path) -> tuple[list[CsvTransaction], list[str]]`

Reads CSV with `utf-8-sig` encoding (handles BOM), `DictReader`, returns transactions and headers list. Each row becomes a `CsvTransaction` with auto-detected column values.

`write_output_csv(transactions, headers, output_path) -> None`

Writes annotated CSV with two appended columns:
- **Category** — the final category (rule or LLM)
- **New Category** — marked `"NEW"` if `is_new` is True, empty otherwise

### Summary Output

`print_summary(transactions, rules_file, output_file) -> None`

Rich terminal output including:
- Total transactions processed
- Coverage bar (visual percentage of categorized transactions)
- Rule-matched count and breakdown by top-level category
- LLM-categorized count and breakdown
- New categories (ones not in existing rules)
- Uncategorized remainder

### CLI Interface

```
usage: hl_classify [-h] [-r RULES] [-o OUTPUT] [--desc-col COL]
                   [--payee-col COL] [--notes-col COL] [--model MODEL]
                   [--api-url URL] [--batch-size N] [--timeout SECONDS]
                   [--no-llm] [--dry-run] [-u] [-v]
                   csv_file
```

| Argument | Default | Description |
|----------|---------|-------------|
| `csv_file` | (positional, required) | Input CSV file |
| `-r, --rules` | None | Path to hledger rules file |
| `-o, --output` | None | Output CSV path (default: input with `-categorized` suffix) |
| `--desc-col` | Auto-detect | Override description column name |
| `--payee-col` | Auto-detect | Override payee column name |
| `--notes-col` | Auto-detect | Override notes column name |
| `--model` | `qwen2.5:3b` | Ollama model name |
| `--api-url` | `http://localhost:11434` | Ollama API URL |
| `--batch-size` | `20` | Transactions per LLM batch |
| `--timeout` | `120` | Seconds before LLM timeout |
| `--no-llm` | False | Skip LLM, rules-only mode |
| `--dry-run` | False | Preview without writing output |
| `-u, --show-uncategorized` | False | List uncategorized transactions |
| `-v, --verbose` | False | Enable debug logging |

### main() Flow

1. Load rules file via `parse_rules_file()`
2. Read CSV via `read_csv()`
3. Auto-detect or use override column names
4. Apply rule matching to all transactions via `match_rules()`
5. If LLM enabled: check connectivity, then `categorize_with_llm()` for unmatched
6. Write output CSV via `write_output_csv()` (unless `--dry-run`)
7. Print summary via `print_summary()`

---

## 2. hl_rules_gen — Rules File Generation

### Purpose

Analyzes journal transaction history to automatically generate an hledger CSV rules file. Extracts description→account mappings, cleans merchant names to find minimal match patterns, deduplicates rules, and formats the output with a template header.

### Public API (`__all__`)

```python
__all__ = [
    "strip_noise", "find_minimal_match", "extract_mappings",
    "build_rules", "dedup_rules", "widen_store_number_patterns",
    "format_rules_file", "main",
]
```

### Noise-Stripping Pipeline

Six regex constants clean raw bank descriptions down to meaningful merchant names:

| Regex | Purpose | Example Match |
|-------|---------|--------------|
| `TXN_PREFIX_RE` | Strip bank transaction prefixes | `"Debit Card - Sig"`, `"POS Purchase"`, `"ACH Payment"`, `"Web Authorized Pmt"` |
| `TXN_CODE_RE` | Strip service codes | `"PRIME*XX"`, `"Svcs*XX"`, `"SQ *"` |
| `PHONE_RE` | Strip phone numbers | `"800-555-1234"` |
| `HASH_RE` | Strip `#CODE` references | `"#1919"`, `"#0"` |
| `NOISE_RE` | Strip `(Pending)`, trailing codes | `"(Pending)"`, trailing alphanumeric codes |
| `LOCATION_RE` | Strip trailing city/state | `"BENTONVILLE AR"` |

Additional patterns: `BARE_NUM_RE` (standalone numbers), `PRESERVED_SHORT_WORDS` (frozenset of words to keep), `LEADING_TRAILING_SPECIAL_RE`.

`strip_noise(description: str) -> str`

Pipeline order:
1. Normalize whitespace
2. `TXN_PREFIX_RE` — remove bank prefixes
3. `TXN_CODE_RE` — remove transaction codes
4. `PHONE_RE` — remove phone numbers
5. `HASH_RE` — remove hash codes
6. `NOISE_RE` — remove pending markers and trailing codes
7. Strip bare numbers
8. `LOCATION_RE` — remove city/state suffixes
9. Strip short words (unless in `PRESERVED_SHORT_WORDS`)
10. Final whitespace normalization
11. Strip leading/trailing special characters

### Minimal Match Finding

`find_minimal_match(description: str) -> str`

Strips noise, then maps cleaned tokens back to the longest contiguous substring of the original description via `_find_longest_contiguous_substr()`. This ensures the generated `if` pattern matches actual CSV data, not just cleaned text.

`_find_longest_contiguous_substr(original, cleaned_tokens) -> str`

Uses `MAX_GAP = 20` characters — allows gaps between tokens in the original string as long as no gap exceeds 20 chars. Returns the longest contiguous span that covers the most cleaned tokens.

### Mapping Extraction

`extract_mappings(journal_path: str) -> list[tuple[str, str, int]]`

Runs `hledger register -f {journal} -O csv` via subprocess, parses output, filters out `assets:` and `equity:` accounts. Returns `(description, account, count)` tuples grouped by unique description→account pairs.

### Rule Building

`build_rules(mappings) -> tuple[list, list, dict]`

Groups mappings by match string (from `find_minimal_match()`). For each group:
- If all entries map to the same account → create rule
- If one account has ≥80% of entries → create rule for majority account, emit warning for minority
- If no clear majority → skip with warning

Returns `(rules, warnings, match_to_descs)` where `match_to_descs` maps each match string to all original descriptions it covers.

### Rule Deduplication

`dedup_rules(rules) -> list`

Removes redundant shorter-match rules when a longer rule already covers the same pattern. **Critical**: preserves shorter rules if removing them would let a different-account rule shadow the match (first-match semantics awareness). This is essential because hledger uses first-match — removing a shorter rule could cause a different longer rule to match first with a wrong account.

### Pattern Generalization

Three generalization passes run after dedup:

`widen_store_number_patterns(rules) -> list`

Replaces short literal patterns ending with digits with `[0-9]+` wildcard patterns (e.g., `Walmart 1234` → `Walmart [0-9]+`).

`_generalize_trailing_numbers(rules) -> list`

Collapses rules that differ only in a trailing 3+ digit number into a single rule with `[0-9]+`. Requires 2+ entries mapping to the same account.

`_generalize_account_refs(rules) -> list`

Collapses rules that differ only in an `xNNNN` account reference suffix.

`_suppress_check_rules(rules) -> list`

Removes `Check #NNNN` patterns — these are too specific to be useful as categorization rules.

### Template Handling

`parse_template_header(template_path) -> str`

Reads everything before the first `if` line from the template file. This preserves the CSV parsing configuration (fields, date-format, skip, currency, account1, etc.).

`template_has_category_field(template_path) -> bool`

Checks if the template's `fields` line includes a "category" field — used to determine if a `%category` override is needed in the output.

### Output Formatting

`format_rules_file(header, rules, match_to_descs) -> str`

Assembles the complete rules file:
1. Template header (CSV parsing config)
2. Auto-generation banner with timestamp
3. Optional `%category` field override (if template has category field)
4. Rules sorted **longest pattern first** (most specific match wins with first-match semantics)
5. Rules grouped by top-level account category with section headers

Each rule is formatted with `_escape_for_hledger()` which escapes regex metacharacters but preserves intentional `[0-9]+` constructs.

### CLI Interface

```
usage: hl_rules_gen [-h] [-f JOURNAL] [-t TEMPLATE] [-o OUTPUT]
                    [--csv CSV] [--min-count N] [--no-dedup]
                    [--dry-run] [-v]
```

| Argument | Default | Description |
|----------|---------|-------------|
| `-f, --journal` | Auto-resolved | Path to hledger journal |
| `-t, --template` | `rules/prosperity.rules.template` | Template for header section |
| `-o, --output` | stdout | Output rules file path |
| `--csv` | None | Check CSV for category column |
| `--min-count` | `1` | Minimum transaction count to generate rule |
| `--no-dedup` | False | Skip deduplication pass |
| `--dry-run` | False | Preview without writing |
| `-v, --verbose` | False | Enable debug logging |

### main() Flow

1. Resolve journal file path
2. Extract description→account mappings via `hledger register`
3. Build rules from mappings (with 80% ambiguity threshold)
4. Deduplicate rules (unless `--no-dedup`)
5. Generalize patterns (trailing numbers, account refs, store numbers)
6. Suppress check rules
7. Parse template header
8. Format complete rules file
9. Write output (or print if `--dry-run`)

---

## 3. hl_rules_diff — Rules File Comparison

### Purpose

Compares two hledger CSV rules files, reporting differences in settings, rule patterns, and account coverage. Used to review changes before applying updated rules files.

### Public API (`__all__`)

```python
__all__ = [
    "Rule", "ParsedRules",
    "parse_rules_file", "diff_settings", "diff_rules",
    "format_report", "format_condition_diff", "main",
]
```

### Data Structures

#### Rule

```python
class Rule:
    __slots__ = ("patterns", "actions")

    patterns: list[str]   # Match patterns from `if` block
    actions: list[str]    # Action lines (account2, comment, etc.)

    @property
    def key(self) -> str:
        """Joined patterns — used as identity for comparison."""
        return "\n".join(self.patterns)

    @property
    def account(self) -> str:
        """Extract account2 value from actions."""
        # Parses "account2  expenses:food:grocery" from action lines

    def action_text(self) -> str:
        """Joined and stripped actions for display."""
        return "\n".join(a.strip() for a in self.actions)
```

#### ParsedRules

```python
class ParsedRules:
    __slots__ = ("path", "settings", "rules")

    path: str                    # File path
    settings: dict[str, str]     # Top-level settings (skip, fields, date-format, etc.)
    rules: list[Rule]            # Parsed rule blocks
```

### Settings Recognition

```python
SETTING_RE = re.compile(
    r"^(skip|fields|date-format|newest-first|separator|currency|"
    r"status|account1|account2|balance|description|comment|"
    r"amount|amount-in|amount-out|if)\b"
)

KNOWN_SETTINGS = frozenset({
    "skip", "fields", "date-format", "newest-first", "separator",
    "currency", "status", "account1", "account2", "balance",
    "description", "comment", "amount", "amount-in", "amount-out",
})
```

### Parsing

`parse_rules_file(path) -> ParsedRules`

Line-by-line parser:
- `if PATTERN` starts a new rule block (pattern on same line)
- Bare `if` line followed by indented lines collects multi-line patterns
- Indented lines after patterns (with recognized keywords) become actions
- Lines matching `KNOWN_SETTINGS` before any `if` block become settings

### Diffing

`diff_settings(a: ParsedRules, b: ParsedRules) -> list[tuple]`

Returns tuples of `(change_type, key, old_val, new_val)` where `change_type` is `"added"`, `"removed"`, or `"changed"`.

`diff_rules(a: ParsedRules, b: ParsedRules) -> tuple[list, list, list]`

Returns `(only_a, only_b, changed)`:
- `only_a`: Rules present only in file A (keyed by pattern text)
- `only_b`: Rules present only in file B
- `changed`: Rules with same pattern but different actions

### Report Formatting

`format_report(a, b, diff_s, only_a, only_b, changed) -> tuple[str, bool]`

Generates a colored diff report with sections:
1. Settings differences
2. Changed rules (same pattern, different account)
3. Rules only in file A
4. Rules only in file B
5. Account coverage diff (which accounts gained/lost rules)

Returns `(report_text, has_differences)`.

`format_condition_diff(a, b, mode) -> str`

Simplified view showing only rule conditions (patterns), in one of three modes:
- `--first` (`-f`): Show only file A's rules
- `--second` (`-s`): Show only file B's rules
- `--side-by-side` (`-y`): Two-column comparison

### CLI Interface

```
usage: hl_rules_diff [-h] [--no-color] [-q] [-v] [--dry-run]
                     [-f | -s | -y]
                     FILE_A FILE_B
```

| Argument | Description |
|----------|-------------|
| `FILE_A` | First rules file (positional) |
| `FILE_B` | Second rules file (positional) |
| `--no-color` | Disable colored output |
| `-q, --quiet` | Suppress output, exit code only |
| `-v, --verbose` | Show detailed diff information |
| `--dry-run` | No-op (included for consistency) |
| `-f, --first` | Show only first file's conditions |
| `-s, --second` | Show only second file's conditions |
| `-y, --side-by-side` | Side-by-side condition comparison |

`-f`, `-s`, and `-y` are mutually exclusive.

### Exit Codes

| Code | Meaning |
|------|---------|
| `0` | Files are equivalent |
| `1` | Differences found |
| `2` | Usage error or file not found |

---

## 4. hl_recategorize — Retroactive Journal Recategorization

### Purpose

Re-applies categorization rules to an existing journal file, changing expense account assignments retroactively. Reads a journal and a rules file, computes which postings would change, and optionally rewrites the journal with updated accounts while preserving formatting.

### Public API (`__all__`)

```python
__all__ = [
    "Posting", "Transaction", "CategorizationRule", "CategoryChange", "Stats",
    "parse_journal", "parse_rules", "match_description",
    "compute_changes", "apply_changes", "compute_stats", "main",
]
```

### Data Structures (Local — NOT from hl_models)

This module defines its own `Posting` and `Transaction` dataclasses, independent of `hl_models`. This is a deliberate pattern — processing modules define local dataclasses tailored to their specific needs.

```python
@dataclass
class Posting:
    account: str
    amount_raw: str        # Raw amount string from journal line
    line_number: int
    indent: str            # Preserved original indentation

    @property
    def amount(self) -> Decimal:
        """Parse amount_raw to Decimal."""
```

```python
@dataclass
class Transaction:
    date: str
    description: str
    postings: list[Posting]
    header_line: int
    raw_lines: list[str]
    status: str = ""       # "*" or "!" or ""
    code: str = ""
    comment: str = ""

    @property
    def expense_postings(self) -> list[Posting]:
        """Postings with accounts starting with 'expenses:'."""

    @property
    def total_amount(self) -> Decimal:
        """Sum of all expense posting amounts."""
```

```python
@dataclass
class CategorizationRule:
    pattern: str
    account: str
    line_number: int
    is_regex: bool          # Auto-detected by _has_regex_chars()

    def matches(self, text: str) -> bool:
        """Case-insensitive substring match, or regex search if is_regex.
        Regex errors fall back to substring matching."""
```

```python
@dataclass
class CategoryChange:
    transaction: Transaction
    posting: Posting
    old_account: str
    new_account: str
    amount: Decimal
```

```python
@dataclass
class Stats:
    total_transactions: int
    total_filtered: int
    changes_count: int
    unchanged_count: int
    flow_counter: Counter      # Counter of (old_account, new_account) pairs
    category_delta: Counter    # Net change per category (+ for gains, - for losses)
    total_amount_moved: Decimal
    elapsed_seconds: float
```

### Journal Parsing

Own regex patterns (similar to `hl_journal.py` but slightly different — no comment capture in header):

```python
_TXN_HEADER = re.compile(r"^(\d{4}[-/]\d{2}[-/]\d{2})\s+.*")
_POSTING = re.compile(r"^(\s+)(\S+.*?)\s{2,}(.+)$")
```

`parse_journal(path) -> tuple[list[Transaction], list[str]]`

Returns `(transactions, lines)` where `lines` is the raw file content split by newline — used later for line-number-based rewriting.

### Rules Parsing

`parse_rules(path) -> tuple[list[CategorizationRule], str]`

Handles both `if PATTERN` (single-line) and bare `if` (multi-line pattern) formats. Skips patterns prefixed with `%` (these are metadata/comment patterns in some rules files).

`_has_regex_chars(pattern) -> bool`

Detects regex metacharacters (`[`, `]`, `(`, `)`, `*`, `+`, `?`, `{`, `}`, `|`, `^`, `$`, `\`) in a pattern string. Used to auto-set `is_regex` on `CategorizationRule`.

### Matching and Change Computation

`match_description(description, rules, default_account) -> str`

First-match semantics — iterates rules in order, returns the first match. Falls back to `default_account`.

`compute_changes(transactions, rules, default_account, date_begin=None, date_end=None, account_filter=None) -> list[CategoryChange]`

For each transaction:
1. Apply date filters (begin inclusive, end exclusive)
2. Apply account filter (substring match on existing expense postings)
3. Match description against rules
4. Compare each expense posting's current account to the new match
5. If different → create `CategoryChange` record

### Journal Rewriting

`apply_changes(lines, changes) -> list[str]`

Builds a `{line_number: change}` map, iterates all lines, and rewrites posting lines where changes apply.

`_rewrite_posting_line(line, old_account, new_account) -> str`

Replaces the account name in the posting line. **Critical behavior**: adjusts spacing between account name and amount to preserve the original amount column alignment. Ensures minimum 2 spaces between account and amount.

### Terminal Output

Five output functions for rich terminal reporting:

| Function | Purpose |
|----------|---------|
| `print_header(source, rules, mode, filters)` | Display run configuration |
| `print_results(stats)` | Top category changes (flow_counter), net category impact (delta) |
| `print_verbose_changes(changes)` | Per-transaction change detail |
| `print_diff_table(changes)` | Tabular old→new comparison |
| `print_footer(stats)` | Summary counts and timing |

### CLI Interface

```
usage: hl_recategorize [-h] -s SOURCE -r RULES [-o OUTPUT]
                       [--mode {replace,append}] [--backup | --no-backup]
                       [--dry-run] [--verbose] [--diff]
                       [--date-begin DATE] [--date-end DATE]
                       [--account PATTERN] [--version]
```

| Argument | Default | Description |
|----------|---------|-------------|
| `-s, --source` | (required) | Journal file to recategorize |
| `-r, --rules` | (required) | Rules file to apply |
| `-o, --output` | Same as source | Output journal path |
| `--mode` | `replace` | `replace` overwrites, `append` adds to end |
| `--backup` | `True` | Create `.bak` backup before writing |
| `--no-backup` | | Disable backup creation |
| `--dry-run` | False | Preview changes without writing |
| `--verbose` | False | Show per-transaction detail |
| `--diff` | False | Show tabular diff of changes |
| `--date-begin` | None | Filter: only transactions on/after this date |
| `--date-end` | None | Filter: only transactions before this date |
| `--account` | None | Filter: only postings matching this account substring |
| `--version` | | Show version and exit |

### main() Flow

1. Parse journal via `parse_journal()`
2. Parse rules via `parse_rules()`
3. Print header with configuration
4. Compute changes via `compute_changes()` (with optional date/account filters)
5. Compute stats via `compute_stats()`
6. Optionally print verbose changes or diff table
7. Print results summary
8. If not `--dry-run`: apply changes, write output (with backup if enabled)
9. Print footer with totals

---

## 5. hl_filter — Transaction Search & Filtering

### Purpose

Provides search, filtering, and date-parsing utilities used by other modules (especially the Categories TUI). Also functions as a standalone CLI for querying transactions.

### Public API (`__all__`)

```python
__all__ = [
    "parse_date", "parse_search_query", "filter_transactions",
    "description_to_search_query", "NOISE_WORDS", "strip_specials",
]
```

### Date Parsing

```python
_DATE_FORMATS = (
    "%Y-%m-%d",    # 2026-03-15
    "%Y-%m",       # 2026-03
    "%Y/%m/%d",    # 2026/03/15
    "%Y/%m",       # 2026/03
    "%Y",          # 2026
)
```

`parse_date(text: str) -> datetime | None`

Tries each format in order, returns first successful parse or `None`.

### Query Parsing

`parse_search_query(query: str) -> tuple[list, list, list]`

Splits query tokens into three categories:

| Prefix | Target | Example |
|--------|--------|---------|
| `#` | Category filters | `#food` → filter by account containing "food" |
| `$` | Amount filters | `$50` → filter by amount matching "50" |
| (none) | Text search | `walmart` → search descriptions |

Returns `(category_filters, amount_filters, text_parts)`.

### Transaction Filtering

`filter_transactions(transactions, query=None, begin=None, end=None, uncategorized_only=False, account_filter=None, category_filter=None) -> list`

Applies filters in order:
1. **Begin date** (inclusive) — transactions on or after
2. **End date** (exclusive) — transactions before
3. **Uncategorized only** — only `expenses:uncategorized` postings
4. **Account filter** — substring match on posting accounts
5. **Category filter** — `startswith` or substring match on posting accounts
6. **Query** — parsed via `parse_search_query()`, applies category/amount/text filters

#### Text Search Details

Text search joins query text parts with `.*` regex. If the pattern looks like a regex (`_is_regex()` detects metacharacters), it's used directly. Otherwise, `_build_fuzzy_pattern()` inserts `[^a-zA-Z0-9]*` between each character for flexible matching.

Search target string per transaction: `"{date} {description} {category} {amount} {code}"`

### Description Cleaning

`NOISE_WORDS` — frozenset containing:
- Common English words: `the`, `and`, `for`, `with`, `from`, `that`, ...
- Banking-specific terms: `debit`, `card`, `sig`, `purchase`, `pos`, `ach`, `web`, `pmt`, `authorized`, ...

`strip_specials(text: str) -> str`

Removes all non-alphanumeric characters except spaces.

`description_to_search_query(description: str) -> str`

Pipeline:
1. `strip_specials()` — remove punctuation
2. Split into tokens
3. Remove short tokens (≤2 characters)
4. Remove tokens in `NOISE_WORDS`
5. Remove pure digit tokens
6. Join remaining tokens with spaces

Used by the Categories TUI to generate search queries from transaction descriptions.

### CLI Interface

```
usage: hl_filter [-h] [-f FILE] [-q QUERY] [-b BEGIN] [-e END]
                 [--account PATTERN] [--category PATTERN]
                 [--uncategorized] [--noise] [-v] [--dry-run]
```

| Argument | Description |
|----------|-------------|
| `-f, --file` | Journal file path |
| `-q, --query` | Search query (supports #category, $amount, text) |
| `-b, --begin` | Start date filter |
| `-e, --end` | End date filter |
| `--account` | Account substring filter |
| `--category` | Category filter (startswith or substring) |
| `--uncategorized` | Show only uncategorized transactions |
| `--noise` | Utility mode: strip noise words from input and print result |
| `-v, --verbose` | Enable debug logging |
| `--dry-run` | No-op (included for consistency) |

The `--noise` mode is a standalone utility — it reads input text, applies `description_to_search_query()`, and prints the cleaned result. Useful for testing noise word removal.

---

## Cross-Module Patterns

### Shared Rules File Format

Four modules parse hledger rules files (`hl_classify`, `hl_rules_gen`, `hl_rules_diff`, `hl_recategorize`). The format is:

```
# Header settings
skip 1
fields date, description, amount, balance
date-format %m/%d/%Y
currency $
account1 assets:bank:prosperity:YMaximum-x0697
account2 expenses:uncategorized

# Rules
if walmart
 account2 expenses:food:grocery

if amazon
prime
 account2 expenses:shopping:online
```

Key semantics:
- `if PATTERN` starts a single-pattern rule
- Bare `if` followed by indented lines starts a multi-pattern rule (any pattern matches)
- First matching rule wins (order matters)
- `account2` sets the target expense account
- Top-level `account2` (before any `if`) is the default for unmatched transactions

### Local Dataclass Pattern

`hl_recategorize` defines its own `Posting` and `Transaction` (not imported from `hl_models`). This is the standard pattern for processing modules — they define dataclasses tailored to their specific parsing and computation needs rather than sharing a generic model.

### First-Match Semantics

All rule-matching code (classify, recategorize, rules-gen dedup) respects hledger's first-match rule ordering. Rules are typically sorted longest-first so the most specific pattern takes priority.

### Noise Stripping

Two independent noise-stripping implementations exist:
- `hl_rules_gen.strip_noise()` — six-regex pipeline for rules generation
- `hl_filter.NOISE_WORDS` + `description_to_search_query()` — word-based removal for search

These serve different purposes: `strip_noise` produces minimal match patterns for rules, while `description_to_search_query` produces human-readable search terms.

### Common CLI Flags

All five modules support `--dry-run` and `--verbose`. All modules that write files use atomic writes or backup patterns. All modules that interact with hledger use `hl_csv.setup_logging()` for dual-channel logging.

### Integration with Categories TUI

`hl_filter` is the primary search engine for the Categories TUI (`hl_categories_ui`). The TUI calls `filter_transactions()` for all search operations, `parse_date()` for date range filtering, and `description_to_search_query()` to suggest searches from selected transactions.

`hl_classify` and `hl_rules_gen` are invoked from the import pipeline (07) and can also be triggered from the Categories TUI's AI-assist features.

`hl_recategorize` is typically run standalone after rules have been updated, to retroactively apply new categorization to historical transactions.

`hl_rules_diff` is used to review changes before committing updated rules files — typically comparing a generated rules file against the current production rules.
