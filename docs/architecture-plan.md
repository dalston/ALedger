# Architecture Implementation Plan

Companion to `docs/architecture-review.md`. Structured as a Conductor-ready
implementation plan: nine phases, each self-contained, ordered from low-risk
stabilization through structural refactor to new feature work.

Effort key: **S** ≤ ½ day · **M** 1–2 days · **L** 3–5 days · **XL** > 1 week.

AGENTS.md hard rules apply throughout:

- Never read `data/*.journal`, `rules/*.rules`, `hl_web_templates.py`,
  `hl_ai_tui.py`, `hl_calendar.py`, `hl_categories_ui.py`,
  `hl_classify_ui.py`, `hl_mcp_tools.py` whole. Filter or use line ranges.
- Never run the `agent` tool against any file > 500 lines.
- Run `cd /home/dalston/t/ledger && PYTHONPATH=lib python3 -m pytest tests/ -q`
  after every phase. All money is `Decimal`. Atomic writes only.
- Never commit unless the user explicitly asks.

---

## Phase 0 — Stabilize [M]

**Goal:** finish the open items in `implementation.md`, sweep the worst lint
hot spots, and stand up CI so later phases land on a green baseline.

**Deliverables**

- WS2 KeyboardInterrupt handlers in the 8 remaining modules
  (`hl_categories_ui.py`, `hl_classify_ui.py`, `hl_calendar.py`,
  `hl_ai_tui.py`, `hl_workflow.py`, `hl_import_tui.py`, `hl_list_ui.py`,
  `hl_tree_ui.py`). Pattern: catch at the top-level `run()`, print
  `\nAborted.` to stderr, return exit code 130.
- WS3 narrow-exception cleanup at the two remaining bare-`except:` /
  broad-`except Exception:` sites flagged by `ruff` (`BLE001`).
- WS4 calendar forecast toggle: surface the existing forecast loader as a
  bound key (`F`), wire `clearChartSelections()` into the view-switch
  handler.
- Lint pass: bring `hl_web_templates.py` warnings down to zero
  (`ruff check --fix` first; manual cleanup of remaining `E501` long
  lines and `F541` placeholder strings). Other modules already at zero or
  near-zero.
- CI: `.github/workflows/ci.yml` running pytest + ruff on push and PR
  against Python 3.11 and 3.12.

**Files to modify**

- `lib/hl/hl_categories_ui.py` (top-level run only)
- `lib/hl/hl_classify_ui.py` (top-level run only)
- `lib/hl/hl_calendar.py` (top-level run + forecast toggle handler)
- `lib/hl/hl_ai_tui.py` (top-level run only)
- `lib/hl/hl_workflow.py`
- `lib/hl/hl_import_tui.py`
- `lib/hl/hl_list_ui.py`
- `lib/hl/hl_tree_ui.py`
- `lib/hl/hl_web_templates.py` (lint only — view targeted ranges)

**Files to create**

- `.github/workflows/ci.yml`
- `tests/test_keyboard_interrupt.py` — assert each TUI entry point returns
  130 on simulated `KeyboardInterrupt`.

**Test plan:** existing suite must stay green; add the new interrupt tests;
`ruff check lib/ tests/` exits 0.

**Risks:** `hl_web_templates.py` lint cleanup must not change rendered HTML —
diff a sample page before/after.

---

## Phase 1 — Web Frontend Extraction [XL]

**Goal:** dissolve the 7,040-line `hl_web_templates.py` into a static SPA
served by `hl_web.py`. Python keeps only data injection and route
definitions; HTML/CSS/JS live as files testable by browser tooling.

**Deliverables**

- New `web/static/` tree: `index.html`, `css/`, `js/` (modules per
  view: `dashboard.js`, `transactions.js`, `budget.js`, `calendar.js`,
  `reconcile.js`, `rules.js`, `ai.js`, plus shared `api.js`, `chart.js`).
- `hl_web.py` switches to a thin Flask/FastAPI app that serves `web/static/`
  and exposes the existing `hl_web_api.py` JSON endpoints. Initial page
  load still receives a small `<script>` block of bootstrap config (theme,
  account list, currency).
- One Python "shim" module `lib/hl/hl_web_assets.py` that returns the
  static-root path and can render the bootstrap config block.
- Vendored or CDN-pinned dependencies (Chart.js, lit-html or vanilla
  template literals — no framework lock-in).
- `package.json` with `vitest` + `playwright` for JS unit + smoke tests.
- `tests/web/` Python integration tests confirming each route returns
  200 and the expected JSON shape.
- `hl_web_templates.py` reduced to deprecation shim (re-exports for any
  remaining imports) then deleted once tests are green.

**Files to create**

