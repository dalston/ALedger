# 09 — Categories TUI

Interactive transaction categorisation interface (`lib/hl/hl_categories_ui.py`, ~1,800 lines) assembled from four mixin modules plus shared curses utilities and a structural protocol.

---

## Module Signature

```python
"""hl_categories_ui — core orchestrator for hledger Categories UI.

Assembles the CategoriesUI application from independently developed mixin
modules (tree view, list view, command palette, AI assistant) and provides
the event loop, state management, drawing dispatch, and CLI wiring.
"""
from __future__ import annotations

__all__ = ["CategoriesUI"]
```

---

## Architecture

`CategoriesUI` uses **cooperative multiple inheritance** — four optional mixins are imported at module load time with `try/except ImportError`, collected into `_mixins: list[type]`, and unpacked into the class bases:

```python
class CategoriesUI(*_mixins):
```

Each mixin is optional. If a mixin fails to import, the UI still launches but that view/feature is unavailable.

| Mixin | Source | Lines | Provides |
|-------|--------|-------|----------|
| `TreeMixin` | `hl_tree_ui.py` | ~1,060 | Category tree view, expand/collapse, tree-scoped transaction list |
| `ListMixin` | `hl_list_ui.py` | ~1,186 | Flat transaction list with sorting, inline editing, split, tag |
| `PaletteMixin` | `hl_palette_ui.py` | ~694 | Command palette overlay (fuzzy search over actions) |
| `AIMixin` | `hl_ai_ui.py` | ~647 | AI assistant panel integration |

---

## Views and Modes

The UI is a state machine with four **views** and several **modes** (defined in `hl_curses_ui`):

```python
# Views
VIEW_STARTUP          # loading splash
VIEW_TRANSACTIONS     # flat transaction list (ListMixin)
VIEW_TREE             # category tree (TreeMixin)
VIEW_TREE_TRANSACTIONS  # tree + transactions side panel

# Modes
MODE_NORMAL, MODE_SEARCH, MODE_CATEGORY, MODE_CONFIRM,
MODE_HELP, MODE_UNDO_HISTORY, MODE_COMMAND_PALETTE,
MODE_RENAME, MODE_SPLIT, MODE_TAG
```

The main menu offers two entry points:

```python
MENU_ITEMS = [
    ('Transaction List', VIEW_TRANSACTIONS),
    ('Category Tree', VIEW_TREE),
]
```

---

## CategoriesUI Constructor

```python
def __init__(self, root_file: str, begin: str = '', end: str = '',
             period: str = '', account: str = '',
             uncategorized: bool = False, query_args: list = None,
             initial_view: str = ''):
```

Loads transactions via `hl_journal`, initialises filter state, and starts the curses event loop. Key instance attributes:

| Attribute | Type | Purpose |
|-----------|------|---------|
| `all_txns` | `list` | Full transaction list from journal |
| `filtered` | `list` | Currently visible (after search/filter) |
| `all_accounts` | `list` | Account names for autocomplete |
| `completer` | `AccountCompleter` | Tab-completion in category edit mode |
| `view` | `str` | Current view constant |

---

## UI Protocol

`hl_ui_protocol.py` (~52 lines) defines `TransactionLike`, a `Protocol` class that decouples views from the concrete `Transaction` model:

```python
@runtime_checkable
class TransactionLike(Protocol):
    date: str
    description: str
    amount: Decimal
    account: str
    ...
```

This lets list/tree/calendar views accept both `Transaction` objects and lightweight CSV preview rows.

---

## Shared Curses Utilities

`hl_curses_ui.py` (~756 lines) is the foundation layer used by all TUI modules:

```python
__all__ = [
    # Color constants
    "COLOR_NORMAL", "COLOR_GREEN", "COLOR_RED", "COLOR_YELLOW",
    "COLOR_CYAN", "COLOR_BLUE", "COLOR_MAGENTA", "COLOR_DIM",
    "COLOR_STATUS_BAR", "COLOR_TREE_BRANCH", "COLOR_CURSOR",
    "COLOR_POPUP", "COLOR_POPUP_SEL", "COLOR_POPUP_BORDER",
    # View/mode/sort constants (see above)
    "VIEW_STARTUP", "VIEW_TRANSACTIONS", "VIEW_TREE", ...
    "MODE_NORMAL", "MODE_SEARCH", ...
    "SORT_DATE_ASC", "SORT_DATE_DESC", ...
    # Panel modes
    "PANEL_HIDDEN", "PANEL_STATS", "PANEL_SETTINGS", "PANEL_CYCLE",
    # Sentinel values
    "AI_CATEGORY_SENTINEL", "AI_THINKING_SENTINEL", "NEW_CATEGORY_SENTINEL",
    # Functions
    "init_colors", "check_term_size", "draw_size_warning",
    "safe_addstr", "truncate", "truncate_start",
    "format_amount", "copy_to_clipboard", "export_transactions_csv",
    "enable_mouse",
    # Widgets
    "LineEditor", "AccountCompleter",
]
```

### Key Components

| Component | Purpose |
|-----------|---------|
| `init_colors()` | Initialise curses color pairs via `apply_shared_theme()` |
| `safe_addstr()` | Write to screen catching curses boundary errors |
| `truncate(s, w)` | Right-truncate with ellipsis |
| `truncate_start(s, w)` | Left-truncate (for long account names) |
| `format_amount(d)` | Right-align dollar amount with color (green positive, red negative) |
| `LineEditor` | Single-line text editor widget with cursor movement, insert, delete |
| `AccountCompleter` | Dropdown autocomplete popup for account names |
| `enable_mouse()` | Enable mouse events with xterm SGR protocol |

---

## CLI Mode

```bash
hl categories [OPTIONS] [QUERY...]
hl cat --uncategorized             # show only uncategorized transactions
hl cat -b 2026-01 -e 2026-02      # date range filter
hl cat --view tree                 # start in tree view
```
