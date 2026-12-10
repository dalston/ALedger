# 11 — MCP Tools

Standalone MCP server and tool modules (`lib/hl/hl_mcp_*.py`, 8 modules, ~3,400 lines total). Exposes project tools over stdio transport for AI integration.

---

## Module Map

| Module | Lines | Role |
|--------|-------|------|
| `hl_mcp_server.py` | ~255 | Server launcher — schema conversion, dispatch index, stdio transport |
| `hl_mcp_tools.py` | ~1,253 | Project tool definitions (import, dedupe, rules, etc.) — 16 tools |
| `hl_mcp_chart.py` | ~276 | ASCII chart rendering (bar, progress) |
| `hl_mcp_hledger.py` | ~497 | hledger query tools (balance, register, print, etc.) |
| `hl_mcp_file.py` | ~234 | File I/O tools (read, write, append) |
| `hl_mcp_docs.py` | ~417 | Documentation tools (list, read, search, outline) |
| `hl_mcp_obsidian.py` | ~266 | Obsidian vault tools (notes, reports) |
| `hl_mcp_web.py` | ~447 | Web dashboard command queue |

---

## Server Architecture

```python
"""hl_mcp_server — Standalone MCP server exposing all hl tools over stdio."""

__all__ = [
    "MODULES", "WEB_MCP_TOOLS",
    "convert_openai_to_mcp", "build_tool_index", "create_server", "main",
]
```

### Schema Conversion

Tool modules define schemas in **OpenAI function-calling format**. The server converts them to MCP Tool format at startup:

```python
def convert_openai_to_mcp(tool_def: dict) -> types.Tool:
    """Convert an OpenAI function-calling tool schema to an MCP Tool."""
```

### Tool Index

```python
def build_tool_index(modules: list) -> dict:
    """Build a unified dispatch index from all tool modules."""
```

Each module exports `TOOLS` (list of tool defs) and `execute(tool_name, arguments, **kwargs)`. The index maps tool names to their module's `execute` function.

### Server Creation

```python
def create_server() -> Server:
    """Create and configure the MCP server with all tools registered."""
```

Uses the `mcp` SDK to register all tools and set up the `call_tool` handler.

---

## Tool Module Pattern

Every `hl_mcp_*.py` module follows the same contract:

```python
TOOLS: list[dict] = [
    {
        "type": "function",
        "function": {
            "name": "tool_name",
            "description": "What the tool does",
            "parameters": {
                "type": "object",
                "properties": { ... },
                "required": [ ... ],
            },
        },
    },
    ...
]

WRITE_TOOLS: set[str] = {"tool_name_that_modifies"}  # optional

async def execute(tool_name: str, arguments: dict, **kwargs) -> str:
    """Dispatch and execute a tool call, returning text output."""
```

### Write Tool Safety

Tools that modify files require a two-call **confirmed** pattern:
1. First call with `dry_run=True` (or `confirmed` absent) — returns preview
2. Second call with `confirmed=True` — executes the change

`WRITE_TOOLS` set identifies which tools require confirmation.

---

## Project Tools (`hl_mcp_tools.py`)

```python
__all__ = ["TOOLS", "WRITE_TOOLS", "execute", "main"]
```

Wraps library modules as tool schemas. 16 tools covering:

| Tool | Wraps |
|------|-------|
| `hl_import_csv` | `hl_import` — bank CSV import |
| `hl_find_csv` | `hl_latest` — find recent CSV |
| `hl_find_duplicates` | `hl_dedupe` — journal duplicate detection |
| `hl_find_overlaps` | `hl_overlap` — CSV/journal overlap check |
| `hl_reconcile` | `hl_reconcile` — CSV vs journal reconciliation |
| `hl_recategorize_preview/apply` | `hl_recategorize` — re-apply rules |
| `hl_rules_show/diff/gen_*` | `hl_rules_parser`, `hl_rules_diff`, `hl_rules_gen` |
| `hl_dedupe_remove` | `hl_dedupe` — remove duplicates |
| `hl_journal_diff` | `hl_journal_diff` — compare journals |
| `hl_forecast_*` | `hl_forecast` — forecast analysis/generation |
| `hl_list_banks` | List configured bank names |

Output is truncated to `_MAX_OUTPUT = 120_000` characters to prevent context overflow.

---

## Chart Tools (`hl_mcp_chart.py`)

Two ASCII chart renderers for terminal/markdown output:
- `chart_bar` — horizontal bar chart from `[label, value]` pairs
- `chart_progress` — budget progress bars from `[category, actual, budget]` triples

---

## hledger Tools (`hl_mcp_hledger.py`)

Direct wrappers around hledger CLI commands: `accounts`, `balance`, `register`, `print`, `balancesheet`, `cashflow`, `incomestatement`, `prices`, `stats`, `tags`.

---

## File Tools (`hl_mcp_file.py`)

File I/O: `file_read`, `file_write`, `file_append`. Write operations require the `confirmed` pattern.

---

## Documentation Tools (`hl_mcp_docs.py`)

Documentation access: `list_docs`, `read_doc`, `search_docs`, `doc_outline`. Searches `docs/` directory with line-number context.

---

## Obsidian Tools (`hl_mcp_obsidian.py`)

Obsidian vault integration: `obsidian_write_note`, `obsidian_create_report`. Creates markdown notes with YAML frontmatter, tags, and wiki-links.

---

## CLI Mode

```bash
hl mcp-server    # launch stdio MCP server (used by .crush.json)
hl mcp           # alias
```

The `.crush.json` config file launches the server automatically for Crush CLI integration.