- `web/static/index.html`, `web/static/css/app.css`,
  `web/static/js/{api,chart,dashboard,transactions,budget,calendar,reconcile,rules,ai}.js`
- `lib/hl/hl_web_assets.py`
- `tests/web/test_routes_smoke.py`, `tests/web/test_static_assets.py`
- `package.json`, `vitest.config.js`, `tests/web-js/*.test.js`

**Files to modify**

- `lib/hl/hl_web.py` (route registration, replace template calls)
- `lib/hl/hl_web_api.py` (no schema change; only confirm JSON contract)
- `bin/hl` (no change expected)
- `docs/buildme/0X-web.md` (rewrite for new architecture)

**Test plan:** run pytest; run `npx vitest run`; manual smoke against each
view in a browser via `hl web`; visual diff dashboard before/after.

**Risk notes:** big surface change. Phase MUST land behind a feature flag
(`HL_WEB_LEGACY=1` falls back to the old templates) so it can be reverted
without code rollback. Keep both code paths until Phase 2 is complete.

---

## Phase 2 — Trust & Verify (`hl health`) [L]

**Goal:** one command answers "is the ledger okay?". Surfaces in TUI
startup banner, web top banner, and an optional daily desktop notification
(reusing Improvement 50 desktop-notify infra).

**Deliverables**

- `lib/hl/hl_health.py` exposing `run_health_checks() -> HealthReport`.
  Checks:
  - Staleness: days since last bank import per account.
  - Balance drift: `hledger bal assets:bank:*` vs latest CSV closing
    balance (when present in `import/` archive metadata).
  - Uncategorized count and trend (7/30 day).
  - Anomalies: per-category µ+3σ outliers (last 90 days), brand-new
    merchants in last 7 days.
  - Forecast vs actuals delta for current month.
  - Rule misses: % of imported transactions hitting `expenses:uncategorized`.
- `bin/hl health` subcommand → table or `-O json`.
- TUI banner: top-of-screen single line `[OK] | [WARN: 3] | [ERR: 1]`
  with key `H` opening the full report.
- Web banner: same shape, served by `/api/health`.
- Daily cron entry shipped via `hl health --notify` (reuses existing
  notify-send wrapper).

**Files to create**

- `lib/hl/hl_health.py`
- `lib/hl/hl_anomaly.py` (statistical detectors, kept testable)
- `tests/test_health.py`, `tests/test_anomaly.py`

**Files to modify**

- `bin/hl` (register subcommand)
- `lib/hl/hl_commands.py` (dispatcher)
- `lib/hl/hl_web_api.py` (`/api/health` route)
- `web/static/js/dashboard.js` (banner widget)
- `lib/hl/hl_workflow.py` (TUI banner integration)
- `docs/buildme/` (new `19-health.md`)

**Test plan:** unit tests with synthetic journals exercising each check;
integration test running `hl health` against `tests/fixtures/`.

**Risk notes:** anomaly detector must be silent until ≥ 30 days of data —
avoid false alarms during onboarding.

---

## Phase 3 — Reconciliation Memory [L]

**Goal:** reconciliation state survives across runs and informs the
calendar/transactions UI.

**Deliverables**

- Extend `hl_journal.tag_transaction()` to write `cleared:`, `pending:`,
  `disputed:` tags atomically.
- `hl_reconcile.py`: state machine driving `cleared:` lifecycle. New
  flow: `unimported → imported (pending:) → matched-to-CSV (cleared:YYYY-MM-DD)
  → reviewed`.
- Incremental drift report: only re-checks transactions with `pending:` or
  changed since last run; cached state in `data/.reconcile-state.json`
  (atomic write).
- Undo-safe `hl reconcile --apply` that records prior tag values and emits
  a one-line undo command.
- TUI + web reconcile views read tag state directly — no extra metadata
  store.

**Files to modify**

- `lib/hl/hl_journal.py` (tag accessor + setter contract)
- `lib/hl/hl_reconcile.py` (state machine, --apply, --undo)
- `lib/hl/hl_models.py` (`Posting.cleared_at`, `Transaction.status`)
- `lib/hl/hl_web_api.py` (expose status in transaction JSON)
- `web/static/js/reconcile.js`
- `tests/test_reconcile.py` (extend)
- `tests/test_journal_tags.py` (new)

**Files to create**

- `data/.reconcile-state.json` (gitignored — add to `.gitignore`)

**Test plan:** round-trip apply → undo → re-apply leaves journal byte-identical;
state file robust to crash mid-write (atomic).

**Risks:** writing into the journal text file in a way that changes hashes
breaks Phase 0 backup verification. Use a single tag-append routine,
fixture-tested.

---

## Phase 4 — Onboarding (`hl init`) [M]

