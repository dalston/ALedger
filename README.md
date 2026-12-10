# ALedger — plaintext home finance on hledger

| Item | Detail |
|---|---|
| What | Home financial tracking / budgeting / forecasting / importing / categorising |
| Backend | Plaintext `.journal` files (hledger). No database. hledger must always read the data. |
| Interfaces | CLI (`aledger`), TUI (`hl`), Web/API (`aledger web`), MCP (`hl mcp-server`) |
| AI | Local Ollama, optional only. Rules/heuristics are the unbreakable core. |
| Data | `$ALEDGER_DATA` (default `$HOME/.aledger/`). Household data never in the repo. |
| Money | `Decimal` only. Multi-currency (USD default, ILS, BTC, …). Display conversion never rewrites the journal. |

## Quick start

```bash
git clone https://github.com/dalston/ALedger.git
cd ALedger
pip install -e .                 # core deps (pyyaml)

# First run — pick one:
bin/aledger quickstart statement.csv   # new household from a bank CSV (preview only)
bin/aledger init --example             # synthetic 6-month household (164 txns)
bin/aledger init --empty               # empty journal + commented rules/budget templates

bin/aledger status               # config, data root, journal, Ollama
bin/aledger doctor               # hledger present? Ollama up? journal found?
bin/aledger check                # parse + balance-check the journal
bin/aledger web                  # web/API on http://127.0.0.1:8080 (token required)
```

No journal yet? `aledger status` says so and prints the fix:

```bash
No journal found at $ALEDGER_DATA/households/household-1/journal/main.journal
aledger init --example --household household-1
aledger quickstart FILE.csv --household household-1
```

## `aledger` commands

| Command | Description |
|---|---|
| `init [--household H] (--example\|--empty) [--force]` | Create household layout; never overwrites an existing journal without `--force` |
| `quickstart FILE.csv [--household H] [--yes] [--learn-rules]` | First import: create layout if missing (asks on TTY, `--yes` if not), preview CSV import |
| `status` | Config, data root, journal path, Ollama endpoint/model |
| `doctor` | hledger / Ollama / journal checks (Ollama down ≠ model missing) |
| `check [--household H]` | Parse journal, verify every transaction balances |
| `import FILE [--household H] [--write] [--learn-rules]` | Prosperity CSV preview (dry-run); `--write` imports atomically (backup, dedupe, archive); `--learn-rules` saves learned rules (explicit permission) |
| `rules list\|show\|generate\|edit` | List/show rules files; `generate --from-journal [--write]` learns rules from journal history; `edit` opens `$EDITOR` |
| `budget init --from D --to D [--period auto] [--write]` | Generate a budget from actuals (fuzzy dates: `last 6 months`, `jan`, `ytd`); `budget show [--month YYYY-MM]` compares budgeted vs actual |
| `remote status\|balance\|transactions\|households\|check\|import` | Workstation client for the container API (`ALEDGER_URL`, default `http://127.0.0.1:8080`) |
| `categorize DESC` | Rules/keyword account for a description |
| `households` | List households under `$ALEDGER_DATA` |
| `web [--port N] [--no-token]` | Web/API server (localhost, token required by default) |
| `--install [--system]` | Install systemd unit — NOT enabled on boot |
| `--uninstall [--system]` | Remove systemd unit (data untouched) |
| `--version` | Version |

Legacy launcher (unchanged in this PR): `bin/hl <command>` — see `AGENTS.md`.

## Docker

```bash
bin/refresh.sh                   # tests + install + build + compose up (one command)
bin/refresh.sh -d                # same, detached; --fast skips tests/install
docker build -t aledger:latest .
docker compose up --build        # web on http://127.0.0.1:8080
```

Permissions: the container entrypoint (`docker/entrypoint.sh`) runs as
root, chowns `$ALEDGER_DATA` to `ALEDGER_UID`/`ALEDGER_GID`
(`UID`/`GID` from your shell in compose), then drops to the `aledger`
user. If the container ever fails with `Permission denied: '/data/config'`,
rebuild (`bin/refresh.sh -d`) — an old image without the entrypoint is
the cause. Last resort on the host: `sudo chown -R $UID:$GID ~/.aledger`.

## Remote workflow (workstation → container)

The container runs the web API (`aledger web`, localhost +
Bearer token); the workstation talks to it with `aledger remote`
(`lib/aledger/remote/` + `lib/aledger/remote_cmd.py`, stdlib only).
Token: `ALEDGER_WEB_TOKEN` env, else `$ALEDGER_DATA/config/.web-token`.

