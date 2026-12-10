# hl — Rebuild Specification Manual

**Purpose**: This manual contains everything needed to rebuild the `hl` project from scratch. An AI agent given only these documents and access to the hledger CLI should be able to produce a reliable, stable, feature-complete implementation matching the existing system.

---

## What This Project Is

A **organization accounting toolkit** built on [hledger](https://hledger.org) (plain-text double-entry bookkeeping). All financial data lives in human-readable `.journal` text files — there is no database. The Python toolkit `hl` extends hledger with:

- **3 interactive TUI tools** (curses-based)
- **16 CLI processing tools**
- **An AI accounting assistant** with tool-calling via MCP
- **A web dashboard** (single-page app, zero external dependencies)

The system tracks a single family's income, expenses, and bank balances. Transactions are imported from bank CSV exports, automatically categorized by merchant-matching rules, and compared against a monthly envelope budget.

### By the Numbers

| Metric | Value |
|--------|-------|
| Python modules in `lib/hl/` | 49 |
| Total lines of Python | ~31,500 |
| Registered subcommands | 19 |
| MCP tool functions | 36+ |
| AI slash commands | 11 |
| Categorization rules | ~315 |
| Expense categories | ~60 leaf accounts |

---

## Spec Documents

Read these in order. Each spec builds on the ones before it.

### Foundation Layer

| # | Document | Scope |
|---|----------|-------|
| 01 | [architecture.md](01-architecture.md) | Directory layout, module conventions, Python patterns, graceful degradation |
| 02 | [data-models.md](02-data-models.md) | Transaction, Posting, CategoryNode, UndoManager, Spinner, tree building |
| 03 | [journal-parser.md](03-journal-parser.md) | Journal file parsing, include following, transaction mutation, atomic writes |
| 04 | [csv-utilities.md](04-csv-utilities.md) | CSV column standards, date/amount parsing, shared utilities |

### Orchestration Layer

| # | Document | Scope |
|---|----------|-------|
| 05 | [cli-launcher.md](05-cli-launcher.md) | `bin/hl` unified launcher, 19-command registry, TUI launcher loop |
| 06 | [config-systems.md](06-config-systems.md) | Three config files, path discovery, defaults, timeout differences |

### Import & Processing Pipeline

| # | Document | Scope |
|---|----------|-------|
| 07 | [import-pipeline.md](07-import-pipeline.md) | CSV import, preprocessing, merge, overlap detection, dedup, reconciliation |
| 08 | [categorization.md](08-categorization.md) | Rules files, LLM classification, rules generation, rules diff, recategorize |

### Interactive Interfaces

| # | Document | Scope |
|---|----------|-------|
| 09 | [categories-tui.md](09-categories-tui.md) | Categories TUI with tree/list views, command palette, AI mixin |
| 10 | [ai-subsystem.md](10-ai-subsystem.md) | AI chat assistant, LLM engine, session persistence, markdown renderer |
| 11 | [mcp-tools.md](11-mcp-tools.md) | All 6 MCP server modules, 36+ tool schemas, dispatch, approval callbacks |
| 12 | [calendar-tui.md](12-calendar-tui.md) | Calendar TUI with 5 time scales, color-coded categories |
| 13 | [web-interface.md](13-web-interface.md) | Web server, JSON API, inlined SPA, daemon management |

### Supporting Systems

| # | Document | Scope |
|---|----------|-------|
| 14 | [forecast-budget.md](14-forecast-budget.md) | Forecast generation, budget format, periodic transactions |
| 15 | [themes.md](15-themes.md) | Color schemes, curses color pair assignments, theme application |
| 16 | [testing.md](16-testing.md) | pytest patterns, conftest fixtures, test data conventions |
| 17 | [expert-system.md](17-expert-system.md) | Shorthand flags, command matching, persistence, standalone CLI |
| 18 | [record-mode.md](18-record-mode.md) | Guided browser config capture, per-institution YAML, selector extraction |

---

## Build Dependency Order

Implement in this sequence. Each tier depends only on tiers above it.

```
Tier 0: Prerequisites
  └── Install hledger, Python 3.10+, pytest

Tier 1: Foundation (no hl dependencies)
  ├── 01-architecture.md   → directory structure, lib/hl/__init__.py
  ├── 02-data-models.md    → lib/hl/hl_models.py
  ├── 04-csv-utilities.md  → lib/hl/hl_csv.py
  └── 15-themes.md         → lib/hl/hl_themes.py

Tier 2: Core Parsing (depends on Tier 1)
  ├── 03-journal-parser.md → lib/hl/hl_journal.py (needs hl_models)
  └── 06-config-systems.md → lib/hl/hl_config.py, hl_ai_config.py

Tier 3: Processing Tools (depends on Tiers 1-2)
  ├── 07-import-pipeline.md → hl_import, hl_preprocess, hl_merge,
  │                           hl_overlap, hl_dedupe, hl_reconcile, hl_latest
  ├── 08-categorization.md  → hl_classify, hl_rules_gen, hl_rules_diff,
  │                           hl_recategorize, hl_filter
  └── 14-forecast-budget.md → hl_forecast

Tier 4: TUI Infrastructure (depends on Tiers 1-2)
  ├── 09-categories-tui.md → hl_curses_ui, hl_tree_ui, hl_list_ui,
  │                          hl_palette_ui, hl_categories_ui
  └── 12-calendar-tui.md   → hl_calendar

Tier 5: AI Subsystem (depends on Tiers 1-4)
  ├── 10-ai-subsystem.md   → hl_ai, hl_ai_config, hl_ai_engine,
  │                          hl_ai_commands, hl_ai_session, hl_ai_tui,
  │                          hl_ai_readline, hl_ai_markdown, hl_ai_sysmon
  └── 11-mcp-tools.md      → hl_mcp_hledger, hl_mcp_tools, hl_mcp_chart,
                              hl_mcp_file, hl_mcp_obsidian, hl_mcp_docs

Tier 6: Web & Integration (depends on Tiers 1-5)
  ├── 13-web-interface.md  → hl_web, hl_web_api, hl_web_templates
  └── 05-cli-launcher.md   → bin/hl, hl_tui.py (registers everything)

Tier 7: Quality
  ├── 16-testing.md        → tests/
  └── 17-expert-system.md  → hl_expert
```

---

## Quick Reference: All 19 Subcommands

| Command | Aliases | Module | Type | Purpose |
|---------|---------|--------|------|---------|
| `categories` | `cat` | `hl.hl_categories_ui` | tui | Interactive transaction categorization |
| `ai` | — | `hl.hl_ai` | tui | AI accounting assistant chat |
| `calendar` | `cal` | `hl.hl_calendar` | tui | Calendar view of transactions |
| `recategorize` | `recat` | `hl.hl_recategorize` | processing | Re-apply rules to journal |
| `classify` | `csv-categories` | `hl.hl_classify` | processing | LLM-assisted CSV categorization |
| `chart` | `csv-chart` | `hl.hl_chart` | processing | CSV chart generation |
| `import` | `import-bank` | `hl.hl_import` | processing | Bank CSV import automation |
| `journal-diff` | `jdiff` | `hl.hl_journal_diff` | processing | Compare two journal files |
| `merge` | — | `hl.hl_merge` | processing | Merge multiple CSV files |
| `preprocess` | `prep` | `hl.hl_preprocess` | processing | Clean/validate CSV before import |
| `overlap` | — | `hl.hl_overlap` | processing | Detect CSV-to-journal overlaps |
| `dedupe` | — | `hl.hl_dedupe` | processing | Find/remove journal duplicates |
| `reconcile` | `recon` | `hl.hl_reconcile` | processing | Bank statement reconciliation |
| `latest` | — | `hl.hl_latest` | processing | Manage .latest.* import markers |
| `rules-diff` | `rdiff` | `hl.hl_rules_diff` | processing | Compare two rules files |
| `rules-generate` | `rgen` | `hl.hl_rules_gen` | processing | Generate rules from journal history |
| `forecast-generate` | `fgen` | `hl.hl_forecast` | processing | Generate forecast from history |
| `expert` | — | `hl.hl_expert` | processing | Standalone expert system CLI |
| `web` | — | `hl.hl_web` | processing | Web dashboard server |

---

## External Dependencies

| Dependency | Required | Purpose |
|------------|:--------:|---------|
| Python 3.10+ | Yes | `X \| Y` union type syntax, `from __future__ import annotations` |
| hledger | Yes | Accounting engine on PATH |
| pytest | Yes | Test suite |
| PyYAML | No | AI config file (falls back to INI) |
| matplotlib, numpy | No | Chart generation (falls back to Mermaid text) |
| Ollama | No | Local LLM for AI assistant (any OpenAI-compatible endpoint works) |
| npx | No | External hledger MCP server (`@iiatlas/hledger-mcp`) |

---

## Account Hierarchy

This is the authoritative chart of accounts. All modules must use these exact paths.

```
assets
  └── bank
      └── prosperity
          └── YMaximum-x0697          # Checking account (primary)

equity
  └── start                           # Opening balances

income
  ├── salary
  ├── interest
  └── tax-refund

expenses
  ├── food (grocery, dining, coffee)
  ├── housing (mortgage, maintenance, hoa, furnishing)
  ├── utilities (electric, water, phone, internet)
  ├── transportation (fuel, maintenance, tolls, registration)
  ├── insurance (auto)
  ├── health (medical, dental, pharmacy, counseling, vision)
  ├── children (activities, clothing, education)
  ├── pets (supplies, boarding, veterinary)
  ├── giving (church, campus_crusade, compassion, ijm, sutts, charity)
  ├── shopping (online, clothing, books, general, hobby, electronics)
  ├── subscriptions (streaming/*, software/*)
  ├── entertainment (outings, movies, holiday)
  ├── personal (care, grooming)
  ├── travel (lodging, flights, transport)
  ├── taxes (preparation, fees)
  ├── gifts
  ├── education (courses)
  ├── legal
  ├── organization (postage)
  ├── allowance (ashley, david)
  ├── fees (bank)
  ├── cash
  ├── check
  └── uncategorized                   # Default for unmatched imports

transfers
  ├── internal
  ├── zelle
  └── venmo
```

---

## Conventions (Universal)

These apply across every module and must be followed exactly:

- **Amounts**: USD with `$` prefix, `Decimal` type exclusively, never `float`. `ZERO = Decimal("0")`.
- **Dates**: ISO-8601 `YYYY-MM-DD` in all code. Bank CSV uses `MM/DD/YYYY`.
- **Accounts**: Lowercase, colon-separated (`expenses:food:grocery`). Parents are implicit sums.
- **Double-entry**: Every transaction's postings sum to zero.
- **Module pattern**: Every module has `__all__`, `main(argv=None) -> int`, `if __name__ == "__main__": sys.exit(main())`.
- **Imports**: `from __future__ import annotations` first line of every module.
- **Logging**: `logger = logging.getLogger(__name__)` at module level.
- **Atomic writes**: All file mutations use tempfile + `os.rename()`. Never write directly.
- **TTY detection**: Colors and interactive prompts only when `sys.stdout.isatty()`.
- **Graceful degradation**: Missing optional dependencies are detected at import time with `_HAS_*` flags.
