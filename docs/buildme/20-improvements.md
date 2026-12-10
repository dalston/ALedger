# 20 — Project-Wide Improvements (Ten Features + Cleanup + Audit)

> **Status**: planning
> **Priority**: high
> **Depends on**: 19 (data entry — must be complete; this plan reuses
> `hl_entry`, `manual:true` tagging, and the Edit-Mode web panel)

This plan lands ten high-value improvements identified in the post-19
review, followed by a code-cleanup pass and a full system architecture
audit. Every feature ships feature-complete with full test coverage,
exception handling, atomic file writes, and continuity with existing TUI
and web ergonomics. **No regressions** — `cd /home/dalston/t/ledger &&
PYTHONPATH=lib python3 -m pytest tests/ -q` must end with at least
3,808 passed and zero new failures at every step.

The ten features in numeric order:

| # | Feature | Primary surface |
|---|---|---|
| 1 | Auto-reconcile on import (manual:true swap) | `hl import` pipeline |
| 2 | Recurring transaction templates | `hl entry --template`, TUI, web |
| 3 | Budget burn-down dashboard | Web UI + CLI report |
| 4 | Smart categorization (embeddings tier) | `hl_import_categorize` |
| 5 | Mobile-installable PWA | Web frontend |
| 6 | Receipt OCR ingestion | `hl receipt` (new subcommand) |
| 7 | Multi-account support | Config + TUIs + import config |
| 8 | Anomaly detection / spending alerts | `hl alerts` (new) |
| 9 | Tax-time export bundle | `hl tax-export` (new) |
| 10 | TUI test coverage harness | `tests/_tui_harness.py` |

Then Step 11 is code cleanup & backend simplification (no feature loss),
and Step 12 is a system architecture audit producing
`docs/buildme/21-architecture-audit.md`.

**Cross-cutting principles** every executor must honor without being told
again: reuse first (inventory existing modules before adding new code);
atomic writes (tempfile → fsync → rename) for any `data/*.journal`,
`etc/*.yaml`, `state/*.json`; dry-run default on every new write tool
(`--commit` or `confirmed=true` to mutate); Edit-Mode gate on every new
web mutation route (`X-HL-Edit-Mode: 1` + IP whitelist); `decimal.Decimal`
only for money (no `float`); specific exceptions only (bare `except:` is
forbidden); CSV-first bulk output; feature flags via
`etc/improvements.yaml` (no env-var toggles); keybinding/layout
continuity per `docs/keybindings.md`; backward compatibility (existing
journals/rules/configs continue to work unchanged; new behavior is
additive). The standard test command is
`cd /home/dalston/t/ledger && PYTHONPATH=lib python3 -m pytest tests/ -q`.

---

## Step 0.1 Foundation — feature-flag config
<!-- depends: none -->

Create the feature-flag config infrastructure for the ten new features.
Add `etc/improvements.yaml` (real, default: every feature `enabled: false`)
and `etc/improvements.yaml.example` (documented). Extend
`lib/hl/hl_config.py` with `load_improvements_config()` returning a typed
dataclass; precedence CLI > env > project > user > defaults; unknown keys
warn to stderr with full path; malformed YAML fails loud (exit 1).

* **Files to create:** `etc/improvements.yaml`, `etc/improvements.yaml.example`, `tests/test_improvements_config.py`
* **Files to modify:** `lib/hl/hl_config.py`
* **Deliverable:** Config blocks for `auto_reconcile`, `templates`,
  `burndown`, `embeddings`, `pwa`, `ocr`, `multi_account`, `alerts`,
  `tax_export`, `tui_test_harness`, each with `enabled: bool` plus
  feature-specific tunables. Loader returns
  `ImprovementsConfig(auto_reconcile=AutoReconcileCfg(...), ...)`.
* **Acceptance:** `pytest tests/test_improvements_config.py -q` passes;
  full sweep `pytest tests/ -q` ≥ 3,808 passed.

## Step 0.2 Foundation — atomic-write + state helpers
<!-- depends: step-0.1 -->

Create shared utility modules used by every later step: `hl_atomic` for
tempfile+fsync+rename writes (text, yaml, json) and `hl_state` for typed
ring-buffer access to `state/*.json` files. Migrate `hl_entry.py`'s
inline tempfile logic to call `hl_atomic.atomic_write_text` (zero
behavior change).

* **Files to create:** `lib/hl/hl_atomic.py`, `lib/hl/hl_state.py`,
  `tests/test_atomic.py`, `tests/test_state.py`
* **Files to modify:** `lib/hl/hl_entry.py` (only the existing tempfile
  block — no logic changes)
* **Deliverable:** `atomic_write_text(path, content)`,
  `atomic_write_yaml(path, obj)`, `atomic_write_json(path, obj)` all
  performing tempfile→fsync→rename. `hl_state.RingBuffer(path, maxlen)`
  with `append`, `read`, `contains`. Both tested.
* **Acceptance:** `pytest tests/test_atomic.py tests/test_state.py
  tests/test_entry.py -q` passes; full sweep ≥ 3,808 passed.

## Step 0.3 Foundation — checkpoint test sweep
<!-- depends: step-0.2 -->

Run the full pytest sweep and record the new baseline transaction count.
Append a one-line entry to `docs/buildme/20-baseline.md` recording date,
git rev, passed/skipped totals.

