# AI parity — main (legacy `lib/hl`) vs overhaul

Audit 2026-12-22, `main@7e9176c` read-only. Legacy source in tree
is blob-identical to main. No legacy security flaw resurrected:
no shell, no model self-confirm writes, no flag injection, no
unsandboxed files, no plaintext session DB, no float money.
AI is optional local Ollama (`127.0.0.1:11434`, `qwen4:latest`
default, `qwen2.5:3b` fallback named in hints); rules/learned/
keyword heuristics are the core and never need a model.
AI output is always a proposal: Use fills/queues only, writes
need explicit user confirm and are undoable.

## Inventory

| Main feature | Overhaul status | Action |
|---|---|---|
| Chat TUI `hl ai` (tools, 25 rounds) | `aledger chat` curses + `aledger ai` REPL + Web Agent tab; aggregate context only, no tools | Done, safe subset |
| Chat sessions SQLite plaintext | Session history memory/sessionStorage only | Deliberate omission: privacy |
| Slash commands/workflows/sysmon/markdown | `/clear /context /help /quit`; prompt chips web | Partial; sysmon/workflow-AI omitted (stub in main) |
| Accountant derived model | Config model choice only | Omitted: unpinned model, unsafe prompt |
| Categories Ctrl+A suggestion | AI Suggestion in every account drop-down (below) | Done, discoverable |
| Web agent + UI commands | Agent tab chat, proposals Use/Dismiss, no UI-command execution | Done, safe subset |
| Standalone MCP 38 tools unsafe | Sandboxed MCP (allowlist, confirm gate, SECURITY.md) | Done earlier |
| Expert shorthand shell commands | `ai expert` deterministic heuristics, no shell | Done, safe subset |
| Classify cascade CSV/rules/history/LLM | Import + categorize + classify + Accounts queue; LLM proposal-only, never auto-approve | Done |
| Classify/import review TUI | `classify` TUI upgraded (quick-tag `t`, bulk-by-tag `T`, progress) + Web Assign view | Done |
| History/rules learning | Learned rules on explicit confirm only | Done |
| Embeddings similarity (sentence-transformers) | TF-IDF `ai similar --embeddings`, off by default | Done, no model download |
| Embedding rules promotion | Not wired | Omitted: self-referential confidence |
| Forecast/dedupe/overlap heuristics | forecast/recategorize/pipeline commands | Done earlier |
| Entry suggestions/autocomplete | Fuzzy autocomplete everywhere; AI Suggestion beside fields | Done |
| Receipt OCR | `receipt` experimental, tesseract optional | Partial earlier |
| Anomaly (orphaned in main) | `ai anomaly` heuristic, no LLM | Done earlier |
| Prompt categorizer EXECUTE protocol | — | Omitted: prompt-injection execution |
| Improvements feature flags (orphaned) | — | Omitted: no consumers in main |
| External MCP `npx -y` template | — | Omitted: supply-chain execution |
| Insights.md injection | Aggregate context only | Omitted: unbounded injection |

## AI chat

- Web: right-panel Agent tab. Enter send, Shift+Enter newline,
  suggested prompt chips, Clear, Copy answer, spinner + Cancel
  (AbortController; server call may finish, result discarded).
- TUI: `aledger chat` curses; `aledger ai [--ask Q]` REPL kept.
- Sent to model, exactly: your question + last 6 Q/A pairs +
  aggregate summary (txn count, date range, uncategorized count,
  per-commodity asset/liability totals, 12-month income/expense/
  net per commodity, top expense groups). Never descriptions,
  merchants, leaf accounts, per-account balances. Card/long
  digit runs scrubbed. Amounts never summed across commodities.
- Proposals (assign/rule) render Use/Dismiss; Use prefills the
  Assign view or copies a rule for review. Never applied.
- Errors coded: unreachable / model-missing (`ollama pull
  qwen4:latest`, fallback `qwen2.5:3b`) / disabled / other.

## AI Suggestion coverage (account drop-downs)

Sparkle button + proposal chip (confidence, reason, Use fills
only, Dismiss), session cache, scrubbed description + candidate
accounts only:

- Transactions: uncategorized inline editor, Editing From/To,
  inline-edit From/To, Dashboard/right-panel/Calendar rows
- Bulk Edit From + To; Quick Entry Account + From
- Rules single-row + bulk; Import per-row
- Assign rapid-assign card (`Shift+I`)
- TUI classify `i`; CLI `categorize --ai`, `rules suggest`,
  `import --ai-suggest`
- Shortcut: `I` not typing; Alt+I in field (Shift+I empty field
  in auto-attached fields, so typing `income:` is never eaten)
- Not assignment fields, no AI: Rename Old/New, sidebar filter,
  chart By select, column mapping, colour override

## Assign rapid-assign view (Web, shortcut 5)

Nav: Dashboards 1, Budget 2, Burn-down 3, Transactions 4,
**Accounts 5**, Calendar 6, Workflows 7, Rules 8, Import 9,
Files 0. Left Accounts picker panel unchanged.

- Queue card one decision at a time + list mode; suggested
  account prominent (source/confidence), Enter/one-tap accept,
  auto-advance, Skip, Undo, progress n of m + remaining
- Default uncategorized; All / tag filters; unified search;
  period + account filters compose
- Quick temp tags: `tmp-*` journal tags (e.g. `tmp-review`),
  recent-tag row, one-tap tag current/selected, tag chips with
  counts, select-all-tagged, bulk assign, offer remove tag
- Shortcuts as Transactions: j/k/arrows, Space, v visual, E,
  T tag, I AI, s skip, u undo, B bulk, Shift+E, Alt+T,
  Alt+Shift+A. Row Delete stays in Transactions.
- Large screen queue+list; phone (Moto G5 target) single
  column, ≥48px targets, sticky thumb accept/skip/tag bar,
  pinned period bar, no horizontal scroll, portrait/landscape
- TUI parity: `classify` a/e/l/i/Space/A/`/`/u/Delete plus
  `t` quick-tag, `T` bulk-assign-by-tag, progress header

## Ask AI auto-assign (Dec 22, 2026)

- Tray action ✦ Ask AI (`I`) on transaction rows + Accounts queue + Bulk Edit "AI Auto-Assign selected": full current account list is the primary prompt options; new account only if none fits, following lowercase colon-hierarchy naming. Applies at ≥60% confidence (≥80% for a new account); below threshold it only proposes. One undo record per batch; subtle Undo in the status-bar message. Multi-select (Dec 29): every selected entry is determined individually — one model call/session-cache hit and one threshold decision per entry, never one account forced on all — collected, then one commit; the run is a cancellable job with progress n/m in the status bar (cancel before commit writes nothing), per-entry proposals for below-threshold entries, splits skipped, one entry's error never discards the others. Assign top bar/Shift+I, tray Ask AI on a selected row, and Bulk Edit share the runner; Rules bulk and Bulk proposal list per-entry proposals; Import included-rows AI suggests per row.
- From accounts never get AI assistance (no sparkle on any From field; Editing rows use the tray action, not field sparkles).
- Feedback: passive timed status-bar messages (bottom right), never inline coloured text on highlighted rows.
- Import catch-all: `expenses:uncategorized`, never `expenses:household`; legacy rules-file bare-`account2` defaults are ignored on import and flagged in Import preview / Rules footer.
