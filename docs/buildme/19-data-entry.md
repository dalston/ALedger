# 19 — Quick Data Entry (TUI + Web)

> **Status**: planning
> **Priority**: high
> **Depends on**: 09 (categories TUI), 12 (calendar TUI), 13 (web), 03 (journal parser), 08 (categorization)

---

## Goal

Let a non-hledger-savvy user enter a payment in seconds — once a day or a
backlog of a week's worth — directly inside the existing transaction
list/filter/calendar interfaces. Every entered transaction must:

1. Be a *real* journal entry written to `data/<YEAR>.journal` (not a draft),
2. Use the same categorization cascade that bank imports use, so when the
   real CSV arrives later it auto-reconciles against the manual entry,
3. Appear immediately in the running TUI/web view it was entered from,
4. Be reversible (undo last add) and editable inline like any other txn.

The interface principle is **ambient autofill, not a form**: every field
has a sensible default; the user only types what differs.

---

## User Stories

| As a … | I want … | So that … |
|---|---|---|
| Spouse who paid cash | press `a` in the calendar TUI on today's date and type "Trader Joes 47.12" | the transaction is filed under `expenses:food:grocery` automatically |
| Spouse entering a week | press `A` once, then keep hitting Enter to confirm/queue the next | I can dump 8 receipts in under a minute |
| Web user in Edit Mode | click a subtle **+** button or press `n` | a slide-in panel appears with autocomplete |
| Bookkeeper | mark an entry `pending=manual` | imports later overwrite/dedupe against it |
| Anyone | undo the last add with `u` / Ctrl-Z | typos don't require manual file editing |

---

## Architecture

```
┌─────────────────────────────────┐
│  hl_entry  (NEW — shared core)  │  ← single source of truth
├─────────────────────────────────┤
│  EntryDraft dataclass           │
│  autocomplete_description()     │
│  autocomplete_account()         │
│  autocomplete_amount()          │
│  validate_draft()               │
│  commit_draft() → Transaction   │
│  undo_last_commit()             │
└──────────┬──────────────────────┘
           │
   ┌───────┴────────┬──────────────┬───────────────┐
   ▼                ▼              ▼               ▼
hl_entry_tui   hl_calendar    hl_categories_ui  hl_web_api
(curses form)  (`a`/`A` key)  (`a` key)         (POST /api/entry)
                                                     │
                                                     ▼
                                              hl_web_templates
                                              (Edit-mode panel,
                                               `n` keystroke,
                                               `+` floating button)
```

The shared `hl_entry` module is the **only** code path that writes new
transactions to disk. All four entry points (calendar, categories TUI,
dedicated TUI, web) use it.

---

## Module Map

| Module | New / Modified | Purpose |
|---|---|---|
| `lib/hl/hl_entry.py` | **NEW** | EntryDraft, autocomplete, validate, commit, undo |
| `lib/hl/hl_entry_tui.py` | **NEW** | Reusable curses overlay panel for entry |
| `lib/hl/hl_journal.py` | modify | Add `insert_transaction()` and `delete_transaction()` |
| `lib/hl/hl_calendar.py` | modify | Bind `a`/`A`, refresh after commit |
| `lib/hl/hl_categories_ui.py` | modify | Bind `a`, refresh after commit |
| `lib/hl/hl_classify_ui.py` | modify | Bind `a` (parity) |
| `lib/hl/hl_web_api.py` | modify | `/api/entry/draft`, `/api/entry`, `/api/entry/undo`, `/api/autocomplete` |
| `lib/hl/hl_web.py` | modify | Route registration |
| `lib/hl/hl_web_templates.py` | modify | Entry panel, `n` keystroke, `+` button (Edit-mode only) |
| `lib/hl/hl_models.py` | modify | `Transaction.source` enum: `bank|manual|forecast` |
| `tests/test_entry.py` | **NEW** | Unit + integration tests |
| `tests/test_entry_web.py` | **NEW** | API contract tests |
| `tests/test_entry_tui.py` | **NEW** | Curses key dispatch tests |
| `docs/keybindings.md` | modify | Document `a`, `A`, `n`, `u` |
| `docs/budget-system/data-entry.md` | **NEW** | End-user guide |
| `docs/buildme/19-data-entry.md` | **NEW** | This spec |

---

## Data Model

### EntryDraft (`hl_entry.py`)

