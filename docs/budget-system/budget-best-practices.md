# Budget Best Practices

Hard-won tips for making envelope budgeting work in real life.

---

## The Golden Rules

### 1. Budget Before the Month Starts

Don't react to spending — plan it. Before each month begins, review last month's performance and adjust envelopes. A budget written on March 28 for April is infinitely more useful than one written on April 15.

### 2. Give Every Dollar a Job

Your budget should account for your full take-home income. "Unbudgeted" money becomes invisible spending. Assign it explicitly — even if the category is `savings` or `margin`.

### 3. Keep a Margin

Budget 85–95% of your income, not 100%. The remaining 5–15% absorbs irregular expenses without blowing the budget. In this system, a ~10% margin ($1,100 on $10,500 income) provides breathing room.

### 4. Budget for Irregular Expenses

Some expenses don't hit every month: car registration, annual subscriptions, holiday gifts. Create "sinking fund" envelopes that accumulate monthly:

```journal
~ monthly
    (expenses:insurance:auto)      $155.00   ; semi-annual, budget monthly
    (expenses:taxes:preparation)    $40.00   ; annual, budget monthly
    (expenses:gifts)               $100.00   ; smooth out holiday spending
```

### 5. Adjust Without Guilt

A budget is a plan, not a cage. If groceries cost more than expected, move money from another envelope. The point is **conscious decisions**, not perfect adherence:

```bash
# Check which categories have room
hledger bal --budget -M
```

Under-budget categories can donate to over-budget ones.

---

## Common Mistakes

### Budgeting Your Gross Income

Budget your **take-home** (net) pay — the amount that actually hits your bank account. Taxes, retirement contributions, and insurance premiums are already deducted.

### Too Many Categories

Start with 10–15 envelopes. You can always add more. Too many categories makes budgeting feel like a second job.

### Ignoring Small Recurring Charges

$10 subscriptions add up. In this system, there are 8+ streaming/software subscriptions totaling ~$83/month. Track them:

```bash
hledger bal expenses:subscriptions --depth 4
```

### Setting Aspirational Numbers

Budget based on **what you actually spend** (use `hledger bal expenses -M --average`), then reduce gradually. Cutting groceries from $2,000 to $800 in one month sets you up for failure. Aim for $1,800 first.

### Never Reviewing

A budget you don't look at doesn't work. Check `hledger bal --budget -M` at least weekly. The end-of-month review (see [End-of-Month Checklist](end-of-month.md)) is essential.

---

## The Envelope Method: Practical Tips

### When an Envelope Runs Out

You have three options:
1. **Stop spending** in that category until next month
2. **Move money** from an under-budget category (adjust the budget file)
3. **Accept the overage** and note it in your review — some months are just expensive

Option 2 is usually the right choice. The budget is a living document.

### Handling Variable Income

If income varies month to month, budget based on your **lowest expected month**. In months with extra income, put the surplus into savings or sinking funds.

### Joint Finances

When two people share finances, the budget is a **communication tool**. Review it together monthly. The numbers create a shared language for spending decisions.

### Cash and Transfers

Money moved between your own accounts isn't an expense — it's a transfer:

```
transfers:internal       Moving money between own accounts
transfers:zelle          Zelle payments
transfers:venmo          Venmo payments
```

Don't budget for transfers unless they represent actual spending (e.g., Venmo to a restaurant for a group dinner should be `expenses:food:dining`, not `transfers:venmo`).

---

## Building Your First Budget: Step by Step

1. **Pull 3 months of actual spending**:
   ```bash
   hledger bal expenses -M -b 2026-01 -e 2026-04 --average --depth 3
   ```

2. **Generate a forecast for comparison**:
   ```bash
   hl forecast-generate --dry-run
   ```

3. **List your fixed expenses** (mortgage, insurance, subscriptions — these rarely change)

4. **Set variable envelopes** (food, gas, shopping — based on your 3-month average, rounded up slightly)

5. **Total it up** — must be less than take-home income

6. **Add a margin line** — whatever's left after all envelopes:
   ```journal
   ; Margin: $10,500 - $9,400 = $1,100 (10.5%)
   ```

7. **Write the budget file** — see [Budgeting](budgeting.md) for the format

8. **Review weekly** — `hledger bal --budget -M` becomes your new habit

---

## Key Reports for Budget Management

| I want to know... | Command |
|---|---|
| Am I on track this month? | `hledger bal --budget -M` |
| How much is left in an envelope? | `hledger bal --budget -M expenses:food` |
| What's my average monthly spending? | `hledger bal expenses -M --average` |
| Where does money actually go? | `hledger bal expenses --depth 2 -M` |
| Am I saving or losing money? | `hledger is -M` |
| What are my recurring expenses? | `hl forecast-generate --dry-run` |

---

## See Also

- [Budgeting](budgeting.md) — creating and maintaining budgets
- [Forecasting](forecasting.md) — predict spending from history
- [End-of-Month Checklist](end-of-month.md) — monthly review workflow
