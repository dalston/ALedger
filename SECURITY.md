# SECURITY — ALedger

## New path (`aledger`, this PR) — defaults

| Control | Default |
|---|---|
| Web bind | `127.0.0.1` only |
| Web auth | Bearer token required; per-install token in `$ALEDGER_DATA/config/.web-token` (mode 0600), or `ALEDGER_WEB_TOKEN` |
| Web writes | Read-only API in v0.2 (no mutating endpoints) |
| ACL | Deny by default; per-organization owner/editor/viewer; no cross-organization reads |
| Journal writes | Atomic only (`core.atomic`: temp + fsync + rename), mode 0600 |
| Money | `Decimal` only; unparsable amounts raise, never silently become 0 |
| AI | Local Ollama only, optional; no cloud, no API key in repo |
| systemd | Installed unit is NOT enabled on boot |
| MCP | stdio only, sandboxed to `$ALEDGER_DATA` (see threat model below) |

## Journal editing (`aledger edit`, web Journal view) — threat notes

Raw file access is the widest surface in the product: tree, editor,
and quickfix over `$ALEDGER_DATA`. Controls:

| Control | Behaviour |
|---|---|
| ACL (web) | Journal view raw read/write: organization owner/editor only; viewer read-only, enforced server-side. No cross-organization paths. |
| Path confinement | Every path resolves inside the organization root (web) / data root or `--organization` root (console). Absolute paths outside, `..`, and symlink escapes are refused before read/write. Console `aledger edit FILE` outside the root is a coded `bad-input` error. |
| Secret exclusion | `.web-token`, `users.yaml`, `.env`, `*.pem`, `*.key` never appear in tree or quickfix and are never served/opened: console refuses the FILE argument; inside vim they open read-only with a warning; web returns 403/404 without content. |
| Writes (web) | Through the shared file service only: atomic (temp + fsync + rename), mode 0600, backup before write. |
| Writes (console) | Vim writes in place (not atomic); session sets `backup` + `backupcopy=yes` (original inode/mode preserved), backups/swap/undo in the cache dir (`~/.cache/aledger`), never the data dir. A crash mid-write can truncate; recover from the cache backup. |
| Lint/quickfix | Messages carry file/line/col/code only — never journal line content, descriptions, or amounts. |
| `--ignore-errors` | Session flag file in the cache dir; visible in-editor; removed on exit / `--no-ignore-errors`. Suppresses auto-jump only, never lint output or ACL. |
| vim runtime | `share/vim/` is in-repo, self-contained, no plugin downloads, no absolute paths; same files feed console nvim/vim and web vim.wasm. |

Residual: console editing is local trust (whoever runs `aledger
edit` already has shell + data-dir access); confinement there is
accident-prevention, not a boundary. The web ACL is the boundary.

## MCP server (`aledger mcp-server`, `lib/aledger/mcp/`) — threat model

Transport: newline-delimited JSON-RPC 2.0 over **stdio only** — no
network listener, no auth token. The client is a local process the
user configured (e.g. Claude Desktop); whoever can spawn the server
already has the user's shell. The threat model is therefore a
*prompt-injected or careless LLM client*, not a remote attacker:
confinement limits what tool calls can reach even when the model is
manipulated by journal descriptions, imported CSVs, or web content.

