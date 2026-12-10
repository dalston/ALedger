# Config Files

Configuration files for the import pipeline and hledger display defaults.

---

## `etc/import.yaml` — Import Configuration

Controls how `hl import` finds and processes bank CSV files.

```yaml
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
    rules_file: prosperity
    accounts:
      - id: "YMaximum-x0697"
        name: "Checking"
        type: checking
        ledger_account: "assets:bank:prosperity:YMaximum-x0697"
        csv_patterns: ["export_*.csv"]

csv_patterns:
  - "export_*.csv"
bank_mappings:
  export_: prosperity
```

| Setting | Purpose | Default |
|---|---|---|
| `downloads_dir` | Directory to scan for CSV files | `import` |
| `ledger_file` | Journal file to import into | `main.journal` |
| `archive_dir` | Where imported CSVs are moved after processing | `imported` |
| `state_dir` | Import state tracking directory | `cache/import-state` |
| `csv_patterns` | Glob patterns matching CSV filenames | `["export_*.csv"]` |
| `bank_mappings` | Maps filename prefix to rules file | `{export_: prosperity}` |
| `institutions` | Structured bank/account registry (preferred over flat mappings) | — |

### Institutions Registry

The `institutions:` section is the preferred way to configure banks. Each institution has:

| Key | Purpose |
|---|---|
| `name` | Human-readable bank name |
| `export_method` | How CSVs are obtained: `playwright`, `api`, or `manual` |
| `rules_file` | Name (without extension) mapping to `rules/{name}.rules` |
| `accounts` | List of accounts at this institution |
| `download` | Playwright download configuration (URL, selectors, nav steps) |

### Example Template

A documented template is at `etc/import.yaml.example`.

---

## `hledger.conf` — Display Defaults

Sets default options for all hledger commands. Located at the project root.

```
--pretty

[ui]
--theme=terminal
--is
--tree
--color=Y
--period="this month"
```

### Global Section

```
--pretty
```

Applies to all hledger commands. `--pretty` adds visual separators and alignment to output.

### `[ui]` Section

Applies only to `hledger ui` (the built-in TUI):

| Option | Effect |
|---|---|
| `--theme=terminal` | Use terminal's native colors |
| `--is` | Start on the income statement view |
| `--tree` | Show accounts as a tree (not flat list) |
| `--color=Y` | Enable color output |
| `--period="this month"` | Default to current month |

### Customizing

Edit `hledger.conf` to change defaults. Common additions:

```
# Always show amounts with 2 decimal places
--commodity-style $1,000.00

# Default depth for account reports
--depth 3
```

A fully documented example is at `etc/hledger.conf.example`.

---

## `.crush.json` — AI Tool Configuration

Configures the hledger MCP (Model Context Protocol) server for AI integration. This connects `hl ai` and other AI tools to your journal.

```json
{
  "mcpServers": {
    "hledger": {
      "command": "hledger-mcp",
      "args": ["--file", "main.journal"],
      "env": {
        "HLEDGER_READ_ONLY": "false"
      }
    }
  }
}
```

| Setting | Purpose |
|---|---|
| `command` | The MCP server binary |
| `args` | Points at your journal file |
| `HLEDGER_READ_ONLY` | `false` = AI can add transactions; `true` = read-only |

You generally don't need to edit this file.

### Relationship to `ai.yaml`

`.crush.json` and `etc/ai.yaml` serve different purposes and do not conflict:

| File | Scope | Controls |
|---|---|---|
| `.crush.json` | External AI tools (Claude Desktop, Crush CLI) | MCP server binary, args, and env vars |
| `etc/ai.yaml` `mcp:` section | `hl` internal commands (`hl ai`, `hl web`) | Which MCP tool servers are enabled/disabled |

`.crush.json` tells external tools *how to launch* the MCP server. `ai.yaml` tells the MCP server *which tool modules to load*.

---

## `etc/ai.yaml` — AI, Web & MCP Configuration

Configures the AI assistant, web dashboard, expert system commands, and MCP tool servers. Used by `hl ai`, `hl classify`, `hl web`, and `hl expert`.

### Config File Search Order

The system searches for the config file in this order (first match wins):

1. `$HLEDGER_AI_CONF` environment variable
2. `{project_root}/etc/ai.yaml`
3. `$XDG_CONFIG_HOME/hledger/hledger-ai.yaml`
4. `~/.hledger/hledger-ai.yaml`