* **Files to create:** `docs/buildme/20-baseline.md` (append-only log)
* **Files to modify:** none
* **Deliverable:** Baseline log entry with current counts.
* **Acceptance:** `pytest tests/ -q` shows ≥ 3,808 passed; baseline file
  contains a new dated line.

---

## Step 1.1 Auto-reconcile — policy module
<!-- depends: step-0.2 -->

Create `lib/hl/hl_reconcile_manual.py` exposing
`reconcile_manual_overlap(journal_txn, csv_row, policy) -> ReconcileAction`
with policies `replace`, `keep`, `prompt`. Match window: ±3 days date,
±$0.01 amount, description fuzzy match (rapidfuzz token-set ratio ≥ 80).
Preserve the manual entry's `note:` tag by appending it to the imported
transaction's comment (`; note:VALUE imported-from-manual`). Extend
`hl_overlap.py` with a public `find_manual_overlaps(journal, csv_rows)`.

* **Files to create:** `lib/hl/hl_reconcile_manual.py`
* **Files to modify:** `lib/hl/hl_overlap.py`
* **Deliverable:** Policy module + overlap detection covering exact,
  fuzzy, outside-window cases. `ReconcileAction` enum +
  `ReconcileResult` dataclass.
* **Acceptance:** `pytest tests/test_reconcile_manual.py -q` passes
  (existing tests from feature 19 still green).

## Step 1.2 Auto-reconcile — pipeline integration
<!-- depends: step-1.1 -->

Wire the reconciler into the import pipeline. When
`improvements.yaml.auto_reconcile.enabled: true`, import replaces the
manual journal txn with the CSV row (preserving `note:`), emitting an
audit line per swap to `logs/auto_reconcile.log`. `--dry-run` shows a
side-by-side preview before committing.

* **Files to create:** none
* **Files to modify:** `lib/hl/hl_preprocess.py`,
  `lib/hl/hl_import_pipeline.py`, `lib/hl/hl_import.py`
* **Deliverable:** Pipeline applies swap when enabled; dry-run preview
  formatted; audit log appended via `hl_atomic`.
* **Acceptance:** `pytest tests/test_reconcile_pipeline.py
  tests/test_import.py -q` passes; manual smoke `hl import --dry-run`
  prints preview.

## Step 1.3 Auto-reconcile — review-screen integration
<!-- depends: step-1.2 -->

Update the import review TUI to show `[SWAPPED]` (replacing `[MANUAL]`)
for rows the pipeline merged. Add key `o` to toggle between "show
original manual" and "show incoming CSV" for a swapped row.

* **Files to create:** none
* **Files to modify:** `lib/hl/hl_import_review.py`
* **Deliverable:** Badge change, toggle key, screen labels updated.
* **Acceptance:** `pytest tests/test_import_review.py -q` passes.

## Step 1.4 Auto-reconcile — tests
<!-- depends: step-1.3 -->
<!-- parallel -->

Author full test coverage of the auto-reconcile feature.

* **Files to create:** `tests/test_reconcile_manual_swap.py`,
  `tests/test_reconcile_pipeline.py`
* **Files to modify:** none
* **Deliverable:** Cases for exact-match swap, fuzzy-match swap,
  outside-window keep, prompt-mode user-replace, prompt-mode user-skip,
  idempotence (running pipeline twice never double-swaps),
  note-preservation.
* **Acceptance:** `pytest tests/test_reconcile_manual_swap.py
  tests/test_reconcile_pipeline.py -q` passes.

---

## Step 2.1 Templates — template store
<!-- depends: step-0.2 -->

Create `lib/hl/hl_templates.py` with a `Template` dataclass (`name`,
`description`, `amount`, `expense_account`, `asset_account`, `note`,
`tags`, `default_day_of_month: int | None`) and CRUD functions `load`,
`save`, `add_from_draft`, `delete`, `list`. Persisted at
`etc/templates.yaml` via `hl_atomic.atomic_write_yaml`.

* **Files to create:** `lib/hl/hl_templates.py`,
  `etc/templates.yaml.example`
* **Files to modify:** none
* **Deliverable:** Round-trippable YAML store with full CRUD.
* **Acceptance:** `pytest tests/test_templates.py -q` passes.

## Step 2.2 Templates — CLI surface
<!-- depends: step-2.1 -->

Add CLI subcommands: `hl entry --template <name>` (apply, open overlay
pre-filled), `hl entry --save-template <name>` (save just-committed
entry), `hl templates list|show|delete <name>`,
`hl templates apply <name> --commit` (cron-friendly: silent on success,
non-zero on validation failure with stderr message).

* **Files to create:** `lib/hl/hl_entry_template_cli.py`
* **Files to modify:** `bin/hl`, `lib/hl/hl_commands.py`
* **Deliverable:** All subcommands wired through `hl_commands` dispatch;
  `--help` text documented.
* **Acceptance:** `pytest tests/test_templates_cli.py
  tests/test_templates_cron.py -q` passes; `hl templates list` exits 0
  on an empty store.

## Step 2.3 Templates — TUI integration
<!-- depends: step-2.2 -->

Add key `t` inside the entry overlay to open a template picker (curses
list); selection populates the form. Add key `T` (capital) in calendar
and categories TUIs to open the picker immediately without typing `a`
first.

* **Files to create:** none
* **Files to modify:** `lib/hl/hl_entry_tui.py`, `lib/hl/hl_calendar.py`,
  `lib/hl/hl_categories_ui.py`, `lib/hl/hl_classify_ui.py`
