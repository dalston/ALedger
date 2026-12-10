# ALedger Example Data — Synthetic Organization, Jan–Jun 2026

**All data in this folder is synthetic.** No real people, employers,
merchants, accounts, or transactions. Names like "Example Corp",
"Exampleville", and "Prosperity Bank Checking x0000" are invented for
testing. Do not use any of it as real financial data.

The organization: 5 people in a suburb of Exampleville, TX, with a van and
a car. Full-time income $175,000/yr ($14,583.33/mo gross). Mortgage
$2,000/mo. Period: 2026-01-01 to 2026-06-30.

## Files

| File | What it is |
|---|---|
| `2026.journal` | Main hledger journal, 164 transactions, 732 lines. Salary (gross + separate tax / Social Security / Medicare / 401k / health-premium postings), mortgage, groceries, utilities, fuel + maintenance for van and car, insurance, kids activities/education, health, dining, subscriptions, giving, organization, one family trip (March), and a $2,000/mo transfer to savings. Opening balances via `equity:opening-balances`. |
| `prosperity-2026-01.csv` … `prosperity-2026-06.csv` | Prosperity Bank checking exports, one per month. Fields exactly: `date,description,check_number,amount,balance,order,category`; dates `%m/%d/%Y`. Every row matches a checking posting in `2026.journal` (same date, description, and amount). The `balance` column is a running balance starting from the $8,500 opening checking balance and continuing across months. The opening-balances transaction itself is not a CSV row. |
| `prosperity.rules` | hledger CSV rules for the Prosperity exports: column mapping, date format, and merchant → account rules (Walmart/Costco/Kroger → `expenses:food:grocery`, Shell/Chevron → `expenses:auto:fuel`, payroll → `income:salary`, etc.). Note: the rules cannot tell van fuel from car fuel by merchant alone, so fuel imports to the parent `expenses:auto:fuel`. The CSV `category` column is informational; the account is derived from the description. |
| `budget-2026.journal` | Monthly periodic budget (`~ monthly`) for the main expense categories plus 401k, deductions, and the $2,000 savings transfer. Budgeted monthly expenses $6,229.43, vs. actual checking expenses averaging ~$6,001/mo (March is higher because of the trip). |
| `README.md` | This file. |
| `../generate_data_example.py` | Generator script (one level up, outside this folder). |

## Multi-currency

A few transactions exercise multi-currency; underlying amounts are
never rewritten, only priced:

- **ILS (shekels):** opening cash ₪1,000; a ₪180 gift (Feb 20) and a
  ₪250 restaurant expense (May 15), both paid from ILS cash. Final ILS
  cash: ₪570. Price directive: `P 2026-01-01 ILS $0.27`.
- **BTC:** opening 0.02 BTC; buys of 0.005 BTC @ $98,000 (Mar 10,
  $490 from savings) and 0.002 BTC @ $105,000 (Jun 20, $210 from
  savings). Final BTC: 0.02700000.

## How to use it

From this folder (requires hledger):

```sh
# Balances / income statement
hledger -f 2026.journal bal
hledger -f 2026.journal is -p 2026-01 -p 2026-06

# Monthly income vs. expenses
hledger -f 2026.journal bal -M expenses income

# Import a bank CSV through the rules file and compare with the journal
hledger -f 2026.journal --rules-file prosperity.rules -f prosperity-2026-01.csv print
hledger -f 2026.journal --rules-file prosperity.rules -f prosperity-2026-0*.csv print

# Budget vs. actuals
hledger -f 2026.journal -f budget-2026.journal bal --budget -M
```

## Monthly totals (from the generator's verification summary)

Gross pay is $14,583.33 every month. Deductions are $5,193.96/mo
(federal tax $2,200.00, Social Security $904.17, Medicare $211.46,
401k $1,458.33, health premium $420.00), so net pay deposited to
checking is $9,389.37/mo. "Expenses" below are checking-paid expenses
only (deductions are already reflected in net pay).

| Month | Gross | Net pay | Checking expenses | Savings transfer | Checking growth |
|---|---|---|---|---|---|
| Jan 2026 | $14,583.33 | $9,389.37 | $5,476.19 | $2,000.00 | $1,913.18 |
| Feb 2026 | $14,583.33 | $9,389.37 | $6,104.64 | $2,000.00 | $1,284.73 |
| Mar 2026 | $14,583.33 | $9,389.37 | $6,897.28 | $2,000.00 | $492.09 |
| Apr 2026 | $14,583.33 | $9,389.37 | $5,699.87 | $2,000.00 | $1,689.50 |
| May 2026 | $14,583.33 | $9,389.37 | $5,921.65 | $2,000.00 | $1,467.72 |
| Jun 2026 | $14,583.33 | $9,389.37 | $5,905.09 | $2,000.00 | $1,484.28 |
| **6-mo total** | **$87,499.98** | **$56,336.22** | **$36,004.72** | **$12,000.00** | **$8,331.50** |

March expenses are higher because of the one family trip
(flights $486.00 + lodging $624.00 + rental car $148.50 = $1,258.50).

End-of-period balances (2026-06-30): checking $16,831.50,
savings $23,300.00 (after the two BTC buys totalling $700 from
savings), 401k $53,749.98, BTC 0.02700000, ILS cash ₪570.

## Regenerating

The data is generated deterministically (seeded, `Decimal` money only,
no floats) by `../generate_data_example.py` (pure stdlib Python):

```sh
python3 ../generate_data_example.py --out /tmp/aledger-data/data-example
```

Re-running it reproduces all four generated files byte-for-byte
(verified: a second run into a scratch directory diffed identical).
The script verifies before reporting success that every journal
transaction balances to zero (per commodity, with `@`-cost postings
counted at their USD cost), that the budget periodic transaction
balances, and that every CSV amount matches a journal checking
posting with a recomputing running balance — and it prints a check
summary with the monthly totals above.
