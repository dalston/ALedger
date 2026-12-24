# Importing Bank Transactions

How to get bank data into your journal — from CSV download to categorized transactions.

---

## Overview

```
Download CSV → import/ → hl import → data/2026.journal → hl categories
```

The process is designed to be safe: preview before committing, automatic duplicate detection, and CSVs are archived (never deleted).

---

## Step 1: Download Your Bank CSV

Export transactions from your bank's website. Place the CSV file in the `import/` directory:

```bash
# Move the downloaded CSV to the import directory
mv ~/Downloads/export_20260301.csv import/
```

The filename should match the pattern in `etc/import.yaml` (default: `export_*.csv`).

---

## Step 2: Preview the Import

Always preview first:

```bash
hl import --dry-run
```

This shows what transactions would be added **without modifying any files**. Check for:
- Correct dates and amounts
- Reasonable categories assigned by rules
- No obvious duplicates

---

## Step 3: Import

```bash
hl import
```

What happens:
1. The CSV is preprocessed (whitespace normalized, dollar signs cleaned)
2. hledger's import mechanism adds new transactions to `data/2026.journal`
3. Duplicate transactions (already in the journal) are skipped automatically
4. The CSV is moved to `imported/` for archival

---

## Step 4: Review and Categorize

After importing, check for uncategorized transactions:

```bash
# See what's uncategorized
hledger reg expenses:uncategorized

# Open the interactive categorizer
hl categories --uncategorized
```

See [Categorizing Transactions](categorizing.md) for the full workflow.

---

## Listing Available CSVs

```bash
# Show CSVs ready for import
hl import --list
```

---

## Advanced: Manual Preprocessing

If a CSV has issues (duplicate rows, encoding problems), preprocess it first:

```bash
# Clean the CSV
hl preprocess import/export_20260301.csv -o import/export_20260301_clean.csv

# Check for overlaps with existing journal entries
hl overlap import/export_20260301_clean.csv

# Then import the cleaned version
hl import -f import/export_20260301_clean.csv
```

---

## Advanced: Merging Overlapping Downloads

If you downloaded two CSV exports that overlap in time:

```bash
hl merge import/export_20260215.csv import/export_20260301.csv -o import/merged.csv
```

This deduplicates by date + description + amount, keeping one copy of each transaction.

---

## Troubleshooting

### "No new transactions"
The import mechanism uses `.latest` tracking files to skip already-imported dates. If you need to re-import:

```bash
# Check import tracking status
hl latest status

# Reset tracking to re-import everything
hl latest reset --dry-run    # preview
hl latest reset              # do it
```

### Wrong categories assigned
Add or fix rules in `rules/prosperity.rules`, then re-apply:

```bash
hl recategorize -s data/2026.journal -r rules/prosperity.rules --dry-run
```

See [Categorizing Transactions](categorizing.md).

---

## Duplicate conflicts (new `aledger import` / web Import / OFX)

Exact duplicates — same date, description, status, comment/tags
and postings as a journal transaction (multiset-aware) — are
auto-skipped and counted. A near match that differs in any
field (date within 3 days + same signed amount/commodity +
similar description; amount changed + very similar
description; or same FITID/check number) is a **conflict** and
is never auto-merged or silently skipped. The chooser card
shows existing / new / modified transactions plus option 4:

1. Keep existing — skip the new row
2. New replaces existing
3. Modify values (merged: new bank values, existing
   comment/tags and cleared status preserved, pending
   cleared), then replace existing
4. Not a duplicate — add new, keep existing

Web: confirming with unresolved conflicts opens the popup
chooser (apply-all existing/replace with confirmation, final
summary, cancel writes nothing). CLI:
`aledger import FILE --write --on-conflict skip|replace|add|ask`
(default `ask`: text chooser, or `--conflict-ui tui` for the
curses card chooser; headless `ask` skips conflicts and
reports them). OFX: `aledger ofx FILE --write --yes
--on-conflict ...` (text chooser). Replacements land in the
journal file owning the existing block (includes followed);
every touched file is backed up, written atomically and
re-parsed, and one undo restores appends + replacements.

## See Also

- [reference/hl-import.md](reference/hl-import.md) — full command reference
- [reference/hl-preprocess.md](reference/hl-preprocess.md) — CSV cleaning
- [reference/hl-merge.md](reference/hl-merge.md) — merging CSVs
- [reference/hl-overlap.md](reference/hl-overlap.md) — overlap detection
- [Categorizing Transactions](categorizing.md) — next step after import
