# ALedger — plaintext home finance on hledger

| Item | Detail |
|---|---|
| What | Home financial tracking / budgeting / forecasting / importing / assigning accounts |
| Backend | Plaintext `.journal` files (hledger). No database. hledger must always read the data. |
| Interfaces | CLI (`aledger`), TUI (`hl`), Web/API (`aledger web`), MCP (`hl mcp-server`) |
| AI | Local Ollama, optional only. Rules/heuristics are the unbreakable core. |
| Data | `$ALEDGER_DATA` (default `$HOME/.aledger/`). Organization data never in the repo. |
| Money | `Decimal` only. Multi-currency (USD default, ILS, BTC, …). Display conversion never rewrites the journal. |

## Quick start

```bash
git clone https://github.com/dalston/ALedger.git
cd ALedger
# No install needed: stdlib only (core.yamlmini replaces PyYAML).
# Optional: pip install -e .  # console script only, no deps

# First run — pick one:
bin/aledger quickstart statement.csv   # new organization from a bank CSV (preview only)
bin/aledger init --example             # synthetic 6-month organization (164 txns)
bin/aledger init --empty               # empty journal + commented rules/budget templates

bin/aledger status               # config, data root, journal, Ollama
bin/aledger demo reset --yes     # reset Demo org to synthetic example data
bin/aledger doctor               # hledger present? Ollama up? journal found?
bin/aledger check                # parse + balance-check the journal
bin/aledger web                  # web/API on http://127.0.0.1:8080 (token required)
# Web Transactions: 'Uncategorized only' button (right of Read-Only,
# shortcut u, ?uncategorized=1) + inline categorize; 'Import CSV'
# Row actions are icons (hover/focus = action + shortcut): E edit,
# T tag, I AI, Delete prompted, Alt+Shift+Delete no prompt (undoable).
# Shift+E toggles Editing mode; selections stay selected across
# mode switches, search refreshes, and reloads (session).
# Space toggles transaction selection; Alt+Shift+A clears filters
# (date kept); Alt+T edits the date range; Alt+[/]/| focus panels
# button opens Import tab (9) — auto/manual account assignment, sample CSV.
# Browser: open http://127.0.0.1:8080/ — a login page asks for the token
# (from $ALEDGER_DATA/config/.web-token); API clients keep using
# Authorization: Bearer <token> and still get 401 JSON without one.
```

## Web interface (original POC parity)

`aledger web` (localhost, Bearer token or login cookie) adopts the
usability and appearance of the original proof of concept: monospace
dark/light/forest themes (forest replaces slate; a saved `slate` preference migrates to `forest`), inverted `hl` header, time-period bar,
Accounts sidebar tree, detail pane (Details/Statistics/
Transactions/Agent; gear right of font −/+ toggles it into
Settings mode, Alt+,; Appearance -> Transaction Colors: 64-entry algorithmic account palette per theme, top-level overrides by index; every table column drag-resizable, persisted), shortcut footer, help overlay (`?`), Quick Entry slide-over
(`n`), edit-mode toggle, toasts. Full inventory:
[docs/web-parity.md](docs/web-parity.md).

Pages (nav order as in the original):

- `/` Dashboards — Overview widgets: Bank Account Balances,
  Summary (selected range: income/expenses/net per commodity,
  transaction + uncategorized counts, delta vs the previous
  comparable range — previous calendar unit for presets,
  equal-length preceding range for custom, none for All/open),
  Period Totals, Top Accounts, Top Payees, plus Years /
  Quarters / Months / Weeks / Days comparison sections
  (Chart default, Table secondary and remembered per section
  in localStorage; bucket/bar/value click → right-panel
  Transactions, account/search/uncategorized filters compose,
  per-commodity). Months use the month name and Weeks/Days
  the weekday name, year subtle in parentheses below,
  numerical identity (2026-11, 2026-W47) on hover and in the
  table. Weekly = 7 days vs same day last week + week vs
  previous week; Monthly = trailing 12 months (+ same-month-
  last-year) and ISO weeks overlapping the month; Quarterly =
  trailing 8 quarters (+ same quarter last year) and 12
  months of the year with quarter subtotals; Yearly =
  trailing 5 years, 4 quarters, 12 months. All Time (and a
  custom range) shows every unit spanned at least twice —
  Years, Quarters, Months, Weeks, full-unit totals — with
  Months grouped by month-of-year (adjacent net bar per year,
  colour = year, year legend; table chronological), Quarters
  grouped likewise over 4 buckets, Weeks over 52. ISO Mon–Sun
  weeks, calendar months/quarters/years, partial current
  bucket marked
