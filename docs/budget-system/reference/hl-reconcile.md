# hl reconcile

Reconcile a bank CSV export against journal entries.

## Synopsis

```
hl reconcile CSV_FILE [OPTIONS]
hl recon CSV_FILE [OPTIONS]
```

## Description

Matches transactions from a bank CSV against journal entries by date and amount. Reports matched, unmatched-in-CSV (missing from journal), and unmatched-in-journal (possible duplicates) transactions.

## Options

| Flag | Description |
|---|---|
| `CSV_FILE` | Bank CSV file (positional) |
| `-f FILE` | Journal file to reconcile against |
| `-a ACCOUNT` | Bank account name (default: `assets:bank:prosperity:YMaximum-x0697`) |
| `-i`, `--interactive` | Interactive reconciliation mode |
| `--batch` | Non-interactive batch mode |
| `--dry-run` | Preview only |
| `-v`, `--verbose` | Detailed output |

## Examples

```bash
# Reconcile a bank statement
hl reconcile import/export_20260301.csv

# Interactive mode
hl reconcile import/export_20260301.csv -i

# Batch report
hl reconcile import/export_20260301.csv --batch

# Specific account
hl reconcile import/export_20260301.csv -a assets:bank:chase:checking
```

## See Also

[Reconciling](../reconciling.md), [hl dedupe](hl-dedupe.md), [hl journal-diff](hl-journal-diff.md)
