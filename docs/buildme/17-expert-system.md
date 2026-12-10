# 17 — Expert System

Shorthand command matching and execution for hledger queries (`lib/hl/hl_expert.py`, ~363 lines). Bypasses the LLM for common queries by matching natural-language patterns to pre-defined hledger commands.

---

## Module Signature

```python
"""hl_expert — Standalone expert system for hledger shorthand commands.

Provides matching, flag expansion, command execution, and persistence
for expert system commands that bypass the LLM and run hledger directly.
"""
from __future__ import annotations

__all__ = [
    "SHORTHAND_FLAGS", "PRETTY_SUBCOMMANDS",
    "expand_flags", "match_command",
    "run_command", "persist_command",
    "load_commands", "main",
]
```

---

## Shorthand Flags

```python
SHORTHAND_FLAGS = {
    '-t': '--tree',
    '-M': '--monthly',
    '-D': '--daily',
    '-W': '--weekly',
    '-Y': '--yearly',
    '-S': '--sort-amount',
}
```

These single-character flags are expanded before command execution so users can type compact queries.

---

## Pretty Subcommands

```python
PRETTY_SUBCOMMANDS = frozenset({
    'balance', 'is', 'register', 'bal',
    'incomestatement', 'cf', 'bs',
    'cashflow', 'balancesheet', 'reg',
})
```

Subcommands in this set automatically get `--pretty-tables` appended if the output is a TTY.

---

## Flag Expansion

```python
def expand_flags(query: str) -> str:
    """Expand shorthand flags in a query string.

    Example:
        expand_flags("bal -t -M expenses") → "bal --tree --monthly expenses"
    """
```

---

## Command Matching

```python
def match_command(query: str, commands: list[dict]) -> dict | None:
    """Match a natural-language query against expert command patterns.

    Each command dict has:
        - 'patterns': list of regex patterns to match
        - 'command': hledger command template
        - 'description': human-readable description

    Returns the first matching command dict, or None.
    """
```

Commands are loaded from `etc/ai.yaml` under the `expert.commands` key. Each entry defines regex patterns and the hledger command to run when matched.

Example command definition (in `etc/ai.yaml`):

```yaml
expert:
  commands:
    - patterns:
        - "what did I spend on (?P<category>\\w+)"
        - "(?P<category>\\w+) spending"
      command: "hledger balance expenses:{category} -M"
      description: "Monthly spending for a category"
```

---

## Command Execution

```python
def run_command(cmd_dict: dict) -> str:
    """Execute a matched expert command and return the output.

    Runs the hledger command via subprocess, captures stdout,
    and returns it as a string.
    """
```

---

## Command Persistence

```python
def persist_command(command: dict, config_path: str | None = None) -> None:
    """Save a new expert command to the config file."""

def load_commands(config_path: str | None = None) -> list[dict]:
    """Load expert commands from the config file."""
```

New commands can be added at runtime via the `/expert add` slash command in the AI chat, which persists them to `etc/ai.yaml`.

---

## Integration with AI Engine

The expert system is the first check in the AI query pipeline:

1. User enters a query
2. `match_expert_command(query, commands)` checks against expert patterns
3. If matched → `run_expert_command(cmd)` executes directly, no LLM call
4. If not matched → query goes to the LLM via `chat_completion()`

This provides instant responses for common queries (budget status, monthly spending, balance checks) without API latency.

---

## CLI Mode

```bash
hl expert                          # list all expert commands
hl expert "what did I spend on food"  # test matching
hl expert --add                    # interactively add a new command
hl expert --verbose                # show match details
```
