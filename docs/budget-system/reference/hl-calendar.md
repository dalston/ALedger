# hl calendar

Searchable calendar TUI for hledger transactions.

## Synopsis

```
hl calendar [OPTIONS]
hl cal [OPTIONS]
```

## Description

Interactive terminal calendar that displays transactions with color-coded categories. Supports multiple time scales (day, week, month, quarter, year) with keyboard-driven navigation and search. Drilling into a day shows transaction detail; pressing Enter again opens `hl categories` for that day.

## Options

| Flag | Description |
|---|---|
| `-f`, `--file` | Path to hledger journal file |
| `--scale SCALE` | Initial time scale: `day`, `week`, `month` (default), `quarter`, `year` |
| `--date DATE` | Initial date to focus on (YYYY-MM-DD) |
| `-v`, `--verbose` | Enable verbose logging |
| `--dry-run` | Read-only mode (default behavior) |

## Key Bindings

| Key | Action |
|---|---|
| `/` | Search (text terms, `#category` filters) |
| `Shift+Up` | Zoom out (day → week → month → quarter → year) |
| `Shift+Down` | Zoom in (year → quarter → month → week → day) |
| Arrow keys | Navigate within view |
| `h`/`j`/`k`/`l` | Vim-style navigation |
| `Enter` | Drill into day detail; again opens `hl cat` |
| `Backspace` | Back (close overlay / clear search / exit) |
| `Ctrl+]` | Toggle category legend panel |
| `?` | Keyboard reference overlay |
| `t` | Jump to today |
| `ESC` / `q` | Back (close overlay / clear search / exit) |
| `Ctrl+C` | Quit |

## Examples

```bash
# Open calendar in default month view
hl calendar

# Start in week view
hl calendar --scale week

# Jump to a specific date
hl cal --date 2026-01-15

# Use a specific journal file
hl cal -f main.journal
```

## See Also

[hl-categories](hl-categories.md), [hl](hl.md)
