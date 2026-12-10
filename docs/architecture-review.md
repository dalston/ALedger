# Architecture Review — Organization Ledger

**Date:** 2026-04-28
**Scope:** All of `lib/hl/` (84 modules, ~60k LOC), `bin/hl`, `tests/` (88 files, 3,741 passing tests), `docs/`, config files.
**Goal:** Identify what's needed to take this from "feature-rich power tool" to "feature-complete, robust, comfortable home-accounting system."

---

## 1. Current State

### Strengths

| Area | Evidence |
|---|---|
| **Core correctness** | 3,741 tests passing, 9 skipped. Double-entry invariants enforced in `hl_journal`. Decimal-only money. Atomic writes. |
| **Plain-text data** | All financial state in `.journal` / `.rules` / `.yaml`. No DB. Git-friendly. |
| **Surface area** | 30+ `hl` subcommands cover the full lifecycle: download → preprocess → import → categorize → reconcile → budget → forecast → report. |
| **Multi-frontend** | TUI (curses), web SPA, MCP server, AI chat. Same engine underneath. |
| **AI integration** | LLM-assisted categorization (`hl classify`), conversational accountant (`hl ai`), MCP server exposing 38 tools. |
| **Test coverage** | Most pure-data modules well-covered. `hl_filter` 485 lines, `hl_web` and TUIs covered after Improvement 24/25. |
| **Bank ingestion** | Playwright auto-download, Plaid API adapter, OFX/QFX/QIF parser, multi-bank parallel import. |

### Weaknesses

| Area | Evidence | Risk |
|---|---|---|
| **`hl_web_templates.py` is 7,040 lines** of inlined HTML/CSS/JS in a single Python string. | `wc -l lib/hl/hl_web_templates.py` | High — every web change is fragile, untestable JS, agents can't read it whole. |
| **797 lint warnings** project-wide. | LSP diagnostics. | Medium — masks real issues. |
| **No end-to-end "first run" experience.** New user must hand-edit YAMLs, find rules templates, create a journal. | No `hl init` command. | High — adoption friction. |
| **Two budget systems coexist:** envelope (`budget/budget-YYYY-MM.journal` with `~ monthly`) and forecast (generated). Roll-over is partly automated. | `hl_budget.py`, `hl_forecast.py` separate. | Medium — confusing for users. |
| **Reconciliation is one-shot.** No persistent "cleared / pending" state on transactions. | `hl_reconcile.py` reports diffs but doesn't mark txns. | High — repeat reconciliations re-find same drift. |
| **Categorization rules grow unbounded.** ~200 rules in one file, no review/expiry workflow. | `rules/prosperity-checking-x0697.rules`. | Medium — rules drift, conflicts, dead rules. |
| **No "savings goals" / sinking funds** — only current-month budgets. | Budget files are flat monthly. | Medium — common home-accounting need. |
| **No net-worth / balance-sheet view** in web UI beyond raw `hledger bal`. | `hl_web_templates.py` lacks NW dashboard. | Low. |
| **Workflow scheduler exists but is undocumented in user guide.** | `hl_workflow_scheduler.py` 349 lines, no entry in `organization-budget-guide.md`. | Low — discoverability. |
| **No mobile capture.** PWA-style web is responsive (Improvement 47) but no quick-add UI for cash receipts. | No `/quick-add` route. | Medium — manual cash entry friction. |
| **Backups are local-only.** `hl backup` rotates locally; no cloud sync hook. | `hl_backup.py`. | Medium — single-disk failure loses everything. |
| **No anomaly / fraud surfacing.** Imports succeed silently even on 10× normal grocery charge. | No anomaly detector. | Medium — fraud detection is a primary home-accounting use case. |
| **AI session bleed.** `hl_ai_session.py` SQLite sessions are append-only; no rotation, no cost ceiling. | `hl_ai_session.py`. | Low — runaway token spend. |
| **MCP server requires `confirmed=true` for writes** but no global "review queue" — each call is independent. | `hl_mcp_tools.py`. | Low — UX friction. |
| **`bin/hl` and TUI command registry** still risk drift even after consolidation (Improvement 30). | Two registries reference each other but a human still wires new commands twice. | Low. |
| **CSV download breakage is silent.** Bank changes a selector → Playwright fails → user notices missing data days later. | `hl_bank_download.py` logs but doesn't alert. | High — data gap. |

---

## 2. Architectural Themes

### A. The web template monolith

`hl_web_templates.py` (7,040 lines) is the single biggest tech-debt item. It contains the entire SPA — HTML skeleton, CSS, dashboard JS, calendar JS, classify JS, AI chat JS — all as Python f-strings. Effects:

1. No browser-side test coverage. JS errors only surface manually.
2. LSP cannot lint the JS / CSS.
3. Agents cannot safely read or edit it without context-overflow risk (already documented in `AGENTS.md`).
4. Hot-reload requires Python restart.
5. Theme work, accessibility audits, and i18n are all blocked.

**Direction:** extract the SPA into a real `web/static/` tree (HTML + CSS + JS files), have `hl_web` serve them statically, and keep only minimal templating (config injection, CSRF tokens, theme bootstrap) in Python. This unlocks a follow-on track of incremental UX improvements.

### B. Two budget mental models

Users currently see:

- `hl forecast generate` → derives recurring patterns from history → writes `budget/forecast-YYYY-MM.journal`.
- `hl budget new` → creates a hand-tunable envelope `budget/budget-YYYY-MM.journal`.
- `hl budget rollover` → carries over balances.
- `hledger bal --budget` → compares actual vs envelope.