**Goal:** a stranger with hledger installed can `hl init` and reach a
working dashboard in < 5 minutes.

**Deliverables**

- `lib/hl/hl_init.py` interactive wizard:
  1. Detect or prompt for ledger root, bank name, account number suffix.
  2. Copy `etc/import.yaml.example` → `etc/import.yaml`,
     `etc/ai.yaml.example` → `etc/ai.yaml` with placeholder fills.
  3. Scaffold `data/<year>.journal`, `budget/budget-<YYYY>-<MM>.journal`,
     `rules/<bank>-checking-x<suffix>.rules` from templates.
  4. Optional: ingest a sample CSV the user drops into `import/`,
     auto-generate starter rules via `hl rules-generate`.
  5. Run `hl health`; print next-step links.
- Idempotent: re-running detects existing files and offers patch-only mode.
- `--non-interactive --bank=X --account=Y` flags for scripting.
- Documentation: `docs/budget-system/getting-started.md` rewritten to a
  five-step quickstart pointing at `hl init`.

**Files to create**

- `lib/hl/hl_init.py`
- `lib/hl/templates/journal.tmpl`, `budget.tmpl`, `rules.tmpl`
- `tests/test_init.py` (uses `tmp_path`)

**Files to modify**

- `bin/hl` (`init` subcommand)
- `lib/hl/hl_commands.py`
- `docs/budget-system/getting-started.md`
- `README.md` (TL;DR install + `hl init`)

**Test plan:** `hl init --non-interactive --bank=test --account=0000 --root=$tmp`
produces a journal that parses cleanly and `hl health` returns OK.

**Risks:** must not overwrite existing user files. Always atomic + backup
suffix `.bak.<timestamp>`.

---

## Phase 5 — Plan & Savings Goals [L]

**Goal:** merge the budget + forecast mental models into one "Plan" view
and add sinking-fund/goal tracking.

**Deliverables**

- `lib/hl/hl_budget.py` extended with a `goals:` section parser:
  ```journal
  ; goals:
  ;   savings:emergency    $10000 by 2027-12-31
  ;   savings:vacation      $3500 by 2026-08-01
  ```
  Goals translate to virtual postings against an `assets:goals:*` tree
  on month-end.
- Unified `Plan` view (web + TUI):
  - Income (forecast + recurring)
  - Envelopes (budget categories)
  - Sinking funds (multi-month accumulators)
  - Savings goals (with progress bar, ETA)
  - Variance: actual vs plan
- `hl plan` subcommand, `-O json` for piping.
- Calendar overlays plan amounts on each day.

**Files to create**

- `lib/hl/hl_plan.py`
- `lib/hl/hl_goals.py`
- `tests/test_plan.py`, `tests/test_goals.py`
- `web/static/js/plan.js`

**Files to modify**

- `lib/hl/hl_budget.py` (goals parser)
- `lib/hl/hl_forecast.py` (export to plan)
- `lib/hl/hl_calendar.py` (plan overlay — touch only render path)
- `lib/hl/hl_web_api.py` (`/api/plan`)
- `bin/hl`, `lib/hl/hl_commands.py`
- `docs/budget-system/concepts.md`, `docs/budget-system/plan.md` (new)

**Test plan:** fixture budgets with goals; assert plan output matches
expected variance; UI snapshot tests for the progress bar.

**Risks:** the goals syntax must remain valid hledger comments so the
journal still parses without `hl`. Keep parser permissive.

---

## Phase 6 — Rule Lifecycle (`hl rules audit`) [M]

**Goal:** rules don't silently rot. Detect dead rules, conflicting rules,
duplicates, and rules whose category drifted.

**Deliverables**

- `lib/hl/hl_rules_audit.py`:
  - Hit-count per rule across the journal (last N months window).
  - Last-match date.
  - Conflict detection (two rules match same description, route different
    accounts).
  - Dead rules (zero hits in window).
  - Duplicate patterns.
  - Suggestions: "merge", "delete", "narrow".
- `bin/hl rules audit` table + `-O json`.
- TUI integration: `hl rules-edit` (existing) annotates each rule row
  with hit count + last-seen.
- Web: rules page columns extended.

**Files to create**

- `lib/hl/hl_rules_audit.py`
- `tests/test_rules_audit.py`

**Files to modify**

- `lib/hl/hl_rules_parser.py` (only if needed for line-number tracking)
- `lib/hl/hl_web_api.py` (`/api/rules` adds audit fields)
- `web/static/js/rules.js`
- `bin/hl`, `lib/hl/hl_commands.py`

**Test plan:** audit a fixture rules file with seeded conflicts/duplicates;
assert all are flagged.

**Risks:** tracking line numbers across edits is fragile — keep audit
read-only; never auto-edit rules.

---