- `/budget` Budget vs Actual · `/burndown` Burn-down
- `/transactions` search/account filter, pagination, recategorize
- `/calendar` grid (weekend columns only when needed; <8-day ranges as side-by-side day columns) · `/workflows` list + run (allowlisted)

Routes: pages above · `GET /login` sign-in page · `POST /login`
(JSON `{"token": ...}`, sets an HttpOnly cookie) · `POST /logout` ·
`GET /static/*` (whitelist assets) · `GET /api/health`
(`journal_ok`, transaction count, never raises).
Theme: dark/light/forest cycle in the header, saved as `hl-theme`.
Settings mode (gear) Appearance sub-tab has a background-image
checkbox beside the theme select
(per-theme in-repo SVG art — dark is a colourful nebula space
scene, full-page with a portrait phone variant; light/forest are
subtle tiles — default on, saved as `aledger-background-image`).
Viewer role is read-only, enforced server-side.

No journal yet? `aledger status` says so and prints the fix:

```bash
No journal found at $ALEDGER_DATA/organizations/organization-1/journal/main.journal
aledger init --example --organization organization-1
aledger quickstart FILE.csv --organization organization-1
```

## `aledger` commands

| Command | Description |
|---|---|
| `init [--organization H] (--example\|--empty) [--force]` | Create organization layout; never overwrites an existing journal without `--force` |
| `quickstart FILE.csv [--organization H] [--yes] [--learn-rules]` | First import: create layout if missing (asks on TTY, `--yes` if not), preview CSV import |
| `status` | Config, data root, journal path, Ollama endpoint/model |
| `doctor` | hledger / Ollama / journal checks (Ollama down ≠ model missing) |
| `check [--organization H]` | Parse journal, verify every transaction balances |
| `edit [FILE] [--ignore-errors] [--lint-only] [--print-vimscript]` · `lint` | Journal Editing IDE: nvim/vim (tree + quickfix + syntax, auto-jump first error) / lint only; web: Files view (`/files`; `/journal` redirects). `lint --fix` auto-fixes date order. [docs/journal-editing.md](docs/journal-editing.md) |
| `import FILE [--write] [--learn-rules] [--map FIELD=COLUMN] [--date-format FMT] [--bank-account ACCT] [--ai-suggest]` | Bank CSV (Prosperity + generic header-mapped) preview; `--write` imports atomically (backup, dedupe, archive); `--learn-rules` explicit permission; `--ai-suggest` preview-only AI proposals, never applied. Web: Import tab (9) Upload (default) / Imports (pick from org `import/`, archived to `imported/` on confirm) tabs, preview, confirm, undo |
| `rules list\|show\|generate\|edit` | List/show rules files; `generate --from-journal [--write]` learns rules from journal history; `edit` opens `$EDITOR` |
| `budget init --from D --to D [--period auto] [--write]` | Generate a budget from actuals (fuzzy dates: `last 6 months`, `jan`, `ytd`); `budget show [--month YYYY-MM]` compares budgeted vs actual |
| `remote status\|balance\|transactions\|organizations\|check\|import` | Workstation client for the container API (`ALEDGER_URL`, default `http://127.0.0.1:8080`) |
| `categorize DESC [--ai] [--allow-new] [--json]` | Rules/keyword account; `--ai` local-AI proposal only. Also `rules suggest PATTERN`; TUI classify `i`; Web Ask AI tray action auto-assigns To account (60%+ confidence, 80%+ new account; From never AI-assisted); AI Suggestion in Bulk Edit / Rules / Import / Assign / Quick Entry To fields — never beside a transaction-row Account field, tray Ask AI only (docs/ai-parity.md) |
| Web Rules tab (`8`) | GUI rules editor: Search → file dropdown → Save (dirty only, diff preview, undo); fuzzy autocomplete, new accounts, Ctrl/Shift multi-select + bulk assign account, Esc reverts. Read-Only toggle = view-only; Editing edits pattern, account, comment, and priority (row order); Matches is derived |
| `accounts [--list] [--rename OLD NEW --yes] [--merge OLD NEW --yes]` | Account tree TUI (curses; legacy alias `categories`); `--list` prints tree + balances; rename/merge rewrite journal postings + rules (backup, re-parse) |
| `calendar [--print [YYYY-MM]] [--day YYYY-MM-DD]` | Month-view TUI (curses) with per-day expense totals; `--print` / `--day` are headless |
| `classify [--list] [--dry-run] [--apply N --account ACCT [--learn] --yes]` | Uncategorized queue TUI (curses) with categoriser suggestion + confidence; `--learn` saves a learned rule only on confirmation |
| `chat` / `ai [--ask Q]` | AI chat TUI / REPL (local Ollama optional, aggregate context only, proposals never auto-apply); Web Agent tab same service. `t` quick-tag, `T` bulk-assign-by-tag in classify |
| Web Assign tab (`5`, `/assign`; `/accounts` redirects) | Rapid-assign queue right of Transactions: type to assign (field clears, starts `expenses:` + typing, fuzzy autocomplete, Enter assigns selected/current, Esc reverts field/Quick Tag), Ask AI (`Shift+I`; multi-select entries determined individually per entry, progress + Cancel, one Undo), Note (`Shift+N`; row Note action `N` elsewhere, stored as `# NOTE:` lines after the header), quick `tmp-*` tags, progress. Dec 29 streamline: search row + ONE assignment bar (account/quick-tag/actions/selection) float together sticky across the top; transaction list alone spans the full center panel (duplicate selected card removed); one account field assigns current or selected (Accept label shows count). Search bar floats sticky + compact at the top of every search view (Dashboards/Budget/Burn-down/Transactions/Assign/Calendar/Workflows/Rules; Import/Files have no search); header -> period -> search stack, content scrolls beneath. Nav: Transactions 4, Assign 5, Calendar 6, Workflows 7, Rules 8, Import 9, Files 0. Assign + Rules list navigation: ↑/↓, PgUp/PgDn (visible-row page), Home/End, j/k, gg/G, Ctrl+D/U half-page, Ctrl+F/B page — never while typing in a field. Rules: inline editing (click/Enter, Tab field-to-field, Esc revert), selecting rule(s) shows related transactions live in the right-panel Transactions tab, ✦ Ask AI analyzes uncategorized in scope for suggested new/extended rules (accept into unsaved state, Save diff writes; heuristic fallback labelled non-AI) |
| `forecast [--months N] [--json]` | Mean monthly spend per account, per commodity |
| `budget rollover --from YYYY-MM --to YYYY-MM [--yes]` | Materialise a month budget file from the recurring/from-month budget (`--yes` = overwrite, backup) |
| `recategorize [--dry-run] [--yes] [--all] [--learn] [--json]` | Re-apply categoriser; dry-run default; correction history (hash only) in org `config/corrections.jsonl` |
| `reconcile\|dedupe\|overlap\|merge\|preprocess\|latest\|journal-diff\|rules-diff\|ofx FILE [--json]` | Import pipeline (also `pipeline <cmd>`); writes need `--write/--out` + `--yes`; OFX/QFX preview/import with FITID dedupe |
| `report [--month YYYY-MM\|--year YYYY] [--format csv\|tsv\|json\|table]` | Income/expense/balances, spreadsheet-friendly |
| `chart [--months N] [--format terminal\|svg] [--out FILE]` | Monthly income vs expenses |
| `tax-export --year YYYY [--format csv\|json]` | Yearly totals by account group (not tax advice) |
| `burndown [--month YYYY-MM] [--format table\|json\|csv]` | Daily cumulative spend vs budget pace |
| `entry add\|list\|edit\|delete\|undo\|tag\|untag` | Manual entries + tags (`; tag:foo`); mutations need `--yes`; web: `POST/PATCH/DELETE /api/entry[/<n>]`, undo, tags (owner/editor only) |
| `ai [--ask Q] \| ai expert NAME \| ai anomaly \| ai similar DESC --embeddings` | Optional Ollama chat (aggregate context only); expert/anomaly are deterministic heuristics; embeddings off by default |
| `mcp-server` | Sandboxed MCP stdio server: file tools confined to `$ALEDGER_DATA`, hledger allowlist, write confirm gate (SECURITY.md) |
| `balance [--account PREFIX] [--json]` · `status/check --json` | Scriptable read output (Decimal strings, per commodity) |
| `git init\|status\|commit\|log` | Version `$ALEDGER_DATA` (token never tracked) |
| `backup [--out FILE]` · `restore FILE --yes` | tar.gz + SHA-256 manifest; `.web-token` excluded; restore verifies + backs up current first |
| `completions bash\|zsh` | Shell completions for all commands |
| `workflow list\|add\|run\|schedule` | Allowlisted aledger steps only, never shell, never web-creatable; schedule writes unit text, enables nothing |
| `template list\|add\|apply\|delete` | Recurring entry templates |
| `bank status\|plaid-sync\|download` | EXPERIMENTAL: Plaid mapping (creds via env, dry-run default), Playwright download (getpass only) |
| `receipt add FILE [--yes]` · `receipt list` | EXPERIMENTAL OCR (tesseract if present); stored under org `receipts/YYYY/`, entry tagged `tag:receipt` |
| Dashboard edit | Add/edit/tag/undo entries, rename account, batch recategorize (dry-run + confirm), calendar view; viewer read-only (server-enforced) |
| `organizations` | List organizations under `$ALEDGER_DATA` |
| `web [--port N] [--no-token] [--single-user]` | Web/API server (localhost, token required by default; `--single-user` is testing only: bypasses user management + token auth, local owns every org) |
| `--install [--system]` | Install systemd unit — NOT enabled on boot |
| `--uninstall [--system]` | Remove systemd unit (data untouched) |
| `--version` | Version |