* **Deliverable:** Pickers open, populate, save; new bindings documented
  in `docs/keybindings.md`.
* **Acceptance:** `pytest tests/test_entry_tui.py
  tests/test_calendar.py tests/test_categories_ui.py -q` passes.

## Step 2.4 Templates — web integration
<!-- depends: step-2.2 -->

Add web routes `GET /api/templates`, `POST /api/templates`,
`DELETE /api/templates/{name}`, `POST /api/templates/{name}/apply`.
Entry panel grows a "Templates" dropdown above the Description field;
selecting one fills the panel. A "Save as template" button appears after
a successful commit toast.

* **Files to create:** none
* **Files to modify:** `lib/hl/hl_web_api.py`, `lib/hl/hl_web.py`,
  `lib/hl/hl_web_templates.py`
* **Deliverable:** All four routes implemented behind Edit-Mode header;
  panel UI rendered; tests cover empty/full template stores.
* **Acceptance:** `pytest tests/test_templates_web.py
  tests/test_entry_web.py -q` passes.

## Step 2.5 Templates — tests
<!-- depends: step-2.4 -->
<!-- parallel -->

Author the comprehensive test suite for templates.

* **Files to create:** `tests/test_templates.py`,
  `tests/test_templates_web.py`, `tests/test_templates_cron.py`,
  `tests/test_templates_cli.py`
* **Files to modify:** none
* **Deliverable:** Cases for round-trip CRUD, atomic save, malformed
  YAML rejection, unattended commit produces a real journal entry,
  picker selection populates EntryDraft correctly, default
  day-of-month applied when `--day-of-month auto`.
* **Acceptance:** `pytest tests/test_templates*.py -q` passes; full
  sweep stable.

---

## Step 3.1 Burn-down — compute module
<!-- depends: step-0.2 -->

Create `lib/hl/hl_burndown.py` that reads
`hledger bal --budget -M -O csv` for the current month and produces, per
category, `{spent, budget, days_elapsed, days_in_month, pace,
projected_eom, overshoot}` (Decimal throughout). `pace = spent / (budget
* days_elapsed/days_in_month)`. `projected_eom = spent *
days_in_month/days_elapsed`. Handles `$0` budget without
division-by-zero.

* **Files to create:** `lib/hl/hl_burndown.py`
* **Files to modify:** none
* **Deliverable:** Pure compute module (no I/O beyond invoking
  `hledger`); typed dataclass per category.
* **Acceptance:** `pytest tests/test_burndown.py -q` passes.

## Step 3.2 Burn-down — CLI report
<!-- depends: step-3.1 -->

Add `hl report burndown` outputting a colored table on TTY or CSV when
piped. Flags: `--month YYYY-MM`, `--category <prefix>`,
`--threshold <pct>` (only show categories pacing above this).

* **Files to create:** none
* **Files to modify:** `lib/hl/hl_report.py`, `bin/hl`,
  `lib/hl/hl_commands.py`
* **Deliverable:** `hl report burndown` returns a deterministic table on
  the test fixture journal.
* **Acceptance:** `pytest tests/test_burndown_cli.py -q` passes.

## Step 3.3 Burn-down — web dashboard
<!-- depends: step-3.1 -->

Add web route `GET /api/burndown?month=YYYY-MM`. Add a new "Burn-down"
tab in the existing nav rendering an SVG bullet-graph per category
(actual bar over budget bar with a target line at today's proportional
position; theme tokens from `hl_themes`). Color: green pace<0.9, yellow
0.9–1.1, red >1.1.

* **Files to create:** none
* **Files to modify:** `lib/hl/hl_web_api.py`,
  `lib/hl/hl_web_templates.py`
* **Deliverable:** Tab renders for fixture journal; SVG element count
  asserted in tests.
* **Acceptance:** `pytest tests/test_burndown_web.py -q` passes.

## Step 3.4 Burn-down — tests
<!-- depends: step-3.3 -->
<!-- parallel -->

* **Files to create:** `tests/test_burndown.py`,
  `tests/test_burndown_web.py`, `tests/test_burndown_cli.py`
* **Files to modify:** none
* **Deliverable:** Cases for empty journal, partial month, full month,
  leap-year February, `$0` budget, CSV pipe output, HTML rendering smoke
  (count tab + 10 SVG `<rect>` elements).
* **Acceptance:** `pytest tests/test_burndown*.py -q` passes.

---

## Step 4.1 Embeddings — cache
<!-- depends: step-0.2 -->

Create `lib/hl/hl_embed.py` that lazy-imports `sentence-transformers`
(declared in `pyproject.toml [project.optional-dependencies] embeddings`)
and degrades to a no-op + stderr warning if absent. Builds embeddings of
all historical descriptions on first use; caches to
`state/embed_cache.npz` keyed by journal mtime.

* **Files to create:** `lib/hl/hl_embed.py`
* **Files to modify:** `pyproject.toml` (add `embeddings` extra)
* **Deliverable:** `embed(text) -> np.ndarray | None`,
  `nearest(text, k)`, mtime-keyed cache, graceful fallback.
* **Acceptance:** `pytest tests/test_embed.py -q` passes (uses a 6-vector
  toy embedding stub — no real model load).

## Step 4.2 Embeddings — categorizer integration
<!-- depends: step-4.1 -->

