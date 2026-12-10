# Architecture — ALedger

> Status: implemented in `overhaul/vibe-coding-architecture` (v0.2.0).
> Style: no prose — tables, diagrams, code blocks only.

## 1. Layer diagram

```
┌─────────────────────────────────────────────────────────────────┐
│  Interfaces (thin; no business logic)                           │
│  web/api  ·  cli (bin/aledger)  ·  plugins  ·  legacy hl/tui    │
├─────────────────────────────────────────────────────────────────┤
│  Features (one package per concern, ≤ 300 lines/module)         │
│  budget  ·  forecast  ·  categorize  ·  rules  ·  csv_import    │
│  ai (optional)  ·  auth/acl  ·  currency  ·  systemd            │
├─────────────────────────────────────────────────────────────────┤
│  Core (no journal I/O except atomic.py)                         │
│  core (money, config, paths, atomic)  ·  journal                │
└─────────────────────────────────────────────────────────────────┘
                         │ reads / writes
                         ▼
┌─────────────────────────────────────────────────────────────────┐
│  $ALEDGER_DATA (default $HOME/.aledger/) — plaintext journal    │
│  is the source of truth. No database.                           │
└─────────────────────────────────────────────────────────────────┘
```

| Dependency rule | Detail |
|---|---|
| Interfaces → Features → Core | One-way only; Core never imports Features or Interfaces |
| Features → Features | Only via Core APIs; no direct cross-feature imports |
| Plugins → Core / journal APIs | Never raw file writes; never import from Interfaces |
| Everything → `core.money` | `Decimal` only; `float` for money is a build failure |

## 2. Package map (implemented)

| Package | Responsibility | Lines/module |
|---|---|---|
| `aledger.core` | Money (`Decimal`), config, paths, atomic I/O | ≤ 150 |
| `aledger.journal` | Parse/append/render journal; balance checks (incl. `@` cost) | ~230 |
| `aledger.csv_import` | CSV parse; Prosperity profile | ~90 |
| `aledger.rules` | ONE rules parser; `\|` alternation; bare `account2` default | ~110 |
| `aledger.categorize` | Rules → learned → keyword → (optional LLM suggestion) | ~80 |
| `aledger.budget` | `~ monthly` parse + compare vs actuals | ~90 |
| `aledger.forecast` | Mean of last N full months per account | ~60 |
| `aledger.ai` | Ollama client; distinct unreachable / missing-model errors | ~110 |
| `aledger.auth` | Multi-household ACL (owner/editor/viewer, deny by default) | ~80 |
| `aledger.currency` | Display-only conversion; pluggable rates | ~70 |
| `aledger.plugins` | In-code registry: importer / rates / reporter / categoriser | ~60 |
| `aledger.systemd` | Render/install/uninstall unit; never enables on boot | ~110 |
| `aledger.web` | Read-only stdlib web/API; localhost + Bearer token | ~170 |
| `aledger.cli` | Thin dispatch: status, doctor, check, import, categorize, web | ~170 |

| Legacy (`lib/hl/`, 104 modules) | Status |
|---|---|
| `hl_web_templates.py` (7,356), `hl_report.py` (2,431), `hl_ai_tui.py` (2,253), `hl_calendar.py` (2,218) | Split plan in `MIGRATION.md`; not yet split |
| All other `hl_*` modules | Working via `bin/hl`; migrate one slice per PR |

## 3. `$ALEDGER_DATA` layout (implemented in `core.paths`)

| Path | Contents |
|---|---|
| `$ALEDGER_DATA/` | Data root. Default `$HOME/.aledger/`. Override via `$ALEDGER_DATA` env var. |
| `$ALEDGER_DATA/config/aledger.yaml` | Global config (web, Ollama, currency, default household) |
| `$ALEDGER_DATA/config/users.yaml` | Users + per-household roles (owner/editor/viewer) |
| `$ALEDGER_DATA/config/.web-token` | Per-install web token (0600, created once) |
| `$ALEDGER_DATA/households/<id>/journal/main.journal` | Household entry point (includes only) |
| `$ALEDGER_DATA/households/<id>/journal/*.journal` | Real transactions, chronological |
| `$ALEDGER_DATA/households/<id>/rules/` | CSV parsing config + categorization rules |
| `$ALEDGER_DATA/households/<id>/import/` | CSVs staged for import |
| `$ALEDGER_DATA/households/<id>/imported/` | Archived CSVs after import |
| `$ALEDGER_DATA/households/<id>/reports/` | Generated reports |
| `$ALEDGER_DATA/households/<id>/config/` `logs/` `cache/` | Per-household config, logs, cache |
| `$ALEDGER_DATA/logs/` `metrics/` `cache/` | Global logs, metrics, cache |

```sh
# Resolve the data root (copy/paste)
export ALEDGER_DATA="${ALEDGER_DATA:-$HOME/.aledger}"
ls "$ALEDGER_DATA/households"
```

## 4. Multi-household ACL model (implemented in `auth`)

| Role | Read | Write | Manage members | Delete household |
|---|---|---|---|---|
| `owner` | ✓ | ✓ | ✓ | ✓ |
| `editor` | ✓ | ✓ | ✗ | ✗ |
| `viewer` | ✓ | ✗ | ✗ | ✗ |
| (none) | ✗ | ✗ | ✗ | ✗ |

