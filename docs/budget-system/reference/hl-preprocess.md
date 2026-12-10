# hl preprocess

Clean and normalize bank CSV files before import.

## Synopsis

```
hl preprocess CSV_FILE [OPTIONS]
hl prep CSV_FILE [OPTIONS]
```

## Description

Prepares raw bank CSV exports for import by normalizing whitespace, stripping dollar signs, and detecting potential duplicate rows within the CSV itself.

## Options

| Flag | Description |
|---|---|
| `CSV_FILE` | Input CSV file (positional) |
| `-f FILE` | Alternative: specify input file with flag |
| `-o OUTPUT` | Output file (default: stdout) |
| `-t THRESHOLD` | Duplicate detection threshold 0–1 (default: 0.85) |
| `-i`, `--interactive` | Interactively review flagged entries |
| `--keep-flagged` | Keep flagged entries in output |
| `--dry-run` | Preview without writing |
| `-v`, `--verbose` | Show detailed processing |

## Examples

```bash
# Clean a CSV and write to new file
hl preprocess import/export_20260301.csv -o import/clean.csv

# Preview changes
hl preprocess import/export_20260301.csv --dry-run

# Interactive review of flagged duplicates
hl preprocess import/export_20260301.csv -i

# Lower duplicate threshold (more sensitive)
hl preprocess import/export_20260301.csv -t 0.75
```

## See Also

[Importing Transactions](../importing.md), [hl import](hl-import.md), [hl merge](hl-merge.md)