```python
@dataclasses.dataclass
class EntryDraft:
    date: date                      # default: today, or focused-day in calendar
    description: str = ""
    amount: Decimal | None = None   # positive = expense; negative = refund/credit
    asset_account: str = ""         # default: primary checking
    expense_account: str = ""       # auto-derived from rules
    note: str = ""                  # optional; goes to comment line
    tags: dict[str, str] = field(default_factory=lambda: {"manual": "true"})
    source_hint: str = "manual"     # written as `; source:manual` tag
    confidence: float = 0.0         # rules-based match confidence (0..1)
    suggested_account: str = ""     # what the cascade chose; user may override
```

### Transaction tag

Every manually-entered transaction carries `; manual:true source:manual` on
its header comment so:

* `hl reconcile` can match-and-merge when the real CSV row arrives later
  (description fuzzy-match + amount-match + ±3-day window).
* Reports can filter manual vs imported.
* Undo is bounded to manual entries only — never deletes imported rows.

---

## Autocomplete Sources (priority order)

1. **Description** — top 200 most-frequent past descriptions (case-folded
   substring + prefix match), weighted by recency (last 90 days × 2).
2. **Account** — once a description is chosen, run the **existing**
   categorization cascade (`hl_import_categorize.categorize_single`) on the
   description string. The chosen account is the suggestion; user can
   override via dropdown showing top 5 candidate accounts ranked by
   historical co-occurrence with similar descriptions.
3. **Amount** — if the same description has been used ≥3 times with the
   same amount (within $0.01), pre-fill amount; otherwise the median of
   the last 5 occurrences.
4. **Date** — defaults to today; in calendar TUI defaults to the
   focused/cursor day.
5. **Asset account** — first `assets:bank:*` account in the journal,
   user-overridable per session via config `etc/entry.yaml`.

All autocomplete is computed once per session and cached; invalidated on
journal reload.

---

## Write Path

### `insert_transaction()` (new — `hl_journal.py`)

```python
def insert_transaction(
    journal_file: str,
    txn: Transaction,
    *,
    keep_chronological: bool = True,
) -> tuple[int, int]:
    """Insert txn into journal_file at the chronologically-correct spot.

    Returns (line_number, end_line) of the inserted block.
    Atomic: writes to tempfile + fsync + rename.
    """
```

Rules:

* Find the last existing transaction with `date <= txn.date` and insert
  *after* its trailing blank line.
* Preserve a single blank line separator between transactions.
* If the active journal is `data/2026.journal` but `txn.date.year` is a
  different year, route to `data/<year>.journal`. Auto-create the file
  and add an `include` directive to `main.journal` if missing (with
  user confirmation in TUI; `--yes` in API).
* Posting amount column alignment matches surrounding transactions
  (re-use the column-detection logic already in `update_transaction`).

### `delete_transaction()` (new)

```python
def delete_transaction(txn: Transaction) -> bool:
    """Remove an entire transaction block (header + postings + comments).

    Refuses if `txn.tags.get('manual') != 'true'` unless force=True.
    """
```

### Undo journal

`~/.config/hl/entry-undo.json` (or `state/entry-undo.json` for repo-local
mode) — a ring buffer of the last 50 manual inserts:

```json
[{"file": "...", "line": 412, "end_line": 415, "ts": "2026-04-29T14:31:09",
  "snapshot": "2026-04-29 Trader Joes\n  ..."}]
```

Undo restores by re-reading the snapshot, locating it in the file, and
removing those lines (matched by content, not just line number, since
later inserts may have shifted lines).

---

## TUI Integration

### Calendar (`hl_calendar.py`)

| Key | Action |
|---|---|
| `a` | Open entry overlay with `date = cursor day` |
| `A` | Open overlay; on commit, immediately reopen for next entry (batch mode) |
| `u` | Undo last manual entry (with confirmation toast) |
| `e` | Edit selected entry (existing behavior; works on manual too) |
| `D` | Delete (only enabled on manual entries) |

### Categories TUI (`hl_categories_ui.py`)

| Key | Action |
|---|---|
| `a` | Open entry overlay with `expense_account = currently-selected category` |
| `A` | Same, batch mode |
| `u` | Undo last |

### Shared overlay (`hl_entry_tui.py`)

A modal curses panel — fixed 60×14 box, centered. Fields top-to-bottom:

```
┌─ New Transaction ─────────────────────────────────┐
│ Date         [2026-04-29        ]                 │
│ Description  [Trader Joes              ▼]         │   ← autocomplete dropdown
│ Amount       [$47.12      ]                       │
│ Category     [expenses:food:grocery     ▼] (95%)  │   ← cascade suggestion
│ From account [assets:bank:prosperity:Y..]         │
│ Note         [                          ]         │
│                                                   │
│ [Tab] next  [Shift-Tab] prev  [Enter] save        │
│ [Esc] cancel  [Ctrl-A] save & add another         │
└───────────────────────────────────────────────────┘
```

