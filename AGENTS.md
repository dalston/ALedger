# AGENTS.md — Household Ledger Project

A **household accounting system** built on [hledger](https://hledger.org). All financial data lives in plain-text `.journal` files — there is no database. Tracks one family's income, expenses, and bank balances. Transactions are imported from bank CSV exports, auto-categorized by merchant-matching rules, and compared against a monthly envelope budget.

---

## hledger Concepts

| Concept | Meaning |
|---|---|
| **Journal file** | `.journal` text file with transactions. Each has a date, description, and postings that balance to zero. |
| **Double-entry** | Every dollar leaving one account enters another. A purchase *decreases* `assets:bank:…` and *increases* `expenses:…` by the same amount. |
| **Account hierarchy** | Colon-separated paths (e.g. `expenses:food:grocery`). Parents are implicit sums of children. |
| **Periodic transaction** | `~ monthly` lines in budget files. Not real transactions — they declare expected amounts for budget comparison. |
| **Rules file** | `.rules` file mapping bank CSV columns to journal format + auto-categorizing by merchant name patterns. |
| **Include directive** | `include path/to/file.journal` pulls another file into the current journal. |

---

## File Structure

```
main.journal                    ← Entry point (includes only, no transactions)
  ├── include budget/budget-2026-03.journal   ← active envelope budget
  └── include data/2026.journal               ← all real transactions
```

| Path | Purpose |
|---|---|
| `data/2026.journal` | All transactions for 2026 (chronological, blank-line-separated) |
| `budget/budget-2026-03.journal` | Active monthly budget with `~ monthly` periodic rules |
| `budget/budget-2026-03.evaluation` | Narrative analysis of budget viability |
| `rules/prosperity-checking-x0697.rules` | CSV parsing config (lines 1–27) + ~200 auto-categorization rules by confidence tier |
| `etc/import.yaml` | Bank import config: download paths, CSV patterns, rules mappings, archive dir |
| `etc/ai.yaml` | AI, web dashboard, and expert system settings |
| `hledger.conf` | Default CLI options (pretty output, UI theme, tree layout) |
| `reports/*.fods` | Pre-generated LibreOffice spreadsheets |
| `.crush.json` | MCP client config — launches `hl mcp-server` over stdio |

**Never add transactions to `main.journal`** — they belong in `data/2026.journal`.

---

## Account Hierarchy

| Top-level | Purpose |
|---|---|
| `assets:bank:prosperity:YMaximum-x0697` | Primary bank account |
| `equity:start` | Opening balance (used once) |
| `income:*` | salary, interest, tax-refund |
| `expenses:*` | All spending (see categories below) |
| `transfers:*` | Internal moves, zelle, venmo (not true expenses) |

### Expense Categories

```
expenses: food (grocery, dining, coffee) | housing (mortgage, maintenance, hoa, furnishing)
  utilities (electric, water, phone, internet) | transportation (fuel, maintenance, tolls)
  insurance (auto) | health (medical, dental, pharmacy, counseling, vision)
  children (activities, clothing, education) | pets (supplies, boarding, veterinary)
  giving (church, campus_crusade, compassion, ijm, sutts, charity)
  shopping (online, clothing, books, general, hobby, electronics)
  subscriptions (streaming/*, software/*) | entertainment (outings, movies, holiday)
  personal (care, grooming) | travel (lodging, flights, transport) | taxes (preparation, fees)
  gifts | education (courses) | legal | household (postage)
  allowance (ashley, david) | fees (bank) | cash | check | uncategorized
```

---

## Transaction Format

```journal
2026-01-02 Debit Card - Sig Walmart.com BENTONVILLE AR #1919 #0
    assets:bank:prosperity:YMaximum-x0697         $-90.41
    expenses:food:grocery                          $90.41
```

- Amounts use USD with `$` prefix, always balance to zero
- Dates: `YYYY-MM-DD`
- Descriptions: raw merchant strings from the bank (not cleaned up)
- Budget files use parenthesized accounts: `(expenses:food:grocery)` (virtual, don't need to balance)
- Manually-added transactions carry `; manual:true, source:manual` (and optional `note:VALUE`) on the description-line comment so the import pipeline can detect and reconcile them. Policy: `etc/entry.yaml::reconcile_manual` (`prompt`/`replace`/`keep`). See `docs/budget-system/data-entry.md`.

---

## Common Operations

```sh
hledger bal --budget -M                    # budget vs actuals
hledger is                                 # income statement (current period)
hledger is -M                              # monthly breakdown
```

**Import workflow:** CSV in `import/` → import with rules → review `expenses:uncategorized` → add rules or recategorize → archive to `imported/`

**Rules file structure:** Header (lines 1–27, CSV parsing) → HIGH confidence rules → MEDIUM → LOW. Each rule: `if PATTERN` / `account2 expenses:category:sub`. Unmatched → `expenses:uncategorized`.

---

## `hl` Subcommands

The `bin/hl` launcher dispatches to `lib/hl/` modules. Run `hl <command> --help` for details.

| Command | Aliases | Description |
|---|---|---|
| `categories` | `cat` | Interactive transaction categorization (TUI) |
| `ai` | | AI accounting assistant (TUI) |
| `calendar` | `cal` | Searchable calendar view of transactions (TUI) |
| `recategorize` | `recat` | Re-apply categorization rules to journal |
| `classify` | `csv-categories` | Interactive CSV classification and import |
| `chart` | `csv-chart` | Generate charts from CSV data |
| `import` | `import-bank` | Import bank CSV into journal |
| `journal-diff` | `jdiff` | Compare two journal files |
| `merge` | | Merge overlapping CSV downloads |
| `preprocess` | `prep` | Clean and normalize bank CSVs |
| `overlap` | | Check for import overlaps |
| `dedupe` | | Detect duplicate journal entries |
| `reconcile` | `recon` | Reconcile CSV against journal |
| `latest` | | Manage latest downloaded files |
| `rules-diff` | `rdiff` | Compare rules files |
| `rules-generate` | `rgen` | Generate rules from journal history |
| `forecast-generate` | `fgen` | Generate forecast from journal history |
| `expert` | | Expert system hledger commands |
| `web` | | Web interface for hledger data |
| `download` | `bank-download` | Download CSV from bank website (Playwright) |
| `record` | `bank-record` | Record bank website interactions as config |
| `git` | | Git integration for journal files |
| `backup` | `bak` | Backup and rotate journal files |
| `budget` | | Budget rollover, creation, and status |
| `report` | `rpt` | Generate budget and comparison spreadsheets |
| `completions` | `complete` | Print shell completion functions |
| `mcp-server` | `mcp` | Start MCP server exposing all hl tools over stdio |

---

## Module Map

76 Python modules in `lib/hl/`. Grouped by function:

| Group | Modules |
|---|---|
| **Core** | `hl_models`, `hl_journal`, `hl_csv`, `hl_config`, `hl_filter`, `hl_themes`, `hl_commands`, `hl_pipeline`, `hl_rules_parser`, `hl_output` |
| **TUIs** | `hl_categories_ui`, `hl_calendar`, `hl_classify_ui`, `hl_tui`, `hl_curses_ui`, `hl_list_ui`, `hl_tree_ui`, `hl_palette_ui`, `hl_ui_protocol`, `hl_stats` |
| **AI system** | `hl_ai`, `hl_ai_config`, `hl_ai_engine`, `hl_ai_commands`, `hl_ai_session`, `hl_ai_tui`, `hl_ai_readline`, `hl_ai_ui`, `hl_ai_markdown`, `hl_ai_sysmon`, `hl_ai_accountant` |
| **Import pipeline** | `hl_import`, `hl_import_account`, `hl_import_archive`, `hl_import_categorize`, `hl_import_config`, `hl_import_detect`, `hl_import_learn`, `hl_import_pipeline`, `hl_import_review`, `hl_import_rules`, `hl_import_tui`, `hl_import_writer` |
| **Processing** | `hl_dedupe`, `hl_merge`, `hl_preprocess`, `hl_overlap`, `hl_reconcile`, `hl_forecast`, `hl_rules_gen`, `hl_rules_diff`, `hl_recategorize`, `hl_journal_diff`, `hl_classify`, `hl_expert`, `hl_completions`, `hl_bank_download`, `hl_bank_record`, `hl_latest`, `hl_chart`, `hl_report`, `hl_backup`, `hl_budget`, `hl_git`, `hl_prompt_categorizer` |
| **Web** | `hl_web`, `hl_web_api`, `hl_web_templates` |
| **MCP** | `hl_mcp_server`, `hl_mcp_tools`, `hl_mcp_chart`, `hl_mcp_hledger`, `hl_mcp_file`, `hl_mcp_docs`, `hl_mcp_obsidian`, `hl_mcp_web` |

The `bin/` directory contains only the `hl` launcher and shell helper scripts. The former `bin/*.py` wrapper scripts have been removed — all subcommands are dispatched through `bin/hl` to `lib/hl/` modules.

---

## Config Files

| File | Purpose |
|---|---|
| `etc/ai.yaml` | AI model/endpoint, web dashboard port/theme, expert system command definitions |
| `etc/import.yaml` | Bank download settings, CSV patterns, rules file mappings, archive directory |
| `hledger.conf` | Default hledger CLI options (pretty output, UI theme, tree layout) |

Both YAML files have `.example` counterparts in `etc/`.

---

## Test Command

```bash
cd /home/dalston/t/ledger && PYTHONPATH=lib python3 -m pytest tests/ -q
```

---

## MCP Integration

The project includes a standalone MCP server (`hl mcp-server`) that exposes 38 tools from 7 modules over stdio transport. Write tools require a two-call `confirmed` pattern (dry-run preview first, then `confirmed=true`). The `.crush.json` file configures Crush to launch the server automatically. Web module exposes only `web_get_state` via MCP; command tools remain in-process for `hl web`.

---

## Context Safety (Critical)

This journal has **1,600+ transactions / 6,400+ lines**. A previous session was permanently killed by one unfiltered `hledger print -O json` call (5+ MB into context).

### Hard Rules

1. **Never `hledger print -O json` without narrow filters** — ~3,200 bytes/transaction, full dump = 5 MB
2. **Never read `data/2026.journal` or `rules/prosperity-checking-x0697.rules` whole** — use filtered queries or line ranges
3. **Use `hledger register -O csv`** for bulk extraction (~160 KB vs 5 MB)
4. **Use bash + pipes for bulk work**, not MCP tools — MCP output cannot be truncated
5. **Check `wc -l` before reading anything large** — if >200 lines, filter first
6. **Process in stages** — extract unique description→account pairs first, then work from the compact set
7. **Maintain relavent documentation** as improvements are made
  - `docs/budget-system/` for changes impacting usability
  - `docs/buildme/` for changes to AI spec files describing everything needed to build this again

### Large Modules in `lib/hl/`

| File | Lines |
|---|---|
| `lib/hl/hl_web_templates.py` | ~2,700 |
| `lib/hl/hl_ai_tui.py` | ~2,100 |
| `lib/hl/hl_calendar.py` | ~2,060 |
| `lib/hl/hl_categories_ui.py` | ~1,700 |
| `lib/hl/hl_classify_ui.py` | ~1,290 |
| `lib/hl/hl_mcp_tools.py` | ~1,210 |

**Never read these whole. Never use `agent` tool on them** — 3 concurrent agents on large modules killed a session (300K+ tokens consumed in one turn, irrecoverable HTTP 400). Use `grep` to find functions, then `view` with narrow offset/limit (≤50 lines). Tests in `tests/` are safe to read in full.

### Safe Extraction Pattern

```bash
hledger register -f main.journal -O csv | python3 -c "
import csv, sys, collections
reader = csv.DictReader(sys.stdin)
pairs = collections.Counter()
for row in reader:
    acct = row['account']
    if acct.startswith('assets:') or acct.startswith('equity:'): continue
    pairs[(row['description'], acct)] += 1
for (desc, acct), count in pairs.most_common():
    print(f'{count}\t{acct}\t{desc}')
" | head -500
```
