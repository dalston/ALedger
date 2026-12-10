# 01 — Architecture & Module Conventions

This document defines the project layout, Python module conventions, and structural patterns that every other spec depends on.

---

## Directory Layout

```
.
├── bin/
│   └── hl                        # Unified CLI launcher (executable, no .py extension)
├── lib/
│   └── hl/                       # Python package — all library modules
│       ├── __init__.py           # Package init, __version__
│       ├── hl_models.py          # Core domain objects
│       ├── hl_journal.py         # Journal parser and mutator
│       ├── hl_csv.py             # Shared CSV/file utilities
│       ├── hl_config.py          # UI configuration (YAML)
│       ├── hl_filter.py          # Transaction search and filtering
│       ├── hl_themes.py          # Color scheme definitions
│       ├── hl_curses_ui.py       # Shared curses constants and widgets
│       ├── hl_stats.py           # Statistics computation
│       │
│       ├── hl_categories_ui.py   # Categories TUI orchestrator
│       ├── hl_tree_ui.py         # Tree view mixin
│       ├── hl_list_ui.py         # List view mixin
│       ├── hl_palette_ui.py      # Command palette mixin
│       ├── hl_ai_ui.py           # AI assistant mixin (for Categories TUI)
│       │
│       ├── hl_calendar.py        # Calendar TUI
│       ├── hl_classify_ui.py     # Interactive CSV classification TUI
│       ├── hl_tui.py             # TUI launcher (curses menu of all commands)
│       │
│       ├── hl_ai.py              # AI assistant entry point
│       ├── hl_ai_accountant.py   # AI accountant persona and analysis
│       ├── hl_ai_config.py       # AI config (YAML)
│       ├── hl_ai_engine.py       # LLM API, MCP dispatch, expert system
│       ├── hl_ai_commands.py     # Slash commands, help topics, workflows
│       ├── hl_ai_session.py      # SQLite session persistence
│       ├── hl_ai_tui.py          # AI curses TUI chat
│       ├── hl_ai_readline.py     # AI readline chat + single-query mode
│       ├── hl_ai_markdown.py     # Terminal markdown renderer + ANSI utils
│       ├── hl_ai_sysmon.py       # Linux /proc system monitor
│       │
│       ├── hl_mcp_hledger.py     # MCP server: hledger CLI wrapper
│       ├── hl_mcp_tools.py       # MCP server: hl library tools
│       ├── hl_mcp_chart.py       # MCP server: ASCII charts
│       ├── hl_mcp_file.py        # MCP server: file I/O
│       ├── hl_mcp_obsidian.py    # MCP server: Obsidian markdown
│       ├── hl_mcp_docs.py        # MCP server: documentation search
│       │
│       ├── hl_import.py          # Bank CSV import CLI entry point
│       ├── hl_import_account.py  # Import pipeline: account resolution cascade
│       ├── hl_import_archive.py  # Import pipeline: CSV archiving
│       ├── hl_import_categorize.py # Import pipeline: smart categorization cascade
│       ├── hl_import_config.py   # Import pipeline: configuration
│       ├── hl_import_detect.py   # Import pipeline: CSV column auto-detection
│       ├── hl_import_learn.py    # Import pipeline: learn from corrections
│       ├── hl_import_pipeline.py # Import pipeline: orchestrator
│       ├── hl_import_review.py   # Import pipeline: review routing
│       ├── hl_import_rules.py    # Import pipeline: rules file validation
│       ├── hl_import_tui.py      # Import pipeline: classify TUI bridge
│       ├── hl_import_writer.py   # Import pipeline: journal writer
│       ├── hl_pipeline.py        # Import pipeline: data model (ImportRun, TransactionRecord)
│       ├── hl_preprocess.py      # CSV preprocessing and cleaning
│       ├── hl_merge.py           # Multi-CSV merge with dedup
│       ├── hl_overlap.py         # CSV-to-journal overlap detection
│       ├── hl_dedupe.py          # Journal duplicate detection
│       ├── hl_reconcile.py       # Bank statement reconciliation
│       ├── hl_latest.py          # .latest.* import marker management
│       │
│       ├── hl_classify.py        # LLM-assisted CSV categorization
│       ├── hl_rules_gen.py       # Rules generation + CSV auto-detection
│       ├── hl_rules_parser.py    # Unified rules file parser
│       ├── hl_rules_diff.py      # Rules file comparison
│       ├── hl_recategorize.py    # Retroactive journal recategorization
│       │
│       ├── hl_bank_download.py   # Bank CSV download (Playwright)
│       ├── hl_bank_record.py     # Bank selector recording mode
│       ├── hl_completions.py     # Shell completion generation
│       ├── hl_forecast.py        # Forecast generation from history
│       ├── hl_expert.py          # Expert system CLI (preconfigured hledger commands)
│       ├── hl_chart.py           # CSV chart generation (matplotlib)
│       ├── hl_journal_diff.py    # Journal file comparison
│       │
│       ├── hl_git.py             # Git integration (status, commit, log, diff, restore)
│       ├── hl_backup.py          # Backup and rotate journal files
│       ├── hl_budget.py          # Budget rollover, creation, and status
│       │
│       ├── hl_web.py             # Web server and daemon management
│       ├── hl_web_api.py         # JSON API layer (WebDataProvider)
│       ├── hl_web_templates.py   # Inlined SPA HTML/CSS/JS (Catppuccin theme)
│       └── hl_prompt_categorizer.py  # Interactive prompt categorization
│
├── data/
│   └── 2026.journal              # All real transactions for 2026
├── budget/
│   ├── budget-2026-03.journal    # Active monthly envelope budget
│   └── forecast.journal          # Auto-generated forecast
├── rules/
│   ├── prosperity.rules          # CSV→journal rules + auto-categorization
│   └── prosperity.rules.template # Clean template for new rules files
├── etc/
│   ├── ai.yaml                   # AI/MCP/web/expert system configuration
│   ├── ai.yaml.example           # Documented template
│   ├── import.yaml               # Bank import configuration
│   └── import.yaml.example       # Documented template
├── import/                       # Staging: bank CSV exports before import
├── imported/                     # Archive: successfully imported CSVs
├── reports/                      # Generated spreadsheet reports (.fods)
├── docs/                         # Documentation and planning notes
│   └── buildme/                  # This specification manual
├── tests/                        # pytest test suite
│   ├── conftest.py               # Shared fixtures
│   └── test_*.py                 # Test files
├── logs/                         # Application log files (auto-created)
├── main.journal                  # Entry point — includes budget + data
├── hledger.conf                  # hledger CLI/UI defaults
├── .crush.json                   # MCP server config for AI tools
└── README.md                     # Project overview
```