Errors are one line, coded, no prose: `aledger: <code>: <message> (hint: <fix>)`.
Web/API errors: `{"error": "<code>", "message": "...", "hint": "..."}` with
400/403/404/409/422/500 as fits; browser page loads get an HTML error page.
Every caught web error logs one redacted line to stderr — `docker logs
aledger` shows `<time> aledger-web GET /path 422 bad-journal JournalError`.
`-v` / `--verbose` (or `ALEDGER_VERBOSE=1`) adds resolved paths, config/token
sources (never the token value), timings, and tracebacks. Logs never contain
passwords or specific financial data (descriptions, amounts, accounts).
Journal broken? `/api/health` reports `status: degraded` + `journal_error`;
fix the reported line or restore the newest `.bak` beside the journal.

Legacy launcher (unchanged in this PR): `bin/hl <command>` — see `AGENTS.md`.

## Search

Live filtering in the search box (`/` focuses, `Esc` clears):

```
walmrt              fuzzy term (approximate substring)
amzn mktp           unquoted spaces split terms; ALL must match
"amazon mktp"       exact phrase ('...' also)
/wal.*t|target/     extended regex; flags i,m,s,c after (i default)
PAY -PAYPAL         -term excludes to next unquoted space
                    (-"exact phrase", -/regex/ also; --term too)
$5.99               amount column, absolute value either sign
-$5.99 / +$5.99     amount column, exact signed value
--$5.99             exclude that amount (-$ is signed, above)
walmrt -$5.99 -"gift card"   combined
```

