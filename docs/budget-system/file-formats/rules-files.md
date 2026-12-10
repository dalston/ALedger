# Rules Files

Rules files tell hledger how to parse bank CSV exports and automatically categorize transactions.

---

## File Location

- **Active rules**: `rules/prosperity.rules`
- **Template**: `rules/prosperity.rules.template`
- **Used by**: `hl import`, `hl recategorize`, `hledger import`

---

## File Structure

A rules file has two sections:

### 1. CSV Parsing Header (Top ~10 Lines)

```
skip 1
fields date, description, check_number, amount, balance, order, category
date-format %m/%d/%Y
currency $
account1 assets:bank:prosperity:YMaximum-x0697
account2 expenses:uncategorized
```

| Directive | Meaning |
|---|---|
| `skip 1` | Skip the first line (CSV header row) |
| `fields ...` | Map CSV columns to hledger fields |
| `date-format` | How dates appear in the CSV (`%m/%d/%Y` = `03/15/2026`) |
| `currency $` | Prefix all amounts with `$` |
| `account1` | The bank account (where money moves from/to) |
| `account2` | Default category when no rule matches |

### 2. Categorization Rules (Bulk of the File)

```
if Walmart
 account2 expenses:food:grocery

if NETFLIX
 account2 expenses:subscriptions:streaming:netflix

if SHELL OIL
 account2 expenses:transportation:fuel
```

Each rule block:
- `if PATTERN` — matches a substring in the transaction description (case-insensitive)
- `account2 CATEGORY` — assigns this expense category when the pattern matches

---

## Rule Matching

### Simple Substring Match

```
if Walmart
 account2 expenses:food:grocery
```

Matches any description containing "Walmart" (case-insensitive): "Debit Card - WALMART SUPERCENTER", "WALMART.COM", etc.

### Multiple Patterns for One Category

```
if
Kroger
Publix
Aldi
HEB
 account2 expenses:food:grocery
```

Multiple `if` lines match any of the listed patterns to the same category.

### First Match Wins

Rules are checked in order. The first matching rule sets the category. Put more specific rules before general ones:

```
; Specific (first)
if WALMART PHARMACY
 account2 expenses:health:pharmacy

; General (second)
if WALMART
 account2 expenses:food:grocery
```

---

## Rule Organization

Rules in this project are organized by confidence level and category:

```
; ═══════════════════════════════════════════════════════
; HIGH CONFIDENCE — Exact merchant matches
; ═══════════════════════════════════════════════════════

; ── Food ────────────────────────────────────────────
if Walmart
 account2 expenses:food:grocery

if Kroger
 account2 expenses:food:grocery

; ── Housing ─────────────────────────────────────────
if MORTGAGE PAYMENT
 account2 expenses:housing:mortgage

; ═══════════════════════════════════════════════════════
; MEDIUM CONFIDENCE — Partial matches
; ═══════════════════════════════════════════════════════

if RESTAURANT
 account2 expenses:food:dining
```

---

## Special Rule: Pre-Categorized CSV Entries

```
if %category .
 account2 %category
```

This rule handles CSV rows that already have a category column filled in. If the bank's CSV includes a category, this passes it through directly.

---

## The Default Category

When no rule matches, the transaction gets:

```
account2 expenses:uncategorized
```

After importing, review uncategorized transactions and add new rules:

```bash
# Find uncategorized transactions
hledger reg expenses:uncategorized

# After adding rules, re-apply
hl recategorize -s data/2026.journal -r rules/prosperity.rules --dry-run
```

---

## Adding a New Rule

1. Find the uncategorized transaction description:
   ```bash
   hledger reg expenses:uncategorized
   ```

2. Identify the unique merchant string (e.g., "COSTCO WHOLESALE")

3. Add a rule to `rules/prosperity.rules` in the appropriate section:
   ```
   if COSTCO
    account2 expenses:food:grocery
   ```

4. Re-apply rules:
   ```bash
   hl recategorize -s data/2026.journal -r rules/prosperity.rules --dry-run
   hl recategorize -s data/2026.journal -r rules/prosperity.rules
   ```

---

## Auto-Generating Rules

If you've manually categorized many transactions, extract rules from your history:

```bash
hl rules-generate -f main.journal -o rules/new-rules.rules --dry-run

# Compare against existing rules
hl rules-diff rules/prosperity.rules rules/new-rules.rules
```

---

## The Template File

`rules/prosperity.rules.template` contains just the CSV parsing header without any categorization rules. It's used by `hl rules-generate` as a starting point.

---

## See Also

- [Categorizing Transactions](../categorizing.md) — how to use rules in practice
- [reference/hl-recategorize.md](../reference/hl-recategorize.md) — re-apply rules
- [reference/hl-rules-generate.md](../reference/hl-rules-generate.md) — auto-generate rules
- [reference/hl-rules-diff.md](../reference/hl-rules-diff.md) — compare rules files
