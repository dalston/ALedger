# 12 — Calendar TUI

Searchable calendar view of transactions (`lib/hl/hl_calendar.py`, ~2,220 lines). Browse transactions by day, week, month, quarter, or year with color-coded categories and a legend panel.

---

## Module Signature

```python
"""hl_calendar — searchable calendar TUI for hledger transactions.

Browse transactions in day/week/month/quarter/year views with
color-coded categories, search bar, and a slide-in legend panel.
"""
from __future__ import annotations

__all__ = [
    "TimeScale", "SCALE_ORDER",
    "CategoryColorMap", "CalendarState",
    "group_transactions_by_date", "dates_in_month",
    "week_bounds", "quarter_bounds",
    "main",
]
```

---

## Time Scale

```python
class TimeScale(IntEnum):
    DAY = 0
    WEEK = 1
    MONTH = 2
    QUARTER = 3
    YEAR = 4

SCALE_ORDER: list[TimeScale] = list(TimeScale)
SCALE_LABELS: dict[TimeScale, str] = {
    TimeScale.DAY: "Day",
    TimeScale.WEEK: "Week",
    TimeScale.MONTH: "Month",
    TimeScale.QUARTER: "Quarter",
    TimeScale.YEAR: "Year",
}
```

Zoom in/out moves through scales. The initial scale is configurable and the UI remembers it to know when back-navigation should exit vs zoom out.

---

## CategoryColorMap

```python
class CategoryColorMap:
    """Assigns unique curses color pairs to top-level expense categories."""
```

Built from the transaction list at startup. Each top-level category (e.g. `food`, `housing`, `utilities`) gets a distinct color pair for calendar cell highlighting and the legend panel.

---

## CalendarState

```python
class CalendarState:
    """Holds all calendar view state — data, filters, navigation."""

    def __init__(self, txns: list, journal_file: str = ""):
        self.all_txns: list = txns
        self.filtered: list = txns
        self.journal_file: str = journal_file
        self.by_date: dict[str, list] = group_transactions_by_date(txns)

        self.scale: TimeScale = TimeScale.MONTH
        self.initial_scale: TimeScale = TimeScale.MONTH
        self.anchor: date = date.today()
        self.cursor_date: date = date.today()

        self.search_text: str = ""
        self.legend_visible: bool = False
        self.stats_visible: bool = False
        self.help_visible: bool = False
        self.list_mode: bool = False
        # ... scroll/cursor state
```

### Key Methods

| Method | Purpose |
|--------|---------|
| `refilter(query)` | Apply search filter using `hl_filter.filter_transactions()` |
| `txns_for_date(d)` | Get transactions for a specific date |
| `txns_in_range(start, end)` | Get transactions in a date range |
| `snap_cursor()` | Snap cursor to nearest date with transactions |
| `zoom_in()` / `zoom_out()` | Change time scale |

---

## CalendarUI

```python
class CalendarUI:
    """Curses TUI for the calendar view."""

    def __init__(self, stdscr, state: CalendarState):
```

### Layered Back Navigation

The `_go_back()` method implements a priority chain:
1. Close help overlay → 2. Clear search → 3. Exit list mode → 4. Zoom out to initial scale → 5. Exit

### Main Loop

```python
def run(self) -> None:
    while self.running:
        self._draw()
        self._handle_input()
```

### Drawing

The draw method dispatches to scale-specific renderers — each scale has its own layout for the calendar grid, day cells, and transaction previews. Month view shows a traditional calendar grid; day view shows a detailed transaction list.

---

## Utility Functions

```python
def group_transactions_by_date(txns: list) -> dict[str, list]:
    """Group transactions by ISO date string."""

def dates_in_month(year: int, month: int) -> list[date]:
    """Return all dates in a month."""

def week_bounds(d: date) -> tuple[date, date]:
    """Return (Monday, Sunday) for the week containing d."""

def quarter_bounds(d: date) -> tuple[date, date]:
    """Return (first_day, last_day) of the quarter containing d."""
```

---

## CLI Mode

```bash
hl calendar                        # open calendar at current month
hl cal -b 2026-01                  # start at January 2026
hl cal --query "food"              # pre-filter to food transactions
hl cal --scale week                # start in week view
```