Case-insensitive, live/dynamic in every search field: global
search (all views), Rules search ($ = match count), Accounts
filter ($ = balance), account autocomplete (special syntax
filters the list), TUI classify (`/`), `classify --search`,
`?search=`. ₪/€/£/BTC/USD amount terms too. Lone `-`/`$` while
typing is ignored; invalid regex/amount keeps last valid results.
Fields: description, accounts, comments/tags, date, amount.

## Docker

```bash
bin/refresh.sh                   # ssh-agent/key + git pull + tests + install
                                 # + take running container down + build + up
bin/refresh.sh -d                # same, detached; --fast skips tests/install
bin/refresh.sh --no-ssh --no-pull  # skip ssh-agent/ssh-add and git pull
bin/refresh.sh --diagnose        # container/journal/AI/build-network verdicts + one next command (no rebuild)
docker build -t aledger:latest .
docker compose up --build        # web on http://127.0.0.1:8080
```

Build network: `bin/refresh.sh` tries to install the extras
(hledger + python3-yaml from the Debian repos) with working
network, escalating automatically and failing fast (apt timeouts
capped ~15s, 1 retry, ForceIPv4):

1. extras build on the default bridge network
2. extras build with `--network=host` (host DNS/wifi path)
3. network-free build + loud warning — the app always runs
   (stdlib-only; hledger binary optional, built-in
   parser/reports/check are core)

