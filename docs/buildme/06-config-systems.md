# 06 — Configuration Systems

Three separate configuration files serve different subsystems. They have overlapping concerns but different formats, different parsers, and different defaults.

---

## Overview

| Config File | Format | Parser | Subsystem | Module |
|-------------|--------|--------|-----------|--------|
| `etc/import.yaml` | YAML | PyYAML | Bank import, pipeline | `hl_import.py` |
| `etc/ai.yaml` | YAML | PyYAML (optional) | AI, MCP, expert system | `hl_ai_config.py` |
| `categories-ui.conf` | INI (with sections) | `configparser` | UI, web, Categories TUI | `hl_config.py` |

---

## 1. etc/import.yaml — Bank Import Config

### Format

YAML with nested structure. Read by `hl_import.load_config()` via PyYAML. Supports both flat legacy keys (`csv_patterns`, `bank_mappings`) and the newer structured `institutions:` registry.

```yaml
# Bank CSV import configuration
downloads_dir: import
ledger_file: main.journal
archive_dir: imported
state_dir: cache/import-state

pipeline:
  auto_approve_threshold: 0.85
  batch_size: 15
  backup_before_import: true
  auto_learn: true
  auto_archive: true

institutions:
  prosperity:
    name: "Prosperity Bank"
    export_method: playwright
    rules_file: prosperity
    accounts:
      - id: "YMaximum-x0697"
        name: "Checking"
        type: checking
        ledger_account: "assets:bank:prosperity:YMaximum-x0697"
        csv_patterns: ["export_*.csv"]
    download:
      bank_url: "https://consumer.prosperity.bank/SignIn.aspx"
      bank_username: "daalston"
      bank_date_format: "%m/%d/%Y"

# Legacy flat mappings (ignored when institutions: is present)
csv_patterns:
  - "export_*.csv"
bank_mappings:
  export_: prosperity
```

### Keys

| Key | Required | Default | Description |
|-----|:--------:|---------|-------------|
| `downloads_dir` | No | `import` | Where to find downloaded bank CSV files |
| `ledger_file` | No | `main.journal` | Target journal file (relative to project root) |
| `archive_dir` | No | `imported` | Where to move CSVs after import |
| `state_dir` | No | `cache/import-state` | Import state tracking directory |
| `csv_patterns` | No | `["export_*.csv"]` | Glob patterns for CSV files |
| `bank_mappings` | No | — | Filename prefix to rules file mapping |
| `institutions` | No | — | Structured bank/account registry |
| `pipeline` | No | — | Pipeline behavior settings |

### Parser Implementation

```python
def _load_yaml_config(config_path: str) -> dict[str, str]:
    """Load YAML config, flattening top-level keys for backward compat."""
    with open(config_path, "r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    cfg = {}
    for k, v in data.items():
        cfg[k] = v
        cfg[k.upper()] = v if isinstance(v, str) else str(v)
    return cfg
```

### Config Resolution

```python
def load_config(config_path: str | None = None) -> dict[str, str]:
    """Resolution: explicit path > etc/import.yaml relative to project root."""
```

### Example File

Ship `etc/import.yaml.example` with documentation.

---

## 2. etc/ai.yaml — AI Configuration

### Format

YAML with nested structure. Read by `hl_ai_config.py`. Requires PyYAML (`_HAS_YAML` guard). Falls back to reading `categories-ui.conf` INI if YAML is unavailable or not found.

### Path Discovery

```python
def _find_config_file() -> str | None:
    """Search for AI config file.

    Order:
    1. $HLEDGER_AI_CONF environment variable
    2. $XDG_CONFIG_HOME/hledger/hledger-ai.yaml
    3. ~/.hledger/hledger-ai.yaml
    """
```

### Structure

```yaml
openai_api:
  endpoint: http://localhost:11434/v1
  model: qwen3.5:2b-dalston
  timeout: 300
  model_params:
    temperature: 0.3

settings:
  input_mode: emacs           # readline input mode (emacs or vi)
  thinking: false             # enable thinking/reasoning mode
  verbose: false
  journal_file: null          # auto-detected if null
  db_path: ~/.local/share/hledger/ai-sessions.db
  db_max_size: 25             # MB
  system_prompt: null         # uses DEFAULT_SYSTEM_PROMPT if null

expert_system:
  commands:
    - prompt: balance
      command: hledger bal
      description: Show account balances
    - prompt: [income, is]    # list = multiple aliases
      command: hledger is
      description: Income statement
      output_to_ai: true
      output_to_ai_prompt: "Analyze this income statement"
    # ... more commands

mcp:
  hledger:
    enabled: true
  chart:
    enabled: true
  obsidian:
    enabled: false
    command: /path/to/obsidian-mcp
    args: ["--vault", "/path/to/vault"]
    env:
      VAULT_PATH: /path/to/vault
  file:
    enabled: true
  hl-tools:
    enabled: true
```

