# hl ai

AI accounting assistant with natural-language chat interface.

## Synopsis

```
hl ai [OPTIONS]
hl ai run "QUESTION"
```

## Description

Opens an interactive chat session with an AI that has direct access to your financial data via MCP tool servers. Ask questions in plain English about your spending, income, budgets, and more. The AI translates your questions into hledger queries and explains the results.

In non-interactive mode (`hl ai run "..."`), asks a single question and prints the answer.

## Options

| Flag | Description |
|---|---|
| `-f FILE` | Journal file |
| `--endpoint URL` | API endpoint (default: from config) |
| `--model MODEL` | AI model to use (e.g., `gpt-4o`, `gpt-4o-mini`) |
| `--system-prompt` | Show the system prompt and exit |
| `--list-tools` | List available MCP tools and exit |
| `--think` / `--no-think` | Show/hide AI reasoning |
| `--input-mode {emacs,vi}` | Line editing mode |
| `--log FILE` | Log conversation to file |
| `-t TIMEOUT` | API request timeout in seconds |
| `--verbose` / `--no-verbose` | Verbose output |
| `--readline` | Use readline for input |

## Slash Commands

| Command | Action |
|---|---|
| `/help` | Show help |
| `/session list` | List saved sessions |
| `/session new` | New session |
| `/session save` | Save session |
| `/session open` | Open saved session |
| `/session title TITLE` | Name current session |
| `/session delete` | Delete a session |
| `/mcp list` | List MCP tool servers |
| `/mcp on SERVER` | Enable a server |
| `/mcp off SERVER` | Disable a server |
| `/mcp set S1 S2...` | Enable only listed servers |
| `/export [FILE]` | Export conversation |
| `/model NAME` | Switch model |
| `/set emacs\|vi` | Change input mode |
| `/think` | Toggle reasoning display |
| `/verbose` | Toggle verbose mode |
| `/clear` | Clear history |
| `/shortcut` | Show shortcuts |
| `/quit` | Exit (also: `/q`, `Ctrl-D`) |

## MCP Servers

| Server | Capability |
|---|---|
| `hledger` | Query journal data (balances, registers, reports) |
| `chart` | Generate visualizations |
| `obsidian` | Access Obsidian notes |
| `file` | Read/write files |

## Configuration

File: `~/.config/hledger/hledger-ai.yaml`

```yaml
openai_api:
  model: gpt-4o
  endpoint: https://api.openai.com/v1
  timeout: 120
settings:
  input_mode: emacs
  thinking: false
  verbose: false
```

## Environment

| Variable | Purpose |
|---|---|
| `OPENAI_API_KEY` | API key (required) |

## Examples

```bash
# Interactive chat
hl ai

# Single question
hl ai run "How much did I spend on food in January?"

# Use a specific model
hl ai --model gpt-4o-mini

# Local Ollama endpoint
hl ai --endpoint http://localhost:11434/v1

# Show AI reasoning
hl ai --think
```

## See Also

[hl ai Guide](../hl-ai.md), [Getting Started](../getting-started.md)