### Sections

The file has five top-level sections:

```yaml
openai_api:       # LLM endpoint and model settings
settings:         # General behavior preferences
web:              # Web dashboard configuration
expert_system:    # Shorthand commands that bypass the LLM
mcp:              # MCP tool server enable/disable
```

### `openai_api` — LLM Connection

```yaml
openai_api:
  endpoint: http://localhost:11434/v1
  model: qwen2.5:3b
  timeout: 300
  model_params:
    temperature: 0.3
    top_p: 0.9
    max_tokens: 4096
```

| Setting | Purpose | Default |
|---|---|---|
| `endpoint` | OpenAI-compatible API URL | `http://localhost:11434/v1` |
| `model` | Model name to request | `qwen2.5:3b` |
| `timeout` | API request timeout in seconds | `300` |
| `model_params` | Optional parameters passed to the model (temperature, top_p, max_tokens) | — |

Any OpenAI-compatible API works (Ollama, LM Studio, OpenAI, Anthropic via proxy).

### `settings` — General Preferences

```yaml
settings:
  input_mode: emacs
  thinking: false
  verbose: false
  journal_file: main.journal
  db_path: ~/.local/share/hledger/ai-sessions.db
  db_max_size: 26214400
  system_prompt: ""
```

| Setting | Purpose | Default |
|---|---|---|
| `input_mode` | Readline editing mode: `emacs` or `vi` | `emacs` |
| `thinking` | Enable chain-of-thought reasoning | `false` |
| `verbose` | Show detailed tool call and API info | `false` |
| `journal_file` | Override `$LEDGER_FILE` for journal path | `main.journal` |
| `db_path` | SQLite database for AI session history | `~/.local/share/hledger/ai-sessions.db` |
| `db_max_size` | Maximum database size in bytes | `26214400` (25 MB) |
| `system_prompt` | Custom system prompt prepended to LLM context | — |

### `web` — Web Dashboard

```yaml
web:
  port: 8787
  whitelist_ips:
    - "192.168.1.0/24"
```

| Setting | Purpose | Default |
|---|---|---|
| `port` | HTTP port for the web dashboard | `8787` |
| `whitelist_ips` | CIDR ranges allowed to access the dashboard | — (all IPs allowed) |

### `expert_system` — Shorthand Commands

Define commands that execute directly without calling the LLM:

```yaml
expert_system:
  commands:
    - prompt: "show categories"
      command: "hledger accounts expenses"
      description: "List expense account categories"

    - prompt:
        - "bal"
        - "balance"
      command: "hledger bal"
      description: "Show account balances"

    - prompt: "analyze spending"
      command: "hledger bal expenses -M --tree --depth 2"
      description: "Analyze spending by category"
      output_to_ai: true
      output_to_ai_prompt: >
        Analyze this monthly expense breakdown. Identify the largest
        spending categories and notable trends.
```

| Field | Purpose | Required |
|---|---|---|
| `prompt` | Trigger phrase(s) — string or list, matched case-insensitively | Yes |
| `command` | Shell command to run (hledger flags appended automatically) | Yes |
| `description` | Shown in `/help` output | Yes |
| `output_to_ai` | Send command output to the LLM for analysis | No (default `false`) |
| `output_to_ai_prompt` | Custom prompt sent with the output to the LLM | No |

Text typed after the trigger phrase is appended as extra arguments. Shorthand flags are expanded automatically: `-t` → `--tree`, `-M` → `--monthly`, `-D` → `--daily`, `-W` → `--weekly`, `-Y` → `--yearly`, `-S` → `--sort-amount`, `depth:N` → `--depth N`.

### `mcp` — MCP Tool Servers

Control which tool modules the MCP server exposes:

```yaml
mcp:
  hledger:
    enabled: true
  chart:
    enabled: true
  obsidian:
    enabled: false
  file:
    enabled: false
```

Available servers: `hledger`, `chart`, `obsidian`, `file`. All are enabled by default. Set `enabled: false` to disable a module.

### Example Template

A fully documented template is at `etc/ai.yaml.example`.

---

## See Also

- [Importing Transactions](../importing.md) — uses import.yaml
- [Project Structure](../project-structure.md) — where config files live
- [hl ai Guide](../hl-ai.md) — uses .crush.json and ai.yaml
- [hl web Reference](../reference/hl-web.md) — web dashboard configured by ai.yaml