Extend the categorizer cascade to: HIGH regex → MEDIUM regex → LOW regex
→ **embeddings** → `expenses:uncategorized`. Embedding match returns the
most-frequent account among the top-5 nearest neighbours
(cosine ≥ 0.65); confidence = mean similarity. Add `--promote` flag to
`hl rgen` to optionally promote embedding-tier hits with confidence
≥ 0.85 to a LOW-tier regex rule.

* **Files to create:** none
* **Files to modify:** `lib/hl/hl_import_categorize.py`,
  `lib/hl/hl_prompt_categorizer.py`, `lib/hl/hl_rules_gen.py`
* **Deliverable:** Cascade order honored; `--promote` writes new rules
  via `hl_atomic`; off-by-default everywhere.
* **Acceptance:** `pytest tests/test_embed_cascade.py
  tests/test_categorize.py -q` passes.

## Step 4.3 Embeddings — recategorize plumbing
<!-- depends: step-4.2 -->

Add `--use-embeddings` flag (default off) to `hl recategorize` so
rebuilds remain deterministic.

* **Files to create:** none
* **Files to modify:** `lib/hl/hl_recategorize.py`
* **Deliverable:** Flag wired through; default off; tests cover both
  modes.
* **Acceptance:** `pytest tests/test_recategorize.py -q` passes.

## Step 4.4 Embeddings — tests
<!-- depends: step-4.3 -->
<!-- parallel -->

* **Files to create:** `tests/test_embed.py`,
  `tests/test_embed_cascade.py`
* **Files to modify:** none
* **Deliverable:** Hermetic 6-vector toy embedding stub; cases for cache
  rebuild on mtime change, cosine threshold, graceful fallback when dep
  missing, cascade order honored.
* **Acceptance:** `pytest tests/test_embed*.py -q` passes.

---

## Step 5.1 PWA — manifest + icons
<!-- depends: step-0.2 -->

Create the PWA manifest and icons. App name "HL Ledger", theme color from
`hl_themes` default, `display: standalone`, `start_url: /`, `scope: /`.

* **Files to create:** `lib/hl/static/manifest.webmanifest`,
  `lib/hl/static/icons/icon-192.png`,
  `lib/hl/static/icons/icon-512.png`,
  `lib/hl/static/icons/icon-maskable.png`
* **Files to modify:** none
* **Deliverable:** Valid manifest JSON with required keys; PNG icons at
  declared sizes.
* **Acceptance:** `pytest tests/test_pwa.py -q -k manifest` passes.

## Step 5.2 PWA — service worker
<!-- depends: step-5.1 -->

Create `lib/hl/static/sw.js` implementing network-first for `/api/*`,
cache-first for `/static/*`, and a background-sync queue for
`/api/entry` when offline. Entries staged in IndexedDB and replayed on
reconnect using the existing Edit-Mode header. If Edit Mode is off on
reconnect, queued entries surface as a banner with [Replay]/[Discard].

* **Files to create:** `lib/hl/static/sw.js`
* **Files to modify:** none
* **Deliverable:** SW registers, caches static assets, queues offline
  entries, replays on reconnect, surfaces banner.
* **Acceptance:** `pytest tests/test_pwa.py -q -k sw` passes.

## Step 5.3 PWA — server wiring
<!-- depends: step-5.2 -->

Serve `/manifest.webmanifest` and `/sw.js` with correct MIME types.
Inject `<link rel="manifest">` and SW registration script in the index
template. Add `Cache-Control: no-cache` to API responses.

* **Files to create:** none
* **Files to modify:** `lib/hl/hl_web.py`,
  `lib/hl/hl_web_templates.py`
* **Deliverable:** Index HTML registers SW exactly once; manifest served
  at `/manifest.webmanifest` with `application/manifest+json`.
* **Acceptance:** `pytest tests/test_pwa.py -q -k server` passes.

## Step 5.4 PWA — offline conflict resolution
<!-- depends: step-5.3 -->

`/api/entry` accepts an optional `client_uuid` header; the server records
committed UUIDs in `state/entry_uuids.json` (ring of last 500 via
`hl_state.RingBuffer`). Replay attempts with a known UUID are no-ops
returning the original `transaction` payload.

* **Files to create:** none
* **Files to modify:** `lib/hl/hl_web_api.py`
* **Deliverable:** Idempotent commit by `client_uuid`; ring buffer at
  `state/entry_uuids.json`.
* **Acceptance:** `pytest tests/test_pwa.py -q -k uuid` passes.

## Step 5.5 PWA — tests
<!-- depends: step-5.4 -->
<!-- parallel -->

* **Files to create:** `tests/test_pwa.py`
* **Files to modify:** none
* **Deliverable:** Cases for manifest valid JSON + required fields; SW
  served with `Content-Type: application/javascript`; `client_uuid`
  idempotence; index HTML registers SW exactly once.
* **Acceptance:** `pytest tests/test_pwa.py -q` passes.

---

## Step 6.1 Receipt OCR — OCR module
<!-- depends: step-0.2 -->

Create `lib/hl/hl_receipt.py` and `lib/hl/hl_receipt_parse.py` with
heuristic (no-LLM) parsing. Optional deps `pytesseract`, `Pillow` declared
in `pyproject.toml [project.optional-dependencies] ocr`.

* **Files to create:** `lib/hl/hl_receipt.py`,
  `lib/hl/hl_receipt_parse.py`