### load_config() Return Value

```python
def load_config() -> dict:
    """Returns dict with these keys:

    endpoint: str        — API endpoint URL
    model: str           — Model name
    timeout: int         — API timeout in seconds (default: 300)
    system_prompt: str   — System prompt (or None for default)
    journal_file: str    — Resolved journal path
    config_path: str     — Path to loaded config file
    db_path: str         — SQLite session database path
    db_max_size: int     — Max DB size in bytes (default: 25*1024*1024)
    input_mode: str      — 'emacs' or 'vi'
    thinking: bool       — Enable thinking mode
    model_params: dict   — Extra model parameters
    expert_commands: list — Expert system command definitions
    verbose: bool        — Verbose logging
    """
```

### Journal File Discovery

```python
def find_journal_file() -> str | None:
    """Find journal file.

    Order:
    1. $LEDGER_FILE environment variable
    2. ~/.hledger.journal
    3. Walk up from cwd looking for main.journal
    """
```

### Persistence

```python
def persist_config(config: dict) -> None:
    """Write config back to YAML file (atomic write)."""

def persist_expert_command(config: dict, command: dict) -> None:
    """Append a new expert command to the YAML config."""
```

### INI Fallback

When PyYAML is not installed or no YAML file exists, `load_config()` falls back to reading `categories-ui.conf` using the same logic as `hl_config.py`, extracting the `[ai]` section.

---

## 3. categories-ui.conf — UI Configuration

### Format

Standard INI with section headers. Read by Python's `configparser`. Used by `hl_config.py`.

### Path Discovery

```python
def load_config() -> configparser.ConfigParser:
    """Search for UI config file.

    Order:
    1. $HLEDGER_CONF environment variable
    2. $XDG_CONFIG_HOME/hledger/categories-ui.conf
    3. ~/.hledger/categories-ui.conf
    """
```

### Sections and Keys

```ini
[ai]
endpoint = http://localhost:11434/v1
model = qwen2.5:3b
timeout = 30

[ui]
status_duration = 3

[web]
port = 8787
whitelist_ips = 127.0.0.1,::1

[mcp.hledger]
command = npx
args = -y,@iiatlas/hledger-mcp

[mcp.obsidian]
command = /path/to/obsidian-mcp
env.VAULT_PATH = /path/to/vault
```

### Defaults

| Section | Key | Default |
|---------|-----|---------|
| `[ai]` | `endpoint` | `http://localhost:11434/v1` |
| `[ai]` | `model` | `qwen2.5:3b` |
| `[ai]` | `timeout` | `30` |
| `[ui]` | `status_duration` | `3` |
| `[web]` | `port` | `8787` |
| `[web]` | `whitelist_ips` | `127.0.0.1,::1` |

### write_default_config()

```python
def write_default_config(path: str, *, dry_run: bool = False) -> None:
    """Write a default config file with all sections and defaults.

    Uses atomic write (tempfile + rename).
    In dry-run mode, prints what would be written.
    """
```

### CLI Mode

```bash
python -m hl.hl_config --show     # Display current config
python -m hl.hl_config --init     # Write default config file
python -m hl.hl_config --dry-run  # Preview default config
```

---

## Overlap and Gotchas

### Timeout Divergence

| Config | Default Timeout | Why |
|--------|:---------:|-----|
| `categories-ui.conf` [ai] | 30s | Quick AI suggestions in the TUI |
| `hledger-ai.yaml` | 300s | Long-running AI conversations with tool calls |

### Model Name Divergence

| Source | Default Model |
|--------|--------------|
| `hl_config.py` Python code | `qwen2.5:3b` |
| `hledger-ai.yaml` file | `qwen3.5:2b-dalston` |

The YAML config value takes precedence when the AI subsystem loads it.

### Which Config for What

| Tool | Config Used |
|------|-------------|
| `hl import` | `etc/import.yaml` |
| `hl ai` | `ai.yaml` (falls back to `categories-ui.conf`) |
| `hl categories` (AI mixin) | `categories-ui.conf` |
| `hl web` | `categories-ui.conf` [web] section |
| `hl expert` | `ai.yaml` (expert_commands) |
| MCP server config | `ai.yaml` [mcp] or `categories-ui.conf` [mcp.*] |
