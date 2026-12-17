# Vibe-Coding Guidelines — ALedger

> Style: no prose — tables, checklists, code blocks only.
> Authority: user decisions, Dec 10–16 2026, branch `overhaul/vibe-coding-architecture`.
> Structure map + audit: `docs/codebase-structure.md`.

## 1. Ground rules

| # | Rule |
|---|---|
| 1 | Plaintext hledger journal is the source of truth. No database. |
| 2 | All persistent organization data/config/logs/metrics live under `$ALEDGER_DATA` (default `$HOME/.aledger/`). |
| 3 | Work in the branch, push upstream. No PRs. Never commit to `main`. |
| 4 | Never commit real financial data, credentials, tokens, or `$ALEDGER_DATA` contents. Synthetic fixtures only. |
| 5 | Never break hledger compatibility. Journal must parse with stock `hledger`. Verify with `hledger check` where available. |
| 6 | Money is `Decimal`. `float` for money is a build failure. |
| 7 | Every journal/config write is atomic: temp file → fsync → rename (`aledger.core.atomic`). Mode 0600. |
| 8 | Every write tool defaults to dry-run preview. Mutation needs `--commit` / `--yes` / `confirmed=true`. |
| 9 | Expert-system rules are the unbreakable core. Ollama/AI is optional only, never required. AI failure never breaks a command. |
| 10 | Web binds `127.0.0.1` by default; token required by default. Never default to `0.0.0.0` or no-auth. |
| 11 | **Standing rule (David, Dec 16 2026): always structure for vibe coding** — CLI/TUI/GUI/API share the same back-end libraries, thin interface adapters, no duplicated domain logic, libraries sized for optimum AI context — unless repo context files explicitly say not to or David requests otherwise. |

## 2. Module-size budget

| Budget | Limit | Action if exceeded |
|---|---|---|
| Target | 120–250 lines per module | — |
| Hard cap | 300 lines (test-enforced, `test_structure.py`) | Split before push; no exceptions without user approval |
| Too small | < ~40 lines, one trivial function | Fold into neighbour; extra reads cost context |
| Single responsibility | 1 concern per module | Extract the second concern |
| Function | ≤ 50 lines | Extract helper |
| Test file | Mirrors one module | `tests_new/test_<module>.py` |

| Largest legacy modules (split plan, see `MIGRATION.md`) | Lines |
|---|---|
| `lib/hl/hl_web_templates.py` | 7,356 |
| `lib/hl/hl_report.py` | 2,431 |
| `lib/hl/hl_ai_tui.py` | 2,253 |
| `lib/hl/hl_calendar.py` | 2,218 |
| `lib/hl/hl_categories_ui.py` | 1,878 |

## 3. Single-responsibility test

| Question | If YES |
|---|---|
| Module name contains `and` / `or` / `utils` / `misc`? | Rename or split |
| Imports from two unrelated domains (CSV parsing + TUI rendering)? | Split at the domain boundary |
| Can you describe it in one sentence without "and"? | Keep |
| Owns both parsing and writing of the same format? | Split: parse / write |
| A test needs > 3 fixtures to cover one function? | Function does too much — split |

## 4. Module header template

Copy verbatim at the top of every new module:

```python
"""<module>: <one-line purpose>.

Purpose: <one sentence>
Inputs: <type / source, one per line>
Outputs: <type / destination, one per line>
Invariants:
  - <guarantee, e.g. "never mutates the journal in place">
  - <e.g. "all money values are Decimal, never float">
"""
```

## 5. Reuse first — shared helpers (new code)