```bash
docker compose up
aledger remote status                    # health + token (masked)
aledger remote balance                   # balances, Decimal per account
aledger remote transactions --limit 10   # newest first
aledger remote households                # households this token may access
aledger remote check                     # health + balance sanity
aledger remote import FILE.csv [--household H]  # token-gated POST /api/import
```

```bash
# systemd (user unit, NOT enabled by default)
bin/aledger --install
systemctl --user enable --now aledger.service   # only when you ask for it
systemctl --user status aledger.service
bin/aledger --uninstall
```

Ollama from Docker: `ALEDGER_OLLAMA_HOST=http://host.docker.internal:11434`
(see `docker-compose.yml`, `.env.example`).

## `$ALEDGER_DATA` layout

| Path | Contents |
|---|---|
| `$ALEDGER_DATA/config/aledger.yaml` | Global config (web, Ollama, currency, default household) |
| `$ALEDGER_DATA/config/users.yaml` | Users + per-household roles (owner/editor/viewer) |
| `$ALEDGER_DATA/config/.web-token` | Per-install web token (mode 0600, created once) |
| `$ALEDGER_DATA/households/<id>/journal/main.journal` | Household entry point |
| `$ALEDGER_DATA/households/<id>/journal/*.journal` | Transactions |
| `$ALEDGER_DATA/households/<id>/rules/` | CSV rules (merchant → category) |
| `$ALEDGER_DATA/households/<id>/import/` | CSVs staged for import |
| `$ALEDGER_DATA/households/<id>/imported/` | Archived CSVs after import |
| `$ALEDGER_DATA/households/<id>/reports/` | Generated reports |
| `$ALEDGER_DATA/households/<id>/config/` `logs/` `cache/` | Per-household config, logs, cache |
| `$ALEDGER_DATA/logs/` `metrics/` `cache/` | Global logs, metrics, cache |

## Import workflow

```bash
# 1. Export CSV from bank → $ALEDGER_DATA/households/<id>/import/
#    Prosperity format: date,description,check_number,amount,balance,order,category
#    date %m/%d/%Y
bin/aledger import $ALEDGER_DATA/households/household-1/import/prosperity.csv
# 2. Review expenses:uncategorized, fix categories, add rules
# 3. Archive CSV to imported/
```

## Multi-currency

| Rule | Detail |
|---|---|
| Default | USD |
| Journal | Native currency per posting (`$`, `₪`, `BTC`, …); never rewritten |
| Display | `aledger.currency.convert(money, "USD")` — new object, input untouched |
| Rates | Pluggable provider; static example rates in `currency/__init__.py` — replace in config |
| Missing rate | Raises `ValueError` — never silently uses 1.0 |

## LLM (Ollama) — optional

| Model | When | Size |
|---|---|---|
| `qwen3:8b` (Q4_K_M) | Default | ~5 GB, 64 GB RAM workstation |
| `qwen2.5:3b` | Fallback (low-end / fast) | ~2 GB |

```bash
ollama pull qwen3:8b
ollama pull qwen2.5:3b   # fallback
curl -s http://127.0.0.1:11434/api/tags | python3 -m json.tool
bin/aledger doctor       # distinguishes: unreachable vs model missing
```

Detail: `docs/llm-selection.md`.

## Testing

```bash
# New core (this PR) — 120 tests, no network, no Ollama, no hledger needed
PYTHONPATH=lib python3 -m pytest tests_new/ -q
# Legacy suite (not run in this PR; old code untouched)
PYTHONPATH=lib python3 -m pytest tests/ -q -m "not tui"
```

Test data (synthetic, 6 months, household of 5, $175k/yr): `data-example/`
— regenerate with `python3 data-example/generate_data_example.py`.

## Docs

| Doc | Contents |
|---|---|
| `AGENTS.md` | Repo guide for humans + AI agents |
| `docs/vibe-coding.md` | Module-size budget, headers, how to add command/plugin/importer |
| `docs/architecture.md` | Packages, `$ALEDGER_DATA`, ACL, currency, plugins, Docker/systemd |
| `docs/llm-selection.md` | LLM choice + Ollama setup |
| `docs/audit-2026-12-10.md` | Prototype audit (security + correctness findings) |
| `SECURITY.md` | Security defaults + known legacy issues |
| `MIGRATION.md` | Old `lib/hl/` → new `lib/aledger/` plan |
| `ASSETS/README.md` | Agent scratch space rules |
