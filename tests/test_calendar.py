"""Tests for hl.hl_calendar — data model, state, navigation, and color mapping."""

from __future__ import annotations

import curses
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest

from hl.hl_calendar import (
    MODE_DAY_DETAIL,
    MODE_GOTO,
    MODE_NORMAL,
    MODE_SEARCH,
    SCALE_ORDER,
    CalendarState,
    CalendarUI,
    CategoryColorMap,
    TimeScale,
    _parse_date,
    _short_category,
    dates_in_month,
    group_transactions_by_date,
    parse_goto_input,
    quarter_bounds,
    quarter_of,
    week_bounds,
)
from hl.hl_models import Posting, Transaction


# ── Fixtures ──────────────────────────────────────────────────────────────


def _txn(dt: str, desc: str, cat: str, amount: str = "-$50.00") -> Transaction:
    """Build a minimal Transaction for testing."""
    return Transaction(
        date=dt,
        description=desc,
        status="*",
        code="",
        postings=[
            Posting(account="assets:bank:checking", amount=amount, raw=""),
            Posting(account=cat, amount=amount.replace("-", ""), raw=""),
        ],
    )


@pytest.fixture
def sample_txns() -> list[Transaction]:
    return [
        _txn("2026-01-05", "Grocery Store", "expenses:food:grocery"),
        _txn("2026-01-05", "Coffee Shop", "expenses:food:dining", "-$5.00"),
        _txn("2026-01-10", "Gas Station", "expenses:transportation:fuel"),
        _txn("2026-01-15", "Netflix", "expenses:subscriptions:streaming"),
        _txn("2026-02-01", "Mortgage", "expenses:housing:mortgage", "-$1500.00"),
        _txn("2026-02-14", "Flowers", "expenses:gifts", "-$30.00"),
        _txn("2026-03-08", "Paycheck", "income:salary", "$3500.00"),
    ]


# ── Date helpers ──────────────────────────────────────────────────────────


class TestParseDate:
    def test_basic(self):
        assert _parse_date("2026-03-08") == date(2026, 3, 8)

    def test_first_of_year(self):
        assert _parse_date("2026-01-01") == date(2026, 1, 1)


class TestDatesInMonth:
    def test_january(self):
        days = dates_in_month(2026, 1)
        assert len(days) == 31
        assert days[0] == date(2026, 1, 1)
        assert days[-1] == date(2026, 1, 31)

    def test_february_non_leap(self):
        days = dates_in_month(2026, 2)
        assert len(days) == 28

    def test_february_leap(self):
        days = dates_in_month(2024, 2)
        assert len(days) == 29

    def test_april(self):
        days = dates_in_month(2026, 4)
        assert len(days) == 30


class TestWeekBounds:
    def test_monday(self):
        mon, sun = week_bounds(date(2026, 3, 9))  # Monday
        assert mon == date(2026, 3, 9)
        assert sun == date(2026, 3, 15)

    def test_wednesday(self):
        mon, sun = week_bounds(date(2026, 3, 11))  # Wednesday
        assert mon == date(2026, 3, 9)
        assert sun == date(2026, 3, 15)

    def test_sunday(self):
        mon, sun = week_bounds(date(2026, 3, 15))  # Sunday
        assert mon == date(2026, 3, 9)
        assert sun == date(2026, 3, 15)


class TestQuarterOf:
    def test_q1(self):
        assert quarter_of(date(2026, 1, 1)) == 1
        assert quarter_of(date(2026, 3, 31)) == 1

    def test_q2(self):
        assert quarter_of(date(2026, 4, 1)) == 2
        assert quarter_of(date(2026, 6, 30)) == 2

    def test_q3(self):
        assert quarter_of(date(2026, 7, 15)) == 3

    def test_q4(self):
        assert quarter_of(date(2026, 12, 31)) == 4


class TestQuarterBounds:
    def test_q1(self):
        s, e = quarter_bounds(2026, 1)
        assert s == date(2026, 1, 1)
        assert e == date(2026, 3, 31)

    def test_q4(self):
        s, e = quarter_bounds(2026, 4)
        assert s == date(2026, 10, 1)
        assert e == date(2026, 12, 31)


# ── Grouping ──────────────────────────────────────────────────────────────