Why: on openSUSE Tumbleweed with default `zypper install docker`
(residential wifi, no proxies) the host reaches repos fine but
the build-container bridge often cannot (DNS/IPv6), so
`apt-get update` hung ~360s and then could not locate packages —
the apt index never downloaded. Host-network retry is the usual
fix. Base stays Debian `python:3.12-slim` (pinned Python, small,
known packages); an openSUSE base would need zypper over the
same broken bridge and fail identically. See Dockerfile header.

```bash
bin/refresh.sh -d                # auto-escalate as above
bin/refresh.sh -d --no-extras    # skip apt: network-free build
bin/refresh.sh -d --with-hledger # force extras; fail if apt cannot
bin/refresh.sh -d --build-network-host  # host network first
bin/refresh.sh --diagnose        # overall verdict: container, journal, AI, build network, next command
docker build -t aledger:latest . # manual: network-free
docker build --network=host --build-arg INSTALL_EXTRAS=1 -t aledger:latest .
ALEDGER_INSTALL_EXTRAS=1 ALEDGER_BUILD_NETWORK=host docker compose up --build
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
aledger remote organizations                # organizations this token may access
aledger remote check                     # health + balance sanity
aledger remote import FILE.csv [--organization H]  # token-gated POST /api/import
```

```bash
# systemd (user unit, NOT enabled by default)
bin/aledger --install
systemctl --user enable --now aledger.service   # only when you ask for it
systemctl --user status aledger.service
bin/aledger --uninstall
```

Ollama from Docker: `bin/refresh.sh` auto-detects the host
Ollama port and bind (`ALEDGER_OLLAMA_HOST` / `OLLAMA_HOST`
env, config endpoint, `ss` listening socket — IPv4/IPv6/
wildcard binds, process column optional — else 11434, with a
curl `/api/tags` loopback fallback when `ss` misses it;
`--diagnose` prints the raw `ss` line or which fallback fired).
Inside the container 127.0.0.1 is the container itself, and
host Ollama usually binds loopback only — so for a
loopback-only bind refresh automatically starts a bridge-only
proxy (`bin/aledger-ollama-proxy`, binds ONLY docker
bridge gateway IPs (docker0 + compose-network gateway;
host-gateway is the gateway of the network the container
is on, not docker0 — refresh learns it after compose up
and rebinds if needed) :11435, forwards to 127.0.0.1:11434, never
0.0.0.0/LAN-exposed) and exports
`ALEDGER_OLLAMA_HOST=http://host.docker.internal:11435`
(compose `extra_hosts: host-gateway`). No Ollama restart or
LAN exposure needed. Ollama bound wider (0.0.0.0/bridge) is
reached directly on its port, no proxy. Proxy pid/state/log
live in `~/.cache/aledger/ollama-proxy.*`: reused if healthy,
stopped by `refresh.sh --down`, reported by
`refresh.sh --diagnose` (which never starts/stops it).
Configured non-local AI endpoints (Settings → AI) get the
same treatment per endpoint. The container is bridge-NATed
behind the host — it is not on your tailnet and not the
workstation — so a tailnet peer (e.g. Steve Z2
`http://100.79.108.89:11435`, model `gpt-oss:20b`), LAN host,
or `.ts.net` name that the workstation reaches can still
refuse/drop container traffic (Tailscale ACLs, host
firewall, return routes). Refresh therefore starts one
bridge-only proxy per enabled tailnet/LAN/loopback endpoint
(deterministic ports 11440+, gateway IPs only, one fixed
configured target, DNS resolved on the workstation, HTTPS
raw passthrough with original SNI/cert, never 0.0.0.0/LAN,
not an open relay) and writes
`$ALEDGER_DATA/config/ai-endpoint-routes.json`; the
container transparently dials
`host.docker.internal:<proxy-port>` while Settings keeps
showing the real endpoint + "via bridge proxy". Public
endpoints stay direct unless the after-up in-container
probe fails while the workstation probe succeeds, then
they are proxied too. Native (non-container) runs always
dial the real endpoint. `--diagnose` prints per endpoint:
workstation / container direct / via bridge proxy / model
present / one next command. `--down` stops endpoint
proxies; host-network mode needs none. If a proxy cannot
start, refresh prints the fallback:
`bin/refresh.sh -d --ollama-host-network` (generated compose
override in `$ALEDGER_DATA`, container shares host network,
web stays on 127.0.0.1:8080). `OLLAMA_HOST=0.0.0.0:11434
ollama serve` is a last resort only — it exposes Ollama to
your LAN. After `up`, refresh probes `/api/tags` from inside
the container and prints the AI verdict + models.
`bin/aledger doctor` / `status`, Settings → General → Test
connection, and every AI error name the exact
endpoint/reason plus a one-line fix (full detail in
doctor/`--diagnose`) — never a bare "AI is not available".
`/api/health` (no org param = configured default) always
populates `journal_error` + `next_command` when degraded
(missing journal, legacy `households/` layout, parse error);
diagnose ends with container/journal/AI/build-network
verdicts and one next command.