## Phase 7 — Backup & Sync [M]

**Goal:** durable, optionally encrypted, optionally remote backups with a
post-commit hook.

**Deliverables**

- `lib/hl/hl_backup.py` extended:
  - `--remote rclone:dst` pushes to any rclone target.
  - `--encrypt` wraps the bundle through `age`
    (key path from `etc/ai.yaml` or env).
  - `--git` creates/updates a sibling git repo of journal + rules.
  - Retention: keep N daily, M weekly, K monthly (config in `etc/ai.yaml`).
- Post-commit hook script `etc/hooks/post-commit` that runs
  `hl backup --remote --quiet` if configured.
- `hl backup verify` re-hashes the latest archive and compares.

**Files to modify**

- `lib/hl/hl_backup.py`
- `etc/ai.yaml.example` (backup section)
- `docs/buildme/` (new `20-backup.md`)
- `tests/test_backup.py`

**Files to create**

- `etc/hooks/post-commit`

**Test plan:** dry-run round-trip with a fake rclone shim; encrypt+decrypt
round-trip; verify command spots a corrupted archive.

**Risks:** never log encryption keys; refuse to run if key file is
world-readable.

---

## Phase 8 — Quick Capture & Polish [L]

**Goal:** capture cash transactions on the phone, surface net worth, keep
AI cost bounded, and review MCP-suggested edits.

**Deliverables**

- `/quick-add` mobile-friendly route: amount, account dropdown, category
  picker (recent + favorites), notes; submit appends to current journal
  via `hl_journal.append_transaction`.
- Optional OCR endpoint `/quick-add/photo` (off by default; pluggable
  via `etc/ai.yaml`).
- Net-worth dashboard widget: assets − liabilities timeline (monthly,
  yearly toggle).
- AI cost ceiling: `hl_ai_engine.py` enforces per-day spend cap from
  `etc/ai.yaml`; `hl health` surfaces nearing-cap warnings.
- MCP review queue: write-tool dry-runs land in `data/.mcp-queue.json`;
  `hl mcp review` TUI lists pending and lets the user apply or reject.

**Files to create**

- `web/static/quick-add.html`, `web/static/js/quick-add.js`
- `lib/hl/hl_quick_add.py`
- `lib/hl/hl_networth.py`
- `lib/hl/hl_mcp_review.py`
- `tests/test_quick_add.py`, `test_networth.py`, `test_mcp_review.py`

**Files to modify**

- `lib/hl/hl_web_api.py` (`/api/quick-add`, `/api/networth`)
- `lib/hl/hl_ai_engine.py` (cost ceiling)
- `bin/hl`, `lib/hl/hl_commands.py`
- `web/static/js/dashboard.js` (net-worth widget)

**Test plan:** end-to-end submit a quick-add, verify journal append is
atomic and idempotent on duplicate submits; net-worth widget snapshot;
MCP review apply/reject round-trip.

**Risks:** mobile route must be auth-gated even on localhost (token in
config) — a rogue browser tab on the same Wi-Fi must not write to the
journal.

---

## Cross-Phase Tracking

| Open work | Lands in |
|---|---|
| WS2 KeyboardInterrupt (8 modules) | Phase 0 |
| WS3 narrow-exception cleanup | Phase 0 |
| WS4 calendar forecast toggle | Phase 0 |
| `hl_web_templates.py` lint sweep | Phase 0 (band-aid), Phase 1 (final delete) |
| Improvement 50 desktop-notify reuse | Phase 2 |
| `hl_journal.tag_transaction` lifecycle | Phase 3 |
| Onboarding cliff | Phase 4 |
| Dual budget/forecast model | Phase 5 |
| Rule rot detection | Phase 6 |
| Cloud-ready backup | Phase 7 |
| Mobile capture, net worth, AI cap, MCP review | Phase 8 |

---

## Conductor Notes

Each phase is a candidate Conductor task. Phases run **sequentially** —
each depends on the previous phase being green (tests + ruff). Within a
phase, subtasks marked with file lists touching disjoint paths are safe to
parallelize (Conductor will detect this from the **Files to modify** /
**Files to create** lists above).

Annotated parallel groups inside phases:

- Phase 0: KeyboardInterrupt edits across 8 modules → all parallel.
- Phase 1: per-view JS module extraction → parallel after `index.html`
  + `api.js` skeleton lands.
- Phase 2: `hl_health.py` and `hl_anomaly.py` → parallel.
- Phase 5: `hl_plan.py` and `hl_goals.py` → parallel after schema.
- Phase 8: `hl_quick_add.py`, `hl_networth.py`, `hl_mcp_review.py` →
  all parallel.

Stop-on-red: any failing test or non-zero ruff exit halts the plan and
requires human review before Conductor advances.
