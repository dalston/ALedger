"""tui.calendar — `aledger calendar`: month view, per-day totals.

  aledger calendar                     # interactive month (curses)
  aledger calendar --print [YYYY-MM]   # headless: month grid + totals
  aledger calendar --day YYYY-MM-DD    # headless: that day's transactions

Keys: h/l or [ ] previous/next month · arrows move the day ·
Enter list the day's transactions · t today · q quit · ? help.
Per-day totals are expense postings only (assets/income excluded),
per commodity — never summed across commodities.
"""
from __future__ import annotations

import argparse
import calendar as _calendar
import sys
from datetime import date
from decimal import Decimal

from ..core.errors import (AledgerError, extract_verbose, guard,
                           is_verbose, set_verbose)
from ..journal import Transaction, render_transaction
from ..org import resolve_organization
from . import common, logic

__all__ = ["main", "day_totals", "month_grid", "day_transactions"]

HELP = ("h/l or [ ] month · arrows move day · Enter day list · "
        "t today · q quit · ? help")


def day_totals(txns: list[Transaction], year: int, month: int
               ) -> dict[date, tuple[int, dict[str, Decimal]]]:
    """{day: (txn count, {commodity: expense total})} for one month.
    Expense total = postings to expenses:* (their recorded sign)."""
    out: dict[date, tuple[int, dict[str, Decimal]]] = {}
    for txn in txns:
        if txn.date.year != year or txn.date.month != month:
            continue
        count, totals = out.get(txn.date, (0, {}))
        for p in txn.postings:
            eff = p.effective()
            if eff is None or not p.account.startswith("expenses:"):
                continue
            totals[eff.commodity] = totals.get(
                eff.commodity, Decimal(0)) + eff.amount
        out[txn.date] = (count + 1, totals)
    return out


def month_grid(year: int, month: int) -> list[list[int]]:
    """calendar.monthcalendar weeks (0 = day outside the month)."""
    return _calendar.monthcalendar(year, month)


def day_transactions(txns: list[Transaction], day: date
                     ) -> list[Transaction]:
    return [t for t in txns if t.date == day]


def _organization(args) -> str:
    return resolve_organization(args)


def _parse_month(text: str | None) -> tuple[int, int]:
    today = date.today()
    if not text:
        return today.year, today.month
    try:
        year_s, month_s = text.split("-")
        year, month = int(year_s), int(month_s)
        if not 1 <= month <= 12:
            raise ValueError
        return year, month
    except ValueError as exc:
        raise AledgerError(
            "bad-date",
            f"bad month {text!r} (hint: YYYY-MM, e.g. 2026-03)") from exc


