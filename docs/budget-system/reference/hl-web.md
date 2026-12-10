# hl web

Local web interface for hledger data.

## Synopsis

```
hl web [ACTION] [OPTIONS]
```

## Description

Starts a local HTTP server that provides a web dashboard for browsing transactions, accounts, balances, and statistics from your hledger journal. The server runs on localhost by default and can optionally allow LAN access via IP whitelisting.

Supports foreground and daemon modes. In daemon mode the server forks to the background, writes a PID file, and handles SIGTERM (shutdown) and SIGHUP (reload journal data).

## Actions

| Action | Description |
|---|---|
| `start` | Start the web server (default) |
| `stop` | Stop a running server |
| `restart` | Restart the server |
| `reload` | Reload journal data without restart |
| `log` | Tail the server log file |
| `status` | Show whether the server is running |
| `url` | Print the URL of the running server |
| `open` | Start if needed and open in browser |

## Options

| Flag | Description |
|---|---|
| `--port`, `-p` | TCP port (default: 8787) |
| `--allow-ip IP` | IP address or CIDR range to allow (repeatable; default: localhost only) |
| `--daemon`, `-d` | Run as a background daemon |
| `-f`, `--journal` | Path to the hledger journal file |
| `-v`, `--verbose` | Enable verbose console output |

## API Endpoints

### GET

| Endpoint | Description |
|---|---|
| `/api/status` | Server and journal status |
| `/api/transactions` | Transaction list with filtering, sorting, and pagination |
| `/api/accounts` | Account tree |
| `/api/stats` | Summary statistics (filterable) |
| `/api/calendar` | Calendar heatmap data (optional `year`, `month` params) |
| `/api/monthly` | Monthly expense summary |
| `/api/balances` | Balance history (optional `date_begin`, `date_end`) |
| `/api/reload` | Reload journal data |
| `/api/config` | Current server configuration |
| `/api/budget` | Budget vs actuals comparison |
| `/api/export` | Download transactions as CSV or journal |
| `/api/parse-date` | Parse a natural-language date string |
| `/api/events` | Server-Sent Events stream for live journal reload notifications |
| `/api/workflows` | List saved automation workflows |
| `/api/workflows/<id>` | Get a single workflow definition |
| `/api/workflows/<id>/logs` | Recent run logs for a workflow |
| `/api/workflows/<id>/export` | Export a workflow's full definition |

#### Transaction query parameters

| Parameter | Default | Description |
|---|---|---|
| `search` | `""` | Full-text search |
| `date_begin` | `""` | Start date filter |
| `date_end` | `""` | End date filter |
| `category` | `""` | Account/category filter |
| `sort` | `date` | Sort field |
| `sort_dir` | `desc` | Sort direction (`asc` or `desc`) |
| `offset` | `0` | Pagination offset |
| `limit` | `100` | Results per page |

### POST

All POST endpoints accept JSON request bodies.

| Endpoint | Required fields | Description |
|---|---|---|
| `/api/recategorize` | `line_number`, `new_account` | Change a transaction's account |
| `/api/update_transaction` | `line_number` | Update date, description, amount, or account |
| `/api/batch_update` | `transactions` (array) | Batch update multiple transactions |
| `/api/rename_category` | `old_name`, `new_name` | Rename an account across all transactions |
| `/api/import` | `csv_path` | Run the import pipeline on a CSV (supports `dry_run`, `bank`, `rules_path`, `journal_path`) |
| `/api/tag` | `line_number` | Add (`tags` map) and/or remove (`remove` list) transaction tags |
| `/api/reload` | _(none)_ | Reload journal data |
| `/api/config` | _(varies)_ | Update server configuration |
| `/api/agent` | `message` | Send a message to the AI agent |
| `/api/workflows` | `name`, `steps` | Create a new workflow definition |
| `/api/workflows/<id>` | `_action` (`update`/`delete`) | Update or delete an existing workflow |
| `/api/workflows/<id>/run` | _(optional `dry_run`)_ | Execute a workflow and return run summary + log path |
| `/api/workflows/<id>/toggle` | _(none)_ | Flip a workflow's `enabled` flag |

#### Budget query parameters

| Parameter | Default | Description |
|---|---|---|
| `months` | `6` | Number of months to include |
| `date_begin` | `""` | Start date filter |
| `date_end` | `""` | End date filter |
| `category` | `""` | Filter to a specific expense category |