---

## Package Init

```python
# lib/hl/__init__.py
"""hl — modular hledger toolkit.

A gracefully-degrading collection of TUI interfaces, processing tools,
and an AI assistant for plain-text accounting with hledger.
"""
__version__ = "0.1.0"
```

The `__version__` string is the single source of truth. The launcher reads it via `from hl import __version__`.

---

## Module Template

Every module in `lib/hl/` follows this exact structure:

```python
#!/usr/bin/env python3
"""hl_example — one-line description.

Longer explanation of purpose and usage.

Usage as library:
    from hl.hl_example import public_function

Usage from CLI:
    python -m hl.hl_example --help
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
import textwrap

__all__ = ["public_function", "main"]

logger = logging.getLogger(__name__)


# ── Section Name ──────────────────────────────────────────────────────


def _build_parser() -> argparse.ArgumentParser:
    """Build argument parser — always private, never in __all__."""
    parser = argparse.ArgumentParser(
        prog="hl_example",
        description="One-line description.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            examples:
              hl example -f data.journal          # basic usage
              hl example --dry-run                # preview mode
              hl example -v                       # verbose output
        """),
    )
    parser.add_argument("-f", "--file", help="path to journal file")
    parser.add_argument("-v", "--verbose", action="store_true",
                        help="Enable verbose logging")
    parser.add_argument("--dry-run", action="store_true",
                        help="Preview changes without modifying files")
    return parser


def public_function(data, *, dry_run: bool = False) -> int:
    """Exported library function."""
    ...
    return 0


def main(argv: list[str] | None = None) -> int:
    """CLI entry point. Returns exit code."""
    parser = _build_parser()
    args = parser.parse_args(argv)
    # ... do work ...
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

### Mandatory Elements

| Element | Convention |
|---------|-----------|
| First import | `from __future__ import annotations` |
| `__all__` | Lists every public name. Private helpers use `_` prefix. |
| `main()` | Accepts `argv: list[str] \| None = None`, returns `int` exit code. Never calls `sys.exit()` internally. |
| `_build_parser()` | Private. Uses `RawDescriptionHelpFormatter`. Epilog has real `examples:` block. |
| `if __name__` | Always `sys.exit(main())`. |
| Logger | `logger = logging.getLogger(__name__)` at module level. |
| Section dividers | `# ── Section Name ──────────` using box-drawing characters. |
| Type hints | Modern `list[str]`, `dict[str, int]`, `X \| None` syntax (Python 3.10+). |