| Concern | Reuse — do not duplicate |
|---|---|
| Data root / organization paths | `aledger.core.paths` (`data_root`, `organization_root`, `journal_file`) |
| Config | `aledger.core.config` (`load_config`, `web_token`) |
| Money | `aledger.core.money` (`Money`, `parse_money`) |
| Atomic writes | `aledger.core.atomic` (`atomic_write`, `atomic_write_bytes`) |
| Journal parse / balance / render | `aledger.journal` (`parse_journal`, `check_balanced`, `render_transaction`) |
| CSV import (Prosperity + generic) | `aledger.csv_import` |
| Journal load/backup/validate | `aledger.services.journal_store` |
| Accounts/tree/balances | `aledger.services.accounts` |
| Filtering (account/search/uncategorized) | `aledger.services.filtering` |
| Classify queue / recategorize | `aledger.services.classify`, `aledger.services.recategorize` |
| Month/date helpers | `aledger.core.dates` |
| CLI org/confirm/emit/bold | `aledger.cli_helpers` |
| HTML escape | `aledger.web.html.esc` |
| Rules parsing | `aledger.rules` (`parse_rules`, `match_account`) — ONE parser |
| Categorisation | `aledger.categorize` (`Categoriser`) |
| Ollama | `aledger.ai` (`OllamaClient`, distinct `OllamaUnreachable` / `OllamaModelMissing`) |
| ACL | `aledger.auth` (`ACL.require`) |
| Currency conversion (display only) | `aledger.currency` (`convert`, `StaticRates`) |
| Plugins | `aledger.plugins` (`register`, `get`, `list_plugins`) |
| Budget / forecast | `aledger.budget`, `aledger.forecast` |
| systemd | `aledger.systemd` (`install`, `uninstall`, `render_unit`) |

Commit-message rule: first commit of a feature references a reused module,
or contains `reuse-audit: none-applicable` + one-line justification.

## 6. How to add a command

- [ ] 1. Logic in a shared back-end library (`services/` or domain package, 120–250 lines, header §4). No business logic in any interface adapter.
- [ ] 2. Wire it in `lib/aledger/cli.py` (`_build_parser` + dispatch). Dry-run by default.
- [ ] 3. Add row to the command table in `README.md` and `AGENTS.md`.
- [ ] 4. Add `tests_new/test_<name>.py` (fixture journal in `tmp_path`, never real data).
- [ ] 5. Run `PYTHONPATH=lib python3 -m pytest tests_new/ -q` — green before push.

```python
# lib/aledger/<package>/__init__.py — skeleton
"""<name>: <one-line purpose>. ... (header §4) ..."""
import argparse


def run(args) -> int:
    """Dry-run by default; --commit performs the write."""
    try:
        result = compute(args)          # pure function, Decimal money
    except (ValueError, FileNotFoundError) as exc:  # specific exceptions only
        print(f"[ERROR] <name>: {exc}", file=sys.stderr)
        return 1
    render(result, args)
    if not args.commit:
        print("Dry run — no files changed. Re-run with --commit to apply.")
        return 0
    atomic_write(args.path, result.text)
    return 0
```

## 7. How to add a plugin

- [ ] 1. `aledger.plugins.register(kind, name, fn)` — kinds: `importer`, `rates`, `reporter`, `categoriser`.
- [ ] 2. Plugin touches the journal only through `aledger.journal` APIs — never raw file writes.
- [ ] 3. Plugin is read-only by default; writes need explicit `--commit` / `confirmed=true`.
- [ ] 4. Add `tests_new/test_plugin_<name>.py` + entry in plugin docs.
- [ ] 5. Never import plugin code from `core` — dependency direction is one-way.

```python
# my plugin module
from aledger.plugins import hook

@hook("importer", "mybank")
def acquire(path):
    """(path) -> list[BankRow]."""
    ...
```

## 8. How to add an importer

- [ ] 1. Add module under `lib/aledger/csv_import/` (or a plugin, §7).
- [ ] 2. Map bank columns → canonical `BankRow` fields (table below).
- [ ] 3. Date parsing: bank format first, fall back to ISO `YYYY-MM-DD` only.
- [ ] 4. Amounts: `Decimal` from raw string, strip `$` `,` — never `float()`.
- [ ] 5. Dedupe before append; never import twice.
- [ ] 6. Unmatched rows → `expenses:uncategorized` (or rules default), never dropped silently.
- [ ] 7. Archive source CSV to `$ALEDGER_DATA/<organization>/imported/` after import.
- [ ] 8. Tests: fixture CSV in `tests_new/`, assert journal balances to zero.

