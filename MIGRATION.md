# MIGRATION — old `lib/hl/` → new `lib/aledger/`

## Decision

- New code is canonical for: paths, config, money, atomic writes, journal
  parse/balance, CSV import, rules parsing, categorisation, Ollama client,
  ACL, currency conversion, plugins, budget, forecast, systemd, web.
- Old `lib/hl/` stays working via `bin/hl` (thin launcher, unchanged).
  It is legacy: do not add new features there; do not leave two competing
  implementations for the same concern — new code wins, old code is
  migrated or deleted in follow-up PRs.
- No old module was edited in this PR (except `.gitignore` / pycache
  removal). Migration is additive, so `hl` keeps working.

## Migration order (next PRs)

| # | Slice | Notes |
|---|---|---|
| 1 | `core` + `journal` | Done in this PR (`aledger.core`, `aledger.journal`) |
| 2 | `csv_import` + `rules` + `categorize` | Done in this PR |
| 3 | `budget` + `forecast` | Done: compute + `forecast` CLI + `budget rollover` + `recategorize` |
| 3b | Import pipeline + reports | Done: reconcile/dedupe/overlap/merge/preprocess/latest/journal-diff/rules-diff/OFX-QFX; report/chart/tax-export/burndown |
| 4 | Web/API extraction | Done: dashboard + edit (entry/rename/recategorize/calendar), ACL-gated mutations |
| 5 | TUI splits | Done: categories/calendar/classify TUIs + `ai` chat REPL (curses/headless) |
| 6 | `hl_report.py`, `hl_mcp_tools.py`, `hl_forecast.py` | Done: reports/, sandboxed mcp/, forecast CLI; entry/tags + ai_surface also done |
| 7 | Fix legacy security issues (SECURITY.md S1–S15) | New code: sandboxed MCP, allowlist workflows (no shell), token+ACL web. Legacy still unsafe — do not expose; deletion needs David's approval |
| 8 | Delete `lib/hl/` | NOT done — needs David's explicit approval. All feature slices migrated (ops/bank-experimental/receipts included) |

## Compatibility guarantees

| Artifact | Guarantee |
|---|---|
| Existing `*.journal` | Reads identically; new code parses the same format |
| Existing `*.rules` | Patterns keep matching (single parser, same syntax) |
| `hl` CLI subcommands | Flags keep working; new flags default off |
| hledger | Journal stays stock-hledger-readable; verify with `hledger check` |