| Control | Behaviour |
|---|---|
| File confinement | `read_file`/`write_file`/`append_file` resolve through `mcp/sandbox.py` only: paths are confined to `$ALEDGER_DATA`; absolute paths outside, any `..` component, `~`, and any symlink component below the root are rejected, and the realpath must still be inside. Reads/appends use `O_NOFOLLOW` + regular-file check. |
| Secret files | Hidden/secret-looking components (`.web-token`, `.env`, `*.pem`, `*.key`, `*secret*`, `*credential*`, …) are denied even inside the data dir, so the web token under `config/` cannot leak to the model. |
| Size caps | Read ≤ 1 MB, write/append content ≤ 256 KB, request line ≤ 1 MB, hledger output ≤ 200 KB. |
| Write gate | `write_file`/`append_file` refuse unless `confirm` is exactly JSON `true`; writes are atomic (`core.atomic`, mode 0600). |
| hledger query | argv list only, never a shell. Subcommands allowlisted (`bal`, `reg`, `print`, `check`, `accounts`); flags allowlisted (`--begin`, `--end`, `--period`/`-p`, `--depth`) with regex-validated values; `-f`/`--file`, `-o`/`--output`, `--rules-file` and every other flag are rejected. The journal path is injected by the server (`-f <organization journal>`), query terms are single argv entries (never split on whitespace) matching a strict pattern. Environment scrubbed to `PATH` + `HOME=$ALEDGER_DATA`; 30 s timeout; missing binary is a coded `hledger_not_found` error, not a crash. |
| Argument hygiene | Unknown tool arguments are rejected; organization ids are slug-validated; error messages carry stable codes, never financial data or echoed input. |
| Logging | stderr logs tool name + outcome code only — never arguments, paths, descriptions, or amounts. stdout is protocol-only. |

Residual risks (accepted, documented):

- **stdio is local trust.** There is no authentication and no
  per-organization ACL on MCP: a client that can spawn the server can
  read any organization's journal/balances under `$ALEDGER_DATA` and,
  with `confirm=true`, write any non-secret file there — including
  overwriting a journal. Do not wrap the server in a network
  transport without adding auth + ACL first.
- **`confirm=true` is client-supplied, not human approval.** It stops
  accidental/partial writes, not a hostile or fully prompt-injected
  client. Human approval, if wanted, belongs in the MCP client's
  tool-permission UI.
- **TOCTOU:** a local process that can already write `$ALEDGER_DATA`
  could race directory components between check and open; the final
  component is protected (`O_NOFOLLOW`, atomic rename), intermediate
  ones are not fully. Same local-trust boundary as above.
- **hledger itself** parses the journal (includes, directives); the
  allowlist constrains flags/terms, not hledger's own parser bugs.
  Keep hledger updated.
- Tool *results* necessarily contain financial data — that is the
  product. What the client/model does with them (cloud LLM context,
  transcripts) is the user's configuration choice; prefer local
  models for sensitive organizations.

Attack cases for every control above: `tests_new/test_mcp.py`
(traversal, symlink escape, secret files, flag injection, confirm
gate, no-shell grep over the package).

## Legacy path (`lib/hl/`, `hl web`, workflows, MCP) — KNOWN ISSUES, do not expose

Audit: `docs/audit-2026-12-10.md` (summary below). The legacy web server is
NOT the deployed path in this PR and must not be exposed to a network until
these are fixed:

| # | Issue | Location |
|---|---|---|
| S1 | Web auth optional; default bind `0.0.0.0`, no token by default | `lib/hl/hl_web.py` |
| S2 | Most mutating web endpoints not gated by Edit Mode | `hl_web.py:do_POST` |
| S3 | Workflows run `subprocess(shell=True)`; creatable via web API | `hl_workflow.py`, `hl_web.py:/api/workflows` |
| S4 | MCP file tools: no sandbox / path-traversal check | `hl_mcp_file.py`, `hl_mcp_obsidian.py` |
| S5 | LLM-controlled hledger flag injection via `shlex.split(query)` | `hl_mcp_hledger.py` |
| S6 | IP whitelist weak; no rate limiting; TLS opt-in only | `hl_web.py` |
| S7 | Web sessions never expire server-side; cookie has no `Secure` flag | `hl_web.py` |
| S9 | `/api/import` takes arbitrary filesystem paths from the request | `hl_web.py:/api/import` |
| S10 | Bank-download filename not sanitised for `../` | `hl_bank_download.py` |
| S15 | Undo token is guessable (`basename:line`) | `hl_web_api.py` |

## Reporting

- Never commit real data, credentials, tokens, or `$ALEDGER_DATA` contents.
- Secrets: env vars or `$ALEDGER_DATA/config/.web-token` only. Never in git.
- Bank passwords: prompted via `getpass` per run, never stored (legacy
  bank-download behaviour, kept).
