# hl expert

Run preconfigured hledger commands with shorthand flags.

## Synopsis

```
hl expert [OPTIONS] [COMMAND ARGS...]
```

## Description

Provides a library of named hledger commands defined in a YAML config file. Commands can be invoked by name with additional arguments appended. Unmatched input is treated as raw hledger arguments with shorthand flag expansion.

## Options

| Flag | Description |
|---|---|
| `-f`, `--file YAML` | Path to hledger-ai.yaml config file |
| `--list` | List configured expert commands |
| `--expand FLAGS` | Show expanded form of shorthand flags |
| `-v`, `--verbose` | Enable verbose logging |
| `ARGS...` | Expert command name and arguments |

## Command Resolution

Input is resolved in this order:

1. **Named command** — matched against `prompt` fields in the config
2. **Flag expansion** — shorthand flags expanded and passed to `hledger` directly
3. **Error** — no match found

When a named command matches, its preconfigured `hledger` invocation runs with any extra arguments appended. Pretty-printing (`--pretty`) is added automatically for supported subcommands.

## Config Resolution

The config file is located using this chain:

| Priority | Source |
|---|---|
| 1 | Explicit `-f` path |
| 2 | `$HLEDGER_AI_CONFIG` environment variable |
| 3 | `etc/hledger-ai.yaml` (relative to cwd) |
| 4 | `$XDG_CONFIG_HOME/hledger-ai/config.yaml` (default: `~/.config/`) |

## Examples

```bash
# List configured commands
hl expert --list

# List from a specific config
hl expert --list -f config.yaml

# Run a named command
hl expert bal -M

# Income statement, monthly tree
hl expert is -M -t

# Show expanded flags
hl expert --expand '-M -t depth:2'
```

## Configuration

Expert commands are defined in the YAML config file:

```yaml
expert:
  commands:
    - prompt: ["bal", "balance"]
      command: "hledger bal"
      description: "Account balances"
    - prompt: "is"
      command: "hledger is"
      description: "Income statement"
```

Each command entry:

| Key | Description |
|---|---|
| `prompt` | String or list of strings that trigger this command |
| `command` | The hledger command to execute |
| `description` | Shown in `--list` output |

## See Also

[hl-ai](hl-ai.md), [Config Files](../file-formats/config-files.md)