### Required CLI Flags (Minimum)

| Flag | Short | Description |
|------|-------|-------------|
| `--help` | `-h` | Rich help with usage examples |
| `--verbose` | `-v` | Debug-level console output |
| `--dry-run` | — | Preview changes without writing |
| `--file FILE` | `-f` | Explicit input file path |

---

## Dual-Use Design

Every module is simultaneously:

1. **A CLI tool**: `python -m hl.hl_dedupe --help`
2. **An importable library**: `from hl.hl_dedupe import find_exact_duplicates`
3. **A launcher subcommand**: `hl dedupe -f data.journal`

The `__all__` list declares the public API. Private helpers use `_` prefix. The `main()` function is always in `__all__`.

---

## Graceful Degradation

If a module or its dependency is missing, the rest of the system continues:

```python
# At module level — detect optional dependency
try:
    import matplotlib
    _HAS_MATPLOTLIB = True
except ImportError:
    _HAS_MATPLOTLIB = False

def _require_matplotlib() -> None:
    if not _HAS_MATPLOTLIB:
        print("Error: matplotlib required.\n"
              "Install with:  pip install matplotlib", file=sys.stderr)
        raise SystemExit(1)
```

The launcher uses `importlib` to probe each module at startup. Missing modules are silently skipped in the menu but reported with `hl status`:

```python
try:
    spec = importlib.util.find_spec(cmd['module'])
    available = spec is not None
except (ModuleNotFoundError, ValueError):
    available = False
```

---

## PYTHONPATH Management

The launcher sets `PYTHONPATH` to include `lib/` relative to its own location:

```python
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(SCRIPT_DIR)
LIB_DIR = os.path.join(PROJECT_ROOT, "lib")

if LIB_DIR not in sys.path:
    sys.path.insert(0, LIB_DIR)
```

This allows `from hl.hl_models import Transaction` to work without pip-installing the package.

---

## File Naming

| Element | Convention | Example |
|---------|-----------|---------|
| Library modules | `hl_{function}.py` | `hl_import.py`, `hl_csv.py` |
| AI modules | `hl_ai_{function}.py` | `hl_ai_engine.py`, `hl_ai_tui.py` |
| MCP modules | `hl_mcp_{server}.py` | `hl_mcp_hledger.py`, `hl_mcp_chart.py` |
| Web modules | `hl_web_{layer}.py` | `hl_web_api.py`, `hl_web_templates.py` |
| TUI mixins | `hl_{view}_ui.py` | `hl_tree_ui.py`, `hl_list_ui.py` |
| Test files | `test_{module}.py` | `test_dedupe.py`, `test_models.py` |
| Config files | descriptive name | `ai.yaml`, `import.yaml` |
| Backup files | `.bak` suffix | `prosperity.rules.bak` |

---

## Error Handling

- Errors go to `stderr`: `print(f"Error: {msg}", file=sys.stderr)`
- Error messages include filepath and operation that failed
- Specific exception types only — bare `except:` is forbidden
- Every I/O operation wrapped in `try/except` with narrow catches
- Exit code `1` for failure, `0` for success
- `Ctrl-C` handled gracefully: `except (EOFError, KeyboardInterrupt): return 130`

