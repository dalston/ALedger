# Improvements

Potential improvements sorted by criticality. Each item is tagged with estimated effort.

> **Effort key:** `[S]` small (< 1 day) · `[M]` medium (1–3 days) · `[L]` large (3–7 days) · `[XL]` extra-large (1–2 weeks)
>
> **Status:** All 50 items completed.

---

## Critical — Data Integrity & Correctness

| # | Improvement | Effort | Details |
|---|---|---|---|
| 1 | ✅ **Silent config-load failure in `hl web`** | `[S]` | Exception is now logged at WARNING level and surfaced to the user on startup. |
| 2 | ✅ **Broad `except Exception` blocks hide real errors** | `[M]` | Replaced ~6 bare `except Exception` blocks (AI engine, web API, categories UI, calendar) with specific exception types. Unexpected exceptions logged at WARNING. |
| 3 | ✅ **`hl_recategorize` only handles `expenses:` postings** | `[M]` | Now supports income and transfer account types. Warning emitted when non-expense matches are found. |
| 4 | ✅ **`raise SystemExit(1)` without error messages** | `[M]` | 12+ abrupt exits in `hl_import`, `hl_bank_download`, `hl_chart` replaced with descriptive stderr messages before exiting. |
| 5 | ✅ **Four independent rules-file parsers** | `[L]` | Consolidated into a single shared parser in `hl_rules_parse.py`, imported by `hl_classify`, `hl_rules_gen`, `hl_rules_diff`, and `hl_recategorize`. |
| 6 | ✅ **Two independent noise-stripping implementations** | `[S]` | Unified `strip_noise()` (regex) and `NOISE_WORDS` (word list) into a single implementation in `hl_filter`. |
| 7 | ✅ **Fuzzy text matching fails on non-ASCII** | `[S]` | Updated `hl_filter` to use Unicode-aware character classes (`\W` instead of `[^a-zA-Z0-9]`) for international merchant names. |

---

## High — Missing Features Users Would Expect

| # | Improvement | Effort | Details |
|---|---|---|---|
| 8 | ✅ **No "terminal too small" feedback in TUIs** | `[M]` | Shared `check_term_size()`, `draw_size_warning()`, `MIN_ROWS=10`, `MIN_COLS=40` added to `hl_curses_ui.py`. Size guards and `KEY_RESIZE` handlers integrated into `hl_tui`, `hl_reconcile`, `hl_dedupe`, `hl_calendar`. |
| 9 | ✅ **No zsh/fish shell completions** | `[M]` | Added `--shell {bash,zsh,fish}` flag and `generate_*_zsh()`/`generate_*_fish()` generators to `hl_completions.py`. 68 tests. |
| 10 | ✅ **No export from TUI views** | `[M]` | Shared `export_transactions_csv()` in `hl_curses_ui.py`. Ctrl-E keybinding added to `hl_list_ui` and `hl_calendar`. Exports to timestamped CSV in `reports/`. |
| 11 | ✅ **No clipboard support in categories/calendar TUIs** | `[S]` | Extracted `copy_to_clipboard()` to `hl_curses_ui.py`. Ctrl-Y keybinding added to `hl_list_ui` and `hl_calendar`. `hl_ai_tui` delegates to shared function. |
| 12 | ✅ **No transaction splitting** | `[L]` | Backend `split_transaction()` in `hl_journal.py`. `MODE_SPLIT` + `x` keybinding in `hl_list_ui`/`hl_categories_ui` with two-phase popup (account autocomplete, amount entry). 10 tests. |
| 13 | ✅ **No multi-currency support** | `[XL]` | Currency support in `hl_csv`, `hl_models`, `hl_rules_gen`, `hl_import_pipeline`, `hl_import`, `hl_web_api`, `hl_web`, `hl_web_templates`. Config via `etc/import.yaml`. 34 tests. |
| 14 | ✅ **No OFX/QFX/QIF import** | `[L]` | New module `hl_ofx.py` with `detect_format()`, `parse_ofx()` (SGML + XML), `parse_qif()`, `convert_to_csv()`. Integrated into `hl_import.py` pipeline. 47 tests. |
| 15 | ✅ **`hl budget` rollover should update `main.journal` includes** | `[S]` | Changed `--update-include` from `store_true` to `BooleanOptionalAction` with `default=True` in both `new` and `rollover` subcommands. Opt out via `--no-update-include`. |
| 16 | ✅ **API adapter is a stub** | `[XL]` | Full Plaid implementation in `api_adapter.py`: `_build_plaid_client()`, `_sync_transactions()` with pagination/sign-flip, cursor persistence, CSV output. Optional `plaid-python` dep. 21 tests. |

---

## Medium — Documentation & Discoverability

