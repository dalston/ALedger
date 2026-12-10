# hl classify

AI-assisted categorization of CSV transactions using a local LLM.

## Synopsis

```
hl classify CSV_FILE [OPTIONS]
hl csv-categories CSV_FILE [OPTIONS]
```

## Description

Reads a bank CSV file and categorizes transactions using a combination of rules-based matching and LLM inference. Matches against existing rules first, then uses an AI model for unmatched entries.

## Options

| Flag | Description |
|---|---|
| `CSV_FILE` | Input CSV file (required, positional) |
| `-r RULES` | Rules file for pattern matching |
| `-o OUTPUT` | Output file for categorized CSV |
| `--desc-col NAME` | CSV column containing descriptions |
| `--payee-col NAME` | CSV column containing payee names |
| `--notes-col NAME` | CSV column containing notes |
| `--model MODEL` | LLM model (default: `qwen2.5:3b`) |
| `--api-url URL` | LLM API URL (default: `http://localhost:11434`) |
| `--batch-size N` | Batch size for LLM requests |
| `--timeout N` | API timeout in seconds |
| `--no-llm` | Rules-only mode (skip AI) |
| `--dry-run` | Preview without writing |
| `-u`, `--show-uncategorized` | Show only unmatched entries |

## Examples

```bash
# Classify a CSV using rules + AI
hl classify import/export_20260301.csv -r rules/prosperity-checking-x0697.rules

# Rules-only (no AI)
hl classify import/export_20260301.csv -r rules/prosperity-checking-x0697.rules --no-llm

# Show only uncategorized entries
hl classify import/export_20260301.csv -r rules/prosperity-checking-x0697.rules -u

# Use a different model
hl classify import/export_20260301.csv --model llama3.2:3b
```

## Prerequisites

Requires [Ollama](https://ollama.ai/) running locally with the specified model pulled.

## See Also

[Categorizing Transactions](../categorizing.md), [hl recategorize](hl-recategorize.md)