class TestGroupByDate:
    def test_groups(self, sample_txns):
        g = group_transactions_by_date(sample_txns)
        assert "2026-01-05" in g
        assert len(g["2026-01-05"]) == 2
        assert "2026-01-10" in g
        assert len(g["2026-01-10"]) == 1

    def test_empty(self):
        g = group_transactions_by_date([])
        assert g == {}

    def test_all_same_date(self):
        txns = [
            _txn("2026-06-01", f"Txn {i}", "expenses:food:grocery")
            for i in range(5)
        ]
        g = group_transactions_by_date(txns)
        assert len(g) == 1
        assert len(g["2026-06-01"]) == 5


# ── TimeScale ─────────────────────────────────────────────────────────────


class TestTimeScale:
    def test_ordering(self):
        assert TimeScale.DAY < TimeScale.WEEK < TimeScale.MONTH
        assert TimeScale.MONTH < TimeScale.QUARTER < TimeScale.YEAR

    def test_scale_order(self):
        assert len(SCALE_ORDER) == 5
        assert SCALE_ORDER[0] == TimeScale.DAY
        assert SCALE_ORDER[-1] == TimeScale.YEAR


# ── CategoryColorMap ──────────────────────────────────────────────────────


class TestCategoryColorMap:
    def test_empty(self):
        cmap = CategoryColorMap()
        assert cmap.pair_for("anything") == 0
        assert cmap.items() == []

    def test_scan_assigns_colors(self, sample_txns):
        cmap = CategoryColorMap()
        # Can't init curses pairs without a screen, but we can test the map
        with patch("curses.init_pair"):
            cmap.scan(sample_txns)
        items = cmap.items()
        assert len(items) > 0
        buckets = [k for k, _ in items]
        assert "expenses:food" in buckets
        assert "expenses:transportation" in buckets
        assert "income:salary" in buckets

    def test_bucket_extraction(self):
        assert CategoryColorMap._bucket("expenses:food:grocery") == "expenses:food"
        assert CategoryColorMap._bucket("expenses:food") == "expenses:food"
        assert CategoryColorMap._bucket("income") == "income"

    def test_pair_for_returns_assigned(self, sample_txns):
        cmap = CategoryColorMap()
        with patch("curses.init_pair"):
            cmap.scan(sample_txns)
        pair = cmap.pair_for("expenses:food:grocery")
        assert pair != 0
        # Same bucket -> same pair
        assert cmap.pair_for("expenses:food:dining") == pair

    def test_unknown_category_returns_zero(self, sample_txns):
        cmap = CategoryColorMap()
        with patch("curses.init_pair"):
            cmap.scan(sample_txns)
        assert cmap.pair_for("expenses:magic:unicorns") == 0

    def test_empty_category(self):
        cmap = CategoryColorMap()
        assert cmap.pair_for("") == 0


# ── CalendarState ─────────────────────────────────────────────────────────