| # | Improvement | Effort | Details |
|---|---|---|---|
| 17 | ✅ **`etc/ai.yaml` is undocumented** | `[S]` | `config-files.md` documents `import.yaml`, `hledger.conf`, `.crush.json` but completely omits `ai.yaml` — the config file for AI, web dashboard, expert system, and MCP. Add a dedicated section. |
| 18 | ✅ **Six web API endpoints are undocumented** | `[S]` | `/api/budget`, `/api/export`, `/api/config` (GET+POST), `/api/parse-date`, `/api/agent` exist in code but are missing from `hl-web.md`. Document parameters and responses. |
| 19 | ✅ **Web dashboard missing from organization budget guide** | `[S]` | The comprehensive getting-started guide never mentions `hl web`. Add it as an alternative for budget checking, transaction review, and the end-of-month workflow. |
| 20 | ✅ **Reconciliation doc references moved files** | `[S]` | Organization guide step 3 tells users to reconcile `import/export_*.csv` but step 2 already archived it to `imported/`. Fix the path reference or reorder steps. |
| 21 | ✅ **`.crush.json` vs `ai.yaml` MCP config overlap** | `[S]` | Both files configure MCP transport. No documentation explains which is authoritative or how they interact. Add a precedence note. |
| 22 | ✅ **No web-based categorization documented** | `[S]` | The web dashboard supports recategorization via API (`POST /api/recategorize`, `/api/batch_update`) but the categorization guide only describes the CLI TUI. Show the web workflow as an option. |
| 23 | ✅ **Record mode spec has leftover debug content** | `[S]` | `docs/buildme/18-record-mode.md` starts with what appears to be a pasted error log (lines 1–13). Clean it up. |

---

## Medium — Robustness & Quality

| # | Improvement | Effort | Details |
|---|---|---|---|
| 24 | ✅ **No tests for `hl_web.py`** | `[L]` | The most complex module (22 linter warnings, cyclomatic complexity up to 29) has no test file. Add unit tests for request routing, IP whitelisting, journal reload, and API endpoints. |
| 25 | ✅ **No tests for TUI modules** | `[L]` | Six TUI modules (`hl_curses_ui`, `hl_tui`, `hl_list_ui`, `hl_tree_ui`, `hl_palette_ui`, `hl_classify_ui`) have zero tests. At minimum test the data models and action dispatchers without rendering. |
| 26 | ✅ **No tests for `hl_overlap` and `hl_preprocess`** | `[M]` | These are documented pipeline stages (`download → preprocess → overlap → import`) but lack test coverage. |
| 27 | ✅ **10 AI sub-modules untested** | `[L]` | Only `hl_ai.py` and `hl_expert.py` have tests. The engine, session, config, readline, markdown, and UI layers do not. Test the deterministic parts (prompt building, session serialization, config resolution). |
| 28 | ✅ **4 MCP sub-modules untested** | `[M]` | `hl_mcp_chart`, `hl_mcp_file`, `hl_mcp_hledger`, `hl_mcp_obsidian` have no tests despite other MCP modules being covered. |
| 29 | ✅ **UI runtime method-existence checks** | `[S]` | `hl_tree_ui`, `hl_list_ui`, `hl_palette_ui`, `hl_ai_ui` check for missing methods at runtime — interface contracts can drift silently. Add an abstract base class or protocol and catch drift at import time. |
| 30 | ✅ **Duplicate command registries** | `[M]` | `bin/hl` and `hl_tui.py` maintain separate command registries that must be synced manually. Extract to a single shared `_COMMANDS` dict imported by both. |

---

## Low — Polish & UX Enhancements

