# Cross-Cutting Principles

> Source plan: `docs/buildme/20-improvements.md` (Cross-Cutting Principles section)
> Status: **enforced** — every feature in the 20-improvements series must satisfy
> all ten principles before its step is marked complete.

These principles apply to **every** new module, CLI subcommand, web route, MCP
tool, and TUI affordance added under the `20-improvements` plan. They are
phrased as hard rules; deviations require explicit justification in the
relevant step's commit message and a follow-up task in `21-architecture-audit`.

---

## 1. Reuse first

Before adding any new code path, inventory the modules below and prefer
extending them over duplicating logic.

| Concern | Existing module |
|---|---|
| Manual journal entry, atomic write, `manual:true` tagging | `lib/hl/hl_entry.py` |
| Recurring/forecast generation from history | `lib/hl/hl_forecast.py` |
| CSV ↔ journal overlap detection | `lib/hl/hl_overlap.py` |
| Rules-based auto-categorization | `lib/hl/hl_import_categorize.py` |
| Web JSON API + Edit-Mode gate | `lib/hl/hl_web_api.py` |
| Curses chrome (status/footer/help) | `lib/hl/hl_curses_ui.py` |
| List TUI mixin (clipboard, export, undo) | `lib/hl/hl_list_ui.py` |
| Theme palette (TUI + web) | `lib/hl/hl_themes.py` |

**Enforcement:** the first commit of every feature step must reference at
least one of the above, or the commit message must contain
`reuse-audit: none-applicable` with one-line justification.

---

## 2. Atomic writes

Anything that mutates a file under `data/`, `etc/`, `state/`, `budget/`, or
`rules/` must use **tempfile → fsync → rename** in the same directory.
Truncate-then-write is forbidden; partial writes leave the journal corrupt.

The shared helper is `lib/hl/hl_atomic.py` (created in Step 0.2). New writers
import `atomic_write_text` / `atomic_write_bytes` rather than rolling their
own `open(path, "w")` block.

---

## 3. Dry-run default

Every new write tool — CLI, MCP, or web — defaults to a non-mutating preview.
The actual mutation requires one of:

| Surface | Opt-in flag |
|---|---|
| CLI | `--commit` (or `--yes` for batch automation) |
| MCP | `confirmed: true` (two-call pattern: dry-run preview → confirmed) |
| Web | `?commit=1` plus `X-HL-Edit-Mode: 1` header |

`--dry-run` output must be byte-for-byte identical to `--commit` output minus
the actual file write — it must not silently skip validation, formatting, or
diff generation.

---

## 4. Edit Mode gate

Every new web mutation route is gated by both:

1. **Header check:** `X-HL-Edit-Mode: 1` (returns `403 edit-mode-required`
   if absent).
2. **IP whitelist:** the existing allow-list enforced by `hl_web` middleware
   (returns `403 ip-not-allowed` if the source IP is not on the list).

Read-only routes do not require either gate. The gate is enforced server-side
via the `@require_edit_mode` decorator on the route handler — never via
client-side checks alone.

---

## 5. `Decimal` only

Money fields, balances, budget amounts, and any value that is summed,
compared, or rounded against a currency must use `decimal.Decimal`.
`float` is forbidden in any new module under `lib/hl/`.

| Operation | Right way |
|---|---|
| Parse from CSV/JSON string | `Decimal(s)` |
| Serialize for JSON | `str(d)` (never `float(d)`) |
| Round for display | `d.quantize(Decimal("0.01"))` |
| Compare | direct `==` / `<` on Decimals |

**Lint:** `tests/test_no_float_in_money.py` (added in Step 0.3) greps new
modules for `float(` near money-typed identifiers and fails the build.

---

## 6. Specific exceptions

Bare `except:` and bare `except Exception:` (without re-raise) are forbidden
in all new modules. Catch the actual exception class. Every caught exception
must log:

