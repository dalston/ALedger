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
bin/aledger status               # config, data root, journal, Ollama
bin/aledger doctor               # hledger present? Ollama up? journal found?
bin/aledger check                # parse + balance-check the journal
bin/aledger web                  # web/API on http://127.0.0.1:8080 (token required)
```

## `aledger` commands

| Command | Description |
|---|---|
| `status` | Config, data root, journal path, Ollama endpoint/model |
| `doctor` | hledger / Ollama / journal checks (Ollama down ≠ model missing) |
| `check [--household H]` | Parse journal, verify every transaction balances |
| `import FILE [--household H]` | Prosperity CSV preview → categorised rows (dry-run) |
| `categorize DESC` | Rules/keyword account for a description |
| `households` | List households under `$ALEDGER_DATA` |
| `web [--port N] [--no-token]` | Web/API server (localhost, token required by default) |
| `--install [--system]` | Install systemd unit — NOT enabled on boot |
| `--uninstall [--system]` | Remove systemd unit (data untouched) |
| `--version` | Version |

Legacy launcher (unchanged in this PR): `bin/hl <command>` — see `AGENTS.md`.

## Docker

```bash
docker build -t aledger:latest .
docker compose up --build        # web on http://127.0.0.1:8080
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
# New core (this PR) — 37 tests, no network, no Ollama, no hledger needed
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
