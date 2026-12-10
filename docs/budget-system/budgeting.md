# Budgeting

How to create, maintain, and track monthly envelope budgets.

---

## The Envelope Method in 60 Seconds

Before each month starts, you decide how to split your income across spending categories:

- Groceries: $800
- Dining: $200
- Gas: $150
- ...and so on

Each category is an "envelope." During the month, you track actual spending against each envelope. When an envelope is empty, you stop spending in that category (or consciously reallocate from another).

---

## Your Budget File

The active budget lives in `budget/budget-2026-03.journal` (the filename reflects when it was last updated — you'll create new versions as your budget evolves).

### Budget File Format

```journal
~ monthly
    (expenses:food:grocery)        $800.00
    (expenses:food:dining)         $200.00
    (expenses:food:coffee)          $60.00
    (expenses:housing:mortgage)  $2,844.00
    (expenses:utilities:electric)  $225.00
```

Key points:
- `~ monthly` means these are targets, not real transactions
- Parentheses `(...)` make them "virtual" — they don't need to balance
- Each line is one budget envelope

### Checking Budget Performance

```bash
# This month: actual vs budget
hledger bal --budget -M

# Specific months
hledger bal --budget -M -b 2026-01 -e 2026-04

# Detailed view (all subcategories)
hledger bal --budget -M --depth 4

# Just food categories
hledger bal --budget -M expenses:food
```

Output looks like:

```
                                      Mar
expenses:food:grocery     $623.41 [78% of  $800]
expenses:food:dining      $187.30 [94% of  $200]
expenses:food:coffee       $42.00 [70% of   $60]
```

Under 100% = on track. Over 100% = overspent.

---

## Creating a Budget from Scratch

### Step 1: See What You Actually Spend

Before budgeting, look at your real spending patterns:

```bash
# Average monthly expenses by category (last 3 months)
hledger bal expenses -M -b 2026-01 -e 2026-04 --average --depth 2

# Detailed breakdown
hledger bal expenses -M -b 2026-01 -e 2026-04 --average --depth 3
```

### Step 2: Use the Forecast as a Starting Point

The forecast shows your detected recurring expenses:

```bash
hl forecast-generate --dry-run
```

This gives you a realistic baseline — what you actually spend, not what you hope to spend.

### Step 3: Write the Budget File

Create `budget/budget-2026-04.journal`:

```journal
; Budget for April 2026
; Take-home: $10,500/mo
; Total budgeted: $9,400/mo (90% allocation, 10% margin)

; ── GIVING ──────────────────────────────────────────────
~ monthly
    (expenses:giving:church)       $1,500.00
    (expenses:giving:charity)        $320.00

; ── HOUSING ─────────────────────────────────────────────
~ monthly
    (expenses:housing:mortgage)    $2,844.00
    (expenses:housing:hoa)           $340.00
    (expenses:housing:maintenance)   $200.00

; ── FOOD ────────────────────────────────────────────────
~ monthly
    (expenses:food:grocery)          $800.00
    (expenses:food:dining)           $200.00
    (expenses:food:coffee)            $60.00

; Add more categories...
```

### Step 4: Include It in main.journal

Replace the old budget include line:

```journal
include budget/budget-2026-04.journal
```

### Step 5: Verify

```bash
hledger bal --budget -M
```

---

## Updating Your Budget

### Mid-Month Adjustments

Edit the budget file directly. For example, if you overspent on dining but have room in groceries:

```journal
    (expenses:food:grocery)          $700.00    ; was $800, moved $100 to dining
    (expenses:food:dining)           $300.00    ; was $200, borrowed from grocery
```

### Monthly Budget Rollover

At month-end, evaluate whether your budget needs changes for next month. See [End-of-Month Checklist](end-of-month.md).

**Tip**: Keep old budget files for reference. Name them by the month they were activated: `budget-2026-03.journal`, `budget-2026-04.journal`, etc.

---

## Budget Reports

### Overview: Where Am I This Month?

```bash
hledger bal --budget -M
```

### Category Deep-Dive

```bash
# Everything under food
hledger bal --budget -M expenses:food --depth 4

# Just housing
hledger bal --budget -M expenses:housing
```

### Multi-Month Trend

```bash
# Budget performance over time
hledger bal --budget -M -b 2026-01 -e 2026-04

# With averages
hledger bal --budget -M -b 2026-01 -e 2026-04 --average
```

### Income vs Total Expenses

```bash
# Quick check: am I spending less than I earn?
hledger is -M
```

The "Net" line at the bottom tells you: positive = saving, negative = deficit.

---

## Budget Math

A healthy budget follows this formula:

```
Take-home income                   $10,500
  − Total budgeted expenses         $9,400
  = Safety margin                    $1,100 (10%)
```

Aim for a **5–15% margin** to absorb irregular expenses. If your budget equals your income exactly, any surprise (car repair, medical bill) forces debt.

---

## See Also

- [Budget Best Practices](budget-best-practices.md) — tips, mistakes, and philosophy
- [Forecasting](forecasting.md) — predict recurring expenses from history
- [End-of-Month Checklist](end-of-month.md) — monthly review workflow
- [Budget Files](file-formats/budget-files.md) — format deep dive