* **Files to modify:** `pyproject.toml` (add `ocr` extra)
* **Deliverable:** `extract_text(image_path) -> str`,
  `parse_receipt(text) -> ReceiptCandidate(merchant, date, amount,
  line_items, confidences)`. Anchored regex on `TOTAL`, `$nn.nn`,
  ISO/US dates.
* **Acceptance:** `pytest tests/test_receipt_parse.py -q` passes.

## Step 6.2 Receipt OCR — CLI subcommand
<!-- depends: step-6.1 -->

Add `hl receipt <path>` (runs OCR, opens entry overlay pre-filled, user
confirms; on commit copies image to
`data/receipts/<YEAR>/<YYYY-MM-DD>-<merchant>.jpg` and appends
`receipt:<filename>` to the transaction tags) and `hl receipt --batch
<dir>` (per-receipt confirm/skip prompt).

* **Files to create:** `lib/hl/hl_receipt_cli.py`
* **Files to modify:** `bin/hl`, `lib/hl/hl_commands.py`
* **Deliverable:** Single + batch modes; image copy is atomic; tag
  persisted on transaction.
* **Acceptance:** `pytest tests/test_receipt_cli.py -q` passes.

## Step 6.3 Receipt OCR — web upload
<!-- depends: step-6.2 -->

Add route `POST /api/receipt` (multipart): saves image, returns
`ReceiptCandidate` JSON, opens the entry panel pre-filled. Entry panel
grows a drag-drop area visible only when feature enabled.

* **Files to create:** none
* **Files to modify:** `lib/hl/hl_web_api.py`, `lib/hl/hl_web.py`,
  `lib/hl/hl_web_templates.py`
* **Deliverable:** Route + panel UI; Edit-Mode gated; max upload size
  enforced.
* **Acceptance:** `pytest tests/test_receipt_web.py -q` passes.

## Step 6.4 Receipt OCR — tests
<!-- depends: step-6.3 -->
<!-- parallel -->

* **Files to create:** `tests/test_receipt_parse.py`,
  `tests/test_receipt_cli.py`, `tests/test_receipt_web.py`,
  `tests/fixtures/receipts/walmart_clean.txt`,
  `tests/fixtures/receipts/grocery_blurry.txt`
* **Files to modify:** none
* **Deliverable:** Pre-extracted text fixtures so CI runs hermetically;
  `extract_text` boundary mocked.
* **Acceptance:** `pytest tests/test_receipt*.py -q` passes.

---

## Step 7.1 Multi-account — account registry
<!-- depends: step-0.2 -->

Create `lib/hl/hl_accounts.py` exposing
`Account(name, journal_path_account, rules_file, csv_glob, kind:
checking|savings|credit|cash, primary: bool)` plus a registry loader.
The loader merges the existing single-account `import.yaml` shape into a
one-element registry for backward compat (no migration required).

* **Files to create:** `lib/hl/hl_accounts.py`
* **Files to modify:** `etc/import.yaml.example`,
  `lib/hl/hl_config.py`
* **Deliverable:** `load_accounts() -> AccountRegistry`,
  `registry.primary()`, `registry.by_name(...)`,
  `registry.by_csv_filename(...)`.
* **Acceptance:** `pytest tests/test_accounts.py -q` passes.

## Step 7.2 Multi-account — generalize hardcodes
<!-- depends: step-7.1 -->

Replace every literal `"assets:bank:prosperity:YMaximum-x0697"` with
`accounts.primary().journal_account` or per-call selection. Entry
overlay's "From account" field becomes a dropdown across registered
accounts.

* **Files to create:** none
* **Files to modify:** `lib/hl/hl_entry.py`, `lib/hl/hl_import.py`,
  `lib/hl/hl_import_pipeline.py`, `lib/hl/hl_reconcile.py`,
  `lib/hl/hl_calendar.py`, `lib/hl/hl_categories_ui.py`,
  `lib/hl/hl_classify_ui.py`, `lib/hl/hl_web_api.py`
* **Deliverable:** `grep -rn 'YMaximum-x0697' lib/` returns no hits in
  source (only fixtures/journals).
* **Acceptance:** `pytest tests/ -q` (full sweep) passes; manual
  `hl entry` opens with dropdown.

## Step 7.3 Multi-account — per-account import dispatcher
<!-- depends: step-7.1 -->

`hl import` with no arg auto-detects the bank from each registered
account's CSV filename pattern; explicit `--account <name>` overrides.
`hl latest` lists per-account most-recent CSVs.

* **Files to create:** none
* **Files to modify:** `lib/hl/hl_import.py`, `lib/hl/hl_latest.py`
* **Deliverable:** Dispatcher resolves account by filename glob;
  ambiguous CSV produces an error with hint listing matching accounts.
* **Acceptance:** `pytest tests/test_accounts_dispatch.py -q` passes.

## Step 7.4 Multi-account — tests
<!-- depends: step-7.3 -->
<!-- parallel -->

* **Files to create:** `tests/test_accounts.py`,
  `tests/test_accounts_dispatch.py`
* **Files to modify:** none
* **Deliverable:** Cases for legacy single-account config still loads,
  dual-account registry, dispatch by filename, dispatch by `--account`,
  ambiguous CSV → error with hint.
* **Acceptance:** `pytest tests/test_accounts*.py -q` passes.

---

## Step 8.1 Anomaly detection — compute module
<!-- depends: step-0.2 -->