## `$ALEDGER_DATA` layout

| Path | Contents |
|---|---|
| `$ALEDGER_DATA/config/aledger.yaml` | Global config (web, Ollama, currency, default organization) |
| `$ALEDGER_DATA/config/users.yaml` | Users + per-organization roles (owner/editor/viewer) |
| `$ALEDGER_DATA/config/ai-endpoint-routes.json` | Generated by refresh: container bridge-proxy routes for tailnet/LAN AI endpoints |
| `$ALEDGER_DATA/config/.web-token` | Per-install web token (mode 0600, created once) |
| `$ALEDGER_DATA/organizations/<id>/journal/main.journal` | Organization entry point |
| `$ALEDGER_DATA/organizations/<id>/journal/*.journal` | Transactions |
| `$ALEDGER_DATA/organizations/<id>/rules/` | CSV rules (merchant → account) |
| `$ALEDGER_DATA/organizations/<id>/import/` | CSVs staged for import |
| `$ALEDGER_DATA/organizations/<id>/imported/` | Archived CSVs after import |
| `$ALEDGER_DATA/organizations/<id>/reports/` | Generated reports |
| `$ALEDGER_DATA/organizations/<id>/config/` `logs/` `cache/` | Per-organization config, logs, cache |
| `$ALEDGER_DATA/logs/` `metrics/` `cache/` | Global logs, metrics, cache |
| `$ALEDGER_DATA/trash/organizations/<id>-<timestamp>/` | Deleted organizations (moved, never erased) |

## Organizations

One data root: `$ALEDGER_DATA/organizations/<id>/`. Each org has
`config/metadata.yaml` (`id`, `name`, `created_at`, `archived_at`, `notes`).

```bash
aledger org create acme --name "Acme Corp" --description "Family accounts"
aledger org list                  # active orgs only
aledger org list --all            # include archived
aledger org show acme
aledger org rename acme acme-2    # renames the dir + metadata + ACL grants
                                  # + the config default when it pointed at acme
aledger org archive acme          # marks archived (archived_at set); excluded
                                  # from default lists and from import/web writes;
                                  # journal and data are kept
aledger org restore acme
aledger org delete acme           # asks on a TTY; --force when non-interactive
                                  # moves the dir to $ALEDGER_DATA/trash/
                                  # organizations/acme-<timestamp>/ — never rm -rf
```

Recovery after delete: move the trashed dir back —
`mv $ALEDGER_DATA/trash/organizations/acme-<timestamp> $ALEDGER_DATA/organizations/acme`
(and reset `organizations.default` in `config/aledger.yaml` if it was the default).

Web: the header Organization drop-down switches organizations and,
for owners in Editing mode, adds (`+ Add a new Organization`, ID
auto-slugged from the name), renames (pencil: name and/or ID — an ID
change renames the directory and updates metadata, ACL grants, and
the config default), and deletes (trash icon, confirm first, moves
to trash; the last organization cannot be deleted). Non-owners see
no CRUD controls.

Web/API (token + owner role for writes): `GET/POST /api/organizations`,
`GET/PATCH/DELETE /api/organizations/<id>` (PATCH accepts
`{name, new_id}`), `POST /api/organizations/<id>/archive|restore`. No TUI surface for
organizations exists in the new code (the `hl` TUIs under `lib/hl/` are
legacy, untouched by the rename, and have no org-management screen),
so org management is CLI / Web / API only.

Migration from the pre-rename layout: if `$ALEDGER_DATA/households/`
exists and `organizations/` does not, `aledger org migrate --yes`
moves each `households/<id>/` dir to `organizations/<id>/`, writes
`config/metadata.yaml` and a `MIGRATED` note. `aledger status` and
`aledger doctor` only offer the migration — nothing moves silently.
There is one data root; `households/` is not kept as a second root.

