# 13 — Web Interface

Local web server for interactive hledger data browsing (`lib/hl/hl_web.py`, ~1,450 lines; `hl_web_api.py`, ~810 lines; `hl_web_templates.py`, ~6,800 lines). Serves a single-page application with keyboard navigation, transaction browsing, calendar views, and charts.

---

## Module Map

| Module | Lines | Role |
|--------|-------|------|
| `hl_web.py` | ~1,450 | HTTP server, request routing, daemon management |
| `hl_web_api.py` | ~810 | JSON API layer — data queries, export, recategorisation |
| `hl_web_templates.py` | ~6,800 | HTML/CSS/JS single-page application (inline) |

---

## Server (`hl_web.py`)

```python
"""hl_web — local web server for the hledger interactive interface."""

__all__ = [
    "HLWebServer", "HLWebHandler", "main",
    "get_server_url", "is_server_running", "get_log_file_path",
    "start_and_open",
]
```

### Classes

| Class | Base | Purpose |
|-------|------|---------|
| `HLWebHandler` | `BaseHTTPRequestHandler` | Route dispatch for GET/POST requests |
| `HLWebServer` | `ThreadingHTTPServer` | Thread-per-request server with `WebDataProvider` |

### GET Routes

| Route | Handler |
|-------|---------|
| `/` | Serve cached SPA HTML |
| `/api/status` | Server status and metadata |
| `/api/transactions` | Paginated, filterable transaction list |
| `/api/accounts` | Account hierarchy |
| `/api/stats` | Summary statistics |
| `/api/calendar` | Calendar data (with optional `forecast` param) |
| `/api/monthly` | Monthly income/expense summary |
| `/api/balances` | Balance history over time |
| `/api/reload` | Reload journal from disk |
| `/api/config` | Current configuration |
| `/api/budget` | Budget vs actuals comparison |
| `/api/export` | CSV or journal file download |
| `/api/parse-date` | Date string parsing helper |

### POST Routes

| Route | Purpose |
|-------|---------|
| `/api/recategorize` | Change a transaction's category |
| `/api/update_transaction` | Update transaction fields |

### Daemon Management

The server runs as a background daemon with PID/port file management:

```python
def _action_start(port, journal, ...) -> int   # start foreground or daemon
def _start_daemon(port, journal, ...) -> int    # fork to background
def _action_stop() -> int                       # stop running daemon
def _action_restart(port, journal, ...) -> int  # stop + start
def _action_reload() -> int                     # signal journal reload
def _action_log() -> int                        # tail the log file
def _action_status() -> int                     # show running/stopped status
def _action_url() -> int                        # print server URL
def _action_open(...) -> int                    # start + open in browser
def start_and_open() -> int                     # convenience wrapper
```

### Access Control

IP whitelist via `_parse_whitelist()` and `_ip_allowed()`. Default whitelist: `127.0.0.1`, `::1`.

---

## API Layer (`hl_web_api.py`)

```python
"""hl_web_api — JSON API layer for the hledger web interface."""

__all__ = [
    "WebDataProvider", "DecimalEncoder",
    "transaction_to_dict", "category_node_to_dict",
]
```

### WebDataProvider

Central data access class — wraps `hl_journal`, `hl_stats`, and `hl_models`:

| Method | Returns |
|--------|---------|
| `get_status()` | Journal path, date range, transaction count |
| `get_transactions(...)` | Paginated, sorted, filtered transaction list |
| `get_accounts()` | Account tree with balances |
| `get_stats(...)` | Aggregate statistics |
| `get_calendar_data(year, month, forecast)` | Calendar cells with daily totals |
| `get_monthly_summary(...)` | Monthly income/expense breakdown |
| `get_balance_history(...)` | Daily running balance |
| `get_config()` | Active config values |
| `get_budget(...)` | Budget vs actuals by category |
| `get_export(fmt)` | CSV or journal export |
| `recategorize(line, file, account)` | In-place category change |
| `reload()` | Re-parse journal from disk |

### Calendar Forecast

The `get_calendar_data()` method accepts `forecast: bool = False`. When enabled, it parses periodic transaction rules (`~ monthly`) from budget files and overlays projected amounts onto future calendar cells.

### JSON Encoding

`DecimalEncoder` extends `json.JSONEncoder` to serialise `Decimal` values as floats for JSON output.

---

## Templates (`hl_web_templates.py`)

The entire SPA is generated as a single HTML string by `get_index_html()`. HTML, CSS, and JavaScript are all inline — no external assets or build step.

Key frontend features:
- Keyboard-navigable transaction table with sorting
- Calendar view with day/week/month scales and forecast toggle
- Category tree with drill-down
- Monthly income/expense charts
- Balance history chart
- Budget comparison view
- Dark/light theme support (vim-compatible themes)
- In-place transaction recategorisation

---

## CLI Mode

```bash
hl web                             # start daemon + open browser
hl web start                       # start without opening
hl web stop                        # stop daemon
hl web restart                     # restart
hl web status                      # show running state
hl web log                         # tail server log
hl web --port 9090                 # custom port
hl web --foreground                # run in foreground (no daemon)
```