Create `lib/hl/hl_anomaly.py` reading `hledger register -O csv` for the
last 90 days. Per category: trailing 90-day median + MAD; anomaly =
last-7-day spend > median + 3·MAD (configurable z-threshold). Reuses
`hl_forecast.regularity_score()` to suppress noise on irregular
categories.

* **Files to create:** `lib/hl/hl_anomaly.py`
* **Files to modify:** none
* **Deliverable:** Pure compute; typed `Anomaly(category, severity,
  z_score, last7, median, mad)` list.
* **Acceptance:** `pytest tests/test_anomaly.py -q` passes.

## Step 8.2 Anomaly detection — CLI surface
<!-- depends: step-8.1 -->

Add `hl alerts` (TTY: colored, piped: CSV) and `hl alerts --json` for
cron. Exit codes: 0 = no anomalies, 1 = anomalies present, 2 = error.
Config `improvements.yaml.alerts.notify`: `none|stderr|file|email`. If
`email`, requires `etc/email.yaml` (created on demand;
smtp_host/port/from/to/auth_token).

* **Files to create:** `lib/hl/hl_alerts_cli.py`
* **Files to modify:** `bin/hl`, `lib/hl/hl_commands.py`
* **Deliverable:** All notify modes; secret loading via env-substitution
  in `etc/email.yaml`.
* **Acceptance:** `pytest tests/test_alerts_cli.py -q` passes.

## Step 8.3 Anomaly detection — web banner
<!-- depends: step-8.1 -->

Add `GET /api/alerts` returning the active list. Top-of-page collapsible
banner shows count + first 3; click expands full list. Snooze (24h)
writes to `state/alert_snooze.json` via `hl_state.RingBuffer`.

* **Files to create:** none
* **Files to modify:** `lib/hl/hl_web_api.py`,
  `lib/hl/hl_web_templates.py`
* **Deliverable:** Route + banner; snooze persists across page reloads.
* **Acceptance:** `pytest tests/test_alerts_web.py -q` passes.

## Step 8.4 Anomaly detection — tests
<!-- depends: step-8.3 -->
<!-- parallel -->

* **Files to create:** `tests/test_anomaly.py`,
  `tests/test_alerts_cli.py`, `tests/test_alerts_web.py`
* **Files to modify:** none
* **Deliverable:** Cases for synthetic spike triggers alert, irregular
  category suppressed, snooze works, exit codes correct, JSON shape
  stable.
* **Acceptance:** `pytest tests/test_anomaly.py tests/test_alerts*.py -q`
  passes.

---

## Step 9.1 Tax export — compute module
<!-- depends: step-0.2 -->

Create `lib/hl/hl_tax_export.py` taking a year and returning a typed
`TaxBundle` with: Schedule A charity (sum of `expenses:giving:*`,
itemized by payee), medical (sum of `expenses:health:*`, itemized),
interest income (`income:interest`), 1099 candidates (any payee paid
≥ $600 in `expenses:contractor:*` or `expenses:legal`; configurable
list).

* **Files to create:** `lib/hl/hl_tax_export.py`
* **Files to modify:** none
* **Deliverable:** Typed dataclass output; payee dedup; threshold
  honored.
* **Acceptance:** `pytest tests/test_tax_export.py -q -k compute`
  passes.

## Step 9.2 Tax export — renderers
<!-- depends: step-9.1 -->

Create `lib/hl/hl_tax_render.py` outputting per-section CSV files plus a
single PDF cover page using `reportlab` (optional dep declared in
`[project.optional-dependencies] pdf`); falls back to plain-text summary
if `reportlab` absent. Output dir: `reports/tax/<YEAR>/`.

* **Files to create:** `lib/hl/hl_tax_render.py`
* **Files to modify:** `pyproject.toml` (add `pdf` extra)
* **Deliverable:** All renderers atomic-write their outputs; missing
  `reportlab` falls back gracefully.
* **Acceptance:** `pytest tests/test_tax_export.py -q -k render` passes.

## Step 9.3 Tax export — CLI subcommand
<!-- depends: step-9.2 -->

Add `hl tax-export <year> [--include-receipts] [--out <dir>]`.
`--include-receipts` copies receipt images referenced by `receipt:` tags
into the bundle.

* **Files to create:** `lib/hl/hl_tax_export_cli.py`
* **Files to modify:** `bin/hl`, `lib/hl/hl_commands.py`
* **Deliverable:** Subcommand wired; dry-run prints intended file list.
* **Acceptance:** `pytest tests/test_tax_export.py -q -k cli` passes.

## Step 9.4 Tax export — tests
<!-- depends: step-9.3 -->
<!-- parallel -->

* **Files to create:** `tests/test_tax_export.py`
* **Files to modify:** none
* **Deliverable:** Known-input fixture journal → expected CSV; payee
  dedup; $600 threshold; missing reportlab graceful fallback;
  receipt-bundling roundtrip.
* **Acceptance:** `pytest tests/test_tax_export.py -q` passes.

---

## Step 10.1 TUI harness — curses pty harness
<!-- depends: step-0.2 -->

Create `tests/_tui_harness.py` exposing `run_tui(target_callable,
keystrokes: list[bytes], rows=40, cols=120) -> (screen_text,
final_state)`. Uses `pty.openpty` + a real curses run loop in a worker
thread, driven by feeding keystrokes with deterministic timing.

* **Files to create:** `tests/_tui_harness.py`
* **Files to modify:** none
* **Deliverable:** Reusable harness usable from any pytest module;
  auto-skip when no real PTY available.
