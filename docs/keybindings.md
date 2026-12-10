# Keybindings Reference

Keyboard shortcuts for all TUI interfaces in the `hl` project. Keys listed with `/` are alternatives (e.g. `j / ↓` means either works).

---

## Universal Keys

These keys work in every TUI:

| Key | Action |
|-----|--------|
| `?` | Toggle help overlay |
| `q` / `Esc` | Back / quit |
| `/` | Open search |
| `j` / `↓` | Move down |
| `k` / `↑` | Move up |

---

## Launcher (`hl`)

| Key | Action |
|-----|--------|
| `j` / `↓` | Move down |
| `k` / `↑` | Move up |
| `g` / `Home` | First item |
| `G` / `End` | Last item |
| `PgUp` / `PgDn` | Page up / down |
| `Enter` | Launch selected command |
| `/` | Search / filter commands |
| `?` | Toggle help |
| `q` / `Esc` / `Backspace` | Quit |

---

## Categories (`hl categories`)

### Startup Menu

| Key | Action |
|-----|--------|
| `j` / `↓` | Move cursor down |
| `k` / `↑` | Move cursor up |
| `l` / `→` / `Enter` | Open selected view |
| `1` / `t` | Transaction List |
| `2` / `c` | Category Tree |
| `?` | Help screen |
| `Ctrl-Q` | Quit (with confirmation) |

### Transaction List View

| Key | Action |
|-----|--------|
| `j` / `↓` | Move down |
| `k` / `↑` | Move up |
| `Space` | Select / deselect transaction |
| `c` | Set category for selection |
| `.` | Repeat last category assignment |
| `s` | Cycle sort order |
| `Tab` | Switch to tree view |
| `/` | Search transactions |
| `?` | Toggle help |
| `q` / `Backspace` | Back |

### Category Tree View

| Key | Action |
|-----|--------|
| `j` / `↓` | Move down |
| `k` / `↑` | Move up |
| `h` / `←` | Collapse node |
| `l` / `→` | Expand node |
| `Enter` | Drill into category |
| `Tab` | Switch to list view |
| `/` | Search |
| `?` | Toggle help |
| `q` / `Backspace` | Back |

### Tree → Transaction Detail

| Key | Action |
|-----|--------|
| `Space` | Select / deselect |
| `c` | Set category |
| `.` | Repeat last category |
| `s` | Cycle sort order |
| `h` / `←` | Back to tree |
| `/` | Search |
| `?` | Toggle help |
| `q` | Back |

### Search Mode (Categories & Classify)

| Key | Action |
|-----|--------|
| `Enter` | Accept search |
| `Esc` | Cancel search |
| `Ctrl-A` / `Ctrl-E` | Jump to start / end |
| `Ctrl-K` | Kill to end of line |
| `Ctrl-W` | Delete word backward |
| `Alt-F` / `Alt-B` | Word forward / backward |

### Shift-Arrow Selection

| Key | Action |
|-----|--------|
| `Shift-↑` | Extend selection up |
| `Shift-↓` | Extend selection down |
| `Shift-←` | Select to start |
| `Shift-→` | Select to end |

---

## Classify (`hl classify`)

Same as Categories with these additions:

| Key | Action |
|-----|--------|
| `I` | Import selected transactions |
| `u` | Undo last action |
| `Ctrl-R` | Redo |

---

## Calendar (`hl calendar`)

### Navigation

| Key | Action |
|-----|--------|
| `h` / `←` | Move cursor left |
| `l` / `→` | Move cursor right |
| `k` / `↑` | Move cursor up / scroll |
| `j` / `↓` | Move cursor down / scroll |
| `H` / `Shift-←` | Previous period |
| `L` / `Shift-→` | Next period |
| `K` / `Shift-↑` | Zoom out (day → week → month → year) |
| `J` / `Shift-↓` | Zoom in (year → month → week → day) |
| `Ctrl-H` | First day of previous month |
| `Ctrl-L` | First day of next month |
| `Ctrl-K` | Jump up (week / period) |
| `Ctrl-D` | Jump down (week / period) |
| `t` | Jump to today |
| `g` | Go to date (e.g. "Mar 2026", "Q1 2026") |
| `Enter` | Select day / open transaction |
| `Backspace` | Back (exit if at top level) |
| `Tab` | Next day with transactions |
| `Shift-Tab` | Previous day with transactions |
| `v` | Toggle list view |
| `PgUp` / `PgDn` | Navigate period |

