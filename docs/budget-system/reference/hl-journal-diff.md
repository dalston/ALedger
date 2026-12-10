# hl journal-diff

Compare two journal files and show differences.

## Synopsis

```
hl journal-diff FILE_A FILE_B [OPTIONS]
hl jdiff FILE_A FILE_B [OPTIONS]
```

## Description

Compares two journal files and reports transactions that are added, removed, or modified between them. Useful for reviewing changes after bulk operations.

## Options

| Flag | Description |
|---|---|
| `FILE_A`, `FILE_B` | Journal files to compare (positional) |
| `-a` | Show only transactions in A but not B |
| `-b` | Show only transactions in B but not A |
| `-m` | Show modified transactions |
| `-A` | Show account-level diff |
| `--show-all` | Show all differences |
| `--match-strategy STRAT` | Matching: `exact`, `fuzzy`, `date-amount` |
| `--fuzzy-threshold N` | Fuzzy match threshold (0–1) |
| `--account-filter REGEX` | Filter by account pattern |
| `--date-range START:END` | Filter by date range |
| `--ignore-accounts PREFIXES` | Ignore account prefixes |
| `-o FORMAT` | Output: `text`, `csv`, `json` |
| `--no-color` | Disable color output |

## Examples

```bash
# Compare before and after recategorization
hl journal-diff data/2026.journal data/2026.journal.bak

# Show only added transactions
hl journal-diff data/2026.journal data/2026.journal.bak -a

# Account-level summary
hl journal-diff data/2026.journal data/2026.journal.bak -A

# CSV output for further processing
hl journal-diff data/2026.journal data/2026.journal.bak -o csv
```

## See Also

[Reconciling](../reconciling.md), [hl rules-diff](hl-rules-diff.md)