def _parse_day(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise AledgerError(
            "bad-date",
            f"bad day {text!r} (hint: YYYY-MM-DD)") from exc


def _print_month(organization: str, year: int, month: int) -> int:
    _, _, txns = logic.load_journal(organization)
    totals = day_totals(txns, year, month)
    title = _calendar.month_name[month] + f" {year}"
    print(title)
    print("Mo Tu We Th Fr Sa Su")
    for week in month_grid(year, month):
        print(" ".join(f"{day:2d}" if day else "  " for day in week))
    for d in sorted(totals):
        count, day_tot = totals[d]
        print(f"{d}: {count} txn  {logic.format_balances(day_tot)}")
    print(f"{sum(c for c, _ in totals.values())} transactions, "
          f"{len(totals)} days with expenses")
    return 0


def _print_day(organization: str, day: date) -> int:
    _, _, txns = logic.load_journal(organization)
    day_txns = day_transactions(txns, day)
    if not day_txns:
        print(f"{day}: no transactions")
        return 0
    for txn in day_txns:
        print(render_transaction(txn))
        print()
    print(f"{len(day_txns)} transactions on {day}")
    return 0


def _screen(stdscr, organization: str) -> int:
    import curses
    curses.curs_set(0)
    today = date.today()
    year, month, selected = today.year, today.month, today.day
    message = ""
    while True:
        _, _, txns = logic.load_journal(organization)
        totals = day_totals(txns, year, month)
        stdscr.erase()
        h, w = stdscr.getmaxyx()
        title = _calendar.month_name[month] + f" {year}"
        common.addstr(stdscr, 0, 0, f"Calendar — {organization} · {title}",
                      curses.A_BOLD)
        common.addstr(stdscr, 1, 0, "Mo Tu We Th Fr Sa Su")
        for wi, week in enumerate(month_grid(year, month)):
            y = wi + 2
            for di, day in enumerate(week):
                if not day:
                    continue
                d = date(year, month, day)
                attr = 0
                if d in totals:
                    attr |= curses.A_BOLD
                if d == today:
                    attr |= curses.A_UNDERLINE
                if day == selected:
                    attr |= curses.A_REVERSE
                common.addstr(stdscr, y, di * 3, f"{day:2d}", attr)
        # Selected-day detail on the right / below the grid.
        detail_y = len(month_grid(year, month)) + 3
        if detail_y < h - 2:
            try:
                d = date(year, month, selected)
            except ValueError:
                d = None
            if d is not None:
                count, day_tot = totals.get(d, (0, {}))
                common.addstr(stdscr, detail_y, 0,
                              f"{d}: {count} transactions"
                              + (f" · {logic.format_balances(day_tot)}"
                                 if count else ""))
                for i, txn in enumerate(
                        day_transactions(txns, d)[: h - detail_y - 4]):
                    common.addstr(stdscr, detail_y + 1 + i, 0,
                                  common.truncate(
                                      f"{txn.description}", w - 1))
        common.help_line(stdscr, HELP)
        common.status(stdscr, message or
                      f"{sum(c for c, _ in totals.values())} "
                      f"transactions in {title}")
        stdscr.refresh()
        key = stdscr.getch()
        if key in (ord("q"), 27):
            return 0
        if key in (ord("h"), ord("[")):
            month -= 1
            if month < 1:
                month, year = 12, year - 1
        elif key in (ord("l"), ord("]")):
            month += 1
            if month > 12:
                month, year = 1, year + 1
        elif key == ord("t"):
            year, month, selected = today.year, today.month, today.day
        elif key in (ord("?"),):
            common.status(stdscr, HELP)
            stdscr.getch()
        elif key in (10, 13):
            d = date(year, month, selected)
            day_txns = day_transactions(txns, d)
            stdscr.erase()
            common.addstr(stdscr, 0, 0, f"{d} — {len(day_txns)} "
                          "transactions", curses.A_BOLD)
            for i, txn in enumerate(day_txns[: h - 4]):
                common.addstr(stdscr, i + 1, 0, common.truncate(
                    f"{txn.description}  "
                    f"{logic.format_balances(txn.total_by_commodity())}",
                    w - 1))
            common.help_line(stdscr, "any key: back")
            stdscr.refresh()
            stdscr.getch()
        elif key in (curses.KEY_LEFT, curses.KEY_RIGHT,
                     curses.KEY_UP, curses.KEY_DOWN):
            days = _calendar.monthrange(year, month)[1]
            if key == curses.KEY_LEFT:
                selected -= 1
            elif key == curses.KEY_RIGHT:
                selected += 1
            elif key == curses.KEY_UP:
                selected -= 7
            else:
                selected += 7
            selected = max(1, min(days, selected))


def _build_parser() -> argparse.ArgumentParser:
    from ..org import add_organization_argument
    p = argparse.ArgumentParser(prog="aledger calendar")
    p.add_argument("--print", nargs="?", const="", metavar="YYYY-MM",
                   help="headless: print the month grid (default: "
                        "this month)")
    p.add_argument("--day", metavar="YYYY-MM-DD",
                   help="headless: list one day's transactions")
    p.add_argument("--verbose", action="store_true")
    add_organization_argument(p)
    return p


@guard
def main(argv: list[str] | None = None) -> int:
    """Entry point for `aledger calendar ...`. Exit code."""
    if argv is None:
        argv = sys.argv[1:]
    _v, argv = extract_verbose(list(argv))
    if _v:
        set_verbose(True)
    args = _build_parser().parse_args(argv)
    if is_verbose():
        args.verbose = True
    organization = _organization(args)
    if args.day:
        return _print_day(organization, _parse_day(args.day))
    if args.print is not None:
        year, month = _parse_month(args.print or None)
        return _print_month(organization, year, month)
    common.require_tty("`aledger calendar --print`")
    common.curses_or_error("`aledger calendar --print`")
    return common.run(lambda s: _screen(s, organization))


if __name__ == "__main__":
    sys.exit(main())
