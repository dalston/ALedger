# hl merge

Merge overlapping CSV downloads into a single deduplicated file.

## Synopsis

```
hl merge CSV_FILE CSV_FILE [CSV_FILE...] [OPTIONS]
```

## Description

Combines multiple CSV exports that may overlap in time. Deduplicates by creating a fingerprint from date + description + amount, keeping one copy of each unique transaction.

## Options

| Flag | Description |
|---|---|
| `CSV_FILE` | Two or more CSV files (positional) |
| `-o OUTPUT` | Output file (required) |
| `--dry-run` | Preview without writing |
| `-v`, `--verbose` | Show detailed processing |

## Examples

```bash
# Merge two overlapping exports
hl merge import/export_20260215.csv import/export_20260301.csv -o import/merged.csv

# Preview
hl merge import/export_*.csv -o import/merged.csv --dry-run
```

## See Also

[Importing Transactions](../importing.md), [hl preprocess](hl-preprocess.md)