---

## Atomic File Writes

All file mutations use the tempfile-and-rename pattern:

```python
import os
import tempfile

def write_atomic(filepath, writer_fn):
    dirname = os.path.dirname(filepath) or "."
    with tempfile.NamedTemporaryFile(
        mode="w", dir=dirname, delete=False, suffix=".tmp"
    ) as tmp:
        writer_fn(tmp)
        tmp_path = tmp.name
    os.rename(tmp_path, filepath)
```

If anything fails mid-write, the original file is untouched.

---

## Monetary Precision

`float` is **forbidden** for monetary amounts. Use `decimal.Decimal` exclusively:

```python
from decimal import Decimal

ZERO = Decimal("0")
amount = Decimal("-90.41")
```

The constant `ZERO` is defined in `hl_csv.py` and used throughout.

---

## Color and TTY Detection

Colors are enabled only when stdout is a TTY:

```python
if sys.stdout.isatty():
    RED = '\033[0;31m'
    GREEN = '\033[0;32m'
    NC = '\033[0m'
else:
    RED = GREEN = NC = ''
```

Interactive prompts (confirmations, menus) are only shown when `sys.stdin.isatty()`. Non-interactive mode requires explicit `--yes` flags for destructive operations.

---

## Dual-Mode Processing Tools

Many processing modules offer both batch and interactive modes:

```python
__all__ = ["parse_csv", "find_overlaps", "run_batch", "run_interactive", "main"]

def run_batch(args) -> int:
    """Non-interactive batch processing."""
    ...

def run_interactive(args) -> int:
    """Curses-based interactive mode."""
    ...

def main(argv=None) -> int:
    args = _build_parser().parse_args(argv)
    if args.batch:
        return run_batch(args)
    return run_interactive(args)
```

Modules with this pattern: `hl_preprocess`, `hl_dedupe`, `hl_overlap`, `hl_reconcile`, `hl_latest`.

---

## Local Dataclass Pattern

Processing modules define their **own local dataclasses** rather than importing from `hl_models`. This is intentional — it allows each module to be standalone with its own specific field requirements:

```python
# In hl_dedupe.py — NOT imported from hl_models
@dataclass
class Transaction:
    date: str
    description: str
    postings: list[str]
    line_number: int
    raw_lines: list[str]
```

Modules with local dataclasses: `hl_recategorize`, `hl_dedupe`, `hl_overlap`, `hl_preprocess`, `hl_journal_diff`, `hl_merge`, `hl_reconcile`.

The core `hl_models.py` dataclasses are used by the TUI tools and shared infrastructure.

---

## Fingerprint Pattern

Multiple modules use a fingerprint string for deduplication: `date|amount|description`. This pattern appears in:

- `hl_preprocess.CsvRow.fingerprint`
- `hl_dedupe.Transaction.fingerprint`
- `hl_overlap` matching logic
- `hl_merge.CsvRow.fingerprint`

---

## Fuzzy Matching

`difflib.SequenceMatcher` is the standard approach for fuzzy string comparison across all modules. Typical usage:

```python
from difflib import SequenceMatcher

ratio = SequenceMatcher(None, desc_a, desc_b).ratio()
```

Used in: `hl_dedupe`, `hl_overlap`, `hl_preprocess`, `hl_filter`.

---

## Known Design Quirks

### Duplicate Command Registry

Both `bin/hl` (the launcher) and `lib/hl/hl_tui.py` (the TUI launcher) maintain their own copy of the command registry. These must be kept in sync manually. The launcher's registry is the authoritative source.

### Two Journal Resolution Paths

- `hl_csv.resolve_journal()` — used by CLI tools. Checks `$LEDGER_FILE`, then walks up directories for `main.journal`.
- `hl_ai_config.find_journal_file()` — used by AI subsystem. Same logic but also checks `~/.hledger.journal`.

### Config Format

Configuration uses YAML files in `etc/`. The `ai.yaml` file configures AI, web, and expert subsystems. The `import.yaml` file configures bank download and CSV import settings.