* The full filepath being read/written (or URL for network calls)
* The operation name (e.g., `"reconcile-manual"`, `"ocr-extract"`)
* The exception class and message

…to **stderr**, formatted as `[ERROR] <op>: <path>: <ExcClass>: <msg>`.
Audit-worthy errors additionally append to `logs/app.log` via `hl_logging`.

---

## 7. CSV-first bulk output

Any tool whose primary output exceeds ~100 rows must:

1. Offer `-O csv` (and accept `--format csv`).
2. Default to CSV when stdout is **not** a TTY (piped).
3. Default to the existing pretty/text format when stdout **is** a TTY.

Rationale: large JSON dumps blow context windows and break MCP transports.
CSV streams cleanly through `head`, `awk`, and `python -c`.

---

## 8. Feature flags via config

Each feature's enable/disable lives as a single `enabled: bool` block under
`etc/improvements.yaml` (created in Step 0.1). No environment-variable
toggles, no hardcoded constants.

```yaml
auto_reconcile:
  enabled: false
  window_days: 3
  amount_tolerance: 0.01
templates:
  enabled: false
  store_path: state/templates.json
# … one block per feature 1–10
```

Precedence (highest first): CLI flag → project `etc/improvements.yaml` →
user `~/.config/hl/improvements.yaml` → built-in defaults. Unknown keys
warn to stderr; malformed YAML fails loud (exit 1).

---

## 9. Continuity

* **TUI keybindings** for new affordances follow `docs/keybindings.md`. If a
  new key is needed, update that doc in the same commit and verify no
  collisions across the four chrome'd TUIs (`hl_categories_ui`,
  `hl_classify_ui`, `hl_workflow_tui`, `hl_calendar`).
* **Web layout:** new mutation panels reuse the slide-in pattern introduced
  in feature 19 (`#editPanel` + `.panel-overlay`). No new modal frameworks.
* **Color tokens:** TUI uses `apply_shared_theme()` pairs 1–17, 20–26; web
  uses `WEB_THEMES` from `hl_themes.py`. No inline `#rrggbb` hex outside
  these registries.

---

## 10. Backward compatibility

Existing artifacts continue to work without modification:

| Artifact | Compatibility guarantee |
|---|---|
| `data/*.journal` written before this plan | Reads identically; new tags are additive comments only |
| `rules/*.rules` files | Existing patterns continue to match; new rule types are opt-in |
| `etc/import.yaml`, `etc/ai.yaml` | Schema is additive; missing keys fall back to current defaults |
| CLI subcommands listed in `AGENTS.md` | All flags continue to work; new flags default to off |
| MCP tool list | Existing 38 tools unchanged; new tools added alongside |

Migrations, if ever required, ship as a separate `hl migrate` subcommand
with `--dry-run` default and a documented rollback path. **No silent
schema upgrades.**

---

## Verification checklist

Before marking any 20-improvements step complete, the implementer (human or
agent) must confirm:

```
[ ] 1.  Reused at least one existing module, OR justified `reuse-audit: none-applicable`
[ ] 2.  All file writes go through hl_atomic helpers
[ ] 3.  --dry-run / confirmed=false is the default and produces equivalent preview output
[ ] 4.  Web mutation routes carry @require_edit_mode and pass IP-whitelist tests
[ ] 5.  No `float` introduced in any new lib/hl/ module
[ ] 6.  No bare except: clauses; all errors log path + operation to stderr
[ ] 7.  Bulk output supports -O csv and auto-selects when piped
[ ] 8.  Feature flag added to etc/improvements.yaml and etc/improvements.yaml.example
[ ] 9.  New keybindings/UI elements documented in docs/keybindings.md (TUI) or follow #editPanel pattern (web)
[ ] 10. Existing journals/rules/configs still load and behave identically
[ ] +   Full suite passes: PYTHONPATH=lib python3 -m pytest tests/ -q
```

A step that ships without satisfying every applicable principle is
considered incomplete and must be reopened.
