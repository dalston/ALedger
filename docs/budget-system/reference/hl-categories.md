# hl categories

Interactive TUI for browsing and categorizing transactions.

## Synopsis

```
hl categories [OPTIONS]
hl cat [OPTIONS]
```

## Description

Opens a full-screen terminal interface for browsing transactions. Select transactions and assign expense categories interactively. Changes are written directly to the journal file.

## Options

| Flag | Description |
|---|---|
| `-f FILE` | Journal file (default: auto-detect) |
| `-b DATE`, `--begin DATE` | Start date (`YYYY-MM-DD`) |
| `-e DATE`, `--end DATE` | End date (`YYYY-MM-DD`) |
| `-p PERIOD`, `--period PERIOD` | Period expression |
| `--account ACCOUNT` | Filter to a specific account |
| `--uncategorized` | Show only uncategorized transactions |
| `--view {list,tree}` | Initial view mode |
| `--batch` | Batch mode (non-interactive) |
| `--dry-run` | Preview changes without writing |

## Keyboard Shortcuts

| Key | Action |
|---|---|
| `↑`/`↓` or `j`/`k` | Navigate |
| `/` | Search |
| `Space` | Select/deselect transaction |
| `c` | Set category for selected transactions |
| `.` | Apply last-used category |
| `n` / `N` | Next / previous uncategorized |
| `*` | Select all uncategorized |
| `Tab` | Toggle list/tree view |
| `E` | Open in `$EDITOR` |
| `q` | Quit |

## Search Syntax

- `walmart` — match description
- `#food` — match category
- `#food walmart` — match both

## Examples

```bash
# Categorize uncategorized transactions
hl categories --uncategorized

# Browse January transactions
hl categories -b 2026-01 -e 2026-02

# Browse food expenses
hl categories --account expenses:food

# Preview mode
hl categories --dry-run
```

## See Also

[Categorizing Transactions](../categorizing.md), [hl recategorize](hl-recategorize.md)
