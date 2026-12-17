# Codebase structure — shared libraries, thin interfaces

> Standing rule (David, Dec 16 2026): all interfaces (CLI, TUI,
> GUI, API) use the same back-end libraries. Libraries are sized
> for optimum vibe coding — intelligent context-token budgeting
> to reduce hallucinations/forgetfulness. Always structure this
> way unless repo context files explicitly say not to, or David
> requests otherwise.

## Dependency rules

| Layer | May import | Never imports |
|---|---|---|
| `core/` | stdlib | anything in `aledger` |
| domain (`journal rules categorize budget forecast reports entry org auth csv_import pipeline ai currency plugins`) | `core`, sibling domain | `web`, `tui`, `*_cmd` |
| `services/` | `core`, domain | `web`, `tui`, `*_cmd`, `cli` |
| `web/` (GUI+API) | `core`, domain, `services` | `tui`, `*_cmd` |
| `tui/` | `core`, domain, `services`, `cli_helpers` | `web`, `*_cmd` |
| CLI adapters (`cli.py`, `*_cmd.py`, `*/cli.py`) | everything below + launchers | domain logic of their own |
| composition root exceptions | `cli.py`→`web.run_server`, `cli_dispatch`→`tui.*`, `ops/workflow`→`cli.main` (allowlisted commands) | — |

Enforced: `tests_new/test_structure.py` (size cap, import graph,
single-definition spot checks).

## Module size

| Budget | Lines |
|---|---|
| Target | 120–250 |
| Hard cap | 300 (test-enforced) |
| Too small | < ~40 with one trivial function: fold into neighbour |
| Split trigger | second responsibility, or >250 and growing |

One module = one responsibility, understandable in one context
read with its imports. Package `__init__` = small documented
public API (lazy where cycles/startup matter, e.g. `services`).

## Duplication audit (Dec 16 2026, head `1ad6bd7`) → canonical home

| Concern | Was duplicated in | Canonical home now |
|---|---|---|
| Journal/rules load, backup, counter-account, txn blocks, account validation | `tui/logic.py` (imported by web, entry, CLI) | `services/journal_store.py` |
| Account rename/merge, tree, flat balances | `tui/logic.py`, `web/util.py` (CLI imported web!) | `services/accounts.py` |
| Account/search/uncategorized filtering | `web/account_filter.py` | `services/filtering.py` (+ `filter_txns` composition) |
| Filtered dashboard/budget/calendar compute | `web/account_filter.py` | `services/filtered_views.py` |
| Classify queue/apply/learned rule | `tui/queue.py` (imported by web, CLI) | `services/classify.py` |
| Bulk recategorize plan/apply/history | `recategorize_cmd.py` privates (imported by web) | `services/recategorize.py` |
| Month parse/key/bounds | `reports/compute.py`, `budget/rollover.py`, web, tui variants | `core/dates.py` (re-exported) |
| Account-name syntax | `tui/logic.py`, `rules/checks.py` regex copies | `core/accounts.py` |
| Money display vs machine format | `tui/logic.format_balances`, ad-hoc `str(amount)` | `core/money.py`: `format_balances`, `plain_amount` |
| CLI bold / org arg / confirm / emit | `_bold`×3, `_organization`×7, `_confirm`×2, `_emit`×3 | `cli_helpers.py`: `bold`, `organization_arg`, `confirm`, `emit_result` |
| HTML escape | `web/shell.py`, `web/shell_panels.py`, `web/charts.py` lambda | `web/html.py: esc` |
| Web write-ACL check | `_can_write`×2 in route modules | `web/handler_base.py: can_write` |
| Merchant key (rule pattern) | `rules/__init__.py`, `recategorize_cmd.py` | `rules.merchant_key` (public) |
| Merchant grouping key | `ai_surface/data.py` same name, different semantics | renamed `grouping_key` (alias kept) |

Compatibility shims (thin re-exports, no logic): `tui/logic.py`,
`tui/queue.py`, `web/account_filter.py`, `web/util.balances`.
New code imports canonical homes directly.

## Known semantic divergences (named, not hidden)

| Divergence | Surfaces | Decision |
|---|---|---|
| `p.money` vs `p.effective()` (cost) vs inferred-resolved | flat balances / tree+flows / reports | preserved per surface, documented in `services/accounts.py`; unify only with pinning tests |
| Broad uncategorized (any `*:uncategorized`) vs narrow (single counter = `expenses:uncategorized`) | display filter vs classify queue | both kept, named: `services.filtering` broad, `services.classify` narrow |
| `pipeline/ops.load_journal(path)` vs `services.load_journal(org)` | pipeline vs interfaces | different concern (path vs org), documented in structure test |
| Budget/forecast cross-commodity sums, USD-only cards | `budget.compare/show_budget`, `forecast_monthly` | latent bugs flagged by audit; fix as own slice with tests, not silently in a refactor |

