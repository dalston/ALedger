# hl backup

Create timestamped backups of journal files and rotate old copies.

## Synopsis

```
hl backup [OPTIONS] [FILE...]
```

## Description

Creates timestamped backup copies of journal, rules, and budget files. Backups are stored in a configurable directory (default: `backups/`) with microsecond-precision timestamps to avoid collisions. Supports listing available backups and rotating old copies beyond a retention limit.

## Options

| Flag | Description |
|---|---|
| `--list` | List available backups |
| `--rotate` | Remove oldest backups beyond `--max-count` |
| `--all` | Include rules and budget files (not just data) |
| `--max-count N` | Maximum backups to keep per file (default: 10) |
| `--backup-dir DIR` | Backup directory (default: `backups/`) |
| `--dry-run` | Preview without modifying files |
| `-v`, `--verbose` | Detailed output |

## Examples

```bash
# Backup journal files
hl backup

# Backup everything (journal + rules + budget)
hl backup --all

# List available backups
hl backup --list

# Rotate old backups (keep last 5)
hl backup --rotate --max-count 5

# Preview rotation
hl backup --rotate --max-count 5 --dry-run
```

## Backup Format

Files are copied with a timestamp suffix:

```
data/2026.journal → backups/2026.journal.20260311-143025123456
```

The timestamp format is `YYYYMMDD-HHMMSSffffff` (microsecond precision).

## Library API

```python
from hl.hl_backup import backup_file, backup_journal, list_backups, rotate_backups

# Backup a single file
info = backup_file("data/2026.journal", backup_dir="backups/")

# Backup all journal files
infos = backup_journal(backup_dir="backups/", include_all=True)

# List backups
for info in list_backups(backup_dir="backups/"):
    print(f"{info.original} → {info.backup_path} ({info.size_human})")

# Rotate old backups
removed = rotate_backups(backup_dir="backups/", max_count=5)
```

## See Also

[hl git](hl-git.md), [Importing](../importing.md)
