# Forecasting

How to predict recurring expenses and income from your transaction history.

---

## What Forecasting Does

The `hl forecast-generate` command analyzes your journal and identifies **recurring transactions** — bills, subscriptions, paychecks, regular transfers. It produces a forecast file that hledger can use for future projections.

```bash
# Preview the forecast (don't write anything)
hl forecast-generate --dry-run

# Generate and save to budget/forecast.journal
hl forecast-generate -o budget/forecast.journal
```

---

## How It Works

The tool scans your transaction history and looks for patterns:

1. **Groups transactions** by description and account
2. **Measures regularity** — does this transaction appear most months?
3. **Calculates the typical amount** — median, not average (resistant to outliers)
4. **Filters** by minimum frequency (default: appears in 40%+ of months)

Each forecast entry includes an annotation showing confidence:

```journal
~ every month
    (expenses:housing:mortgage)    $2,844.00  ; 100% of months, ~1.0x/mo
    (expenses:utilities:electric)    $255.80  ; 93% of months, ~2.6x/mo
    (income:salary)              $-5,250.00   ; 100% of months, ~2.0x/mo
```

- **100% of months** = extremely reliable (appears every month)
- **~2.0x/mo** = happens about twice per month (e.g., biweekly paychecks)

---

## Using the Forecast

### Viewing Future Projections

Once `budget/forecast.journal` is included in `main.journal`, hledger can project into the future:

```bash
# What will the next 3 months look like?
hledger bal --forecast -M -b 2026-03 -e 2026-06

# Projected income statement
hledger is --forecast -M -b 2026-03 -e 2026-06
```

### Budget Starting Point

The forecast gives you realistic baseline numbers for building a budget. Compare forecast vs. your current budget:

```bash
# What does the forecast predict?
hl forecast-generate --dry-run

# What does your budget say?
hledger bal --budget -M
```

If the forecast shows $1,800/month in groceries but your budget says $800, your budget may be too aggressive.

---

## Options

```bash
# Require transactions to appear in at least 50% of months
hl forecast-generate --min-regularity 0.5

# Require at least 4 months of history
hl forecast-generate --min-months 4

# Verbose output — show why transactions were included/excluded
hl forecast-generate -v --dry-run
```

---

## When to Regenerate

Regenerate the forecast when:
- You've imported 2+ new months of data
- A recurring expense has changed (new subscription, canceled service)
- You want to see how your spending patterns have shifted

```bash
hl forecast-generate -o budget/forecast.journal
```

---

## See Also

- [Budgeting](budgeting.md) — use forecasts to build realistic budgets
- [reference/hl-forecast-generate.md](reference/hl-forecast-generate.md) — full command reference
- [Forecast Files](file-formats/forecast-files.md) — file format deep dive
