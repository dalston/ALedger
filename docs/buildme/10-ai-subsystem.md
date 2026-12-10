# 10 — AI Subsystem

AI-powered accounting assistant spread across 11 modules (~6,500 lines total). Provides a chat interface that can query the journal, run hledger commands, and manage categorisation via an LLM with tool-calling.

---

## Module Map

| Module | Lines | Role |
|--------|-------|------|
| `hl_ai.py` | ~222 | Entry point — CLI parsing, mode dispatch |
| `hl_ai_engine.py` | ~849 | Core engine — API calls, tool dispatch, MCP, expert system |
| `hl_ai_commands.py` | ~773 | Shared command definitions for TUI and readline |
| `hl_ai_session.py` | ~297 | `SessionDB` — SQLite conversation persistence |
| `hl_ai_readline.py` | ~838 | Readline-based interactive chat + single-query mode |
| `hl_ai_markdown.py` | ~660 | Terminal markdown renderer, ANSI utilities, `Spinner` |
| `hl_ai_config.py` | ~366 | Config loading (YAML + INI), journal resolution |
| `hl_ai_tui.py` | ~2,252 | Curses TUI chat interface (largest module) |
| `hl_ai_ui.py` | ~647 | `AIMixin` for CategoriesUI integration |
| `hl_ai_accountant.py` | ~316 | Ollama model creation (`make_accountant`) |
| `hl_ai_sysmon.py` | ~364 | System monitoring (CPU, memory, disk, GPU) |

---

## Entry Point

```python
"""hl_ai — Entry point for the hl-ai accounting assistant."""

__all__ = ['main']

def main(argv: list[str] | None = None) -> int:
```

Dispatches to one of three modes based on CLI flags:
1. **Single query** (`-q "question"`) — one-shot answer via readline engine
2. **Readline chat** (default or `--readline`) — interactive REPL
3. **TUI chat** (`--tui`) — full curses interface

---

## Configuration

```python
"""hl_ai_config — AI configuration loading and persistence."""

__all__ = [
    "AI_DEFAULT_ENDPOINT", "AI_DEFAULT_MODEL",
    "load_config", "persist_config", "persist_expert_command",
    "ensure_yaml_config_path", "find_journal_file", "main",
]

AI_DEFAULT_ENDPOINT = "http://localhost:11434/v1"
AI_DEFAULT_MODEL = "qwen2.5:3b"
```

Config resolution: CLI arg → `etc/ai.yaml` → `~/.config/hl/ai.yaml` → defaults. The config file stores the model, endpoint, expert commands, and web dashboard settings.

---

## Engine

```python
"""hl_ai_engine — Core AI engine: API calls, tool dispatch, expert system."""

__all__ = [
    "MCP_SERVERS", "MAX_TOOL_ROUNDS",
    "active_tools", "parse_slash_command",
    "handle_mcp_command", "handle_session_command",
    "DEFAULT_SYSTEM_PROMPT", "build_system_prompt", "load_insights",
    "QueryCancelled", "interruptible_call",
    "chat_completion", "fetch_available_models", "ping_endpoint",
    "process_tool_calls",
    "match_expert_command", "run_expert_command",
    "expand_shorthand_flags", "main",
]
```

### MCP Server Registry

The engine manages a registry of MCP tool servers, each providing a subset of tools:

```python
MCP_SERVERS = {
    'hledger':  {'tools': HLEDGER_TOOLS,  'enabled': True, 'options': {}},
    'chart':    {'tools': CHART_TOOLS,    'enabled': True, 'options': {}},
    'obsidian': {'tools': OBSIDIAN_TOOLS, 'enabled': True, 'options': {}},
    'file':     {'tools': FILE_TOOLS,     'enabled': True, 'options': {}},
}
```

### Chat Completion Flow

1. `build_system_prompt()` — constructs context with journal metadata and insights
2. `chat_completion()` — sends messages to the LLM API (OpenAI-compatible)
3. `process_tool_calls()` — executes any tool calls returned by the model
4. Loop for up to `MAX_TOOL_ROUNDS` until the model produces a text response

### Expert System Integration

Before sending to the LLM, queries are checked against the expert system (`hl_expert`). If a match is found, the hledger command runs directly without an API call:

```python
match_expert_command(query, commands) -> dict | None
run_expert_command(cmd_dict) -> str
expand_shorthand_flags(query) -> str
```

---

## Session Persistence

```python
"""hl_ai_session — Persistent conversation storage (SQLite)."""

__all__ = ["SessionDB", "resolve_session", "main"]
```

`SessionDB` stores conversations in SQLite with automatic size-based eviction. Sessions can be listed, loaded, continued, and deleted. The database lives at `~/.local/share/hl/sessions.db`.

---

## Markdown Rendering

```python
"""hl_ai_markdown — Terminal markdown renderer and ANSI utilities."""

__all__ = [
    # ~20 ANSI constants (ANSI_BOLD, ANSI_DIM, ANSI_CYAN, etc.)
    "detect_terminal_bg", "render_markdown",
    "Spinner", "terminal_width", "print_status", "format_elapsed",
]
```

Converts markdown to ANSI-styled terminal output with syntax highlighting for code blocks, table formatting, and proper wrapping. The `Spinner` class provides an animated status indicator during API calls.

---

## Commands

`hl_ai_commands.py` (~773 lines) defines the slash-command vocabulary shared between TUI and readline interfaces: `/help`, `/model`, `/session`, `/tools`, `/expert`, etc.

---

## Accountant Model

`hl_ai_accountant.py` (~316 lines) provides `make_accountant()` which creates a specialised Ollama model with a custom system prompt for accounting tasks (Modelfile creation and pull).

---

## System Monitor

`hl_ai_sysmon.py` (~364 lines) provides real-time system stats (CPU, memory, disk, GPU utilisation) displayed in the TUI status bar.

---

## CLI Mode

```bash
hl ai                              # interactive readline chat
hl ai --tui                        # curses TUI
hl ai -q "what did I spend on food this month?"  # single query
hl ai --model gpt-4o              # use specific model
hl ai --session last              # continue last session
```
