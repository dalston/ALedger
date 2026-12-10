# 05 — CLI Launcher

The unified launcher (`bin/hl`, ~568 lines) is the single entry point for all 19 subcommands. It also has a companion TUI launcher (`lib/hl/hl_tui.py`, ~726 lines) that provides a curses menu interface.

---

## bin/hl — The Launcher Script

`bin/hl` is an executable Python script (no `.py` extension) at the project root.

### Startup Sequence

1. Resolve `SCRIPT_DIR` and `PROJECT_ROOT` relative to `__file__`.
2. Insert `lib/` into `sys.path`.
3. Import `from hl import __version__`.
4. Parse top-level flags (`--help`, `--version`) and handle `status` subcommand.
5. If no subcommand → call `_try_tui_launcher()` to show interactive menu.
6. If subcommand given → look up in `_COMMANDS`, import module, call `module.main(argv)`.

### Command Registry

The `_COMMANDS` list is the authoritative source of all subcommands. Each entry is a dict:

```python
_COMMANDS = [
    {
        'name': 'categories',
        'aliases': ['cat'],
        'module': 'hl.hl_categories_ui',
        'type': 'tui',
        'summary': 'Interactive transaction categorization',
        'detail': 'Search, filter, and recategorize transactions with tree/list views...',
    },
    {
        'name': 'ai',
        'aliases': [],
        'module': 'hl.hl_ai',
        'type': 'tui',
        'summary': 'AI accounting assistant',
        'detail': 'Chat with an AI assistant that has access to hledger tools...',
    },
    {
        'name': 'calendar',
        'aliases': ['cal'],
        'module': 'hl.hl_calendar',
        'type': 'tui',
        'summary': 'Calendar view of transactions',
        'detail': 'Browse transactions in day/week/month/quarter/year views...',
    },
    # --- Processing tools below ---
    {
        'name': 'recategorize',
        'aliases': ['recat'],
        'module': 'hl.hl_recategorize',
        'type': 'processing',
        'summary': 'Re-apply categorization rules to journal',
        'detail': '...',
    },
    {
        'name': 'classify',
        'aliases': ['csv-categories'],
        'module': 'hl.hl_classify',
        'type': 'processing',
        'summary': 'LLM-assisted CSV categorization',
        'detail': '...',
    },
    {
        'name': 'chart',
        'aliases': ['csv-chart'],
        'module': 'hl.hl_chart',
        'type': 'processing',
        'summary': 'Generate charts from CSV data',
        'detail': '...',
    },
    {
        'name': 'import',
        'aliases': ['import-bank'],
        'module': 'hl.hl_import',
        'type': 'processing',
        'summary': 'Import bank CSV transactions',
        'detail': '...',
    },
    {
        'name': 'journal-diff',
        'aliases': ['jdiff'],
        'module': 'hl.hl_journal_diff',
        'type': 'processing',
        'summary': 'Compare two journal files',
        'detail': '...',
    },
    {
        'name': 'merge',
        'aliases': [],
        'module': 'hl.hl_merge',
        'type': 'processing',
        'summary': 'Merge multiple CSV files',
        'detail': '...',
    },
    {
        'name': 'preprocess',
        'aliases': ['prep'],
        'module': 'hl.hl_preprocess',
        'type': 'processing',
        'summary': 'Clean and validate CSV before import',
        'detail': '...',
    },
    {
        'name': 'overlap',
        'aliases': [],
        'module': 'hl.hl_overlap',
        'type': 'processing',
        'summary': 'Detect CSV-to-journal overlaps',
        'detail': '...',
    },
    {
        'name': 'dedupe',
        'aliases': [],
        'module': 'hl.hl_dedupe',
        'type': 'processing',
        'summary': 'Find and remove journal duplicates',
        'detail': '...',
    },
    {
        'name': 'reconcile',
        'aliases': ['recon'],
        'module': 'hl.hl_reconcile',
        'type': 'processing',
        'summary': 'Reconcile bank statement with journal',
        'detail': '...',
    },
    {
        'name': 'latest',
        'aliases': [],
        'module': 'hl.hl_latest',
        'type': 'processing',
        'summary': 'Manage .latest.* import markers',
        'detail': '...',
    },
    {
        'name': 'rules-diff',
        'aliases': ['rdiff'],
        'module': 'hl.hl_rules_diff',
        'type': 'processing',
        'summary': 'Compare two rules files',
        'detail': '...',
    },
    {
        'name': 'rules-generate',
        'aliases': ['rgen'],
        'module': 'hl.hl_rules_gen',
        'type': 'processing',
        'summary': 'Generate rules from journal history',
        'detail': '...',
    },
    {
        'name': 'forecast-generate',
        'aliases': ['fgen'],
        'module': 'hl.hl_forecast',
        'type': 'processing',
        'summary': 'Generate forecast from spending history',
        'detail': '...',
    },
    {
        'name': 'expert',
        'aliases': [],
        'module': 'hl.hl_expert',
        'type': 'processing',
        'summary': 'Run expert system hledger commands',
        'detail': '...',
    },
    {
        'name': 'web',
        'aliases': [],
        'module': 'hl.hl_web',
        'type': 'processing',
        'summary': 'Web dashboard server',
        'detail': '...',
    },
]
```