There is no single "Plan & Track" experience. The web "Budget" tab partly unifies them but does not let the user *edit* envelopes, only view variance.

**Direction:** introduce a "Plan" view that combines the forecast (auto-suggested envelopes) with a plain-text editor (`(account)  $amount` lines) and writes back to the active budget file. Sinking funds (multi-month rolling buckets) become a thin layer on top.

### C. Reconciliation has no memory

`hl reconcile` compares CSV-of-record against the journal and prints diffs. It does not annotate matched transactions with `; cleared:YYYY-MM-DD` tags. Users must re-process the same drift each time.

**Direction:** persist reconciliation status as transaction tags. Add a "cleared / pending / disputed" state machine, a reconciliation report that only lists *new* drift, and an undo-safe `hl reconcile --apply`.

### D. Trust-but-verify import pipeline

The pipeline (preprocess → overlap → import) is good, but failure modes (selector drift, partial download, duplicate file with different formatting) are silent or only logged. A home user comes back after a vacation and finds 2 weeks missing.

**Direction:** add an `hl health` command + `health-check` cron-style workflow that flags:

1. Days since last successful import per account.
2. Accounts whose balance differs from the latest CSV closing balance.
3. Recent transactions categorized as `expenses:uncategorized`.
4. Anomalies (transactions > μ + 3σ for that category, or net-new merchants over a threshold).
5. Forecast vs actuals drift for the current month.

Surface this at TUI startup, web dashboard top banner, and as a daily desktop notification (machinery already exists from Improvement 50).

### E. Onboarding cliff

There is no `hl init`. A new user must:

1. Clone the repo.
2. Hand-create `etc/import.yaml` and `etc/ai.yaml` from the `.example` files.
3. Hand-create `main.journal`, `data/<year>.journal`, `budget/`, `rules/`.
4. Edit the rules template.
5. Run their first import and pray.

**Direction:** an interactive `hl init` (or `hl setup`) wizard that creates the directory layout, copies example configs, asks for the bank account name + opening balance, generates a starter rules file, and ends with a successful smoke test.

### F. Categorization rules: no lifecycle

Rules accumulate but there is no review:

- Dead rules (matched once 18 months ago, merchant defunct).
- Conflicting rules (two patterns match same merchant; first wins silently).
- Coverage gaps (a category has no rules at all).

**Direction:** `hl rules audit` — scoring each rule by hit-count, last-match date, conflict overlap; surfacing the result in TUI + web.

### G. Backup / sync

`hl backup` writes timestamped tarballs locally. There's no remote sync hook. Single-disk loss = total data loss.

**Direction:** post-commit hook (or `hl backup --remote`) that pushes to a configurable destination (rclone / git remote / S3-compatible). Encrypt at rest if the destination is untrusted.

---

## 3. Remaining Incomplete Work (from `implementation.md`)

Verified open items as of this review:

| Stream | Status |
|---|---|
| WS1 broken tests | Done — 3,741 pass, 0 collection errors. |
| WS2 `KeyboardInterrupt` in 8 modules | **Open.** |
| WS3 narrow exception types in 2 sites | **Open.** |
| WS4 calendar forecast toggle + `clearChartSelections` in `switchView` | **Open.** |
| WS5 9 buildme docs | **Done** — files 09–17 exist. Verify currency. |
| WS6 TUI test gaps | **Mostly done** — `test_workflow_tui.py` covers L key / footer / help. |
| 797 lint warnings | **Open** — concentrated in `hl_web_templates.py`. |

---

## 4. Feature-Completeness Targets

The following are the user-visible features needed for "comfortable home accounting." Each maps to a workstream in the implementation plan (`docs/architecture-plan.md`).

| Target | Today | Needed |
|---|---|---|
| **First-run wizard** | None | `hl init` interactive setup |
| **Health dashboard** | None | `hl health`, web banner, daily notification |
| **Persistent reconciliation state** | One-shot diff | `cleared:` tags, state machine, incremental report |
| **Anomaly detection** | None | μ+3σ + new-merchant alerts, surfaced in import + web |
| **Unified Plan view** | Forecast and envelope are separate | Web "Plan" tab, edits write back, sinking funds |
| **Savings goals** | None | `goals` section in budget files, progress widget |
| **Rule lifecycle** | Manual edits | `hl rules audit` (hit-count, conflicts, dead rules) |
| **Cloud-ready backup** | Local only | rclone/git/S3 remote sync, optional age-encryption |
| **Quick-capture (mobile)** | None | `/quick-add` web route, photo→OCR optional |
| **Net-worth view** | Only via `hledger bal` | Web NW dashboard with sparkline |
| **Static-asset web frontend** | 7k-line Python string | `web/static/` tree, hot-reload, JS tests |
| **Polished onboarding docs** | Long guide assumes existing journal | Update once `hl init` exists |
| **CI** | Not configured | GH Actions running pytest + ruff |

---

## 5. Risk Constraints

Per `AGENTS.md`:

- Never read `data/*.journal`, `rules/*.rules`, `hl_web_templates.py`, `hl_ai_tui.py`, `hl_calendar.py`, `hl_categories_ui.py`, `hl_classify_ui.py`, `hl_mcp_tools.py` whole.
- Never run `agent` tool against >500-line files.
- All Python work pinned ≥ 3.11.
- Decimal-only money. No float drift introduction.
- Never commit unless asked.
- Atomic writes for any journal mutation.

These are baked into every task in the plan.