| Rule | Detail |
|---|---|
| Isolation | Each household has its own data root (§3). No cross-household reads. |
| Enforcement | `ACL.require(user, household, action)` at every API/CLI entry — never client-side only. |
| Default | New household: creator is `owner`; no other members. |
| Storage | `$ALEDGER_DATA/config/users.yaml` (`users: {name: {households: {id: role}}}`) |
| Single-user | No `users.yaml` → local user is owner of the default household only. |

```yaml
# $ALEDGER_DATA/config/users.yaml
users:
  david:
    households:
      household-1: owner
  ashley:
    households:
      household-1: editor
```

## 5. Currency model (implemented in `currency` + `core.money`)

| Rule | Detail |
|---|---|
| Default currency | USD |
| Journal amounts | Stored in the transaction's native currency; never rewritten |
| Display conversion | Converted values are display-only; journal bytes unchanged |
| Money type | `decimal.Decimal` everywhere; `float` forbidden |
| Rounding | Fiat 2 dp; BTC 8 dp |
| Rates | Pluggable provider; static example rates in `currency/__init__.py` — replace in config |
| Missing rate | Raises `ValueError`; never silently uses 1.0 |
| Multi-currency balance | Per-commodity sums; `@` cost postings balance at cost |

```journal
; Journal keeps native currency — conversion never rewrites it
2026-02-20 Gift — Tel Aviv
    assets:cash:ils                        ₪-180.00
    expenses:gifts                          ₪180.00

2026-03-10 BTC purchase
    assets:crypto:btc                      0.005 BTC @ $98,000.00
    assets:bank:savings                    $-490.00
```

## 6. Plugin contract (implemented in `plugins`)

| Item | Detail |
|---|---|
| Discovery | In-code registry (`aledger.plugins.register` / `@hook`). Entry-point discovery is a future option, not yet implemented. |
| Kinds | `importer`, `rates`, `reporter`, `categoriser` |
| Context | Plugins receive plain args (path, description, transactions) — no global state |
| Journal access | Only through `journal` package APIs; plugins never open journal files directly |
| Writes | Read-only by default; writes require `--commit` / `confirmed=true` |
| Unknown plugin | `KeyError` with the available list — fail loudly, never silently skip |

```python
from aledger.plugins import hook

@hook("importer", "mybank")
def acquire(path):
    """(path) -> list[BankRow]."""
    ...
```

## 7. Ollama integration (optional only)

| Rule | Detail |
|---|---|
| Status | Optional. App works fully without Ollama. |
| Core | Expert-system rules (`rules/` + `categorize`) decide categorization. Ollama output is advisory only. |
| Endpoint | `http://127.0.0.1:11434` by default (not `localhost` — avoids IPv6/IPv4 ambiguity) |
| Config | `aledger.yaml`: `ollama.endpoint`, `ollama.model`, `ollama.fallback_model`, `ollama.timeout` |

| Failure mode | Detection | Behaviour |
|---|---|---|
| Ollama unreachable | Connection refused / timeout | `OllamaUnreachable`; continue with rules only |
| Model missing | HTTP 404 from Ollama | `OllamaModelMissing`; suggest `ollama pull <model>`; continue with rules only |
| Other HTTP error | HTTP status attached | `OllamaError(status=…)`; continue with rules only |

```sh
# Check Ollama (copy/paste)
curl -s http://127.0.0.1:11434/api/tags | python3 -m json.tool
ollama list
ollama pull qwen3:8b        # default model
ollama pull qwen2.5:3b      # fallback
bin/aledger doctor          # distinguishes unreachable vs missing model
```

## 8. Docker / systemd

| Item | Decision |
|---|---|
| Image | `python:3.12-slim` + hledger (apt) + `pip install -e .` |
| Data | `$ALEDGER_DATA` mounted as a volume; container never owns the data |
| systemd | Unit ships in `deploy/aledger.service`; install via `bin/aledger --install`; **NOT enabled by default** |
| Ports | Web on `127.0.0.1:8080` only |
| AI | Ollama on the host (`host.docker.internal:11434`) or a second compose service; container works without it |
| Healthcheck | `GET /api/health` (public liveness only, no data) |

```sh
# Build + run (copy/paste)
docker build -t aledger:latest .
docker compose up --build
docker run --rm -p 127.0.0.1:8080:8080 -v "$HOME/.aledger:/data" aledger:latest

# systemd (copy/paste) — NOT enabled by default
bin/aledger --install
systemctl --user enable --now aledger.service   # only when you ask
systemctl --user status aledger.service
bin/aledger --uninstall
```

## 9. Request flows

```
Import:
  CSV in import/ → csv_import.parse → rules.apply → categorize
    → (dedupe) → journal.append (atomic) → archive to imported/

Web read:
  browser → web (localhost + Bearer token) → ACL.require(read)
    → journal.parse → JSON (Decimal as str)

AI assist:
  prompt → ai.ollama (optional) → advisory suggestion
    → rules engine decides → journal unchanged unless user confirms
```

## 10. Compatibility guarantees

| Artifact | Guarantee |
|---|---|
| Existing `*.journal` | Reads identically; new tags are additive comments only |
| Existing `*.rules` | Patterns keep matching; `\|` alternation + bare `account2` default supported |
| `hl` CLI subcommands | All flags keep working; new flags default off |
| hledger | Journal stays stock-hledger-readable; verify with `hledger check` |
| Migrations | Additive schema; no silent upgrades |