#### Export query parameters

| Parameter | Default | Description |
|---|---|---|
| `format` | `csv` | Export format: `csv` or `journal` |

#### Agent request fields

| Field | Required | Description |
|---|---|---|
| `message` | Yes | User message to send to the AI |
| `history` | No | Conversation history as `[{role, content}, ...]` |

Response: `{ok: bool, response: str, commands: list}`

#### Import request fields

| Field | Required | Default | Description |
|---|---|---|---|
| `csv_path` | Yes | — | Path to CSV file to import |
| `bank` | No | `""` | Institution key for rules selection |
| `rules_path` | No | `""` | Override rules file path |
| `journal_path` | No | `""` | Override target journal path |
| `dry_run` | No | `true` | Preview only (no journal mutation) |

Response: `{ok: bool, imported: str}` on success, `{ok: false, error: str}` on failure.

#### Tag request fields

| Field | Required | Description |
|---|---|---|
| `line_number` | Yes | Line of transaction in journal |
| `file_path` | No | Restrict match to this journal file |
| `tags` | No | Object of `{tag_name: value}` pairs to add |
| `remove` | No | List of tag names to remove |

Response: `{ok: bool, tags: object}`.

#### Workflow request fields (POST `/api/workflows`)

| Field | Required | Default | Description |
|---|---|---|---|
| `name` | Yes | — | Workflow display name |
| `steps` | Yes | `[]` | Array of step objects (see `WorkflowStep.from_dict`) |
| `description` | No | `""` | Free-form description |
| `schedule` | No | `""` | Cron-style or natural-language schedule |
| `enabled` | No | `true` | Whether the workflow runs on schedule |
| `tags` | No | `[]` | List of tag strings |

#### Workflow update / delete (POST `/api/workflows/<id>`)

| Field | Required | Description |
|---|---|---|
| `_action` | No | `"update"` (default) or `"delete"` |
| `name`, `description`, `steps`, `schedule`, `enabled`, `tags` | No | Any subset; only provided fields are changed |

#### Workflow run (POST `/api/workflows/<id>/run`)

| Field | Required | Default | Description |
|---|---|---|---|
| `dry_run` | No | `false` | Skip side effects; report what would run |

Response: `{ok, success, summary, output, log}` where `log` is the path to the persisted run log.

## Examples

```bash
# Start on default port
hl web

# Start if needed and open browser
hl web open

# Custom port
hl web start --port 9000

# Run in background
hl web start --daemon

# Stop a running server
hl web stop

# Reload journal data
hl web reload

# Tail the log file
hl web log

# Allow LAN access
hl web start --allow-ip 192.168.1.0/24
```

### API examples

```bash
# Dry-run an import
curl -s http://localhost:8787/api/import \
  -H 'Content-Type: application/json' \
  -d '{"csv_path":"import/prosperity-2026-04.csv","bank":"prosperity","dry_run":true}'

# Add a tag to a transaction
curl -s http://localhost:8787/api/tag \
  -H 'Content-Type: application/json' \
  -d '{"line_number":1234,"tags":{"reviewed":"yes"}}'

# Subscribe to live reload events
curl -N http://localhost:8787/api/events

# List workflows
curl -s http://localhost:8787/api/workflows

# Run a workflow (dry-run)
curl -s http://localhost:8787/api/workflows/monthly-import/run \
  -H 'Content-Type: application/json' \
  -d '{"dry_run":true}'
```

## Configuration

Reads from `etc/ai.yaml` under the `web:` key:

```yaml
web:
  port: 8787
  whitelist_ips:
    - 192.168.1.0/24
```

| Key | Default | Description |
|---|---|---|
| `port` | `8787` | TCP port for the server |
| `whitelist_ips` | `[]` | Additional IP addresses/CIDRs to allow (localhost always allowed) |

## Server Details

- Binds to `0.0.0.0` (all interfaces) but only serves requests from whitelisted IPs
- Default whitelist: `127.0.0.1`, `::1` (localhost only)
- Uses Python's `ThreadingHTTPServer` with daemon threads
- PID file and port file written for daemon management
- SIGHUP triggers journal reload without restart

## See Also

[hl-ai](hl-ai.md), [Config Files](../file-formats/config-files.md)
