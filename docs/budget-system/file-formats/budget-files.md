# Budget Files

Budget files define monthly spending targets using hledger's periodic transaction syntax.

---

## File Location

- **Active budget**: `budget/budget-2026-03.journal` (or whichever month is current)
- **Included by**: `main.journal`

---

## Format

```journal
~ monthly
    (expenses:food:grocery)        $800.00
    (expenses:food:dining)         $200.00
    (expenses:food:coffee)          $60.00
```

### Key Syntax

| Element | Meaning |
|---|---|
| `~ monthly` | This is a periodic (budget) transaction, repeating monthly |
| `(account)` | Parentheses = virtual posting (doesn't need to balance) |
| `$800.00` | The budgeted amount for this envelope |

### Why Parentheses?

Regular postings must balance to zero. Budget declarations are one-sided targets — you're saying "I plan to spend $800 on groceries" without specifying where the money comes from. Parentheses make the posting "virtual," exempting it from the balance requirement.

---

## Full Budget File Example

```journal
; Budget for March 2026
; Take-home: $10,500/mo
; Total budgeted: $9,423/mo (90% allocation)

; ── GIVING ($1,820) ─────────────────────────────────────
~ monthly
    (expenses:giving:church)         $1,500.00
    (expenses:giving:charity)          $320.00

; ── HOUSING ($3,480) ────────────────────────────────────
~ monthly
    (expenses:housing:mortgage)      $2,844.00
    (expenses:housing:hoa)             $340.00
    (expenses:housing:maintenance)     $200.00
    (expenses:housing:furnishing)      $100.00

; ── FOOD ($2,060) ───────────────────────────────────────
~ monthly
    (expenses:food:grocery)            $800.00
    (expenses:food:dining)             $200.00
    (expenses:food:coffee)              $60.00
    (expenses:food:grocery)          $1,000.00   ; NOTE: can have multiple entries

; ── UTILITIES ($446) ────────────────────────────────────
~ monthly
    (expenses:utilities:electric)      $225.00
    (expenses:utilities:water)          $45.00
    (expenses:utilities:phone)          $96.00
    (expenses:utilities:internet)       $80.00
```

### Conventions

- **Section headers** use comment lines with category totals
- **Derivation notes** explain how numbers were calculated (in comments)
- **Multiple `~ monthly` blocks** are allowed — hledger combines them
- **Budget summary** at the bottom shows total vs. income

---

## How hledger Uses Budget Files

When included in `main.journal`, the budget activates the `--budget` report:

```bash
# Compare actual spending against budget targets
hledger bal --budget -M

# Just food categories
hledger bal --budget -M expenses:food

# Multiple months
hledger bal --budget -M -b 2026-01 -e 2026-04
```

Output:

```
                                          Mar
expenses:food:grocery       $623.41 [78% of  $800]
expenses:food:dining        $187.30 [94% of  $200]
expenses:food:coffee         $42.00 [70% of   $60]
```

Categories without a budget line are excluded from the budget report (they still appear in regular `hledger bal` output).

---

## Creating a New Monthly Budget

```bash
# Copy the current budget
cp budget/budget-2026-03.journal budget/budget-2026-04.journal

# Edit the new file
$EDITOR budget/budget-2026-04.journal

# Update main.journal to include the new budget
# Change: include budget/budget-2026-03.journal
# To:     include budget/budget-2026-04.journal
```

---

## Other Period Intervals

While `~ monthly` is the most common, hledger supports:

| Syntax | Period |
|---|---|
| `~ monthly` | Every month |
| `~ weekly` | Every week |
| `~ quarterly` | Every 3 months |
| `~ yearly` | Every year |
| `~ every 2 months` | Custom interval |

For organization budgeting, `~ monthly` is almost always what you want.

---

## See Also

- [Budgeting](../budgeting.md) — how to create and maintain budgets
- [Budget Best Practices](../budget-best-practices.md) — tips and philosophy
- [Journal Files](journal-files.md) — real transaction format
- [Forecast Files](forecast-files.md) — auto-generated predictions