Deprecated aliases (kept so existing scripts keep working):
`--household` (for `--organization`), `?household=` / `X-Household`
(for `?organization=` / `X-Organization`), `aledger households`,
`aledger remote households`, `GET /api/households`, and the legacy
`households:` key in `config/aledger.yaml` / `config/users.yaml`.
A one-line deprecation note prints only with `--verbose`
(or `ALEDGER_VERBOSE=1`).

## Import workflow

```bash
# 1. Export CSV from bank → $ALEDGER_DATA/organizations/<id>/import/
#    Prosperity format: date,description,check_number,amount,balance,order,category
#    date %m/%d/%Y
bin/aledger import $ALEDGER_DATA/organizations/organization-1/import/prosperity.csv
# 2. Review expenses:uncategorized, fix accounts, add rules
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
| `qwen4:latest` | Default | Size depends on the current `latest` tag |

Settings → AI: multiple endpoint configs (name, URL, model
browse/select from `/api/tags`, enabled, timeout, test).
Drag rows / Alt+↑↓ / ↑↓ buttons set priority; first enabled
is primary; the Fallback checkbox on later rows designates
automatic failover (unreachable/timeout/model-missing only;
unticked rows are never tried). "Use now" quick-switches
primary and saves. Failover shows a passive bottom-right
popup naming what failed and what is tried next. The green
glowing "using AI" icon in the status bar cancels any running
AI operation. Presets: Local Ollama (default, `qwen4:latest`,
fallback model `qwen2.5:3b`) and Steve Z2 (Tailscale)
`http://100.79.108.89:11435` (standby until you choose a model
and tick Fallback or Use now — data leaving this machine is
always your explicit choice). Persisted under
`$ALEDGER_DATA/config/aledger.yaml` (`ollama.endpoints`);
legacy `ollama.endpoint/model` migrate automatically and
mirror the primary.
| `qwen2.5:3b` | Fallback (low-end / fast) | ~2 GB |

```bash
ollama pull qwen4:latest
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

Test data (synthetic, 6 months, organization of 5, $175k/yr): `data-example/`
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

## Fonts (web UI, optional)

No fonts are bundled or downloaded. The web UI asks your system
for a proportional friendly-coding font first —
"FiraSans Nerd Font", "Ubuntu Nerd Font",
"NotoSans Nerd Font", then plain
"Fira Sans", Ubuntu, "Noto Sans", system-ui — at 16px by
default. The **− / +** buttons right of **Read-Only** in the
period bar step it 14–22px and remember your choice in the
browser. Money and code use a mono stack (FiraCode /
JetBrainsMono Nerd Font first) so amounts stay column-aligned.
Without any of these installed it simply falls back to your
system sans/mono.

openSUSE, plain Fira Sans from the repos:

```bash
sudo zypper install mozilla-fira-fonts
```

For the Nerd Font variant, install `FiraSans.zip` from the
[Nerd Fonts releases](https://github.com/ryanoasis/nerd-fonts/releases)
into `~/.local/share/fonts/`, then `fc-cache -f` and reload.

| Undo/redo | Status-bar ↩ Undo / ↪ Redo + `Ctrl+Z` / `Ctrl+Shift+Z` (`Ctrl+Y`): session-persistent transaction-edit history (account/inline/bulk/AI-assign/delete/tag/date/status/comment), survives reloads; new edit clears redo. Feedback is passive timed messages at the bottom-right of the status bar |
| Import catch-all | No rule/learned/keyword/AI match → `expenses:uncategorized` (Uncategorized), never `expenses:household`; a legacy rules-file bare-`account2` default is ignored on import and flagged in Import preview + Rules footer |


## Demo organization

Always provided (auto-provisioned on `init`/web startup if
missing, id `demo`, name **Demo**): synthetic family of 5
(3 young kids), van + car, $2,000 mortgage, Dallas, TX area,
rolling 6 months ending the current month, with budget,
rules, and import CSVs. Reset it any time:

```bash
aledger demo reset --yes
```

or the ↺ icon on the Demo row in the organization picker /
Settings → General → Reset Demo data (confirmation prompt).
Prior Demo state moves to `trash/organizations/`; real
organizations are never touched. Deterministic within a
month, so reset is idempotent.
