# hl forecast-generate

Generate a recurring expense forecast from journal history.

## Synopsis

```
hl forecast-generate [OPTIONS]
hl fgen [OPTIONS]
```

## Description

Analyzes your journal to identify recurring transactions (bills, subscriptions, regular purchases). Produces a forecast file with `~ every N months` periodic transactions annotated with regularity and frequency scores. Use the forecast to predict upcoming expenses and build more accurate budgets.

## Options

| Flag | Description |
|---|---|
| `-f FILE` | Journal file to analyze (default: auto-detect) |
| `-o OUTPUT` | Output forecast file (default: `budget/forecast.journal`) |
| `--min-months N` | Minimum months of history required (default: 3) |
| `--min-regularity FLOAT` | Regularity threshold 0–1 (default: 0.4) |
| `--bank-account ACCOUNT` | Bank account name for postings |
| `--dry-run` | Preview forecast without writing |
| `-v`, `--verbose` | Detailed output |

## How It Works

1. Scans all transactions in the journal
2. Groups them by normalized description (merchant name)
3. Calculates how often each merchant appears and how regular the timing is
4. Transactions meeting the `--min-months` and `--min-regularity` thresholds become forecast entries
5. Each entry is annotated with `regularity:` and `frequency:` scores

## Options Detail

**`--min-regularity`** controls how consistent the timing must be. A value of 1.0 means perfectly regular (e.g., always on the 15th). A value of 0.4 means somewhat regular. Lower values include more transactions but with less predictable timing.

**`--min-months`** filters out transactions that haven't appeared enough times. Setting this to 3 means a merchant must appear in at least 3 different months to be forecasted.

## Examples

```bash
# Generate forecast with defaults
hl forecast-generate

# Preview without writing
hl forecast-generate --dry-run

# Stricter: only very regular transactions
hl forecast-generate --min-regularity 0.7 --min-months 6

# Looser: catch more recurring items
hl forecast-generate --min-regularity 0.3 --min-months 2

# Specify output location
hl forecast-generate -o budget/forecast-2026-Q2.journal

# Verbose: see what was included/excluded and why
hl forecast-generate -v
```

## See Also

[Forecasting](../forecasting.md), [Forecast Files](../file-formats/forecast-files.md), [Budgeting](../budgeting.md)
