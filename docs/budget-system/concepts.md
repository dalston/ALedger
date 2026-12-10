# Accounting Concepts for Newcomers

You don't need an accounting degree to manage organization finances. Here are the only concepts that matter.

---

## Double-Entry Bookkeeping

Every transaction touches **two accounts**. Money doesn't appear or disappear — it moves.

```
2026-03-15 Grocery Store
    assets:bank:prosperity:YMaximum-x0697    $-85.00
    expenses:food:grocery                     $85.00
```

The bank account goes **down** $85 (`-`), and the grocery expense goes **up** $85 (`+`). The two lines — called **postings** — always sum to zero. This is the entire principle of double-entry: **every debit has an equal and opposite credit**.

Why this matters: your books are self-checking. If the numbers don't balance, hledger refuses to proceed. You'll never have a mystery discrepancy.

---

## The Five Account Types

Every account falls into one of five top-level types:

| Type | What It Represents | Normal Sign | Examples |
|---|---|---|---|
| **Assets** | What you own | Positive | Bank accounts, cash, investments |
| **Liabilities** | What you owe | Negative | Credit cards, loans, mortgage |
| **Income** | Money coming in | Negative* | Salary, interest, refunds |
| **Expenses** | Money going out | Positive | Groceries, rent, gas |
| **Equity** | Opening balances | Negative* | Starting bank balance |

*Income and equity are negative by accounting convention — they represent money flowing *into* your accounts. Don't worry about this; hledger handles the signs correctly in reports.

---

## Account Hierarchy

Accounts use colons to create a tree:

```
expenses
├── food
│   ├── grocery          ← expenses:food:grocery
│   ├── dining           ← expenses:food:dining
│   └── coffee           ← expenses:food:coffee
├── housing
│   ├── mortgage
│   └── maintenance
└── transportation
    ├── fuel
    └── tolls
```

**Parent accounts are automatic** — `expenses:food` is the sum of all its children. You never create a parent explicitly; it exists because its children exist.

---

## Transactions

A transaction is a dated event with a description and two or more postings:

```
2026-03-15 Debit Card - Sig WALMART STORE #1234
    assets:bank:prosperity:YMaximum-x0697    $-42.50
    expenses:food:grocery                     $42.50
```

- **Date**: `2026-03-15` (always YYYY-MM-DD)
- **Description**: The raw text from your bank statement
- **Postings**: Where the money came from and where it went
- **Balance**: The postings must sum to exactly zero

You can omit the amount on the last posting — hledger infers it:

```
2026-03-15 Grocery Store
    assets:bank:prosperity:YMaximum-x0697    $-42.50
    expenses:food:grocery                              ← hledger fills in $42.50
```

---

## Budgets (Envelope Method)

The envelope method means **giving every dollar a job before the month starts**. Imagine putting cash into labeled envelopes:

- Groceries: $800
- Dining: $200
- Gas: $150
- Fun: $100

When an envelope runs out, you stop spending in that category (or explicitly move money from another envelope).

In this system, budget envelopes are declared as **periodic transactions** in a budget file:

```
~ monthly
    (expenses:food:grocery)    $800
    (expenses:food:dining)     $200
```

Then `hledger bal --budget` compares your actual spending against these envelopes:

```bash
hledger bal --budget -M
```

```
                              Mar
expenses:food:grocery    $623.41 [78% of $800]
expenses:food:dining     $187.30 [94% of $200]
```

You can see at a glance: 78% of the grocery budget is used, 94% of dining. Adjust behavior or adjust the budget — either way, you're making informed decisions.

---

## Reports You'll Use

| Command | What It Shows |
|---|---|
| `hledger bs` | **Balance sheet** — what you own minus what you owe |
| `hledger is` | **Income statement** — income minus expenses = net |
| `hledger bal --budget -M` | **Budget report** — actual vs. planned per category |
| `hledger bal expenses -M` | **Expense breakdown** — where the money went |
| `hledger reg expenses:food` | **Register** — every transaction in a category |

---

## Next Steps

- [Project Structure](project-structure.md) — how the files are organized
- [Getting Started](getting-started.md) — set up and run your first report
