# hl budget

Budget rollover, creation, and status comparison.

## Synopsis

```
hl budget <subcommand> [OPTIONS]
```

## Description

Manages monthly envelope budgets. Creates new budget files from templates or previous months, rolls budgets forward, and compares budgeted amounts against actual spending via hledger.

Budget files use hledger's `~ monthly` periodic transaction syntax and follow the naming convention `budget/budget-YYYY-MM.journal`.

## Subcommands

### new

Create a new monthly budget file.

```bash
hl budget new 2026 04                      # from previous month
hl budget new 2026 04 -t template.journal  # from template
hl budget new 2026 04 --update-include     # also update main.journal
hl budget new 2026 04 --dry-run            # preview only
```

If no template is given, copies the previous month's budget. Month names in comments (e.g., `;; March 2026`) are automatically updated.

### rollover

Roll the latest budget forward to the next month.

```bash
hl budget rollover                         # latest → next month
hl budget rollover --from budget-2026-03.journal
hl budget rollover --update-include        # also update main.journal
```

### status

Compare budget entries against actual spending for the current month.

```bash
hl budget status
hl budget status --budget budget/budget-2026-03.journal
hl budget status -f main.journal
```

Output is a formatted table showing budget, actual, remaining, and percent-used for each account.

## Options

| Flag | Description |
|---|---|
| `-t`, `--template FILE` | Template file for `new` (default: previous month) |
| `--from FILE` | Source file for `rollover` (default: latest) |
| `--update-include` | Update `main.journal` include directive |
| `-f`, `--file FILE` | Journal file for `status` (default: auto-detect) |
| `--budget FILE` | Budget file for `status` (default: latest) |
| `--dry-run` | Preview without modifying files |
| `-v`, `--verbose` | Detailed output |

## Budget File Format

```journal
;; March 2026 Budget

~ monthly  giving
    (expenses:giving:church)                  $850
    (expenses:giving:campus_crusade)          $200

~ monthly  food
    (expenses:food:grocery)                   $400
    (expenses:food:dining)                    $150
```

## Library API

```python
from hl.hl_budget import (
    parse_budget_file,
    create_monthly_budget,
    rollover_budget,
    budget_status,
    update_main_journal_include,
)

entries = parse_budget_file("budget/budget-2026-03.journal")
dest = create_monthly_budget(2026, 4)
dest = rollover_budget()
summaries = budget_status("main.journal")
```

## See Also

[Budgeting](../budgeting.md), [End of Month](../end-of-month.md), [Budget Files](../file-formats/budget-files.md)