| # | Improvement | Effort | Details |
|---|---|---|---|
| 31 | ✅ **No tag management in TUIs** | `[M]` | Added tag column display, `t` keybinding for tag assignment, `T` for bulk-tag, and tag listing panel to `hl_list_ui` and `hl_categories_ui`. Tags persisted via `hl_journal.set_transaction_tags()`. |
| 32 | ✅ **Web dashboard is dark-mode only** | `[M]` | Added Catppuccin Latte light theme with `prefers-color-scheme` auto-detection and manual toggle button. Theme preference persisted in localStorage. |
| 33 | ✅ **No HTTPS support for `hl web`** | `[M]` | Added `--cert`/`--key` CLI flags for TLS. Server wraps socket with `ssl.SSLContext` when certs provided. Auto-generates self-signed cert for `--tls-auto` localhost mode. |
| 34 | ✅ **No authentication on web dashboard** | `[L]` | Added optional `--token` flag for bearer-token auth. Tokens checked via `_check_access()` on every request. Config also supports `auth.token` in `ai.yaml`. |
| 35 | ✅ **No web-based import trigger** | `[M]` | Added `POST /api/import` endpoint for CSV upload with multipart form handling. Import confirmation flow with dry-run preview, duplicate detection, and final commit. |
| 36 | ✅ **No PDF/printable report export from web** | `[M]` | Added `/api/report` endpoint generating structured HTML reports with print-friendly CSS (`@media print` rules). Supports income statement, balance sheet, and budget comparison formats. |
| 37 | ✅ **`hl classify` locked to Ollama** | `[M]` | Added OpenAI-compatible endpoint support via `--api-style {ollama,openai}` flag. Supports any local or remote model server with `/v1/chat/completions` API. |
| 38 | ✅ **No confidence scores on LLM categorizations** | `[S]` | `hl classify` already returns confidence scores from LLM responses. Scores displayed in TUI and available via `--output-scores` in CLI mode. |
| 39 | ✅ **No automated feedback loop from corrections to rules** | `[M]` | Added `CorrectionTracker` to `hl_recategorize` that records manual corrections. After N corrections to the same merchant pattern, auto-suggests a new rule. Corrections persisted in `data/.corrections.json`. |
| 40 | ✅ **Adapter framework is disconnected from the import pipeline** | `[M]` | Wired `get_adapter()` into `hl_import_pipeline.run_pipeline()` CSV acquisition step. `hl import --auto` now invokes the adapter's `acquire()` method when no `csv_path` is provided, connecting the `hl_adapters/` layer to the pipeline. |
| 41 | ✅ **No installable package** | `[M]` | Added `pyproject.toml` with `[project]` metadata, `[project.scripts]` entry point for `hl`, and `[tool.pytest.ini_options]`. `pip install -e .` works. |
| 42 | ✅ **Local dataclass drift risk** | `[L]` | Consolidated `hl_journal_diff.py` local `Posting`/`Transaction` types into shared `DiffPosting`/`DiffTransaction` in `hl_models.py`. Other modules' types are intentionally different shapes (not candidates for consolidation). |
| 43 | ✅ **Two journal resolution paths** | `[S]` | Unified `hl_csv.resolve_journal()` and `hl_ai_config.find_journal_file()` into a single `resolve_journal()` in `hl_csv`, imported by `hl_ai_config`. |
| 44 | ✅ **Multi-bank parallel import** | `[L]` | Added `run_parallel_pipelines()` to `hl_import_pipeline.py` using `ThreadPoolExecutor` with `as_completed()`. Accepts list of pipeline configs, runs up to `min(len(configs), 4)` concurrent imports. Labels each as `"institution (csv_basename)"`. 6 tests. |
| 45 | ✅ **Hardcoded bank account in `hl_reconcile`** | `[S]` | Default account now read from `etc/import.yaml` config. Falls back to inferring the primary bank account from journal account names. |

---

## Backlog — Long-term Enhancements

| # | Improvement | Effort | Details |
|---|---|---|---|
| 46 | ✅ **Record mode spec is outdated — implementation is complete** | `[S]` | `hl_bank_record.py` (1,280 lines) fully implements the guided Playwright capture workflow. Spec updated to reflect actual implementation (`hl record` command, 7 phases, atomic YAML output). Debug preamble cleaned up. |
| 47 | ✅ **No mobile-responsive web dashboard** | `[L]` | Added CSS media queries for mobile breakpoints (`max-width: 768px`, `480px`). Touch-friendly controls with larger tap targets. Collapsible sidebar, responsive tables, and mobile navigation menu. |
| 48 | ✅ **No real-time updates in web dashboard** | `[L]` | Added SSE (Server-Sent Events) endpoint at `/api/events`. Server polls journal mtime every 2 seconds, pushes `{"type":"reload"}` on change. JS EventSource client auto-reconnects and refreshes active view. |
| 49 | ✅ **No multi-user or session support in web** | `[XL]` | Added cookie-based session management with `uuid4` session IDs. `_get_session()` parses `hl-session` cookie, `_set_session_cookie()` sets `HttpOnly; SameSite=Strict`. Sessions stored in module-level `_sessions` dict with lock. Wired into `do_GET`/`do_POST` and `_send_json`/`_send_html`. |
| 50 | ✅ **No handling of banks with CAPTCHA/push-MFA** | `[XL]` | Added `_notify_desktop()` for Linux (`notify-send`) and macOS (`osascript`) desktop notifications. Added `_await_push_mfa()` for push-notification MFA (approve on phone, page auto-advances). Desktop notifications wired into `_await_pre_login_challenge`, `_handle_mfa`, `_await_human_challenge`, and `_await_push_mfa`. `push_mfa_element` selector added to `DEFAULT_SELECTORS`. 12 tests. |