* **Acceptance:** `pytest tests/test_tui_harness.py -q` passes.

## Step 10.2 TUI harness — smoke tests for each large TUI
<!-- depends: step-10.1 -->

* **Files to create:** `tests/test_calendar_smoke.py`,
  `tests/test_categories_ui_smoke.py`,
  `tests/test_classify_ui_smoke.py`,
  `tests/test_calendar_entry.py`,
  `tests/test_categories_entry.py`
* **Files to modify:** none
* **Deliverable:** Each test boots its TUI on a fixture journal, sends a
  scripted keystroke sequence, asserts the resulting screen contains
  expected substrings and the journal has the expected mutation.
* **Acceptance:** `pytest -m tui -q` passes; default `pytest tests/ -q`
  still passes (skips `tui` mark when PTY absent).

## Step 10.3 TUI harness — CI marker
<!-- depends: step-10.1 -->

Register `pytest -m tui` mark in `pyproject.toml`. Default suite runs
without the harness; environments without a real PTY skip
automatically.

* **Files to create:** none
* **Files to modify:** `pyproject.toml`
* **Deliverable:** Marker registered; `pytest --markers` lists `tui`.
* **Acceptance:** `pytest --markers | grep -q '^@pytest.mark.tui'`
  succeeds.

## Step 10.4 TUI harness — tests-of-the-tests
<!-- depends: step-10.3 -->
<!-- parallel -->

* **Files to create:** `tests/test_tui_harness.py`
* **Files to modify:** none
* **Deliverable:** Boot a 5-line dummy curses program, send a keystroke,
  assert the captured screen matches.
* **Acceptance:** `pytest tests/test_tui_harness.py -q` passes.

---

## Step 11.1 Cleanup — inventory
<!-- depends: step-1.4, step-2.5, step-3.4, step-4.4, step-5.5, step-6.4, step-7.4, step-8.4, step-9.4, step-10.4 -->

Run `vulture lib/ --min-confidence 70` (optional dep declared in
`[project.optional-dependencies] dev`) and produce a triaged table at
`docs/cleanup-inventory.md` with columns
`path:line | symbol | confidence | decision (remove|keep|refactor)`.
Re-grep every `from hl.X import Y` to verify removed symbols.

* **Files to create:** `docs/cleanup-inventory.md`
* **Files to modify:** `pyproject.toml` (add `vulture` to `dev` extra)
* **Deliverable:** Triaged inventory ready to drive 11.2/11.3/11.4.
* **Acceptance:** `pytest tests/ -q` still passes; inventory file
  exists with ≥ 1 row.

## Step 11.2 Cleanup — dead-code removal
<!-- depends: step-11.1 -->

Remove only items decided `remove` in 11.1: unused imports flagged by
pyflakes, functions with zero callers across `lib/`, `bin/`, `tests/`,
dataclass fields never read after assignment. Forbidden: removing public
APIs (`hl <subcommand>`), MCP tools, config keys.

* **Files to create:** none
* **Files to modify:** as identified by 11.1
* **Deliverable:** Cleanup applied; `pytest --collect-only -q` count
  unchanged from pre-11.2 baseline (test count is identical).
* **Acceptance:** `pytest tests/ -q` passes with the same numerical
  totals as the 11.1 baseline.

## Step 11.3 Cleanup — de-duplication
<!-- depends: step-11.1 -->

Centralize repeated patterns into shared helpers: atomic-write loops
through `hl_atomic`, description fuzzy-match into a new `hl_match.py`
(used by overlap, reconcile, embeddings, anomaly), and
confidence-threshold rendering helpers into `hl_format.py` (TUI badges +
web ribbon share one helper).

* **Files to create:** `lib/hl/hl_match.py`, `lib/hl/hl_format.py`
* **Files to modify:** `lib/hl/hl_overlap.py`,
  `lib/hl/hl_reconcile_manual.py`, `lib/hl/hl_embed.py`,
  `lib/hl/hl_anomaly.py`, `lib/hl/hl_import_review.py`,
  `lib/hl/hl_web_templates.py`
* **Deliverable:** Duplicate inline code replaced with the new helper
  imports; behavior unchanged.
* **Acceptance:** `pytest tests/ -q` passes; `grep -rn 'rapidfuzz' lib/`
  shows imports only in `hl_match.py`.

## Step 11.4 Cleanup — module simplification
<!-- depends: step-11.1 -->

Mechanical refactors only on the 6 large files flagged in `AGENTS.md`
(`hl_web_templates.py`, `hl_ai_tui.py`, `hl_calendar.py`,
`hl_categories_ui.py`, `hl_classify_ui.py`, `hl_mcp_tools.py`): extract
method, inline dead branches, replace nested ifs with early-returns. No
behavior change. Each file must shrink by ≥ 5%. Snapshot
`pytest --collect-only -q` count before and after — must be identical.

* **Files to create:** none
* **Files to modify:** the 6 files above
* **Deliverable:** Each file ≥ 5% shorter; collect count unchanged.
* **Acceptance:** `pytest tests/ -q` passes; `wc -l` per file shows
  reduction; test collection count identical.

## Step 11.5 Cleanup — final test sweep
<!-- depends: step-11.2, step-11.3, step-11.4 -->

Run the full pytest sweep; record new totals in
`docs/buildme/20-baseline.md`.