### Dispatch Logic

```python
def _find_command(name: str) -> dict | None:
    """Find command by name or alias (case-insensitive)."""
    name_lower = name.lower()
    for cmd in _COMMANDS:
        if cmd['name'] == name_lower or name_lower in cmd['aliases']:
            return cmd
    return None

def _dispatch(cmd: dict, argv: list[str]) -> int:
    """Import module and call its main()."""
    try:
        module = importlib.import_module(cmd['module'])
    except ImportError as exc:
        print(f"Error: Cannot load {cmd['module']}: {exc}", file=sys.stderr)
        return 1
    return module.main(argv)
```

### Module Availability Probing

The `hl status` command shows which modules are available:

```python
def _check_availability(cmd: dict) -> bool:
    try:
        spec = importlib.util.find_spec(cmd['module'])
        return spec is not None
    except (ModuleNotFoundError, ValueError):
        return False
```

### TUI Launcher Mode

When `bin/hl` is run with no arguments, it launches the TUI menu:

```python
def _try_tui_launcher() -> int:
    """Launch the TUI command picker. Loop: show menu, launch selected, return to menu."""
    try:
        from hl.hl_tui import LauncherTUI
    except ImportError:
        # Fall back to text-based help
        _print_help()
        return 0
    tui = LauncherTUI(_COMMANDS)
    while True:
        selected = tui.run()
        if selected is None:
            return 0  # User quit
        result = _dispatch(selected['cmd'], selected.get('argv', []))
        # After subcommand exits, loop back to menu
```

---

## lib/hl/hl_tui.py — TUI Launcher

The TUI launcher provides a curses menu for selecting commands.

### IMPORTANT: Duplicate Registry

`hl_tui.py` has its own `COMMANDS` list that **duplicates** the `_COMMANDS` from `bin/hl`. These must be kept in sync. The TUI version adds section grouping:

- **TUI INTERFACES** section: categories, ai, calendar
- **WEB INTERFACE** section: web actions (open, status, start, stop, restart, logs)
- **CLI PROCESSING** section: all processing commands

### LauncherTUI Class

```python
class LauncherTUI:
    """Curses-based command picker.

    Navigation:
    - j/k or Up/Down: move cursor
    - PgUp/PgDn: page through commands
    - Home/End: jump to first/last
    - Enter: launch selected command
    - q/Escape: quit

    Section headers are non-selectable.
    Web action items delegate to hl_web functions.
    """
```

The TUI uses color pairs from `hl_themes.apply_shared_theme()`.

### Web Actions

The TUI launcher integrates web server management as a special section:

```python
def _execute_web_action(self, action: str) -> None:
    """Handle web-specific actions without leaving the TUI.

    Actions: open, status, start, stop, restart, logs
    Delegates to hl_web module functions.
    """
```

---

## Top-Level CLI Arguments

| Argument | Description |
|----------|-------------|
| (none) | Launch TUI menu |
| `COMMAND [args...]` | Dispatch to subcommand |
| `--help`, `-h` | Show help with command list |
| `--version` | Print version from `hl.__version__` |
| `status` | Show availability of all modules (also `--status` for backward compat) |
