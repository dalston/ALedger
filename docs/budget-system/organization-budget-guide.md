# Organization Budget Guide

A practical, start-to-finish guide for managing a organization budget with
hledger and the `hl` toolkit. Covers forecasting, budgeting, importing
bank transactions, reconciling, and a repeatable end-of-month workflow.

**Audience:** Someone new to accounting, hledger, and this project.
No prior bookkeeping knowledge is assumed.

---

## Contents

1. [Core Concepts](#1-core-concepts)
2. [How the Files Fit Together](#2-how-the-files-fit-together)
3. [Forecasting Recurring Expenses](#3-forecasting-recurring-expenses)
4. [Creating a Budget](#4-creating-a-budget)
5. [Importing Bank Transactions](#5-importing-bank-transactions)
6. [Reconciling Your Bank Statement](#6-reconciling-your-bank-statement)
7. [Checking Budget Performance](#7-checking-budget-performance)
8. [End-of-Month Workflow](#8-end-of-month-workflow)
9. [Quick Reference](#9-quick-reference)

---

## 1. Core Concepts

### Double-entry bookkeeping in one paragraph

Every dollar that moves is recorded twice: it leaves one account and
enters another. When you buy groceries for $90, your bank account
decreases by $90 and your grocery expense increases by $90. The two
sides always balance to zero. That's the entire idea.

### Accounts are organized in a tree

Account names use colons to form a hierarchy:

```
expenses
├── food
│   ├── grocery
│   ├── dining
│   └── coffee
├── housing
│   ├── mortgage
│   └── maintenance
└── utilities
    ├── electric
    └── water
```

`expenses:food` is automatically the sum of `expenses:food:grocery`,
`expenses:food:dining`, and `expenses:food:coffee`. You never have to
add them up yourself — hledger does it.

### Three key ideas

| Concept | What it means | Example |
|---------|---------------|---------|
| **Forecast** | What you *actually* spend, projected forward from history | "Based on the last 12 months, you average $2,060/mo on food" |
| **Budget** | What you *plan* to spend — an intentional target | "I want to limit food to $2,010/mo" |
| **Reconciliation** | Verifying that your records match the bank's records | "My journal says $4,312.50; the bank says $4,312.50 — good" |

The monthly cycle is: **forecast → budget → import → reconcile → review**.

---

## 2. How the Files Fit Together

```
main.journal                    ← hledger reads this file
  ├── include budget/budget-2026-03.journal   ← budget targets
  └── include data/2026.journal                ← actual transactions
```

- **`main.journal`** is the entry point. It contains only `include`
  lines — never add transactions here directly.
- **`data/2026.journal`** holds every real transaction for the year,
  in chronological order.
- **`budget/budget-2026-03.journal`** declares your monthly spending
  targets so hledger can compare planned vs. actual.

When you run any `hledger` or `hl` command against `main.journal`,
it reads all three files as one combined ledger.

### Other important files

| File | Purpose |
|------|---------|
| `budget/forecast.journal` | Auto-generated forecast of recurring income and expenses |
| `rules/prosperity.rules` | Tells hledger how to read your bank's CSV and auto-categorize transactions |
| `etc/import.yaml` | Configuration for the import workflow (file paths, bank mappings) |
| `import/` | Drop zone for downloaded bank CSV files |
| `imported/` | Archive of CSVs that have already been imported |

---

## 3. Forecasting Recurring Expenses

Before you can set a realistic budget, you need to know what you
actually spend. The `hl forecast-generate` command analyzes your
transaction history and identifies recurring patterns.

### Generate a forecast

```bash
hl forecast-generate -f main.journal -o budget/forecast.journal \
    --bank-account assets:bank:prosperity:YMaximum-x0697
```

This scans every transaction in your journal, finds accounts that
appear regularly, computes monthly averages, and writes a forecast file.

### What the output looks like

The generated `budget/forecast.journal` contains blocks like this:

```journal
;; --------------------------------------------------
;; INCOME                               $-12,052.80/mo
;; --------------------------------------------------

~ every month  income
    (income:salary)       $-12,049.02  ; 93% of months, ~2.6x/mo
    (income:interest)         $-3.78  ; 93% of months, ~1.0x/mo
```

Each line tells you:

- **The account** — where the money goes (e.g., `income:salary`).
- **The monthly average** — how much, on average, flows through that account.
- **The regularity** — how consistently it appears ("93% of months" means
  it showed up in almost every month of your history).
- **The frequency** — how many times per month ("~2.6x/mo" means about
  2–3 transactions per month in that category).

### Tuning the forecast

| Option | Default | What it does |
|--------|---------|-------------|
| `--min-months` | 3 | Account must appear in at least this many months to be included |
| `--min-regularity` | 0.4 | Account must appear in at least 40% of months |

To see only highly regular expenses (things you pay every single month):

```bash
hl forecast-generate -f main.journal --min-regularity 0.8 --dry-run
```

The `--dry-run` flag prints the forecast to the screen without writing
a file, so you can experiment freely.

### Previewing future months

Once you have a forecast file, you can project it forward:

```bash
hledger bal --forecast -f budget/forecast.journal -M \
    -b 2026-03 -e 2026-06 --depth 1
```

```
Balance changes in 2026-03-01..2026-05-31:
┌───────────╥────────────┬────────────┬────────────┐
│           ║        Mar │        Apr │        May │
╞═══════════╬════════════╪════════════╪════════════╡
│ expenses  ║  $13453.27 │  $13453.27 │  $13453.27 │
│ income    ║ $-12052.80 │ $-12052.80 │ $-12052.80 │
│ transfers ║   $-409.84 │   $-409.84 │   $-409.84 │
├───────────╫────────────┼────────────┼────────────┤
│           ║    $990.63 │    $990.63 │    $990.63 │
└───────────╨────────────┴────────────┴────────────┘
```

This tells you: if spending patterns continue unchanged, you'll spend
about $990 more than you earn each month. That's the gap a budget
is designed to close.

---

## 4. Creating a Budget

A forecast tells you what *is*. A budget tells you what *should be*.
The forecast is your starting point — then you make intentional choices
about where to cut, hold, or increase.

### Budget file structure

A budget file uses hledger's periodic transaction syntax. Each block
starts with `~ monthly` and lists the accounts you want to track:

```journal
;; --------------------------------------------------
;; FOOD                                    $2,010/mo
;; --------------------------------------------------

~ monthly
    (expenses:food:grocery)       $1,500.00
    (expenses:food:dining)          $450.00
    (expenses:food:coffee)           $60.00
```

Key details:

- **`~ monthly`** tells hledger "this is a monthly budget target, not a
  real transaction."
- **Parenthesized accounts** like `(expenses:food:grocery)` are virtual
  postings — they don't need to balance to zero because they're targets,
  not real money movement.
- **Positive amounts** for expenses (money going out).
- **Comments** (lines starting with `;;`) are free-form notes.

### Step-by-step: building your first budget

1. **Start from the forecast.** Open `budget/forecast.journal` and
   review the monthly averages. These are your baselines.

2. **Create a new budget file:**

   ```bash
   cp budget/forecast.journal budget/budget-2026-04.journal
   ```

3. **Edit the file.** For each category, decide: keep the average,
   reduce it, or increase it. Add comments explaining your reasoning.

   ```journal
   ;; --------------------------------------------------
   ;; FOOD                                    $2,010/mo
   ;; --------------------------------------------------
   ;; Forecast average was $2,060.  Reducing dining by $50.

   ~ monthly
       (expenses:food:grocery)       $1,500.00
       (expenses:food:dining)          $450.00
       (expenses:food:coffee)           $60.00
   ```

4. **Include it in `main.journal`.** Replace the old budget include
   line with the new file:

   ```journal
   include budget/budget-2026-04.journal
   include data/2026.journal
   ```

5. **Verify it works:**

   ```bash
   hledger bal --budget -f main.journal -b 2026-04 -e 2026-05
   ```

### Tips for a realistic budget

- **Don't budget to zero.** Leave a margin between total expenses and
  take-home income. A 5–10% buffer absorbs surprises.
- **Use the forecast as a reality check.** If you forecast $1,665/mo on
  groceries but budget $800, that's a 50% cut — probably unrealistic.
- **Group categories by priority.** Fixed costs (mortgage, insurance)
  come first. Discretionary spending (shopping, dining) is where you
  have room to adjust.
- **Add a summary comment** at the bottom of the budget file:

  ```journal
  ;; ========================
  ;; BUDGET SUMMARY
  ;; ========================
  ;; Total planned expenses:    $9,423
  ;; Estimated take-home:      $10,500
  ;; Monthly margin:            $1,077 (10%)
  ```

For detailed syntax reference (quarterly envelopes, yearly targets,
advanced periodic rules), see [docs/envelope-budgeting.md](envelope-budgeting.md).

---

## 5. Importing Bank Transactions

Bank transactions are how reality enters your ledger. The workflow is:
download a CSV from your bank, import it, then review.

### Quick import

```bash
hl import
```

With no arguments, `hl import` does the following automatically:

1. Looks in `import/` for CSV files matching the configured pattern
   (e.g., `export_*.csv`).
2. Previews what will be imported (transaction count, date range).
3. Asks for confirmation.
4. Runs `hledger import` with the appropriate rules file to convert CSV
   rows into journal transactions.
5. Appends the new transactions to `data/2026.journal`.
6. Moves the processed CSV to `imported/` so it won't be imported again.

### Step by step

1. **Download your bank statement** as CSV and place it in `import/`:

   ```bash
   mv ~/Downloads/export_20260301.csv import/
   ```

2. **Preview first** (always recommended):

   ```bash
   hl import --dry-run
   ```

   This shows exactly what would be imported without changing any files.

3. **Import for real:**

   ```bash
   hl import
   ```

4. **Check for uncategorized transactions:**

   ```bash
   hledger reg expenses:uncategorized -f main.journal
   ```

   Any transaction the rules file couldn't match lands in
   `expenses:uncategorized`. You have two options:
   - **Add a rule** to `rules/prosperity.rules` so future imports of
     that merchant are categorized automatically.
   - **Edit the transaction** in `data/2026.journal` to assign the
     correct account manually.

### Importing a specific file

```bash
hl import -f import/export_20260301.csv
```

### What the rules file does

The file `rules/prosperity.rules` has two jobs:

1. **CSV parsing** — tells hledger which columns are the date,
   description, amount, etc.
2. **Auto-categorization** — pattern-matching rules that assign expense
   categories based on merchant names:

   ```
   if Walmart
     account2  expenses:food:grocery

   if Netflix
     account2  expenses:subscriptions:streaming:netflix
   ```

   When a transaction description contains "Walmart", it's
   automatically filed under `expenses:food:grocery`.

---

## 6. Reconciling Your Bank Statement

Reconciliation answers one question: **does my journal match the bank?**

After importing, run the reconcile command against the same CSV you
imported:

```bash
hl reconcile import/export_20260301.csv -f main.journal
```

This compares the running balance in the CSV (what the bank says)
against the computed balance in your journal (what hledger says) for
each date. If they match, you're good. If they diverge, something
needs investigation.

### What discrepancies mean

| Situation | Likely cause | Fix |
|-----------|-------------|-----|
| Journal balance is lower than bank | A deposit is missing from the journal | Check for un-imported transactions |
| Journal balance is higher than bank | An expense is missing from the journal | Look for transactions in the CSV that weren't imported |
| Small rounding difference | Rare edge case | Usually safe to ignore if < $0.01 |

### Interactive mode

For a side-by-side visual comparison:

```bash
hl reconcile import/export_20260301.csv -f main.journal --interactive
```

This launches an ncurses interface showing bank and journal entries
lined up by date, with discrepancies highlighted.

### Verbose output

For a detailed per-date table without the full TUI:

```bash
hl reconcile imported/export_20260301.csv -f main.journal --verbose
```

---

## 7. Checking Budget Performance

This is the payoff: seeing how your actual spending compares to your
plan.

### Monthly budget report

```bash
hledger bal --budget -M -f main.journal -b 2026-01 -e 2026-02
```

```
Budget performance in 2026-01:

┌───────────────────────────╥──────────────────────────────────┐
│                           ║                              Jan │
╞═══════════════════════════╬══════════════════════════════════╡
│ expenses                  ║  $11,563.84 [ 123% of $9,373.00] │
│ expenses:food             ║   $2,072.30 [ 103% of $2,010.00] │
│ expenses:giving           ║   $1,388.23 [  98% of $1,420.00] │
│ expenses:health           ║   $1,671.98 [ 384% of   $435.00] │
│ expenses:housing          ║   $2,718.20 [  94% of $2,907.00] │
│ expenses:shopping         ║   $1,653.06 [ 348% of   $475.00] │
│ ...                       ║       ...                        │
└───────────────────────────╨──────────────────────────────────┘
```

**How to read it:**

- **`103% of $2,010.00`** — You spent 3% over budget on food. Close
  enough; minor adjustments next month.
- **`384% of $435.00`** — Health spending was nearly 4x the budget.
  This is a red flag — either the budget was too low or there was an
  unusual expense (a dental bill, a specialist visit). Check the
  transactions.
- **`94% of $2,907.00`** — Housing came in under budget. On track.

### Drilling into a category

When a category is way over budget, look at the individual transactions:

```bash
hledger reg expenses:health -f main.journal -b 2026-01 -e 2026-02
```

This shows every health-related transaction for January, so you can
see exactly what happened.

### Web dashboard

For a visual, browser-based alternative, start the web dashboard:

```bash
hl web open
```

The dashboard shows budget vs. actuals, transaction lists, and category
breakdowns — all filterable by date range. See [hl web](reference/hl-web.md)
for details.

### Multi-month comparison

```bash
hledger bal --budget -M -f main.journal -b 2026-01 -e 2026-03 --depth 2
```

This shows January and February side by side at the category level,
making it easy to spot trends.

### Income statement

For a complete picture of income vs. expenses (without budget
comparison):

```bash
hledger is -M -f main.journal -b 2026-01 -e 2026-03 --depth 2
```

```
Monthly Income Statement 2026-01-01..2026-02-28

┌─────────────────────────╥────────────┬────────────┐
│                         ║    2026-01 │    2026-02 │
╞═════════════════════════╬════════════╪════════════╡
│ Revenues                ║            │            │
├─────────────────────────╫────────────┼────────────┤
│ income:salary           ║ $15,848.35 │          0 │
│ ...                     ║            │            │
╞═════════════════════════╬════════════╪════════════╡
│ Expenses                ║            │            │
├─────────────────────────╫────────────┼────────────┤
│ expenses:food           ║  $2,072.30 │    $506.54 │
│ expenses:housing        ║  $2,718.20 │  $2,481.65 │
│ ...                     ║            │            │
├─────────────────────────╫────────────┼────────────┤
│ Net:                    ║  $4,287.59 │ $-4,783.85 │
└─────────────────────────╨────────────┴────────────┘
```

**Net** is income minus expenses. Positive means you saved money that
month. Negative means you spent more than you earned (or income hasn't
been imported yet — check the date range).

---

## 8. End-of-Month Workflow

This is the complete monthly routine, condensed into a repeatable
checklist. It takes 15–30 minutes once you're familiar with it.

### Checklist

```
□  1. Download bank CSV
□  2. Import transactions
□  3. Reconcile balances
□  4. Review uncategorized
□  5. Check budget performance
□  6. Investigate overages
□  7. Prepare next month's budget
```

### Step-by-step

#### 1. Download and stage the bank CSV

Log in to your bank, export the month's transactions as CSV, and move
the file into the staging area:

```bash
mv ~/Downloads/export_20260301.csv import/
```

#### 2. Import transactions

Preview first, then import:

```bash
hl import --dry-run        # see what will be imported
hl import                  # import for real
```

The processed CSV is automatically archived to `imported/`.

#### 3. Reconcile

Compare your journal against the bank's numbers:

```bash
hl reconcile imported/export_20260301.csv -f main.journal
```

The import step archives the CSV to `imported/`, so point the reconcile
command there. If the reconcile command reports all dates matching,
move on. If there are discrepancies, investigate before continuing (see
[Section 6](#6-reconciling-your-bank-statement)).

#### 4. Review uncategorized transactions

```bash
hledger reg expenses:uncategorized -f main.journal -b 2026-03 -e 2026-04
```

For each uncategorized transaction, decide:

- **Add a rule** to `rules/prosperity.rules` if this merchant will
  appear again.
- **Edit the transaction** directly in `data/2026.journal` if it's
  a one-time purchase.

After adding rules, re-apply them to fix the current month's entries:

```bash
hl recategorize -f main.journal --dry-run   # preview
hl recategorize -f main.journal             # apply
```

#### 5. Check budget performance

```bash
hledger bal --budget -M -f main.journal -b 2026-03 -e 2026-04
```

Scan the percentages. Anything significantly over 100% needs attention.

#### 6. Investigate overages

For any category far over budget, drill in:

```bash
hledger reg expenses:shopping -f main.journal -b 2026-03 -e 2026-04
```

Ask yourself:

- Was this a one-time event (medical emergency, car repair, holiday
  gifts)? If so, the budget isn't broken — life happened.
- Is this a recurring pattern? If so, either increase the budget to be
  realistic, or change the behavior.

#### 7. Prepare next month's budget

If the current budget is still accurate, do nothing — the same
`~ monthly` targets carry forward automatically.

If adjustments are needed:

1. Copy the current budget file:

   ```bash
   cp budget/budget-2026-03.journal budget/budget-2026-04.journal
   ```

2. Edit the new file — adjust amounts, add or remove categories, update
   comments with your reasoning.

3. Update `main.journal` to include the new budget:

   ```journal
   include budget/budget-2026-04.journal
   include data/2026.journal
   ```

4. Optionally, regenerate the forecast to see if your spending trends
   have shifted:

   ```bash
   hl forecast-generate -f main.journal -o budget/forecast.journal \
       --bank-account assets:bank:prosperity:YMaximum-x0697
   ```

   Compare the new forecast against your budget targets. If the
   forecast for a category is consistently higher than the budget,
   that's a signal to either adjust the budget or actively work on
   reducing that spending.

---

## 9. Quick Reference

### `hl` commands for the monthly cycle

| Command | Alias | What it does |
|---------|-------|-------------|
| `hl import` | `hl import-bank` | Import bank CSV into journal |
| `hl import --dry-run` | | Preview import without changes |
| `hl reconcile FILE` | `hl recon FILE` | Compare CSV balances against journal |
| `hl reconcile FILE -i` | | Interactive ncurses reconciliation |
| `hl recategorize` | `hl recat` | Re-apply rules to fix categories |
| `hl forecast-generate` | `hl fgen` | Generate forecast from history |
| `hl categories` | `hl cat` | Interactive category browser (TUI) |
| `hl web` | | Start the web dashboard |
| `hl web open` | | Start and open dashboard in browser |

### `hledger` commands for reports

| Command | What it shows |
|---------|--------------|
| `hledger bal --budget -M -f main.journal` | Budget vs. actual by month |
| `hledger is -M -f main.journal` | Income statement by month |
| `hledger reg expenses:food -f main.journal` | All food transactions |
| `hledger reg expenses:uncategorized -f main.journal` | Uncategorized transactions |
| `hledger bal --forecast -f budget/forecast.journal -M -b 2026-04 -e 2026-07` | Projected spending |
| `hledger bs -f main.journal` | Balance sheet (assets & liabilities) |

### Date filtering

Use `-b` (begin) and `-e` (end) with ISO dates. The end date is
exclusive (up to but not including).

| To see... | Use |
|-----------|-----|
| January only | `-b 2026-01 -e 2026-02` |
| January through March | `-b 2026-01 -e 2026-04` |
| All of 2026 | `-b 2026-01 -e 2027-01` |
| This month | `-p thismonth` |
| Last month | `-p lastmonth` |

> **Note:** Named month syntax like `-p 'jan 2026'` does not work
> reliably. Use numeric dates instead.

### Further reading

- **[docs/envelope-budgeting.md](envelope-budgeting.md)** — Deep dive
  into hledger's periodic transaction syntax, virtual postings,
  quarterly and yearly envelopes, and advanced budget features.
- **[docs/ledger-tools.md](ledger-tools.md)** — Reference for all
  import and preprocessing tools.
- **[hledger.org](https://hledger.org)** — Official hledger
  documentation.