### Search

| Key | Action |
|-----|--------|
| `/` | Open search bar |
| `Esc` | Clear search / back |
| `#food` | Filter by category (prefix with `#`) |

### Panels

| Key | Action |
|-----|--------|
| `Ctrl-S` | Toggle statistics sidebar |
| `Ctrl-]` | Toggle legend panel |

### Clipboard & Export

| Key | Action |
|-----|--------|
| `Ctrl-Y` | Copy transaction to clipboard |
| `Ctrl-E` | Export current view to CSV |

### Exit

| Key | Action |
|-----|--------|
| `q` / `Esc` | Back (exit at top level) |
| `Ctrl-C` | Force quit |

---

## Workflow Manager (`hl workflow`)

### List Panel

| Key | Action |
|-----|--------|
| `j` / `↓` | Move down |
| `k` / `↑` | Move up |
| `l` / `→` / `Enter` | Open detail panel |
| `/` | Search workflows |
| `c` | Create new workflow |
| `d` | Delete selected workflow |
| `r` | Run selected workflow |
| `L` | Full-screen logs viewer |
| `?` | Toggle help |
| `q` | Quit |

### Detail Panel (Read-Only)

| Key | Action |
|-----|--------|
| `h` / `←` | Return to list panel |
| `Tab` | Switch list ↔ detail |
| `J` / `K` | Move step cursor |
| `i` | Enter edit mode |
| `Space` / `Enter` | Toggle boolean fields |
| `r` | Run workflow |
| `L` | Full-screen logs viewer |
| `?` | Toggle help |
| `q` / `Esc` | Back to list |

### Detail Panel (Edit Mode)

| Key | Action |
|-----|--------|
| `Enter` | Edit selected field value |
| `t` | Toggle enabled/disabled |
| `a` | Add step |
| `x` | Remove selected step |
| `o` | Open in external editor |
| `n` | Rename workflow |
| `e` | Edit description |
| `N` | Edit notes |
| `Esc` | Return to read-only mode |
| `q` | Quit |

---

## Web Interface

The web interface uses mouse-driven controls with these keyboard shortcuts:

| Key / Control | Action |
|---------------|--------|
| Theme toggle button | Cycle dark → light → slate |
| Settings panel | Switch theme, configure date ranges |
| Ctrl-F (browser) | Find in page |

---

## Shared Chrome

All TUIs share visual chrome from `hl_curses_ui.py`:

- **Status bar** — top row showing context (file, view name, counts)
- **Footer** — bottom row with key hints for current context
- **Help overlay** — centered popup triggered by `?`, dismissed by `?` / `q` / `Esc`

---

## Adding Transactions (Quick Entry)

Manual transactions tagged `manual:true` for safe reconciliation against future bank imports. See `docs/budget-system/data-entry.md`.

| Context | Key | Action |
|-----|-----|--------|
| `hl categories` | `a` | Open quick-entry modal (today's date) |
| `hl categories` | `A` | Open prefilled from highlighted row |
| `hl calendar`   | `a` / `A` | Open with selected date prefilled |
| `hl classify`   | `a` / `A` | Open from current CSV row |
| All TUIs above  | `u` | Undo last manual entry (50-deep ring) |
| Web dashboard   | `n` | Open Quick Entry side panel (edit-mode) |
| Web panel       | `Ctrl+Enter` | Save and close |
| Web panel       | `Ctrl+Shift+Enter` | Save and continue |
| Web panel       | `Esc` | Close panel |
| Web toast       | `[Undo]` link | Reverse most-recent entry (30s window) |
