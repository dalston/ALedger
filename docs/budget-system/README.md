# Organization Budget System

A plain-text organization accounting system built on [hledger](https://hledger.org) and the `hl` command-line toolkit. Every dollar is tracked in human-readable text files — no database, no cloud service, no vendor lock-in.

---

## What This System Does

- **Imports** bank transactions automatically from CSV exports
- **Categorizes** spending using pattern-matching rules (315+ rules)
- **Budgets** with monthly envelopes so every dollar has a job
- **Forecasts** recurring expenses from your actual history
- **Reconciles** bank statements against your records
- **Reports** on income, expenses, and budget performance with a single command

## Why Plain Text

| Benefit | How |
|---|---|
| **You own your data** | Files are UTF-8 text — readable with any editor, forever |
| **Version control** | Track every change with `git` |
| **Scriptable** | Pipe `hledger` output through any Unix tool |
| **Fast** | 1,600+ transactions query in milliseconds |
| **Auditable** | Every transaction visible, every rule inspectable |

---

## Quick Start

```bash
# See your current balances
hledger bs

# This month's income vs expenses
hledger is

# Budget performance this month
hledger bal --budget -M

# Import new bank transactions
hl import --dry-run          # preview first
hl import                    # import for real

# Categorize uncategorized transactions
hl categories --uncategorized
```

---

## Documentation Index

### Getting Started
| Document | Description |
|---|---|
| [Accounting Concepts](concepts.md) | Double-entry basics for complete newcomers |
| [Project Structure](project-structure.md) | Directories, files, and how they connect |
| [Getting Started](getting-started.md) | First-time setup walkthrough |

### How-To Guides (Day-to-Day)
| Document | Description |
|---|---|
| [Importing Transactions](importing.md) | Get bank data into your journal |
| [Categorizing Transactions](categorizing.md) | Assign categories with rules, TUI, or AI |
| [Budgeting](budgeting.md) | Create and maintain monthly envelope budgets |
| [Budget Best Practices](budget-best-practices.md) | Tips, common mistakes, and the envelope method |
| [Forecasting](forecasting.md) | Predict future spending from history |
| [Reconciling](reconciling.md) | Verify your records match the bank |
| [End-of-Month Checklist](end-of-month.md) | Monthly close-out and next-month prep |

### Tools
| Document | Description |
|---|---|
| [hl ai — Your AI Assistant](hl-ai.md) | Chat with your finances using natural language |
| [Local AI with Ollama](ollama-setup.md) | Install Ollama, choose a model, run AI tools privately |
| [hl Command Reference](reference/hl.md) | Man-page-style docs for every `hl` subcommand |

### File Format Deep Dives
| Document | Description |
|---|---|
| [Journal Files](file-formats/journal-files.md) | Transaction format and conventions |
| [Budget Files](file-formats/budget-files.md) | Periodic transaction syntax for envelopes |
| [Forecast Files](file-formats/forecast-files.md) | Auto-generated recurring expense projections |
| [Rules Files](file-formats/rules-files.md) | CSV parsing and auto-categorization rules |
| [Config Files](file-formats/config-files.md) | Import config and hledger settings |

---

## System at a Glance

```
Bank CSV Export
     │
     ▼
┌──────────┐    ┌──────────────┐    ┌──────────────┐
│ hl import │───▶│ data/2026    │◀───│ hl categories│
│           │    │ .journal     │    │ (categorize) │
└──────────┘    └──────┬───────┘    └──────────────┘
                       │
              ┌────────┴────────┐
              ▼                 ▼
     ┌──────────────┐  ┌──────────────┐
     │ hledger is   │  │ hledger bal   │
     │ (income stmt)│  │ --budget      │
     └──────────────┘  └──────────────┘
```
