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
