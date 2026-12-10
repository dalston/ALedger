# 14 — Forecast & Budget

Forecast generation from journal history (`lib/hl/hl_forecast.py`, ~1,180 lines) and budget rollover/creation (`lib/hl/hl_budget.py`, ~533 lines).

---

## Forecast Module

```python
"""hl_forecast — generate hledger forecast files from journal history.

Analyzes recurring transactions in an hledger journal and generates a
forecast file containing periodic transaction rules (~ every month)
for use with hledger's --forecast flag.
"""
from __future__ import annotations

__all__ = [
    "RecurringAccount", "analyze_recurring",
    "classify_account", "compute_forecast_amount",
    "detect_incomplete_months", "generate_forecast",
    "generate_sinking_fund", "write_forecast_file", "main",
]
```

### RecurringAccount

```python
@dataclass
class RecurringAccount:
    account: str
    monthly_amounts: dict[str, Decimal]
    average: Decimal
    median: Decimal
    stddev: Decimal
    regularity: float          # 0.0–1.0 (months active / total months)
    classification: str        # "fixed", "recurring-stable", etc.
```

### Classification

```python
def classify_account(regularity: float, cv: float) -> str:
```

| Classification | Regularity | CV (coefficient of variation) |
|----------------|------------|-------------------------------|
| `fixed` | ≥0.9 | <0.05 |
| `recurring-stable` | ≥0.7 | <0.3 |
| `recurring-volatile` | ≥0.4 | any |
| `irregular` | <0.4 | any |
| `one-off` | appears once | any |

### Forecast Amount

```python
def compute_forecast_amount(
    monthly_amounts: dict[str, Decimal],
    classification: str,
) -> Decimal:
```

Strategy varies by classification: fixed accounts use the mode, stable accounts use the median, volatile accounts use the average, irregular accounts use the average of non-zero months.

### Analysis

```python
def analyze_recurring(
    journal_file: str,
    min_months: int = 3,
    min_regularity: float = 0.4,
) -> list[RecurringAccount]:
    """Analyze the journal for recurring monthly patterns."""
```

### Generation

Two generation algorithms:

```python
def generate_forecast(journal_file: str, ...) -> str:
```

- **v1**: Simple periodic rules from `analyze_recurring()` output
- **v2**: Enhanced with sinking funds for irregular large expenses

### Sinking Fund

```python
def generate_sinking_fund(account: str, annual_total: Decimal) -> str:
    """Generate a monthly sinking fund periodic rule for an irregular expense."""
```

Divides the annual total by 12 to create a monthly set-aside.

### File Output

```python
def write_forecast_file(content: str, output_path: str, dry_run: bool = True) -> None:
```

---

## Budget Module

```python
"""hl_budget — Budget rollover, creation, and status for hledger."""

__all__ = [
    "BudgetError", "BudgetEntry",
    "create_monthly_budget", "rollover_budget",
    "budget_status", "parse_budget_file", "main",
]
```

### Data Classes

```python
class BudgetError(Exception):
    """Budget operation error."""

@dataclass
class BudgetEntry:
    account: str
    amount: Decimal

@dataclass
class BudgetSummary:
    entries: list[BudgetEntry]
    month: str
    total: Decimal
```

### Budget Operations

```python
def parse_budget_file(path: str) -> list[BudgetEntry]:
    """Parse a budget journal file into BudgetEntry objects."""

def create_monthly_budget(
    month: str,                    # "2026-03"
    entries: list[BudgetEntry],
    output_dir: str = "budget",
) -> str:
    """Create a new monthly budget file with periodic transaction rules."""

def rollover_budget(
    source_month: str,
    target_month: str,
    adjustments: dict[str, Decimal] | None = None,
) -> str:
    """Roll over a budget from one month to the next, applying adjustments."""

def budget_status(
    journal_file: str,
    budget_month: str | None = None,
) -> BudgetSummary:
    """Compare actual spending against budget for a month."""

def update_main_journal_include(
    journal_file: str,
    budget_path: str,
) -> None:
    """Update the main.journal include directive for the active budget."""
```

Budget files use hledger's periodic transaction syntax (`~ monthly`) with parenthesized virtual accounts.

---

## CLI Mode

```bash
# Forecast
hl forecast-generate                      # analyze and preview forecast
hl fgen -o budget/forecast-2026.journal   # write forecast file
hl fgen --min-months 6 --min-regularity 0.6  # stricter thresholds

# Budget
hl budget status                          # show current budget vs actuals
hl budget rollover 2026-02 2026-03        # roll over to next month
hl budget create 2026-04                  # create new budget from template
```
