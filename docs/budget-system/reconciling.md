# Reconciling

How to verify that your journal matches your bank's records.

---

## Why Reconcile

Mistakes happen: missed imports, duplicate entries, amount typos. Reconciliation compares your journal against the bank's truth to catch discrepancies.

---

## Quick Balance Check

The simplest reconciliation: compare your journal's bank balance against your actual bank balance.

```bash
# Your journal's bank balance
hledger bal assets:bank:prosperity:YMaximum-x0697
```

Log into your bank and compare. If they match, you're done.

---

## CSV Reconciliation

For a thorough check, reconcile a bank CSV export against your journal:

```bash
# Reconcile interactively
hl reconcile export_20260301.csv -i

# Batch mode (just show mismatches)
hl reconcile export_20260301.csv --batch

# Preview only
hl reconcile export_20260301.csv --dry-run
```

The reconciler matches transactions by date and amount, then highlights:
- **Matched**: Transaction exists in both CSV and journal ✓
- **Unmatched in CSV**: Bank shows it, journal doesn't (missed import?)
- **Unmatched in journal**: Journal shows it, bank doesn't (duplicate entry?)

---

## Checking for Duplicates

After multiple imports, duplicates can creep in:

```bash
# Detect duplicate journal entries
hl dedupe --dry-run

# Interactive duplicate resolution
hl dedupe -i

# Auto-remove exact duplicates
hl dedupe --auto --dry-run    # preview
hl dedupe --auto              # execute
```

---

## Checking Import Overlap

Before importing a new CSV, check whether it overlaps with existing data:

```bash
hl overlap import/export_20260315.csv
```

This catches cases where hledger's date-based duplicate detection might miss (e.g., same date, same amount, different merchant).

---

## Comparing Journal Versions

If you've made bulk changes, compare before and after:

```bash
# Compare two journal files
hl journal-diff data/2026.journal data/2026.journal.bak

# Show only transactions in the new file but not the old
hl journal-diff data/2026.journal data/2026.journal.bak -a
```

---

## Monthly Reconciliation Workflow

1. Download this month's full bank statement as CSV
2. Run `hl reconcile` against your journal
3. Fix any discrepancies
4. Run `hl dedupe --dry-run` to check for duplicates
5. Verify the final balance: `hledger bal assets:bank`

---

## See Also

- [reference/hl-reconcile.md](reference/hl-reconcile.md) — full reconcile reference
- [reference/hl-dedupe.md](reference/hl-dedupe.md) — duplicate detection
- [reference/hl-overlap.md](reference/hl-overlap.md) — import overlap checking
- [reference/hl-journal-diff.md](reference/hl-journal-diff.md) — journal comparison
- [End-of-Month Checklist](end-of-month.md) — includes reconciliation
