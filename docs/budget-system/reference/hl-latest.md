# hl latest

Manage `.latest` import tracking files that prevent duplicate imports.

## Synopsis

```
hl latest status [OPTIONS]
hl latest reset [OPTIONS]
hl latest set DATE [OPTIONS]
hl latest catchup [OPTIONS]
```

## Description

hledger uses `.latest.FILE.csv` marker files to track which transactions have already been imported from each CSV source. This prevents the same transactions from being imported twice. `hl latest` provides subcommands to inspect and manipulate these tracking files.

## Subcommands

| Subcommand | Description |
|---|---|
| `status` | Show tracking state for all known CSV sources |
| `reset` | Clear tracking (next import will re-process everything) |
| `set DATE` | Set the latest imported date to a specific value |
| `catchup` | Mark all transactions in a CSV as already imported |

## Options

| Flag | Description |
|---|---|
| `-d DIR` | Directory containing `.latest.*` files (default: current directory) |
| `-f FILE` | Journal file for context |
| `-i`, `--interactive` | Prompt before each change |
| `--dry-run` | Preview changes without modifying files |
| `-v`, `--verbose` | Detailed output |

## Examples

```bash
# Check current import tracking state
hl latest status

# Check tracking for a specific directory
hl latest status -d import/

# Reset all tracking (re-import everything next time)
hl latest reset --dry-run
hl latest reset

# Set tracking to a specific date
hl latest set 2026-03-01

# Mark everything as imported (skip old transactions)
hl latest catchup
```

## See Also

[Importing](../importing.md), [hl import](hl-import.md), [hl overlap](hl-overlap.md)