### Canonical CSV fields (Prosperity Bank)

| Field | Type | Notes |
|---|---|---|
| `date` | `date` | Prosperity: `%m/%d/%Y` |
| `description` | `str` | Raw merchant string, uncleaned |
| `check_number` | `str` | Empty when absent |
| `amount` | `Decimal` | Signed; negative = money out |
| `balance` | `Decimal` | Bank-reported running balance |
| `order` | `str` | Row order within file (stable sort) |
| `category` | `str` | Bank's pre-assigned category (informational) |

### Journal output (one transaction per row)

```journal
2026-01-02 WALMART SUPERCENTER #4521
    assets:bank:checking         $-367.32
    expenses:food:grocery         $367.32
```

- [ ] Postings balance to zero (assert in test).
- [ ] Dates `YYYY-MM-DD`; amounts `$` prefix; descriptions raw.
- [ ] Manual entries carry `; manual:true, source:manual` on the description line.

## 9. How to test

| Command | When |
|---|---|
| `PYTHONPATH=lib python3 -m pytest tests_new/ -q` | After every change, before every PR |
| `PYTHONPATH=lib python3 -m pytest tests_new/test_<module>.py -q` | While working on one module |
| `PYTHONPATH=lib python3 -m pytest tests/ -q -m "not tui"` | Legacy suite only (old code) |

| Rule | Detail |
|---|---|
| Fixtures | Synthetic data only, in `data-example/` or `tmp_path` |
| Journal fixtures | Small (≤ 20 transactions), must parse with stock `hledger` |
| Money assertions | Compare `Decimal` to `Decimal`, never `float` |
| Write tests | Assert atomic write: temp file + rename, no partial file on failure |
| Dry-run tests | Dry-run output byte-identical to `--commit` output minus the write |
| No network | Tests never hit Ollama, bank sites, or the internet |
| No real paths | Tests use `tmp_path` / `$ALEDGER_DATA` override, never `$HOME/.aledger/` |

## 10. Never do

| Never | Why / instead |
|---|---|
| `float` for money | `Decimal` only (§5) |
| Real data in repo (journal, CSV, account numbers) | Synthetic fixtures |
| Read a journal/rules file whole without checking size | `wc -l` first; filter |
| `hledger print -O json` unfiltered | `hledger register -O csv` + `head` / aggregation |
| Duplicate a helper that exists (§5) | Extend the shared module |
| Truncate-then-write | Atomic temp → fsync → rename |
| Bare `except:` / bare `except Exception:` | Specific exception class + `[ERROR] <op>: <msg>` to stderr |
| Silent config/schema upgrades | Additive schema; migrations with `--dry-run` + rollback |
| Break existing CLI flags | New flags default off; old flags keep working |
| Commit to `main` | Branch only, no PRs; push to the branch |
| Hardcode a organization path | Resolve via `$ALEDGER_DATA` + organization id |
| Let AI bypass expert rules | Ollama output is advisory; rules engine decides |
| Log secrets / keys / tokens | Never log credentials |
| New web mutation without auth + ACL | Token + `ACL.require()` first, 403 otherwise |
| Bind web to `0.0.0.0` by default | `127.0.0.1` |

## 11. Context-safety rules (large files)

| Rule | Detail |
|---|---|
| Check size first | `wc -l <file>` before reading; > 200 lines → filter first |
| Never read whole | `hl_web_templates.py` (7,356), `hl_report.py` (2,431), `hl_ai_tui.py` (2,253), `hl_calendar.py` (2,218), `hl_categories_ui.py` (1,878) |
| Bulk extraction | `hledger register -f main.journal -O csv` (~160 KB) instead of JSON (~5 MB) |
| Aggregate before reading | `python -c` + `collections.Counter` over CSV, `head -500` |
| One agent per large file | Never run parallel agents on the same > 500-line file |
| New modules | ≤ 300 lines — safe to read whole |
| Keep docs current | `docs/` for usability changes; `AGENTS.md` + `README.md` in the same PR |

