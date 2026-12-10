# hl git

Git integration for journal files — stage, commit, log, diff, and restore.

## Synopsis

```
hl git <subcommand> [OPTIONS]
```

## Description

Manages version control for journal-related files (`data/`, `budget/`, `rules/`, `main.journal`). All operations are filtered to journal paths only, keeping non-journal files out of commits.

## Subcommands

### status

Show git status filtered to journal paths.

```bash
hl git status
```

### commit

Stage and commit journal files with an auto-generated or custom message.

```bash
hl git commit                      # auto-generated message
hl git commit -m "March reconcile" # custom message
hl git commit --dry-run            # preview without committing
```

### log

Show recent commits affecting journal files.

```bash
hl git log          # last 20 commits (default)
hl git log -n 5     # last 5 commits
```

### diff

Diff journal files against a git ref.

```bash
hl git diff              # diff against HEAD
hl git diff --ref HEAD~3 # diff against 3 commits ago
```

### restore

Restore a journal file from a previous commit.

```bash
hl git restore data/2026.journal --ref HEAD~1
```

## Options

| Flag | Description |
|---|---|
| `-m MESSAGE` | Commit message (commit subcommand) |
| `-n COUNT` | Number of log entries (log subcommand, default: 20) |
| `--ref REF` | Git ref for diff/restore (default: HEAD) |
| `--dry-run` | Preview without modifying files |
| `-v`, `--verbose` | Detailed output |

## Journal Paths

Operations are scoped to: `data/`, `budget/`, `rules/`, `main.journal`.

## See Also

[hl backup](hl-backup.md), [hl journal-diff](hl-journal-diff.md)