Behavior:

* Description field shows live dropdown as user types (max 8 entries).
* Selecting/typing a description triggers re-computation of Category and
  Amount suggestions.
* Category field shows confidence badge: `(95%)` green ≥0.8, yellow
  ≥0.5, red <0.5. Red forces explicit Tab-through (cannot Enter-save
  without acknowledging).
* Validation errors display inline in red beneath the offending field;
  Enter is a no-op until cleared.
* Esc cancels with no write; if dirty, asks `Discard? (y/N)`.

---

## Web Integration

### Edit-mode gating

The entry panel and `+` button are mounted only when `S.editMode === true`.
Outside Edit Mode, the `n` keystroke is a no-op (or shows a toast hint:
"Enable Edit Mode to add transactions").

### UI elements

* **Floating action button** — bottom-right, 40px circle, `+`, opacity
  0.4 by default rising to 1.0 on hover. Visible only in Edit Mode.
* **Keystroke `n`** — opens the panel anywhere (except inside text
  inputs).
* **Slide-in panel** — right side, 420px wide, mirrors the TUI overlay
  field layout. Same autocomplete behavior (debounced 150ms XHR to
  `/api/autocomplete`).
* **Keyboard `Ctrl+Enter`** in the panel = save; `Ctrl+Shift+Enter` =
  save & add another; `Esc` = close.
* **Toast on success** — "Added: Trader Joes — $47.12 — food:grocery
  · [Undo]" — Undo link active for 30 seconds.

### API surface

| Method | Route | Purpose |
|---|---|---|
| GET | `/api/entry/defaults?date=YYYY-MM-DD&category=...` | Returns prefilled draft |
| POST | `/api/autocomplete` (body: `{field, query, context}`) | Returns ranked suggestions |
| POST | `/api/entry/preview` | Returns rendered journal text + confidence (no write) |
| POST | `/api/entry` | Commits; returns inserted txn dict + undo token |
| POST | `/api/entry/undo` (body: `{token}`) | Removes the matching block |
| GET | `/api/entry/recent?limit=10` | Last N manual entries (for "redo similar") |

All write endpoints require Edit Mode header `X-HL-Edit-Mode: 1` and the
existing IP whitelist; reject otherwise with 403.

---

## Categorization Reuse

The cascade (`hl_import_categorize.categorize_single`) already takes a
`Categorizable` protocol object. Build a thin adapter:

```python
class _DraftAsCategorizable:
    description: str
    amount: Decimal
    date: date
```

Pass it through the same `CascadeConfig` that bank imports use, with
`fallback_to_uncategorized=False` so we can show a confidence ribbon
instead of silently dumping into `expenses:uncategorized`.

If confidence is below 0.5 the panel highlights the Category field and
suggests "press Tab to pick from list". The list is populated from
`hl_journal.collect_accounts()` filtered to `expenses:*` and ranked by
how often they've been paired with similar descriptions.

---

## Reconciliation with Future Imports

When a real CSV later contains the same payment:

1. `hl_overlap` already detects duplicates by date+amount+description
   similarity. Extend it to recognize `manual:true` rows and prefer to
   *replace* them with the imported version (preserving the imported
   row's bank-provided description and any `code:` field), while
   carrying the `note` from the manual entry into a `; orig-note:` tag.
2. Fall back to creating both rows and flagging in the import review
   TUI if amount delta > $0.01 or date delta > 3 days.
3. Add a config flag `etc/import.yaml::reconcile_manual: replace|keep|prompt`
   (default `prompt`).

---

## Configuration

`etc/entry.yaml` (new — with `.example`):

```yaml
default_asset_account: assets:bank:prosperity:YMaximum-x0697
description_history_limit: 200
recency_window_days: 90
recency_weight: 2.0
min_confidence_warn: 0.5
min_confidence_block: 0.0     # 0 = never block; >0 = require explicit override
batch_mode_default: false
undo_ring_size: 50
date_default: today           # today | cursor | last-entered
auto_create_year_files: true
```

Loaded via existing `hl_config` precedence (CLI > env > project > user > defaults).

---

## Validation Rules

| Field | Rule | Action on fail |
|---|---|---|
| Date | parseable, within ±5 years of today | Inline error |
| Description | non-empty after strip, ≤ 200 chars | Inline error |
| Amount | non-zero `Decimal`, ≤ \$100,000 abs | Inline error |
| Asset account | exists in `collect_accounts()` | Dropdown to pick |
| Expense account | exists OR confirmed-new (warn) | Inline warn |
| Postings balance | sum == 0 to nearest cent | Block save |
| Duplicate guard | same date+amount+description in last 7d | Warn, allow override |

All validation is performed server-side too — the web layer never trusts
client validation alone.

---

## Error Handling & Safety

* All disk writes are atomic (tempfile + fsync + rename) — already the
  pattern in `hl_journal`.
* Concurrent-write protection: take an `fcntl.flock` on the target
  journal file for the duration of insert/delete.
* If `main.journal` lacks an include for the year file we're routing to,
  refuse rather than create unless `auto_create_year_files: true`.
* Web POST handlers wrap the write in try/except; on failure return JSON
  `{ok: false, error: "..."}` with HTTP 500 and log full traceback to
  `logs/web.log`.
* Ctrl-C in the TUI overlay cancels the entry without partial writes.
* All money in `Decimal`; UI parses `$47.12`, `47.12`, `47`, `-47.12`.
* Reject any description containing newlines or tabs (sanitize).

---

## Testing Strategy

### `tests/test_entry.py` (unit)

* `EntryDraft` defaults
* `autocomplete_description()` ranking by recency + frequency
* `autocomplete_account()` confidence values
* `validate_draft()` for each rule above
* `commit_draft()` writes correctly-formatted journal block
* `commit_draft()` inserts at the correct chronological position
* Atomicity: simulate crash mid-write (mock `os.rename`) — no partial
* Undo restores file byte-for-byte
* Year-routing: txn dated 2025 lands in `data/2025.journal`

### `tests/test_entry_web.py` (API)

* `/api/entry/preview` returns expected dict
* `/api/entry` writes file and returns undo token
* `/api/entry` rejected when Edit-Mode header absent
* `/api/entry/undo` removes the row even after another insert shifted lines
* Concurrency: two simultaneous POSTs serialize via flock

### `tests/test_entry_tui.py` (curses)

* `a` key in calendar opens overlay
* Tab cycles fields; Shift-Tab reverses
* Enter on valid draft writes file and refreshes view
* `A` reopens overlay after commit
* `u` undoes within ring buffer

### `tests/test_reconcile_manual.py`

* Manual row + later imported row: overlap detection picks `replace`
* Replace preserves `; orig-note:`

---

## Documentation Updates

* `docs/keybindings.md` — new section "Adding transactions" with the
  `a` / `A` / `u` / `n` table.
* `docs/budget-system/data-entry.md` (new) — end-user walkthrough with
  screenshots of the panel in both TUI and web.
* `docs/buildme/13-web-interface.md` — add `/api/entry/*` and
  `/api/autocomplete` routes to the route table.
* `docs/buildme/12-calendar-tui.md` — note new `a`/`A`/`u`/`D` keys.
* `docs/buildme/09-categories-tui.md` — same.
* `AGENTS.md` — add `hl_entry`, `hl_entry_tui` to the Module Map.

---

## Implementation Plan

> Conductor parses this section into the dependency graph. File
> annotations let it auto-parallelize independent tasks.

### Step 1 — Foundations

#### 1.1 EntryDraft + validators

* **Files to create:** `lib/hl/hl_entry.py`
* **Files to modify:** `lib/hl/hl_models.py`
* **Context needed:** `lib/hl/hl_models.py`, `lib/hl/hl_journal.py`
* Define `EntryDraft`, `validate_draft`, error types.
* No I/O yet; pure functions.

#### 1.2 Journal write primitives <!-- depends: step-1.1 -->

* **Files to modify:** `lib/hl/hl_journal.py`
* Add `insert_transaction()`, `delete_transaction()`, `_find_insert_point()`.
* Atomic write + fcntl locking.
* Year-file routing helper `resolve_year_file(date)`.

#### 1.3 Autocomplete index <!-- depends: step-1.1 -->

* **Files to modify:** `lib/hl/hl_entry.py`
* Build description→account frequency map from `collect_all_transactions`.
* Cache invalidation on journal mtime change.

#### 1.4 Categorization adapter <!-- depends: step-1.1 -->

* **Files to modify:** `lib/hl/hl_entry.py`
* `_DraftAsCategorizable` adapter; reuse `categorize_single`.
* Return `(account, confidence, alternates)`.

#### 1.5 Undo ring buffer <!-- depends: step-1.2 -->

* **Files to modify:** `lib/hl/hl_entry.py`
* JSON ring buffer; `commit_draft` records snapshot;
  `undo_last` restores by content match.

### Step 2 — Configuration & Reconciliation

<!-- parallel -->

#### 2.1 Entry config

* **Files to create:** `etc/entry.yaml`, `etc/entry.yaml.example`
* **Files to modify:** `lib/hl/hl_config.py`
* Schema, defaults, validation.

#### 2.2 Manual-aware overlap detection

* **Files to modify:** `lib/hl/hl_overlap.py`, `lib/hl/hl_import_review.py`
* Detect `manual:true` rows; surface in review TUI; honor `reconcile_manual`
  setting.

### Step 3 — TUI Integration

<!-- parallel -->

#### 3.1 Shared overlay

* **Files to create:** `lib/hl/hl_entry_tui.py`
* Curses modal panel, field navigation, dropdown widget, validation
  display.
* **Context needed:** `lib/hl/hl_curses_ui.py`, `lib/hl/hl_palette_ui.py`

#### 3.2 Calendar bindings <!-- depends: step-3.1, step-1.5 -->

* **Files to modify:** `lib/hl/hl_calendar.py`
* Bind `a`, `A`, `u`, `D`; refresh state after commit/undo.

#### 3.3 Categories-UI bindings <!-- depends: step-3.1, step-1.5 -->

* **Files to modify:** `lib/hl/hl_categories_ui.py`
* Bind `a`, `A`, `u`; pass selected category as suggestion.

#### 3.4 Classify-UI bindings <!-- depends: step-3.1, step-1.5 -->

* **Files to modify:** `lib/hl/hl_classify_ui.py`
* Bind `a` for parity.

### Step 4 — Web API

#### 4.1 API endpoints <!-- depends: step-1.5, step-1.4 -->

* **Files to modify:** `lib/hl/hl_web_api.py`, `lib/hl/hl_web.py`
* Implement `/api/autocomplete`, `/api/entry/defaults`, `/api/entry/preview`,
  `/api/entry`, `/api/entry/undo`, `/api/entry/recent`.
* Edit-Mode header gate; flock-serialized writes.

#### 4.2 Frontend panel <!-- depends: step-4.1 -->

* **Files to modify:** `lib/hl/hl_web_templates.py`
* Slide-in panel HTML/CSS/JS; debounced autocomplete; confidence
  ribbon; toast with undo; `n` keystroke; floating `+` button.
* Mounted only when `S.editMode === true`.

### Step 5 — Tests

<!-- parallel -->

#### 5.1 Unit tests

* **Files to create:** `tests/test_entry.py`
* **Context needed:** `lib/hl/hl_entry.py`, `lib/hl/hl_journal.py`

#### 5.2 Web API tests

* **Files to create:** `tests/test_entry_web.py`
* **Context needed:** `lib/hl/hl_web_api.py`

#### 5.3 TUI dispatch tests

* **Files to create:** `tests/test_entry_tui.py`
* **Context needed:** `lib/hl/hl_entry_tui.py`

#### 5.4 Reconciliation tests

* **Files to create:** `tests/test_reconcile_manual.py`
* **Context needed:** `lib/hl/hl_overlap.py`

### Step 6 — Docs & Polish

<!-- parallel -->

#### 6.1 User guide

* **Files to create:** `docs/budget-system/data-entry.md`

#### 6.2 Keybinding & spec updates

* **Files to modify:** `docs/keybindings.md`, `docs/buildme/12-calendar-tui.md`,
  `docs/buildme/13-web-interface.md`, `docs/buildme/09-categories-tui.md`,
  `AGENTS.md`

#### 6.3 MCP exposure (optional)

* **Files to modify:** `lib/hl/hl_mcp_tools.py`
* Expose `entry_preview` and `entry_commit` (with the standard
  `confirmed=true` pattern) so AI assistants can offer entry too.

### Step 7 — Verification

#### 7.1 Full test sweep <!-- depends: step-5.1, step-5.2, step-5.3, step-5.4 -->

* `cd /home/dalston/t/ledger && PYTHONPATH=lib python3 -m pytest tests/ -q`
* Must pass cleanly, including pre-existing tests.

#### 7.2 Smoke walkthrough <!-- depends: step-7.1, step-3.2, step-4.2 -->

* Open calendar TUI, add entry, verify it appears in journal.
* Open web UI, enable Edit Mode, add via `n`, verify, undo, verify.
* Run `hl recategorize --dry-run` — manual entries unchanged.
* Drop a CSV containing the same payment, run `hl import --dry-run`,
  confirm overlap detection flags it.

---

## Out of Scope (deliberate)

* Multi-currency entry (USD only — matches rest of project).
* Recurring/templated entries (covered by existing `hl_forecast`).
* Bulk paste/CSV-style entry in TUI (web only, future iteration).
* Mobile-specific UI (web is responsive, but no native app).
* Splitting one entry across multiple expense accounts in v1
  (use existing `hl_journal.split_transaction` after entry).
