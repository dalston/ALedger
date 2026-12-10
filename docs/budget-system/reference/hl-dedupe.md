# hl dedupe

Detect and optionally remove duplicate entries in the journal.

## Synopsis

```
hl dedupe [OPTIONS]
```

## Description

Scans the journal for duplicate transactions using fuzzy matching. Can run interactively (review each duplicate), in batch mode (report only), or in auto mode (remove exact duplicates automatically).

## Options

| Flag | Description |
|---|---|
| `-f FILE` | Journal file (default: auto-detect) |
| `-t THRESHOLD` | Similarity threshold 0–1 (default: 0.85) |
| `-i`, `--interactive` | Interactively review each duplicate pair |
| `--batch` | Report duplicates without prompting |
| `--auto` | Automatically remove exact duplicates |
| `--dry-run` | Preview removals without modifying files |
| `-v`, `--verbose` | Detailed output |

## Examples

```bash
# Check for duplicates (report only)
hl dedupe --dry-run

# Interactive duplicate resolution
hl dedupe -i

# Auto-remove exact duplicates (preview)
hl dedupe --auto --dry-run

# Auto-remove exact duplicates
hl dedupe --auto

# Lower threshold (finds near-duplicates)
hl dedupe -t 0.75
```

## See Also

[Reconciling](../reconciling.md), [hl overlap](hl-overlap.md), [hl reconcile](hl-reconcile.md)