* **Files to create:** none
* **Files to modify:** `docs/buildme/20-baseline.md`
* **Deliverable:** Updated baseline log entry.
* **Acceptance:** `pytest tests/ -q` passes with the same count as
  Step 10's baseline + new tests.

---

## Step 12.1 Audit — disciplines pass
<!-- depends: step-11.5 -->

Walk the 14 disciplines from `~/.config/crush/AGENTS.md § Systems
Architecture` against current state and produce
`docs/architecture-audit-2026.md`. Disciplines: Init/Install,
Integration, Security, Logging/Observability, Fault Tolerance,
Recovery & Data Safety, Maintenance, Plugin Architecture,
Configurability, HA/Scalability, Testing Strategy, CI/CD, Docs as
Architecture, Automatable, Data Architecture. Per discipline, score
`Pass | Partial | Gap`, evidence as `file:line` references, recommended
remediation. Audit must specifically cover all ten new features for
security surface (file uploads, embeddings cache poisoning, receipt path
traversal, PWA scope), data safety (atomic writes everywhere new), and
observability (every new command emits to `logs/`).

* **Files to create:** `docs/architecture-audit-2026.md`
* **Files to modify:** none
* **Deliverable:** Document with one section per discipline, scored
  table at top, evidence sections below.
* **Acceptance:** Document exists and contains all 14 discipline
  sections (verified by `grep -c '^## ' docs/architecture-audit-2026.md`
  ≥ 14).

## Step 12.2 Audit — follow-up plan generation
<!-- depends: step-12.1 -->

Produce `docs/buildme/21-architecture-audit.md` strict-template-matched
to `19-data-entry.md` / `20-improvements.md` (Goal, User Stories
operator/admin, Architecture, Module Map, flat `## Step N.M` headings
each with `<!-- depends -->` and optional `<!-- parallel -->` markers,
Out of Scope). Plan is **review-ready** but **NOT yet added to
Conductor** — only the `.md` file is produced.

* **Files to create:** `docs/buildme/21-architecture-audit.md`
* **Files to modify:** none
* **Deliverable:** Plan file conforming to the same heading discipline
  used by this document (one `## Step N.M` per work unit; no other H2s
  inside the step block; preamble + appendix as plain prose).
* **Acceptance:** `grep -c '^## Step' docs/buildme/21-architecture-audit.md`
  > 0; `grep '^## ' docs/buildme/21-architecture-audit.md | grep -v
  '^## Step'` returns empty (after the preamble). No call to `conductor`
  is made.

## Step 12.3 Audit — supply-chain check
<!-- depends: step-12.1 -->

Run `pip-audit` against current deps + the new optional groups
(`embeddings`, `ocr`, `pdf`). Document findings in
`docs/architecture-audit-2026.md § Supply Chain`. Modify `pyproject.toml`
**only** if findings require version bumps.

* **Files to create:** none
* **Files to modify:** `docs/architecture-audit-2026.md`,
  `pyproject.toml` (only if findings)
* **Deliverable:** Section appended; any version bumps justified
  inline.
* **Acceptance:** Section "Supply Chain" exists in the audit document;
  `pip install -e .` still succeeds.

## Step 12.4 Audit — verification
<!-- depends: step-12.2, step-12.3 -->

Final verification step. Run pytest, confirm both new docs exist with
required sections, confirm no Conductor invocation occurred.

* **Files to create:** none
* **Files to modify:** none
* **Deliverable:** Verification log printed to stderr listing each
  check + result.
* **Acceptance:** `pytest tests/ -q` passes;
  `test -f docs/architecture-audit-2026.md && test -f
  docs/buildme/21-architecture-audit.md` succeeds; `grep -c '^## ' docs/
  architecture-audit-2026.md` ≥ 14.

---

**Out of scope (deliberate):** native mobile app (PWA only — users
install via Add-to-Home-Screen); real-time bank API integration
(Plaid/MX) — CSV remains the ingestion contract; LLM categorization
(embeddings only; LLMs already covered by `hl ai`); cloud-hosted
multi-user (organization-scale single-trust-zone remains the model);
alerting integrations beyond email/file/stderr (no Slack/SMS in v1);
OCR via cloud API (local tesseract only); Schedule C / business taxes
(Schedule A scope only in v1); TUI test snapshot regeneration tooling
(manual update of expected screens for now).

**Sequencing & parallelism notes for Conductor:** Step 0.x must complete
before any later step starts. Steps 1–10 are mostly independent; their
`<!-- parallel -->` markers allow Conductor to dispatch the per-feature
test tasks concurrently except where dependencies are explicit. Step 11
must wait for all 1–10 step-N.4/N.5 tests to pass (declared on
step-11.1). Step 12 must wait for Step 11.5. Each step ends with a
`pytest tests/ -q` checkpoint inside its Acceptance line; failure halts
the run.

**Final acceptance:** the plan is complete when (1) all ten feature
steps have new tests, each green; (2) `pytest tests/ -q` totals
≥ 3,808 baseline + sum of new tests, zero failures, zero new skips
beyond intentional `tui`/optional-dep ones; (3) `vulture` reports no
fresh dead code introduced by Steps 1–10 that survived Step 11; (4)
`docs/architecture-audit-2026.md` exists and covers all 14 disciplines;
(5) `docs/buildme/21-architecture-audit.md` exists, is review-ready, and
is **not** yet added to Conductor; (6) no regressions in pre-existing
TUIs, web routes, or CLI commands (verified by Step 10 harness +
Step 11.5 sweep).
