# AGENTS.md — ALedger

| Item | Detail |
|---|---|
| What | Plaintext home finance on hledger. Journal is the source of truth. No database. |
| Entry points | `bin/aledger` (new, `aledger` CLI) · `bin/hl` (legacy launcher, unchanged) |
| Data | `$ALEDGER_DATA` (default `$HOME/.aledger/`). Organization data never in the repo. |
| Money | `Decimal` only. Multi-currency, USD default. Display conversion never rewrites the journal. |
| AI | Ollama optional only; default `qwen4:latest`, fallback model `qwen2.5:3b`. Settings → AI multi-endpoint priority list (`ollama.endpoints` in `$ALEDGER_DATA/config/aledger.yaml`): drag/Alt+arrows priority, first enabled primary, Fallback checkbox after first designates failover (unreachable/timeout/model-missing; unticked never tried), Use-now quick switch, model browse/test, Steve Z2 Tailscale preset `http://100.79.108.89:11435` standby (never pre-designated). Container endpoint routes: refresh proxies each enabled configured tailnet/LAN/loopback endpoint (bridge NAT source is not on the tailnet) on deterministic 11440+ bridge-gateway-only ports, mapping in `$ALEDGER_DATA/config/ai-endpoint-routes.json` applied only in-container (`services/ai_routes.py`, `ai_proxy_manager.py`); Settings shows real endpoint + via bridge proxy; public endpoints direct unless in-container probe fails while workstation succeeds; diagnose per-endpoint workstation/direct/via-proxy/model. Failover popup bottom-right; green glowing status-bar AI icon cancels any AI op. One FailoverClient per operation (sticky). Rules/heuristics are the core. Demo org (`demo`) always auto-provisioned on init/web startup: synthetic Dallas family-of-5 rolling-6-months dataset; reset `aledger demo reset --yes` or picker ↺/Settings (confirm, prior state to trash, real orgs untouched). |
| Branching | Branch only, no PRs. Never commit to `main`. Push to `overhaul/vibe-coding-architecture`. |
| Structure (standing rule, David Dec 16 2026) | Always structure for vibe coding: CLI/TUI/GUI/API share the same back-end libraries, thin interface adapters, no duplicated domain logic, libraries sized for optimum AI context (~120–250 lines, cap 300, single responsibility) — unless repo context files explicitly say not to or David requests otherwise. See `docs/codebase-structure.md`. |

## Layout

| Path | Contents |
|---|---|
| `lib/aledger/` | New code. Shared `services/` back-end + thin CLI/TUI/Web adapters, ≤ 300 lines/module. See `docs/codebase-structure.md`. |
| `lib/hl/` | Legacy prototype (104 modules). Working, untouched in the overhaul PR. See `MIGRATION.md`. |
| `bin/aledger` | Wrapper: run locally, `--docker`, `--install` / `--uninstall` (systemd) |
| `bin/hl` | Legacy launcher |
| `data-example/` | Synthetic 6-month organization data (164 txns) + Prosperity CSVs + rules + budget + generator |
| `tests_new/` | Tests for new code (556+ tests, no network; incl. `test_structure.py`) |
| `tests/` | Legacy test suite (not run in the overhaul PR) |
| `docs/` | `codebase-structure.md`, `vibe-coding.md`, `web-parity.md`, `architecture.md`, `audit-2026-12-10.md` |
| `ASSETS/` | Agent scratch space. Never imported by product code. |
| `deploy/aledger.service` | Systemd unit template (ships disabled) |
| `Dockerfile`, `docker-compose.yml` | Container: `python:3.12-slim` (kept over openSUSE base: bridge DNS/IPv6 is the fault, zypper would fail identically; pinned Python). `refresh.sh` build auto-escalates extras (hledger + python3-yaml via apt, timeouts ~15s/1 retry/ForceIPv4) bridge -> `--network=host` -> network-free fallback + warning; `--with-hledger` forces extras, `--no-extras` network-free, `--build-network-host` host first; app stdlib-only (`core.yamlmini`), hledger optional; Ollama port/bind auto-detected by refresh (env/config/ss — IPv4/IPv6/wildcard, process column optional —/default 11434, curl /api/tags loopback fallback when ss misses; diagnose prints raw ss line, overall container/journal/AI/build-network verdict + one next command; build-network probe is bin/aledger-build-network-probe.py passed via python3 -c, exit 3 DNS/4 apt/5 script-error never conflated; /api/health shared services/journal_health verdict, degraded always journal_error+next_command, no-org = configured default); loopback-only host bind auto-fixed by bridge-only proxy `bin/aledger-ollama-proxy` (every docker bridge gateway IP:11435 -> 127.0.0.1:<port>; compose host-gateway != docker0, refresh learns container host.docker.internal after up and rebinds on mismatch, diagnose names gateway mismatch, bind refused outside loopback+172.16.0.0/12, never 0.0.0.0/LAN; pid/state/log `~/.cache/aledger/ollama-proxy.*`, reused if healthy, stopped on `--down`, reported by `--diagnose`) -> `ALEDGER_OLLAMA_HOST=http://host.docker.internal:11435` + extra_hosts host-gateway; wider bind direct :<port> no proxy; proxy-fail fallback `--ollama-host-network` (generated override in `$ALEDGER_DATA` via COMPOSE_FILE, web pinned 127.0.0.1); in-container /api/tags probe verdict after up; `services/ollama_health` one-line hint for web, full detail for doctor/diagnose |

