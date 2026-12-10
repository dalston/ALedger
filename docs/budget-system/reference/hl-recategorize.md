# hl recategorize

Re-apply categorization rules to existing journal entries.

## Synopsis

```
hl recategorize -s SOURCE -r RULES [OPTIONS]
hl recat -s SOURCE -r RULES [OPTIONS]
```

## Description

Reads a journal file and re-applies rules from a rules file to recategorize transactions. Useful after adding new rules to retroactively fix historical categorization. Creates a backup by default.

## Options

| Flag | Description |
|---|---|
| `-s SOURCE` | Source journal file (required) |
| `-r RULES` | Rules file (required) |
| `-o OUTPUT` | Output file (default: overwrites source) |
| `--mode {replace,append}` | Write mode (default: `replace`) |
| `--backup` / `--no-backup` | Create backup before overwriting (default: on) |
| `--dry-run` | Preview changes without writing |
| `--verbose` | Show detailed output |
| `--diff` | Show diff of changes |
| `--date-begin DATE` | Only recategorize after this date |
| `--date-end DATE` | Only recategorize before this date |
| `--account PATTERN` | Only recategorize matching accounts |

## Examples

```bash
# Preview what would change
hl recategorize -s data/2026.journal -r rules/prosperity-checking-x0697.rules --dry-run

# Apply rules with diff output
hl recategorize -s data/2026.journal -r rules/prosperity-checking-x0697.rules --diff

# Only recategorize uncategorized entries
hl recategorize -s data/2026.journal -r rules/prosperity-checking-x0697.rules --account uncategorized

# Recategorize a specific date range
hl recategorize -s data/2026.journal -r rules/prosperity-checking-x0697.rules --date-begin 2026-01 --date-end 2026-02
```

## See Also

[Categorizing Transactions](../categorizing.md), [hl categories](hl-categories.md), [hl rules-generate](hl-rules-generate.md)
