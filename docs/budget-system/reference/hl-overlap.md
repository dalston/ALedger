# hl overlap

Check a CSV file for transactions that overlap with existing journal entries.

## Synopsis

```
hl overlap CSV_FILE [OPTIONS]
```

## Description

Compares transactions in a bank CSV against the journal to detect potential duplicates. Uses content-aware matching that goes beyond hledger's built-in date-based duplicate detection.

## Options

| Flag | Description |
|---|---|
| `CSV_FILE` | CSV file to check (positional) |
| `-f FILE` | Journal file to check against |
| `-t THRESHOLD` | Match threshold 0–1 (default: 0.80) |
| `-i`, `--interactive` | Interactively review matches |
| `--batch` | Non-interactive batch mode |
| `--dry-run` | Preview only |
| `-v`, `--verbose` | Detailed output |

## Examples

```bash
# Check for overlaps
hl overlap import/export_20260301.csv

# Interactive review
hl overlap import/export_20260301.csv -i

# Lower threshold (more matches)
hl overlap import/export_20260301.csv -t 0.70

# Check against a specific journal
hl overlap import/export_20260301.csv -f data/2026.journal
```

## See Also

[Importing Transactions](../importing.md), [hl dedupe](hl-dedupe.md), [hl import](hl-import.md)