## New packages (`lib/aledger/`)

| Package | Responsibility | Key file |
|---|---|---|
| `core` | paths (`$ALEDGER_DATA`), config, `Decimal` money, dates, account syntax, atomic writes | `core/paths.py`, `core/money.py`, `core/dates.py`, `core/accounts.py`, `core/atomic.py`, `core/config.py`, `core/yamlmini.py` (+yamlflow/yamlparse/yamldump) |
| `services` | Shared back-end for CLI/TUI/GUI/API: journal store, accounts/tree/balances, filtering, filtered views, classify queue, recategorize. Interfaces are thin adapters over this. | `services/journal_store.py`, `services/accounts.py`, `services/filtering.py`, `services/classify.py` |
| `journal` | Parse/write/balance-check journals (incl. `@` cost, `commodity`/`P` directives) | `journal/__init__.py` |
| `csv_import` | Prosperity CSV profile: `date,description,check_number,amount,balance,order,category`, `%m/%d/%Y` | `csv_import/__init__.py` |
| `rules` | ONE rules parser (`if` + `account2`, `\|` alternation, bare `account2` default) | `rules/__init__.py` |
| `categorize` | Rules → learned → keyword → (optional LLM suggestion). AI never required. | `categorize/__init__.py` |
| `budget` | `~ monthly` parse + compare vs actuals | `budget/__init__.py` |
| `forecast` | Mean of last N full months per account (deterministic) | `forecast/__init__.py` |
| `ai` | Ollama client. Distinct errors: unreachable vs missing model (404). | `ai/__init__.py` |
| `auth` | Multi-organization ACL: owner/editor/viewer, deny by default | `auth/__init__.py` |
| `currency` | Display-only conversion, pluggable rates, never rewrites journal | `currency/__init__.py` |
| `plugins` | In-code registry: importer / rates / reporter / categoriser | `plugins/__init__.py` |
| `systemd` | Render/install/uninstall unit. Never enables on boot. | `systemd/__init__.py` |
| `web` | Web/API, original-POC-parity interface (docs/web-parity.md). Native: 127.0.0.1; Docker: 0.0.0.0 in-container (host mapping stays 127.0.0.1:8080). Bearer token or login cookie required; /api/* 401 JSON without. Pages: / Dashboards, /budget, /burndown, /transactions, /calendar, /workflows, /assign (5, rapid-assign queue; /accounts redirects + quick tmp-* tags; Dec 29: search + one assignment bar float sticky at top, list full center-panel width, duplicate selected card removed; search floats compact on every search view, header->period->search stack; Ask AI multi-select determines each selected entry individually, cancellable job progress n/m, one commit/Undo; Assign+Rules list nav ↑/↓/PgUp/PgDn/Home/End/j/k/gg/G/Ctrl+D/U/F/B via keys.js listNav, never while typing; Rules inline Tab field-to-field, rule selection -> right-panel Transactions union via rule_pattern scope, ✦ Ask AI uncategorized -> suggested new/extended rules services/rules_suggest, accept unsaved, heuristic fallback labelled), /rules (8, GUI rules editor), /import (9, CSV preview/confirm/undo) — proportional FiraSans/Ubuntu/NotoSans Nerd Font stack (16px default, −/+ beside Read-Only, persisted; mono only for money/code), dark/light/forest themes (hl-theme, WCAG AA; forest replaces slate, stored slate migrates to forest; per-theme SVG background art (dark = colourful nebula space scene, full-page cover + portrait phone variant; light/forest tiles), Settings checkbox default on, aledger-background-image), AL header + AL favicon, pinned period bar (range shown once; click/Tab/Alt+T edits it as fuzzy text via ?range= round-trip to core/fuzzy_dates, invalid keeps previous range + in-page error, presets remain, Alt+Shift+A keeps range), Accounts picker (a focus outside panel / types inside, ↑/↓, Space/Enter toggle, Shift+Enter/middle-click new tab, Shift+click toggle, plain click select-only, Alt+Shift+A clears filters except date range; repeatable ?account= server-side filter across all views), account links to Transactions; chart-element click + dashboard-widget background click route to right panel (window.openRightPanel(tab,scope), GET /api/panel/transactions; Shift/Ctrl accumulate, release opens right Transactions; widget -> Chart-or-Transactions open, neither -> Chart; middle-click scoped new tab), detail pane (Details/Statistics/Chart/Transactions/Agent; Chart tab + Transactions toolbar chart share one component over the filtered-or-selected set with a scope line, send-to-main Alt+Shift+C/T + fullscreen Alt+Shift+F), Quick Entry, edit-mode toggle, keyboard shortcuts. Static assets whitelist-served from web/static/ (ETag/cache, pre-auth, no data). Viewer read-only server-enforced; every string escaped; no financial data in logs. Handler errors -> coded {error,message,hint} JSON (400/403/404/409/422/500) or HTML error page for browser loads, one redacted log line each (web/errors.py funnel); /api/health never raises, degraded + journal_error when journal broken. Import descriptions whitespace-collapsed (embedded newline poisoned journal); writers validate-before-write. | `web/handlers.py`, `web/handler_base.py`, `web/shell.py`, `web/views.py`, `web/parity_data.py`, `web/parity_routes.py`, `web/account_filter.py`, `web/static_routes.py`, `web/static/`, `web/login.py` |
| `org` | Organization CRUD + archive lifecycle + legacy households/ migration. Metadata in `organizations/<id>/config/metadata.yaml`; delete moves to `trash/`. | `org/core.py`, `org/migrate.py`, `org/flags.py`, `org/cli.py` |
| `cli` | `aledger` dispatch: status, doctor, check, init, quickstart, import, rules, budget, remote, web, org, organizations, accounts, calendar, classify | `cli.py` |
| `tui` | Curses screens + headless modes: `accounts` (tree, rename/merge), `calendar` (month, per-day totals), `classify` (uncategorized queue, learn-on-confirm). Logic in `services/` (TTY-free, tested; `tui/logic.py`/`tui/queue.py` are shims); screens are thin curses wrappers. Writes are text-level journal rewrites (backup + atomic write + re-parse). | `tui/logic.py`, `tui/queue.py`, `tui/calendar.py`, `tui/categories.py`, `tui/classify.py`, `tui/common.py` |
| `initcmd` / `quickstart` | First run: `init --example/--empty`, `status`, `quickstart FILE.csv` | `initcmd.py`, `quickstart.py` |
| `budget_cmd` / `rules_cmd` / `remote_cmd` | Subcommand front ends for budget / rules / remote | `budget_cmd.py`, `rules_cmd.py`, `remote_cmd.py` |
| `remote` | Workstation HTTP client for the container API (stdlib urllib) | `remote/__init__.py` |
| `core/doctor` | Package self-check: every subpackage found/missing | `core/doctor.py` |
| `core/errors` / `core/logging` | Coded errors (`aledger: <code>: <msg> (hint: ...)`), `-v/--verbose`, log redaction (no passwords, no financial data in logs) | `core/errors.py`, `core/logging.py` |
| `core/fuzzy_dates` | Fuzzy date references (`last month`, `last two weeks`, `jan`, `ytd`/`mtd`/`wtd`/`qtd`, `A to B`/`A..B`, `all`, …); `parse_fuzzy_range_text` is the one-field parser every interface shares | `core/fuzzy_dates.py` |
| `pipeline` / `reports` | reconcile/dedupe/overlap/merge/preprocess/latest/diffs/OFX-QFX; report/chart/tax-export/burndown | `pipeline/cli.py`, `reports/cli.py` |
| `entry` | Manual add/edit/delete/undo/tags + web API routes | `entry/logic.py`, `web/entry_routes.py` |
| `mcp` | Sandboxed MCP stdio: $ALEDGER_DATA-confined files, hledger allowlist, confirm gate | `mcp/server.py`, SECURITY.md |
| `ai_surface` | Optional Ollama chat (aggregate context), expert heuristics, anomaly, TF-IDF similar (off default) | `ai_surface/cli.py` |
| `ops` | git/backup-restore/completions/workflow (allowlist, no shell)/templates | `ops/cli.py` |
| `bank` / `receipts` | EXPERIMENTAL Plaid/Playwright; receipt OCR (tesseract optional) | `bank/cli.py`, `receipts/cli.py` |
| `cli_dispatch` | Passthrough command table + parser builder (lazy imports) | `cli_dispatch.py` |

## `$ALEDGER_DATA` layout

| Path | Contents |
|---|---|
| `config/aledger.yaml` | Global config (web, Ollama, currency, default organization) |
| `config/users.yaml` | Users + per-organization roles |
| `config/.web-token` | Per-install web token (0600) |
| `organizations/<id>/journal/main.journal` | Organization entry point |
| `organizations/<id>/journal/*.journal` | Transactions |
| `organizations/<id>/config/metadata.yaml` | Org metadata: id, name, created_at, archived_at, notes |
| `organizations/<id>/rules/` `import/` `imported/` `reports/` `config/` `logs/` `cache/` | Per-organization dirs |
| `trash/organizations/<id>-<timestamp>/` | Deleted orgs (moved, never erased; move back to recover) |

## Commands

```bash
bin/aledger status                    # config, data root, journal, Ollama
bin/aledger doctor                    # package self-check + hledger/Ollama/journal
bin/aledger check [--organization H]     # parse + balance-check journal
bin/aledger edit [FILE] [--ignore-errors] [--lint-only]  # journal IDE: nvim/vim tree+quickfix+syntax (docs/journal-editing.md)
bin/aledger lint [--fix]                 # journal/rules lint, quickfix; --fix auto-orders txns by date (info only; zero amounts + out-of-order never errors)
bin/aledger import FILE [--organization H] [--write] [--learn-rules]
bin/aledger quickstart FILE.csv [--organization H] [--yes] [--learn-rules]
bin/aledger rules list|show|generate|edit
bin/aledger budget init|show          # generate / compare a budget
bin/aledger remote status|balance|transactions|organizations|check|import
bin/aledger remote organization <id> | org-create <id> | org-archive <id> | org-restore <id> | org-delete <id>
bin/aledger org create <id> [--name N] [--description T] | list [--all] | show <id> | rename <id> <new-id> | archive <id> | restore <id> | delete <id> [--force] | migrate [--yes] [--force]
bin/aledger categorize DESC [--ai]    # rules/keyword; --ai = AI proposal only (also rules suggest, import --ai-suggest, classify TUI i)
bin/aledger accounts [--list]       # account-tree TUI (legacy: categories); --rename/--merge OLD NEW --yes (headless)
bin/aledger calendar [--print [YYYY-MM]] [--day YYYY-MM-DD]  # month-view TUI
bin/aledger classify [--list]         # uncategorized queue TUI; Delete prompted, Alt+Shift+Delete bypass, u undo; --apply N --account ACCT [--learn] --yes
bin/aledger forecast [--months 3] [--json]
bin/aledger budget rollover --from 2026-06 --to 2026-07
bin/aledger recategorize [--yes] [--all] [--learn] [--json]  # dry-run default
bin/aledger reconcile|dedupe|overlap|merge|preprocess|latest|journal-diff|rules-diff|ofx FILE [--json]
bin/aledger report [--month 2026-06] [--format csv|json|table]
bin/aledger chart [--months 6] [--format terminal|svg]
bin/aledger tax-export --year 2026 [--format csv|json]
bin/aledger burndown [--month 2026-06] [--format table|json|csv]
bin/aledger web [--port N]            # web/API on 127.0.0.1:8080 (token required)
# Web Transactions: Uncategorized-only button right of Read-Only (u,
# ?uncategorized=1, count badge, Alt+Shift+A clears); inline categorize via
# POST /api/transactions/categorize; Import CSV button -> Import tab (9).
bin/aledger web --single-user         # testing only: bypass user mgmt + token
                                      # (also: --single-user before web, ALEDGER_SINGLE_USER=1,
                                      #  bin/refresh.sh --single-user)
bin/aledger --install                 # systemd user unit (NOT enabled on boot)
bin/aledger --uninstall
bin/refresh.sh                        # ssh-agent/key + git pull + tests + install
                                      # + down running container + build + up
bin/refresh.sh -d                     # detached; --fast skips tests/install; --tests-only
bin/refresh.sh --no-ssh --no-pull     # skip ssh-agent/ssh-add and git pull
bin/refresh.sh --diagnose               # container/journal/AI/build-network verdicts + one next command (no rebuild)
bin/aledger entry add --description DESC --account ACCT --amount 12.34 --yes
bin/aledger entry list|edit N|delete N|undo|tag N TAG|untag N TAG [--json]
bin/aledger chat                   # AI chat TUI (aggregate context, proposals only)
bin/aledger ai --ask "top account?"   # optional Ollama; expert/anomaly need no AI
bin/aledger ai expert subscriptions|top-expenses|unusual|cashflow [--json]
bin/aledger anomaly [--json] [--strict]
bin/aledger mcp-server                 # sandboxed stdio MCP (SECURITY.md)
bin/aledger balance|status|check [--json]
bin/aledger git init|status|commit|log
bin/aledger backup [--out FILE] ; bin/aledger restore FILE --yes  # token excluded
bin/aledger completions bash|zsh
bin/aledger workflow list|add NAME --step CMD|run NAME|schedule NAME --daily HH:MM
bin/aledger template list|add|apply NAME --yes|delete NAME --yes
bin/aledger bank status|plaid-sync [--dry-run]|download  # EXPERIMENTAL
bin/aledger receipt add FILE [--yes] ; bin/aledger receipt list [--json]
PYTHONPATH=lib python3 -m pytest tests_new/ -q   # new tests
```

## hledger concepts

| Concept | Meaning |
|---|---|
| Journal file | `.journal` text file. Date + description + postings balancing to zero (per commodity, `@` cost counts at cost). |
| Double-entry | Every dollar leaving one account enters another. |
| Account hierarchy | Colon paths (`expenses:food:grocery`). Parents are implicit sums. |
| Periodic transaction | `~ monthly` lines in budget files. Expected amounts, not real transactions. |
| Rules file | `.rules`: CSV mapping + `if PATTERN` / `account2 <account>`. Unmatched → default (bare `account2`) or `expenses:uncategorized`. |
| Include directive | `include path/to/file.journal` pulls another file in. |

## Account hierarchy (example data)

| Top-level | Purpose |
|---|---|
| `assets:bank:checking` / `assets:bank:savings` | Bank accounts (synthetic) |
| `assets:cash:ils`, `assets:crypto:btc`, `assets:retirement:401k` | ILS cash, BTC, 401k |
| `equity:opening-balances` | Opening balance (once) |
| `income:salary` | Salary (gross; deductions are separate expense postings) |
| `expenses:*` | food, housing, utilities, auto, insurance, health, kids, giving, subscriptions, travel, household, tax |
| `assets:bank:savings` (transfer) | Internal moves, not expenses |

## Transaction format

```journal
2026-01-02 WALMART SUPERCENTER #4521
    assets:bank:checking         $-367.32
    expenses:food:grocery         $367.32
```

- Amounts: USD `$` prefix, Decimal, balance to zero.
- Dates: `YYYY-MM-DD`. Descriptions: raw merchant strings.
- Budget files use parenthesised accounts: `(expenses:food:grocery)`.
- Multi-currency: `assets:cash:ils  ₪-180.00` / `assets:crypto:btc  0.005 BTC @ $98,000.00` (costed; balances at cost).
- Price directives: `P 2026-01-01 ILS $0.27`.

## Context safety (critical)

| Rule | Detail |
|---|---|
| Never read whole | Large legacy modules: `hl_web_templates.py` (7,356 lines), `hl_report.py` (2,431), `hl_ai_tui.py` (2,253), `hl_calendar.py` (2,218). Read ≤ 50 lines at a time. |
| Bulk extraction | `hledger register -O csv`, never unfiltered `hledger print -O json` |
| New modules | ≤ 300 lines each — read whole, safe |
| Never run legacy tests blindly | Old suite imports old code; run `tests_new/` for new code |
| No real data | Synthetic `data-example/` only. `wc -l` before reading any journal/rules file |

## Legacy (`lib/hl/`) — known issues

- Web auth optional, default bind `0.0.0.0`; workflows run `shell=True`; MCP file tools unsandboxed. See `SECURITY.md` + `docs/audit-2026-12-10.md`.
- Do not expose legacy web to a network. New `aledger web` is the deployed path: localhost + token (+ token-gated POST /api/import).
- `hl` commands still work via `bin/hl`. Migrate per `MIGRATION.md`, one slice per PR.

