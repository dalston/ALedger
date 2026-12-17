"""fuzzy_dates — hledger-style fuzzy date references.

Purpose: turn human date references into exact dates/ranges.
  This is THE shared parser (CLI/TUI/Web); interfaces never
  re-implement it (the web period bar round-trips to here).
Inputs: text like 'last two weeks', 'ytd', 'jan 2026',
  '2026-01-15', '2026-01-01 to 2026-01-31'; an optional
  `today` (injectable so tests are deterministic).
Outputs: `parse_fuzzy_date` -> date (start of the referenced
  span); `parse_fuzzy_range` -> (start, end) for a from/to
  pair; `parse_fuzzy_range_text` -> (start, end) for ONE
  text field (a single reference or 'A to B' / 'A..B'), where
  'all' / 'all time' -> (None, None).
Invariants:
  - `today` defaults to date.today(); never read elsewhere.
  - Case-insensitive, whitespace-tolerant.
  - Weeks run Monday..Sunday (the period bar's week).
  - 'this/last <unit>' = the whole calendar unit;
    'mtd/wtd/qtd/ytd' = unit start .. today.
  - 'last N days/weeks' = rolling N days / 7N days ending
    today inclusive ('last two weeks' = 14 days incl. today,
    unlike calendar 'last week'). 'last N months/quarters/
    years' = the N whole calendar units before the current
    one ('last 3 months' excludes the current month).
  - Unparseable input / start > end raises ValueError
    listing the accepted forms.
"""
from __future__ import annotations

import calendar
import re
from datetime import date, timedelta

__all__ = ["parse_fuzzy_date", "parse_fuzzy_range",
           "parse_fuzzy_range_text", "ACCEPTED_FORMS"]

ACCEPTED_FORMS = (
    "YYYY-MM-DD (e.g. 2026-01-15), YYYY-MM (2026-01), YYYY, "
    "month name ('jan', 'january', 'jan 2026'), '2026-Q4' / "
    "'Q4 2026', 'today', 'yesterday', 'tomorrow', "
    "'this/last week|month|quarter|year', 'wtd', 'mtd', "
    "'qtd', 'ytd', 'last N days|weeks|months|quarters|years' "
    "(e.g. 'last 30 days', 'last two weeks', "
    "'last 6 months'), 'all', or a range 'A to B' / 'A..B' "
    "(e.g. '2026-01-01 to 2026-01-31', 'last month to today')"
)

_MONTHS = {name.lower(): i for i, name in enumerate(calendar.month_name)
           if name}
_MONTHS.update({abbr.lower(): i for i, abbr in enumerate(calendar.month_abbr)
                if abbr})
_MONTHS["sept"] = 9
_NUMBERS = {w: i for i, w in enumerate(
    ("one two three four five six seven eight nine ten "
     "eleven twelve").split(), 1)}

_ISO_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_ISO_MONTH_RE = re.compile(r"^(\d{4})-(\d{2})$")
_YEAR_RE = re.compile(r"^(\d{4})$")
_MONTH_YEAR_RE = re.compile(r"^([a-z]+)\s+(\d{4})$")
_QUARTER_RE = re.compile(r"^(?:(\d{4})-?q([1-4])|q([1-4])"
                         r"(?:\s+(\d{4}))?)$")
_LAST_N_RE = re.compile(
    r"^(?:last|past)\s+(\d+|[a-z]+)\s+"
    r"(day|week|month|quarter|year)s?$")
# Range separators, tried in order. ' - ' needs surrounding
# spaces so ISO dates keep their internal hyphens.
_RANGE_RES = (re.compile(r"\s*\.\.\s*"),
              re.compile(r"\s+(?:to|through)\s+"),
              re.compile(r"\s*[–—]\s*"),
              re.compile(r"\s+-\s+"))


def _fail(text: str, what: str = "cannot parse date") -> ValueError:
    return ValueError(f"{what} {text!r}; "
                      f"accepted forms: {ACCEPTED_FORMS}")


def _last_day(year: int, month: int) -> int:
    return calendar.monthrange(year, month)[1]


def _add_months(year: int, month: int, delta: int) -> tuple[int, int]:
    total = (year * 12 + (month - 1)) + delta
    return total // 12, total % 12 + 1


def _month_span(year: int, month: int) -> tuple[date, date]:
    return date(year, month, 1), date(year, month, _last_day(year, month))


def _quarter_span(year: int, quarter: int) -> tuple[date, date]:
    first = 3 * (quarter - 1) + 1
    return (date(year, first, 1),
            date(year, first + 2, _last_day(year, first + 2)))


def _week_span(day: date) -> tuple[date, date]:
    monday = day - timedelta(days=day.weekday())
    return monday, monday + timedelta(days=6)


