# Journal Files

The journal file is the core data format. Every real transaction lives here.

---

## File Location

- **Active data**: `data/2026.journal` (one file per year)
- **Entry point**: `main.journal` (includes all data files)

---

## Transaction Format

```journal
2026-01-15 Debit Card - Sig WALMART SUPERCENTER CITY ST #1234 #0
    assets:bank:prosperity:YMaximum-x0697    $-90.41
    expenses:food:grocery                     $90.41
```

### Anatomy

```
DATE DESCRIPTION
    ACCOUNT1    AMOUNT1
    ACCOUNT2    AMOUNT2
```

| Part | Rules |
|---|---|
| **Date** | `YYYY-MM-DD` format, always |
| **Description** | Free text — typically raw bank merchant strings |
| **Postings** | Indented with 4 spaces. At least two per transaction |
| **Amounts** | `$` prefix, negative = money leaving the account |
| **Balance** | All postings must sum to exactly zero |

### The Last Posting Can Omit the Amount

hledger infers it:

```journal
2026-01-15 Grocery Store
    assets:bank:prosperity:YMaximum-x0697    $-90.41
    expenses:food:grocery
```

hledger automatically fills in `$90.41` for the second posting.

---

## Spacing and Formatting

- **Blank line** between each transaction (required)
- **4-space indent** for postings
- **At least 2 spaces** between account name and amount
- Amounts are typically right-aligned for readability, but hledger doesn't require it

---

## Comments

```journal
; This is a line comment

2026-01-15 Grocery Store
    ; This comment is attached to the transaction
    assets:bank:prosperity:YMaximum-x0697    $-90.41
    expenses:food:grocery                     $90.41  ; inline comment
```

Comments use `;` and are ignored by hledger.

---

## Include Directives

`main.journal` uses includes to pull in other files:

```journal
include budget/forecast.journal
include budget/budget-2026-03.journal
include data/2026.journal
```

Paths are relative to the file containing the `include` directive.

---

## Account Names

Colon-separated hierarchy:

```
expenses:food:grocery
assets:bank:prosperity:YMaximum-x0697
income:salary
transfers:zelle
```

Conventions in this project:
- 5 top-level types: `assets`, `equity`, `income`, `expenses`, `transfers`
- 2–4 levels deep for most accounts
- Lowercase, hyphenated words (`tax-refund`, not `TaxRefund`)

---

## Currency

All amounts use USD with `$` prefix:

```
$90.41
$-90.41
$1,234.56
```

---

## Adding a Transaction Manually

Append to `data/2026.journal`:

```journal
2026-03-15 Coffee shop purchase
    assets:bank:prosperity:YMaximum-x0697    $-5.50
    expenses:food:coffee                      $5.50
```

Verify it parses:

```bash
hledger check
```

---

## Validation

```bash
# Check for parse errors
hledger check

# Check that all accounts are balanced
hledger bal

# Check for duplicates
hl dedupe --dry-run
```

---

## See Also

- [Budget Files](budget-files.md) — periodic transaction format
- [Forecast Files](forecast-files.md) — auto-generated recurring transactions
- [Project Structure](../project-structure.md) — how files connect