## 12. ASSETS/ — agent scratch space

| Path | Contents | Lifetime |
|---|---|---|
| `ASSETS/bin/` | Throwaway scripts, one-off helpers | Delete when task done |
| `ASSETS/lib/` | Scratch modules, experiments, spikes | Delete or promote via PR |
| `ASSETS/doc/` | Agent notes, plans, working drafts | Delete or promote to `docs/` via PR |
| `ASSETS/tmp/` | Raw dumps, scrapes, intermediate output | Ephemeral; purge anytime |

| Rule | Detail |
|---|---|
| Product code never imports from `ASSETS/` | `ASSETS/` is not on `PYTHONPATH` |
| Promote, don't copy | Move scratch → product location in a PR, with tests + header (§4) |
| No real data | Same rule as repo (§10); synthetic only |
| No secrets | No tokens/keys in `ASSETS/` |

## 13. Branch / PR checklist

- [ ] Branch off `main`: `git checkout -b overhaul/<short-name>` (or `feature/<name>`)
- [ ] One concern per PR; module ≤ 300 lines (§2)
- [ ] `PYTHONPATH=lib python3 -m pytest tests_new/ -q` green
- [ ] Reuse audit in commit message (§5) or `reuse-audit: none-applicable`
- [ ] Docs updated in same PR (`README.md`, `AGENTS.md`, `docs/`)
- [ ] No real data, no secrets, no `main` commits
- [ ] PR description: what changed, how tested, what was not tested

## 14. Budget generation (`aledger budget`)

Generate a periodic-transaction budget from actuals, then compare it
against a month's real spend. Amounts are Decimal averages per period
over the range, rounded to cents; a checking plug line makes the rule
balance. Dates accept hledger-style fuzzy references (`last 6 months`,
`jan 2026`, `today`, `ytd`, ...); see `lib/aledger/core/fuzzy_dates.py`.

```bash
# Preview a budget built from the last 6 months (auto period)
aledger budget init --from "last 6 months" --to today --period auto

# Write it to organizations/<id>/journal/budget-<period>.journal
# (backs up any existing file to .bak first)
aledger budget init --from "last 6 months" --to today --period auto --write

# Budgeted vs actual for a month
aledger budget show --month 2026-06
```

Period auto-pick: span < 45 days → weekly, < 1 year → monthly,
≥ 1 year → quarterly, ≥ 2 years → yearly. Generated budgets cover
USD expense/income accounts only; opening balances are excluded.

## 15. Remote workflow (workstation → container)

The container runs the web API (`aledger web`, localhost +
Bearer token); the workstation talks to it with `aledger remote`.
Client: `lib/aledger/remote/` (`RemoteClient`, stdlib urllib only);
commands: `lib/aledger/remote_cmd.py` (`main(argv) -> int`, wired into
`cli.py` as the `remote` subcommand).

```bash
docker compose up
aledger remote status                    # health + token (masked, last 4)
aledger remote balance [--organization H]   # balances, Decimal per account
aledger remote transactions --limit 10   # newest first
aledger remote organizations                # organizations this token may access
aledger remote check                     # health + balance sanity
aledger remote import FILE.csv [--organization H]  # token-gated POST /api/import
```

Config: base URL from `ALEDGER_URL` (default `http://127.0.0.1:8080`);
token from `ALEDGER_WEB_TOKEN`, else `$ALEDGER_DATA/config/.web-token`
(0600). Errors are actionable: connection refused → `docker compose up`;
401 → token sources; 403 → cross-organization ACL denial. The full token
is never printed (masked to last 4 chars). Amounts are parsed as
`Decimal` from JSON strings, never float.

