# Getting Started

First-time setup and your first commands.

---

## Prerequisites

- **hledger** installed ([hledger.org/install](https://hledger.org/install.html))
- **Python 3.10+** (`python3 --version` to check)
- The project repository cloned to your machine

Verify hledger works:

```bash
hledger --version
```

---

## First Commands

From the project root directory:

```bash
# What do I own? (Balance sheet)
hledger bs

# How much did I earn/spend? (Income statement)
hledger is

# Monthly expense breakdown
hledger bal expenses -M

# Budget performance this month
hledger bal --budget -M

# List all accounts in use
hledger accounts
```

All commands automatically read `main.journal` from the current directory. No `-f` flag needed.

---

## Understanding the Output

### Balance Sheet (`hledger bs`)
Shows your current account balances:
```
Assets:
  assets:bank:prosperity:YMaximum-x0697    $12,345.67
Net: $12,345.67
```

### Income Statement (`hledger is`)
Shows income minus expenses for the current period:
```
Revenues:
  income:salary    $10,500.00
Expenses:
  expenses:food     $1,200.00
  expenses:housing  $3,400.00
  ...
Net: $2,100.00        ← positive means you saved money
```

### Budget Report (`hledger bal --budget -M`)
Shows actual spending vs. budget envelopes:
```
expenses:food:grocery    $623.41 [78% of $800]
```
Under 100% = under budget. Over 100% = overspent.

---

## Date Filtering

Most hledger commands accept date filters:

```bash
# Specific month
hledger is -b 2026-01 -e 2026-02       # January only

# This month
hledger is -p 'this month'

# Last 3 months
hledger bal expenses -M -b 2026-01 -e 2026-04    # Jan through Mar

# Specific date range
hledger reg expenses:food -b 2026-01-15 -e 2026-02-01
```

**Important**: Use `-b` (begin) and `-e` (end) for date ranges. The end date is *exclusive* — `-e 2026-02` means "up to but not including February 1st," so it captures all of January.

---

## The `hl` Toolkit

Beyond raw hledger commands, the `hl` toolkit adds powerful workflows:

```bash
# See all available commands
hl

# Import bank transactions
hl import

# Interactive transaction categorizer
hl categories

# AI assistant for natural-language queries
hl ai

# Web dashboard (browser-based reports and editing)
hl web open

# Generate a spending forecast
hl forecast-generate
```

Run `hl COMMAND --help` for details on any command.

---

## Typical Daily Workflow

1. **Check** how you're doing: `hledger bal --budget -M`
2. **Import** when you have new bank data: `hl import`
3. **Categorize** any unmatched transactions: `hl categories --uncategorized`
4. **Review** at month-end: see [End-of-Month Checklist](end-of-month.md)

---

## Next Steps

- [Importing Transactions](importing.md) — bring in bank data
- [Budgeting](budgeting.md) — create your first budget
- [hl ai — Your AI Assistant](hl-ai.md) — ask questions in plain English