## Structure map

| Package | Responsibility | Read together with |
|---|---|---|
| `core/` | paths, config, money, dates, accounts syntax, atomic, errors, logging | — |
| `journal/ rules/ categorize/` | parse, one rules parser, categorisation pipeline | `services/journal_store.py` |
| `services/` | shared domain operations (see `services/__init__.py`) | the interface adapter using it |
| `budget/ forecast/ reports/` | budget compare/rollover, forecast, report compute/render | `core/dates.py` |
| `csv_import/ pipeline/` | bank CSV profiles/mapping, reconcile/dedupe/OFX | `services/classify.py` |
| `entry/ org/ auth/` | manual entries, org lifecycle, ACL | `web/entry_routes.py`, `web/org_routes.py` |
| `ai/ ai_surface/` | Ollama client + suggestion, chat/expert/anomaly | `categorize/` |
| `web/` | GUI+API adapters, shell/views/routes, static assets | `services/filtering.py`, `docs/web-parity.md` |
| `tui/` | curses screens (thin) + headless modes | `services/classify.py`, `services/accounts.py` |
| `*_cmd.py`, `*/cli.py`, `cli*.py` | CLI adapters: parse, call service, render | the service they call |
| `mcp/ ops/ bank/ receipts/ remote/ systemd/ plugins/ currency/` | sandboxed MCP, ops, experimental bank/OCR, remote client, unit, registries, FX display | `SECURITY.md` for mcp |

## Context bundles (read these together, nothing more)

| Task | Files |
|---|---|
| Rules editing | `services/journal_store.py`, `rules/document.py`, `rules/store.py`, `web/rules_routes.py`, `tests_new/test_web_rules.py` |
| Import | `csv_import/pipeline.py`, `services/classify.py`, `web/import_routes.py`, `tests_new/test_import_web.py` |
| Filtering/views | `services/filtering.py`, `services/filtered_views.py`, `web/parity_data.py`, `tests_new/test_web_accounts.py` |
| Classify queue | `services/classify.py`, `tui/classify.py`, `tests_new/test_tui_logic.py` |
| Balances/tree | `services/accounts.py`, `core/money.py`, `tests_new/test_dashboard.py` |
| New feature | service module first, then one thin adapter per interface, then tests |

## Anti-patterns

- Domain logic in a view/route/screen/`*_cmd` module
- Interface importing another interface (web→tui, cli→web internals)
- Copying a helper instead of importing the canonical one
- Module >300 lines, or a 20-line module forcing extra reads
- Private cross-package imports (`other._thing`) — make it public in its canonical home
- Speculative abstraction: registry/protocol only where a real second implementation is expected (bank profile, AI provider, view)

## Audit findings deferred as behaviour-changing slices

Found by the Dec 16 audit; each needs pinning tests + David-visible
behaviour decision, so not folded silently into this refactor:

| Divergence | Detail | Proposed home |
|---|---|---|
| Rules-file loading order | web import: prosperity first, learned last; classify/recategorize: A–Z (learned wins); CLI/OFX import: prosperity only | `rules/loading.py`: one `load_org_rules(org)` |
| Learned-map keying | merchant keys vs exact-description keys; queue learned-miss for store-number variants; csv tier only in preview/confirm engine | `categorize/learned.py` + engine tier fold-in |
| Import engines ×3 + dedupe identity ×3 | path-based `import_csv`, text preview/confirm/undo, OFX plan; set vs multiset dedupe | `csv_import/service.py` over `pipeline/compare` identity |
| Learned-rules writers ×4 | overwrite vs merge vs append clobber semantics | `rules/learn.py`: merge/append, overwrite explicit-only |
| AI wrappers | per-surface cache/error mapping; Ollama client construction ×2; embeddings separate shape | `ai/client.py`, `ai/service.py` |
| Org ACL persistence | grant-on-create web-only; delete done twice; no `update_organization` in core | `auth/store.py`, `org.update_organization` |
| Web route prologue + error mapping | per-route `_STATUS`/message policy, raw `str(exc)` leaks in org routes | `web/guard.py`, `web/errors.py` |
| Token resolution | server create vs remote read copies; cookie name literal ×2 | `auth/token.py` |
| Journal commit safety ladder | entry commit (pre-parse+restore+undo) vs classify/rename (no pre-parse/restore/undo) vs import append (no re-parse) | `services/journal_store.commit()` for all writers |
| Archived-org gate | ~10 call-site wrappers; service writers don't check; MCP write bypasses | check inside service write functions |
| Modules 250–300 lines (32) | cap-shaped; split candidates listed in audit (ai/suggest, csv_import/generic, pipeline/ops, web/parity_data, …) | split on next touch of each module |