def _unit_span(unit: str, today: date,
               shift: int) -> tuple[date, date]:
    """Whole calendar unit `shift` units from today's."""
    if unit == "week":
        return _week_span(today + timedelta(weeks=shift))
    if unit == "month":
        return _month_span(*_add_months(today.year, today.month, shift))
    if unit == "quarter":
        y, m = _add_months(today.year, today.month, 3 * shift)
        return _quarter_span(y, (m - 1) // 3 + 1)
    return (date(today.year + shift, 1, 1),
            date(today.year + shift, 12, 31))  # year


def _last_n(n: int, unit: str, today: date) -> tuple[date, date]:
    if unit in ("day", "week"):  # rolling, ending today incl.
        days = n if unit == "day" else 7 * n
        return today - timedelta(days=days - 1), today
    # Whole calendar units before the current one.
    return (_unit_span(unit, today, -n)[0],
            _unit_span(unit, today, -1)[1])


def _resolve(text: str, today: date) -> tuple[date, date]:
    """Resolve one reference to an inclusive (start, end) span."""
    raw = " ".join((text or "").strip().lower().split())
    if raw.endswith(".") and ".." not in raw:
        raw = raw[:-1].strip()
    if not raw:
        raise _fail(text, "empty date")
    try:
        return _resolve_inner(raw, text, today)
    except (OverflowError, ValueError) as exc:
        if isinstance(exc, ValueError) and \
                "accepted forms" in str(exc):
            raise
        raise _fail(text, "invalid date") from exc


def _resolve_inner(raw: str, text: str,
                   today: date) -> tuple[date, date]:
    m = _ISO_DATE_RE.match(raw)
    if m:
        d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        return d, d
    m = _ISO_MONTH_RE.match(raw)
    if m:
        return _month_span(int(m.group(1)), int(m.group(2)))
    m = _YEAR_RE.match(raw)
    if m:
        return _unit_span("year", date(int(m.group(1)), 1, 1), 0)
    m = _QUARTER_RE.match(raw)
    if m:
        year = int(m.group(1) or m.group(4) or today.year)
        return _quarter_span(year, int(m.group(2) or m.group(3)))
    m = _MONTH_YEAR_RE.match(raw)
    if m and m.group(1) in _MONTHS:
        return _month_span(int(m.group(2)), _MONTHS[m.group(1)])
    if raw in _MONTHS:
        return _month_span(today.year, _MONTHS[raw])
    if raw in ("today", "yesterday", "tomorrow"):
        d = today + timedelta(days={"today": 0, "yesterday": -1,
                                    "tomorrow": 1}[raw])
        return d, d
    m = re.match(r"^(this|current|last|previous|next)\s+"
                 r"(week|month|quarter|year)$", raw)
    if m:
        shift = {"this": 0, "current": 0, "last": -1,
                 "previous": -1, "next": 1}[m.group(1)]
        return _unit_span(m.group(2), today, shift)
    if raw in ("wtd", "mtd", "qtd", "ytd"):
        unit = {"wtd": "week", "mtd": "month",
                "qtd": "quarter", "ytd": "year"}[raw]
        return _unit_span(unit, today, 0)[0], today
    m = _LAST_N_RE.match(raw)
    if m:
        n = int(m.group(1)) if m.group(1).isdigit() \
            else _NUMBERS.get(m.group(1), 0)
        if n < 1:
            raise _fail(text, "invalid span")
        return _last_n(n, m.group(2), today)
    raise _fail(text)


def parse_fuzzy_date(text: str, today: date | None = None) -> date:
    """Parse a fuzzy date reference; returns the start of its span.

    'jan' -> Jan 1 of the current year; 'last 3 months' -> first
    day of the month 3 months ago; 'ytd' -> Jan 1 this year.
    """
    return _resolve(text, today or date.today())[0]


def parse_fuzzy_range(from_text: str, to_text: str,
                      today: date | None = None) -> tuple[date, date]:
    """Parse a (from, to) pair into inclusive (start, end) dates.

    The from side takes the span's start, the to side its end, so
    ('2026-01', '2026-06') covers Jan 1 - Jun 30 and
    ('last 6 months', 'today') covers the last 6 full months to
    today.
    """
    today = today or date.today()
    start = _resolve(from_text, today)[0]
    end = _resolve(to_text, today)[1]
    if start > end:
        raise _fail(f"{from_text} to {to_text}", "empty range")
    return start, end


def parse_fuzzy_range_text(
        text: str, today: date | None = None
        ) -> tuple[date | None, date | None]:
    """Parse ONE editable-field text into an inclusive range.

    A single reference gives its whole span ('last month',
    'ytd', '2026-01'); 'A to B' / 'A..B' / 'A – B' takes A's
    start and B's end; 'all' / 'all time' gives (None, None).
    """
    today = today or date.today()
    raw = " ".join((text or "").strip().lower().split())
    if raw in ("all", "all time", "alltime"):
        return None, None
    for sep in _RANGE_RES:
        parts = sep.split(raw, maxsplit=1)
        if len(parts) == 2 and all(p.strip() for p in parts):
            return parse_fuzzy_range(parts[0], parts[1], today)
    return _resolve(text, today)
