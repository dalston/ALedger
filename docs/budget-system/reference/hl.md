# hl — Command Reference

`hl` is the unified launcher for all organization ledger tools. Run `hl` with no arguments to see the command menu.

---

## Usage

```
hl [COMMAND] [OPTIONS]
```

---

## Commands

### Interactive / TUI

| Command | Alias | Description |
|---|---|---|
| [`hl categories`](hl-categories.md) | `cat` | Interactive transaction categorization |
| [`hl ai`](hl-ai.md) | | AI accounting assistant (chat interface) |

### Importing & Processing

| Command | Alias | Description |
|---|---|---|
| [`hl import`](hl-import.md) | `import-bank` | Import bank CSV into journal |
| [`hl preprocess`](hl-preprocess.md) | `prep` | Clean bank CSVs before import |
| [`hl merge`](hl-merge.md) | | Merge overlapping CSV downloads |
| [`hl overlap`](hl-overlap.md) | | Check CSV against journal for overlaps |
| [`hl latest`](hl-latest.md) | | Manage `.latest` import tracking files |

### Categorization

| Command | Alias | Description |
|---|---|---|
| [`hl recategorize`](hl-recategorize.md) | `recat` | Re-apply rules to journal entries |
| [`hl classify`](hl-classify.md) | `csv-categories` | AI-assisted CSV categorization |
| [`hl rules-generate`](hl-rules-generate.md) | `rgen` | Generate rules from journal history |
| [`hl rules-diff`](hl-rules-diff.md) | `rdiff` | Compare two rules files |

### Verification

| Command | Alias | Description |
|---|---|---|
| [`hl reconcile`](hl-reconcile.md) | `recon` | Reconcile bank CSV against journal |
| [`hl dedupe`](hl-dedupe.md) | | Detect duplicate journal entries |
| [`hl journal-diff`](hl-journal-diff.md) | `jdiff` | Compare two journal files |

### Reporting

| Command | Alias | Description |
|---|---|---|
| [`hl chart`](hl-chart.md) | `csv-chart` | Generate charts from CSV data |
| [`hl forecast-generate`](hl-forecast-generate.md) | `fgen` | Generate forecast from history |

---

## Common Flags

Most `hl` commands support:

| Flag | Description |
|---|---|
| `--help`, `-h` | Show help with usage examples |
| `--dry-run` | Preview changes without modifying files |
| `-v`, `--verbose` | Show detailed processing output |
| `-f FILE` | Specify input journal or CSV file |
