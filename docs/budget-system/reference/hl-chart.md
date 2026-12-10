# hl chart

Generate charts from CSV data on stdin.

## Synopsis

```
hl chart --type TYPE --x-column COL --y-column COL --output FILE [OPTIONS]
hl csv-chart --type TYPE --x-column COL --y-column COL --output FILE [OPTIONS]
```

## Description

Reads CSV data from stdin and generates a chart. Designed to be piped from hledger CSV output or any other CSV source.

## Options

| Flag | Description |
|---|---|
| `--type TYPE` | Chart type: `bar`, `line`, `pie`, `scatter`, `area` (required) |
| `--x-column COL` | Column name for X axis (required) |
| `--y-column COL` | Column name for Y axis (required) |
| `--output FILE` | Output file path (required) |
| `--title TEXT` | Chart title |
| `--xlabel TEXT` | X axis label |
| `--ylabel TEXT` | Y axis label |
| `--format FMT` | Output format: `png`, `svg`, `pdf`, `mermaid` |

## Examples

```bash
# Monthly expenses as a bar chart
hledger bal expenses -M -O csv | hl chart \
  --type bar --x-column period --y-column total \
  --output reports/monthly-expenses.png --title "Monthly Expenses"

# Expense breakdown as a pie chart
hledger bal expenses --depth 2 -O csv | hl chart \
  --type pie --x-column account --y-column total \
  --output reports/expense-breakdown.png

# Spending trend as a line chart
hledger bal expenses -M -O csv | hl chart \
  --type line --x-column period --y-column total \
  --output reports/spending-trend.svg --format svg
```

## See Also

[hl ai](hl-ai.md) (can generate charts via natural language)