`remote import FILE.csv` POSTs multipart to the token-gated
`POST /api/import` (editor/owner role). The server runs the same
`csv_import.import_csv` pipeline as the CLI (atomic write, backup,
dedupe, archive to `imported/`).

## 16. First run — init / quickstart

| Command | Behaviour |
|---|---|
| `aledger init --example [--organization H] [--force]` | Seed layout from `data-example/` (journal, rules, budget, Prosperity CSVs) |
| `aledger init --empty [--organization H] [--force]` | Empty journal + commented rules/budget templates (hledger-valid) |
| `aledger quickstart FILE.csv [--organization H] [--yes] [--learn-rules]` | Create layout if missing, then preview the CSV import (nothing written) |
| `aledger status [--organization H]` | Organizations, journal + txn count; `No journal found` + exact fix when missing |
| `aledger org create <id> [--name N] [--description T]` | Create org dirs + `config/metadata.yaml` (no journal; use `init` for that) |
| `aledger org list [--all]` \| `show <id>` \| `rename <id> <new-id>` \| `archive <id>` \| `restore <id>` \| `delete <id> [--force]` | CRUD + archive lifecycle; rename updates dir + metadata + ACL grants + config default; delete moves to `$ALEDGER_DATA/trash/organizations/<id>-<ts>/` (never rm -rf); archived orgs are excluded from default lists and from import/web writes |
| `aledger org migrate [--yes] [--force]` | Move a legacy `households/` layout to `organizations/` (asks on a TTY, `--yes` when not); `status`/`doctor` only offer it, never move silently |

| Rule | Detail |
|---|---|
| Never overwrite | `init` refuses when the journal exists; `--force` required to overwrite |
| No silent creation | `quickstart` without `--yes` asks `y/N` on a TTY; non-interactive without `--yes` creates nothing |
| Preview only | `quickstart` never writes the journal; import pipeline is `aledger.csv_import` |
| Wired | Rule learning: `csv_import.import_csv(learn_rules=True)` + `rules.generate_rules_text`; `--learn-rules` writes `rules/learned.rules`. Starter budget: `budget.budget_from_actuals` on the preview transactions (in-memory); save it with `aledger budget init … --write` |
| Wiring | Logic in `lib/aledger/initcmd.py` + `lib/aledger/quickstart.py`; dispatch in `cli.py` |

```bash
aledger quickstart ~/Downloads/prosperity.csv --yes
aledger init --example --organization organization-1
aledger init --empty --force   # overwrite an existing journal
```

## 17. Import --write + auto-rules workflow

```bash
aledger import FILE --write --learn-rules
aledger rules list
aledger rules show [FILE]
aledger rules generate --from-journal [--organization H] [--write]
aledger rules edit [FILE]
```

| Rule | Detail |
|---|---|
| Preview is the default | `import` without `--write` categorises and counts, writes nothing |
| `--write` | Backs up the journal first (`<journal>.<YYYYMMDD-HHMMSS>.bak`), appends new balanced transactions atomically (`core.atomic`), dedupes on (date, description, amount), moves the CSV to `imported/` (move, not copy) |
| `--learn-rules` | Explicit flag only (or interactive y/N on a TTY in the CLI when `--write`); never by default. The CLI writes the learned text to `rules/learned.rules` when the flag was given |
| `rules generate --write` | Writes `<organization>/rules/learned.rules`; without `--write` it prints to stdout |
| Learned rules | Merchant → account from journal history, only merchants seen 2+ times (or explicitly confirmed); counts in comments; header says "edit this file by hand — rules are plain text" |
| One parser only | `rules.parse_rules` / `match_account` — learned text re-parses with it; never write a second parser |
| Wiring | `csv_import.import_csv`, `rules.learn_rules` / `rules_from_history` / `generate_rules_text`, `rules_cmd.main` — dispatch in `cli.py` |