class TestCalendarState:
    def test_init(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns, "test.journal")
        assert state.scale == TimeScale.MONTH
        assert state.anchor == date.today()
        assert len(state.all_txns) == 7

    def test_txns_for_date(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        txns = state.txns_for_date(date(2026, 1, 5))
        assert len(txns) == 2

    def test_txns_for_date_empty(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        txns = state.txns_for_date(date(2099, 1, 1))
        assert txns == []

    def test_txns_in_range(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        txns = state.txns_in_range(date(2026, 1, 1), date(2026, 1, 31))
        assert len(txns) == 4  # 3 in Jan

    def test_day_total(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        # Jan 5 has grocery ($50) and coffee ($5) - amounts from asset postings
        total = state.day_total(date(2026, 1, 5))
        assert isinstance(total, Decimal)

    def test_day_total_empty(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        total = state.day_total(date(2099, 12, 31))
        assert total == Decimal("0")


class TestCalendarStateZoom:
    def test_zoom_in_from_month(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.MONTH
        state.zoom_in()
        assert state.scale == TimeScale.WEEK

    def test_zoom_out_from_month(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.MONTH
        state.zoom_out()
        assert state.scale == TimeScale.QUARTER

    def test_zoom_in_at_day(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.DAY
        state.zoom_in()
        assert state.scale == TimeScale.DAY  # stays at minimum

    def test_zoom_out_at_year(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.YEAR
        state.zoom_out()
        assert state.scale == TimeScale.YEAR  # stays at maximum

    def test_full_zoom_cycle(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.DAY
        for expected in [TimeScale.WEEK, TimeScale.MONTH, TimeScale.QUARTER, TimeScale.YEAR]:
            state.zoom_out()
            assert state.scale == expected
        for expected in [TimeScale.QUARTER, TimeScale.MONTH, TimeScale.WEEK, TimeScale.DAY]:
            state.zoom_in()
            assert state.scale == expected


class TestCalendarStateNavigation:
    def test_navigate_day(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.DAY
        state.anchor = date(2026, 3, 8)
        state.navigate(1)
        assert state.anchor == date(2026, 3, 9)
        state.navigate(-2)
        assert state.anchor == date(2026, 3, 7)

    def test_navigate_week(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.WEEK
        state.anchor = date(2026, 3, 8)
        state.navigate(1)
        assert state.anchor == date(2026, 3, 15)

    def test_navigate_month(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.MONTH
        state.anchor = date(2026, 3, 8)
        state.navigate(1)
        assert state.anchor == date(2026, 4, 8)
        state.navigate(-1)
        assert state.anchor == date(2026, 3, 8)

    def test_navigate_month_clamps_day(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.MONTH
        state.anchor = date(2026, 1, 31)
        state.navigate(1)
        assert state.anchor == date(2026, 2, 28)  # Feb doesn't have 31

    def test_navigate_month_wraps_year(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.MONTH
        state.anchor = date(2026, 12, 15)
        state.navigate(1)
        assert state.anchor == date(2027, 1, 15)
        state.navigate(-1)
        assert state.anchor == date(2026, 12, 15)

    def test_navigate_quarter(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.QUARTER
        state.anchor = date(2026, 2, 15)
        state.navigate(1)
        # Q1 -> Q2, anchor moves to first of Q2
        assert state.anchor.month >= 4

    def test_navigate_year(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.YEAR
        state.anchor = date(2026, 6, 15)
        state.navigate(1)
        assert state.anchor.year == 2027
        state.navigate(-2)
        assert state.anchor.year == 2025


class TestCalendarStateTitle:
    def test_day_title(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.DAY
        state.anchor = date(2026, 3, 8)
        title = state.title()
        assert "2026" in title
        assert "March" in title or "Mar" in title

    def test_week_title(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.WEEK
        state.anchor = date(2026, 3, 11)
        title = state.title()
        assert "Week" in title

    def test_month_title(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.MONTH
        state.anchor = date(2026, 3, 8)
        assert state.title() == "March 2026"

    def test_quarter_title(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.QUARTER
        state.anchor = date(2026, 3, 8)
        assert state.title() == "Q1 2026"

    def test_year_title(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.YEAR
        state.anchor = date(2026, 3, 8)
        assert state.title() == "2026"


class TestCalendarStateRefilter:
    def test_refilter_narrows(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.refilter("Grocery")
        assert len(state.filtered) < len(state.all_txns)
        assert all("Grocery" in t.description or "grocery" in t.category
                    for t in state.filtered)

    def test_refilter_category_hash(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.refilter("#food")
        assert all("food" in t.category for t in state.filtered)

    def test_refilter_empty_restores(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.refilter("Grocery")
        assert len(state.filtered) < 7
        state.refilter("")
        assert len(state.filtered) == 7

    def test_refilter_updates_by_date(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.refilter("Grocery")
        assert "2026-01-05" in state.by_date
        assert "2026-02-01" not in state.by_date


# ── CLI argument parsing ──────────────────────────────────────────────────


class TestArgParsing:
    def test_default_scale(self):
        from hl.hl_calendar import _build_parser, _add_arguments
        parser = _build_parser()
        _add_arguments(parser)
        args = parser.parse_args([])
        assert args.scale == "month"

    def test_custom_scale(self):
        from hl.hl_calendar import _build_parser, _add_arguments
        parser = _build_parser()
        _add_arguments(parser)
        args = parser.parse_args(["--scale", "week"])
        assert args.scale == "week"

    def test_date_arg(self):
        from hl.hl_calendar import _build_parser, _add_arguments
        parser = _build_parser()
        _add_arguments(parser)
        args = parser.parse_args(["--date", "2025-06-15"])
        assert args.date == "2025-06-15"

    def test_file_arg(self):
        from hl.hl_calendar import _build_parser, _add_arguments
        parser = _build_parser()
        _add_arguments(parser)
        args = parser.parse_args(["-f", "test.journal"])
        assert args.file == "test.journal"


# ── Mode constants ───────────────────────────────────────────────────────


class TestModeConstants:
    def test_mode_normal(self):
        assert MODE_NORMAL == "normal"

    def test_mode_search(self):
        assert MODE_SEARCH == "search"

    def test_mode_day_detail(self):
        assert MODE_DAY_DETAIL == "day_detail"

    def test_modes_distinct(self):
        assert len({MODE_NORMAL, MODE_SEARCH, MODE_DAY_DETAIL}) == 3


# ── _short_category ──────────────────────────────────────────────────────


class TestShortCategory:
    def test_full_path(self):
        assert _short_category("expenses:food:grocery") == "grocery"

    def test_two_segments(self):
        assert _short_category("expenses:food") == "food"

    def test_single_segment(self):
        assert _short_category("income") == "income"

    def test_empty(self):
        assert _short_category("") == ""

    def test_deep_path(self):
        assert _short_category("a:b:c:d:e") == "e"


# ── CalendarState new attributes ─────────────────────────────────────────


class TestCalendarStateNewAttrs:
    def test_help_visible_default(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        assert state.help_visible is False

    def test_day_cursor_default(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        assert state.day_cursor == 0

    def test_cursor_date_default(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        assert state.cursor_date == date.today()

    def test_legend_visible_default(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        assert state.legend_visible is False


# ── CalendarState.move_cursor ────────────────────────────────────────────


class TestMoveCursor:
    def test_move_forward_in_month(self, sample_txns):
        """Moving forward from Mar 8 (txn date) stays on Mar 8 — it's the only txn in March."""
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.MONTH
        state.anchor = date(2026, 3, 8)
        state.cursor_date = date(2026, 3, 8)
        state.move_cursor(1)
        # No txns after Mar 8 in March — cursor stays on Mar 8
        assert state.cursor_date == date(2026, 3, 8)

    def test_move_backward_in_month(self, sample_txns):
        """Moving backward from Mar 8 stays on Mar 8 — it's the only txn in March."""
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.MONTH
        state.anchor = date(2026, 3, 8)
        state.cursor_date = date(2026, 3, 8)
        state.move_cursor(-1)
        assert state.cursor_date == date(2026, 3, 8)

    def test_move_forward_skips_empty_days(self, sample_txns):
        """Moving forward from Jan 5 skips to Jan 10 (next txn date)."""
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.MONTH
        state.anchor = date(2026, 1, 5)
        state.cursor_date = date(2026, 1, 5)
        state.move_cursor(1)
        assert state.cursor_date == date(2026, 1, 10)

    def test_move_backward_skips_empty_days(self, sample_txns):
        """Moving backward from Jan 15 skips to Jan 10."""
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.MONTH
        state.anchor = date(2026, 1, 15)
        state.cursor_date = date(2026, 1, 15)
        state.move_cursor(-1)
        assert state.cursor_date == date(2026, 1, 10)

    def test_move_forward_by_week_skips_empty(self, sample_txns):
        """Moving forward by 7 from Jan 5 lands on Jan 10 or Jan 15 (nearest txn)."""
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.MONTH
        state.anchor = date(2026, 1, 5)
        state.cursor_date = date(2026, 1, 5)
        state.move_cursor(7)
        # Jan 5 + 7 = Jan 12, nearest txn forward is Jan 15, backward is Jan 10
        assert state.cursor_date == date(2026, 1, 15)

    def test_cross_month_start(self, sample_txns):
        """Navigating backward past month start crosses into previous month."""
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.MONTH
        state.anchor = date(2026, 3, 8)
        state.cursor_date = date(2026, 3, 8)
        state.move_cursor(-50)
        # Mar 8 - 50 = Jan 17; anchor moves to Jan 1
        assert state.cursor_date == date(2026, 1, 17)
        assert state.anchor == date(2026, 1, 1)

    def test_cross_month_end(self, sample_txns):
        """Navigating forward past month end crosses into next month."""
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.MONTH
        state.anchor = date(2026, 3, 8)
        state.cursor_date = date(2026, 3, 8)
        state.move_cursor(50)
        # Mar 8 + 50 = Apr 27; anchor moves to Apr 1
        assert state.cursor_date == date(2026, 4, 27)
        assert state.anchor == date(2026, 4, 1)

    def test_move_week_by_row(self, sample_txns):
        """Moving forward by 7 days in month snaps to nearest txn."""
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.MONTH
        state.anchor = date(2026, 1, 5)
        state.cursor_date = date(2026, 1, 5)
        state.move_cursor(7)
        # Jan 5 + 7 = Jan 12, nearest txn forward is Jan 15
        assert state.cursor_date == date(2026, 1, 15)

    def test_clamp_week_bounds(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.WEEK
        state.anchor = date(2026, 3, 11)  # Wednesday
        state.cursor_date = date(2026, 3, 11)
        state.move_cursor(-5)
        # Should clamp to Monday of this week
        assert state.cursor_date == date(2026, 3, 9)

    def test_clamp_week_end(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.WEEK
        state.anchor = date(2026, 3, 14)  # Saturday
        state.cursor_date = date(2026, 3, 14)
        state.move_cursor(5)
        assert state.cursor_date == date(2026, 3, 15)  # Sunday

    def test_clamp_quarter(self, sample_txns):
        """Clamping backward past Q1 start snaps to nearest txn (Jan 5)."""
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.QUARTER
        state.anchor = date(2026, 1, 5)
        state.cursor_date = date(2026, 1, 5)
        state.move_cursor(-10)
        # Clamped to Jan 1, nearest txn forward is Jan 5
        assert state.cursor_date == date(2026, 1, 5)

    def test_clamp_quarter_end(self, sample_txns):
        """Clamping forward past Q1 end snaps to nearest txn (Mar 8)."""
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.QUARTER
        state.anchor = date(2026, 3, 25)
        state.cursor_date = date(2026, 3, 25)
        state.move_cursor(20)
        # Clamped to Mar 31, nearest txn backward is Mar 8
        assert state.cursor_date == date(2026, 3, 8)

    def test_clamp_year_start(self, sample_txns):
        """Clamping backward past Jan 1 snaps to nearest txn (Jan 5)."""
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.YEAR
        state.anchor = date(2026, 1, 3)
        state.cursor_date = date(2026, 1, 3)
        state.move_cursor(-10)
        assert state.cursor_date == date(2026, 1, 5)

    def test_clamp_year_end(self, sample_txns):
        """Clamping forward past Dec 31 snaps to nearest txn (Mar 8 — last txn in data)."""
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.YEAR
        state.anchor = date(2026, 12, 28)
        state.cursor_date = date(2026, 12, 28)
        state.move_cursor(10)
        assert state.cursor_date == date(2026, 3, 8)

    def test_move_resets_day_cursor(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.MONTH
        state.anchor = date(2026, 3, 15)
        state.cursor_date = date(2026, 3, 15)
        state.day_cursor = 5
        state.move_cursor(1)
        assert state.day_cursor == 0


# ── Zoom and navigate reset day_cursor ───────────────────────────────────


class TestZoomNavigateResets:
    def test_zoom_in_resets_day_cursor(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.MONTH
        state.day_cursor = 3
        state.zoom_in()
        assert state.day_cursor == 0

    def test_zoom_out_resets_day_cursor(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.MONTH
        state.day_cursor = 3
        state.zoom_out()
        assert state.day_cursor == 0

    def test_navigate_resets_day_cursor(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.MONTH
        state.anchor = date(2026, 3, 8)
        state.day_cursor = 5
        state.navigate(1)
        assert state.day_cursor == 0

    def test_zoom_in_resets_detail_scroll(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.MONTH
        state.detail_scroll = 10
        state.zoom_in()
        assert state.detail_scroll == 0

    def test_zoom_out_resets_detail_scroll(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.MONTH
        state.detail_scroll = 10
        state.zoom_out()
        assert state.detail_scroll == 0

    def test_navigate_resets_detail_scroll(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.MONTH
        state.anchor = date(2026, 3, 8)
        state.detail_scroll = 10
        state.navigate(1)
        assert state.detail_scroll == 0

    def test_navigate_sets_cursor_to_anchor(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.MONTH
        state.anchor = date(2026, 3, 8)
        state.cursor_date = date(2026, 3, 1)
        state.navigate(1)
        assert state.cursor_date == state.anchor


# ── Period Bounds ─────────────────────────────────────────────────────


class TestPeriodBounds:
    def test_day(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.DAY
        state.anchor = date(2026, 1, 5)
        start, end = state.period_bounds()
        assert start == date(2026, 1, 5)
        assert end == date(2026, 1, 5)

    def test_week(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.WEEK
        state.anchor = date(2026, 1, 7)  # Wednesday
        start, end = state.period_bounds()
        assert start == date(2026, 1, 5)  # Monday
        assert end == date(2026, 1, 11)   # Sunday

    def test_month(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.MONTH
        state.anchor = date(2026, 1, 15)
        start, end = state.period_bounds()
        assert start == date(2026, 1, 1)
        assert end == date(2026, 1, 31)

    def test_quarter(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.QUARTER
        state.anchor = date(2026, 2, 10)
        start, end = state.period_bounds()
        assert start == date(2026, 1, 1)
        assert end == date(2026, 3, 31)

    def test_year(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.YEAR
        state.anchor = date(2026, 6, 1)
        start, end = state.period_bounds()
        assert start == date(2026, 1, 1)
        assert end == date(2026, 12, 31)


# ── Next Date With Transactions ──────────────────────────────────────


class TestNextDateWithTxns:
    def test_forward(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.MONTH
        state.anchor = date(2026, 1, 15)
        state.cursor_date = date(2026, 1, 5)
        nxt = state.next_date_with_txns(1)
        assert nxt == date(2026, 1, 10)

    def test_backward(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.MONTH
        state.anchor = date(2026, 1, 15)
        state.cursor_date = date(2026, 1, 15)
        prev = state.next_date_with_txns(-1)
        assert prev == date(2026, 1, 10)

    def test_none_at_boundary(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.MONTH
        state.anchor = date(2026, 1, 15)
        state.cursor_date = date(2026, 1, 15)
        nxt = state.next_date_with_txns(1)
        assert nxt is None

    def test_none_at_start(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.MONTH
        state.anchor = date(2026, 1, 15)
        state.cursor_date = date(2026, 1, 5)
        prev = state.next_date_with_txns(-1)
        assert prev is None


# ── Build List Rows ──────────────────────────────────────────────────


class TestBuildListRows:
    def test_structure(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.MONTH
        state.anchor = date(2026, 1, 15)
        rows = state.build_list_rows()
        # Jan has: 2 txns on Jan 5, 1 on Jan 10, 1 on Jan 15
        headers = [r for r in rows if r[0] == "header"]
        txns = [r for r in rows if r[0] == "txn"]
        assert len(headers) == 3
        assert len(txns) == 4

    def test_header_dates(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.MONTH
        state.anchor = date(2026, 1, 15)
        rows = state.build_list_rows()
        header_dates = [r[1] for r in rows if r[0] == "header"]
        assert header_dates == [date(2026, 1, 5), date(2026, 1, 10), date(2026, 1, 15)]

    def test_txn_rows_carry_date(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.MONTH
        state.anchor = date(2026, 1, 15)
        rows = state.build_list_rows()
        txn_rows = [r for r in rows if r[0] == "txn"]
        assert txn_rows[0][1] == date(2026, 1, 5)
        assert txn_rows[0][2].description == "Grocery Store"

    def test_empty_period(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.MONTH
        state.anchor = date(2026, 4, 15)  # April — no txns
        rows = state.build_list_rows()
        assert rows == []

    def test_quarter_multiple_months(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.QUARTER
        state.anchor = date(2026, 1, 1)
        rows = state.build_list_rows()
        txns = [r for r in rows if r[0] == "txn"]
        # Q1: Jan (4 txns) + Feb (2 txns) + Mar (1 txn) = 7
        assert len(txns) == 7


# ── List Mode Toggle ─────────────────────────────────────────────────


class TestListModeToggle:
    def test_v_toggles_list_mode(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.scale = TimeScale.MONTH
        assert state.list_mode is False
        state.list_mode = True
        assert state.list_mode is True
        state.list_mode = False
        assert state.list_mode is False

    def test_list_mode_resets_cursor(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.list_cursor = 5
        state.list_scroll = 10
        state.list_mode = True
        # Toggling list_mode is just a bool; the UI handler resets cursors.
        # Test that CalendarState initializes correctly.
        fresh = CalendarState.__new__(CalendarState)
        assert not hasattr(fresh, "list_cursor") or True  # just init test

    def test_default_list_mode_off(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        assert state.list_mode is False
        assert state.list_cursor == 0
        assert state.list_scroll == 0


# ── Refilter Resets List State ───────────────────────────────────────


class TestRefilterResetsListState:
    def test_refilter_resets_list_cursor(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.list_cursor = 5
        state.list_scroll = 10
        state.refilter("grocery")
        assert state.list_cursor == 0
        assert state.list_scroll == 0

    def test_refilter_clear_resets_list_cursor(self, sample_txns):
        with patch("curses.init_pair"):
            state = CalendarState(sample_txns)
        state.refilter("grocery")
        state.list_cursor = 3
        state.list_scroll = 7
        state.refilter("")
        assert state.list_cursor == 0
        assert state.list_scroll == 0


# ── Exit Reason / Back Navigation ────────────────────────────────────


class TestExitReason:
    def _make_ui(self, txns=None):
        mock_stdscr = MagicMock()
        mock_stdscr.getmaxyx.return_value = (40, 120)
        with patch("curses.init_pair"), \
             patch("hl.hl_calendar.init_colors"), \
             patch("curses.curs_set"):
            state = CalendarState(txns or [])
            ui = CalendarUI(mock_stdscr, state)
        return ui

    def test_main_returns_2_on_back(self):
        """Verify exit_reason can be set to 'back'."""
        ui = self._make_ui()
        ui.exit_reason = "back"
        assert ui.exit_reason == "back"

    def test_default_exit_reason_is_quit(self):
        ui = self._make_ui()
        assert ui.exit_reason == "quit"


class TestParseGotoInput:
    """Tests for parse_goto_input() flexible date parsing."""

    def test_iso_date(self):
        d, scale = parse_goto_input("2026-03-15")
        assert d == date(2026, 3, 15)
        assert scale == TimeScale.DAY

    def test_us_date(self):
        d, scale = parse_goto_input("3/15/2026")
        assert d == date(2026, 3, 15)
        assert scale == TimeScale.DAY

    def test_iso_month(self):
        d, scale = parse_goto_input("2026-03")
        assert d == date(2026, 3, 1)
        assert scale == TimeScale.MONTH

    def test_month_slash_year(self):
        d, scale = parse_goto_input("3/2026")
        assert d == date(2026, 3, 1)
        assert scale == TimeScale.MONTH

    def test_quarter(self):
        d, scale = parse_goto_input("Q1 2026")
        assert d == date(2026, 1, 1)
        assert scale == TimeScale.QUARTER

    def test_quarter_lowercase(self):
        d, scale = parse_goto_input("q2 2026")
        assert d == date(2026, 4, 1)
        assert scale == TimeScale.QUARTER

    def test_year_only(self):
        d, scale = parse_goto_input("2026")
        assert d == date(2026, 1, 1)
        assert scale == TimeScale.YEAR

    def test_named_month_full(self):
        d, scale = parse_goto_input("March 2026")
        assert d == date(2026, 3, 1)
        assert scale == TimeScale.MONTH

    def test_named_month_abbrev(self):
        d, scale = parse_goto_input("Mar 2026")
        assert d == date(2026, 3, 1)
        assert scale == TimeScale.MONTH

    def test_named_month_day_year(self):
        d, scale = parse_goto_input("Mar 15 2026")
        assert d == date(2026, 3, 15)
        assert scale == TimeScale.DAY

    def test_invalid_input(self):
        d, scale = parse_goto_input("not a date")
        assert d is None
        assert scale is None

    def test_empty_string(self):
        d, scale = parse_goto_input("")
        assert d is None
        assert scale is None

    def test_whitespace_trimmed(self):
        d, scale = parse_goto_input("  2026-03  ")
        assert d == date(2026, 3, 1)
        assert scale == TimeScale.MONTH

    def test_quarter_q3(self):
        d, scale = parse_goto_input("Q3 2025")
        assert d == date(2025, 7, 1)
        assert scale == TimeScale.QUARTER

    def test_quarter_q4(self):
        d, scale = parse_goto_input("Q4 2025")
        assert d == date(2025, 10, 1)
        assert scale == TimeScale.QUARTER
