# hl rules-generate

Generate categorization rules from journal transaction history.

## Synopsis

```
hl rules-generate [OPTIONS]
hl rgen [OPTIONS]
```

## Description

Analyzes existing journal transactions to build `if`/`account2` rules that can be added to a rules file. Learns which merchant descriptions map to which expense categories based on your history. Produces a rules file compatible with `hledger import`.

## Options

| Flag | Description |
|---|---|
| `-f JOURNAL` | Journal file to learn from (default: auto-detect) |
| `-t TEMPLATE` | Template file for header/structure (default: `rules/prosperity.rules.template`) |
| `-o OUTPUT` | Output rules file path |
| `--csv CSV` | Optional CSV file for column hints |
| `--min-count N` | Minimum occurrences to generate a rule (default: 1) |
| `--no-dedup` | Allow duplicate rules (default: deduplicates) |
| `--dry-run` | Preview generated rules without writing |
| `-v`, `--verbose` | Detailed output |

## Examples

```bash
# Generate rules from all journal history
hl rules-generate -f main.journal -o rules/generated.rules

# Preview without writing
hl rules-generate --dry-run

# Require at least 3 occurrences for a rule
hl rules-generate --min-count 3 -o rules/high-confidence.rules

# Use a specific template
hl rules-generate -t rules/prosperity.rules.template -o rules/new.rules

# Compare generated rules against current
hl rules-generate -o /tmp/generated.rules
hl rules-diff rules/prosperity.rules /tmp/generated.rules
```

## See Also

[Rules Files](../file-formats/rules-files.md), [hl rules-diff](hl-rules-diff.md), [Categorizing](../categorizing.md)
