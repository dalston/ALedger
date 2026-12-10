# hl completions

Print Bash auto-complete functions for hl and hledger.

## Synopsis

```
hl completions [OPTIONS]
hl complete [OPTIONS]
```

## Description

Generates Bash shell completion functions for both the `hl` launcher and the `hledger` CLI. Output is designed to be sourced directly into the current shell or added to a shell profile.

## Options

| Flag | Description |
|---|---|
| `--hl-only` | Print only `hl` completions (mutually exclusive with `--hledger-only`) |
| `--hledger-only` | Print only `hledger` completions (mutually exclusive with `--hl-only`) |
| `-v`, `--verbose` | Enable verbose logging |
| `--version` | Show version and exit |

## Examples

```bash
# Print all completions
hl completions

# Enable in current shell
eval "$(hl completions)"

# Add to shell profile
echo 'eval "$(hl completions)"' >> ~/.bashrc

# Print only hl completions
hl completions --hl-only

# Print only hledger completions
hl completions --hledger-only
```

## See Also

[hl](hl.md)
