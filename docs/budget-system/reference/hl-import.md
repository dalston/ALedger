# hl import

Import bank CSV files into the journal.

## Synopsis

```
hl import [OPTIONS]
hl import-bank [OPTIONS]
```

## Description

Scans the import directory for bank CSV files, preprocesses them, imports new transactions into the journal using hledger's import mechanism, and archives the CSVs. Duplicate transactions (already in the journal) are automatically skipped.

## Options

| Flag | Description |
|---|---|
| `-f CSV` | Import a specific CSV file |
| `-d`, `--dry-run` | Preview without modifying files |
| `-l`, `--list` | List CSV files available for import |
| `--config PATH` | Path to config file (default: `etc/import.yaml`) |
| `-v`, `--verbose` | Show detailed processing output |

## Process

1. Scans `import/` for files matching `CSV_PATTERNS` from config
2. Preprocesses: normalizes whitespace, strips dollar signs
3. Runs `hledger import` with the matched rules file
4. Skips transactions already in the journal (duplicate detection)
5. Moves processed CSVs to `imported/`

## Examples

```bash
# List available CSVs
hl import --list

# Preview import
hl import --dry-run

# Import all pending CSVs
hl import

# Import a specific file
hl import -f import/export_20260301.csv

# Verbose output
hl import -v
```

## Configuration

Reads `etc/import.yaml`:

```yaml
downloads_dir: import
ledger_file: main.journal
archive_dir: imported
csv_patterns:
  - "export_*.csv"
bank_mappings:
  export_: prosperity
institutions:
  prosperity:
    name: "Prosperity Bank"
    rules_file: prosperity
    accounts:
      - id: "YMaximum-x0697"
        csv_patterns: ["export_*.csv"]
```

## See Also

[Importing Transactions](../importing.md), [hl preprocess](hl-preprocess.md), [hl overlap](hl-overlap.md), [hl latest](hl-latest.md)
