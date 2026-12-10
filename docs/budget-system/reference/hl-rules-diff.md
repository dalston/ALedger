# hl rules-diff

Compare two rules files and show differences.

## Synopsis

```
hl rules-diff FILE_A FILE_B [OPTIONS]
hl rdiff FILE_A FILE_B [OPTIONS]
```

## Description

Compares two hledger rules files and reports categorization rules that exist in one but not the other. Useful after generating new rules to see what changed, or when merging rule sets from different sources.

## Options

| Flag | Description |
|---|---|
| `FILE_A` | First rules file (positional, required) |
| `FILE_B` | Second rules file (positional, required) |
| `-f` | Show rules only in the first file |
| `-s` | Show rules only in the second file |
| `-y` | Side-by-side comparison |
| `-q`, `--quiet` | Suppress output; exit code only |
| `--no-color` | Disable colored output |

## Exit Codes

| Code | Meaning |
|---|---|
| `0` | Files are equivalent |
| `1` | Differences found |
| `2` | Error (file not found, parse error) |

## Examples

```bash
# Compare current rules against a backup
hl rules-diff rules/prosperity-checking-x0697.rules rules/prosperity-checking-x0697.rules.bak

# Show only rules added in the new file
hl rules-diff rules/prosperity-checking-x0697.rules.bak rules/prosperity-checking-x0697.rules -s

# Show only rules removed from the old file
hl rules-diff rules/prosperity.rules.bak rules/prosperity.rules -f

# Side-by-side comparison
hl rules-diff rules/prosperity.rules rules/generated.rules -y

# Quiet mode (just check if different)
hl rules-diff rules/prosperity.rules rules/generated.rules -q
echo $?  # 0 = same, 1 = different
```

## See Also

[Rules Files](../file-formats/rules-files.md), [hl rules-generate](hl-rules-generate.md), [Categorizing](../categorizing.md)
