# Household Ledger

A household accounting system built on [hledger](https://hledger.org). All financial data lives in plain-text `.journal` files — no database. Tracks income, expenses, and bank balances using double-entry bookkeeping.

## Prerequisites

- **Python 3.10+**
- **hledger** (install via your package manager)

## Install

```bash
pip install -e .                # core deps (pyyaml)
pip install -e '.[all]'         # all optional deps
# or manually:
pip install -r requirements.txt
```

Optional extras: `openai` (AI assistant), `playwright` (bank download), `matplotlib` (charts). See `pyproject.toml` for version constraints.

## Quick Start

```bash
# Run any subcommand via the launcher
bin/hl import                  # import bank CSV into journal
bin/hl categories              # TUI for reviewing/recategorizing transactions
bin/hl ai                      # AI accounting assistant
bin/hl web                     # web dashboard

# Common hledger queries
hledger bal --budget -M        # budget vs actuals
hledger is -M                  # monthly income statement
```

## `hl` Subcommands

| Command | Aliases | Description |
|---|---|---|
| `categories` | `cat` | Interactive transaction categorization TUI |
| `ai` | | AI accounting assistant (chat with LLM) |
| `calendar` | `cal` | Searchable calendar view of transactions |
| `classify` | `csv-categories` | Interactive CSV classification and import |
| `chart` | `csv-chart` | Generate charts from CSV data |
| `import` | `import-bank` | Import bank CSV into journal |
| `recategorize` | `recat` | Re-apply categorization rules to journal |
| `journal-diff` | `jdiff` | Compare two journal files |
| `merge` | | Merge overlapping CSV downloads |
| `preprocess` | `prep` | Clean and normalize bank CSVs |
| `overlap` | | Check for import overlaps |
| `dedupe` | | Detect duplicate journal entries |
| `reconcile` | `recon` | Reconcile CSV against journal |
| `latest` | | Manage latest downloaded files |
| `rules-diff` | `rdiff` | Compare rules files |
| `rules-generate` | `rgen` | Generate rules from journal history |
| `forecast-generate` | `fgen` | Generate forecast from history |
| `expert` | | Expert system hledger commands |
| `web` | | Web dashboard for hledger data |
| `download` | `bank-download` | Download CSV from bank website |
| `completions` | `complete` | Print shell completion functions |

## Directory Structure

```
main.journal                 Entry point (include directives only)
├── bin/hl                   Launcher — dispatches to lib/hl/ modules
├── lib/hl/                  Python library (53 modules)
├── data/2026.journal        All transactions for 2026
├── budget/                  Monthly budget files (~ monthly periodic rules)
├── rules/                   CSV import rules (merchant → category mapping)
├── etc/
│   ├── ai.yaml              AI, web, and expert system config
│   └── import.yaml          Bank import and download config
├── docs/budget-system/      User documentation and reference
├── import/                  CSV files staged for import
├── imported/                Archived CSVs after import
├── reports/                 Generated spreadsheets
├── templates/               Budget worksheet templates
├── tests/                   pytest test suite
└── hledger.conf             Default hledger CLI options
```

## Import Workflow

1. Export CSV from bank → drop in `import/`
2. `bin/hl import` — preprocess, apply rules, import
3. `bin/hl categories` — review `expenses:uncategorized`, fix categories
4. `bin/hl rules-generate` — create rules from corrections
5. CSV auto-archived to `imported/`

## Testing

```bash
cd /home/dalston/t/ledger && PYTHONPATH=lib python3 -m pytest tests/ -q
```

## Documentation

Detailed guides in `docs/budget-system/` covering budgeting, categorizing, importing, reconciling, forecasting, and AI setup.
