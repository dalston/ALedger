# End-of-Month Checklist

A complete monthly close-out and next-month preparation workflow. Run through this on the last day of each month (or the first day of the new month).

---

## The Checklist

### 1. Import Final Transactions (5 min)

Download the latest CSV from your bank and import:

```bash
mv ~/Downloads/export_*.csv import/
hl import --dry-run
hl import
```

### 2. Categorize Everything (10–15 min)

Clear out any uncategorized transactions:

```bash
# How many are uncategorized?
hledger reg expenses:uncategorized | wc -l

# Categorize them
hl categories --uncategorized
```

If you see recurring merchants, add rules so they're automatic next time:

```bash
# After adding rules to rules/prosperity-checking-x0697.rules:
hl recategorize -s data/2026.journal -r rules/prosperity-checking-x0697.rules --dry-run
hl recategorize -s data/2026.journal -r rules/prosperity-checking-x0697.rules
```

### 3. Reconcile (5 min)

Verify your journal matches the bank:

```bash
# Compare balances
hledger bal assets:bank

# Check for duplicates
hl dedupe --dry-run
```

Log into your bank and confirm the balance matches.

### 4. Review Budget Performance (10 min)

How did this month go?

```bash
# Budget vs actual
hledger bal --budget -M

# Income statement (did you save or spend more than you earned?)
hledger is -M

# Biggest expense categories
hledger bal expenses --depth 2 -M
```

Ask yourself:
- Which envelopes went over? Why?
- Which envelopes had money left? Can I reduce them?
- Were there any one-time expenses that skew the picture?

### 5. Review Trends (5 min)

Compare this month against previous months:

```bash
# 3-month trend
hledger bal expenses -M -b 2026-01 -e 2026-04 --depth 2

# 3-month average
hledger bal expenses -M -b 2026-01 -e 2026-04 --average --depth 2
```

Are expenses trending up or down? Any category growing unexpectedly?

### 6. Update the Forecast (2 min)

Regenerate the forecast with this month's data included:

```bash
hl forecast-generate -o budget/forecast.journal
```

### 7. Prepare Next Month's Budget (10 min)

Decide if the budget needs changes. If so, create a new budget file:

```bash
# Copy current budget as a starting point
cp budget/budget-2026-03.journal budget/budget-2026-04.journal
```

Edit `budget/budget-2026-04.journal`:
- Adjust envelopes based on this month's review
- Account for any known upcoming expenses (annual subscriptions, car registration, etc.)
- Verify total budgeted < take-home income

Update the include in `main.journal`:

```journal
include budget/budget-2026-04.journal
```

Verify:

```bash
hledger bal --budget -M
```

### 8. Back Up (1 min)

If using git:

```bash
git add -A
git commit -m "Close March 2026"
```

---

## Quick Version (5 min)

If you're short on time, at minimum:

```bash
hl import                                   # get latest transactions
hl categories --uncategorized               # categorize stragglers
hledger bal --budget -M                     # check budget
hledger is -M                               # check net savings
```

---

## Monthly Calendar Reminder

Set a recurring reminder for the 1st of each month:

> **Monthly money review** (30 min)
> Run through the end-of-month checklist in `docs/budget-system/end-of-month.md`

The habit matters more than perfection. A quick 5-minute check beats no check at all.

---

## See Also

- [Budgeting](budgeting.md) — creating budget files
- [Budget Best Practices](budget-best-practices.md) — adjustment philosophy
- [Importing Transactions](importing.md) — getting bank data in
- [Reconciling](reconciling.md) — verifying accuracy
