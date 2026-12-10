"""tui.classify — `aledger classify`: work the uncategorized queue.

  aledger classify                          # interactive queue (curses)
  aledger classify --list                   # headless: queue + suggestions
  aledger classify --dry-run                # same as --list, no writes
  aledger classify --apply N --account ACCT [--learn] --yes

Queue = transactions whose single counter-account is
expenses:uncategorized. Each item shows the categoriser's suggestion
(rules -> learned -> keyword, with source + confidence). Accepting
writes the new account into the journal (text-level, backup +
atomic write + re-parse balance check). A learned rule is saved
only with --learn in headless mode, or with `l` (confirmed) in the
TUI — never silently.

Keys: j/k move · a accept suggestion · e edit account · l accept +
learn rule · s skip · q quit · ? help.
"""
from __future__ import annotations

import argparse
import sys

from ..core.errors import (AledgerError, extract_verbose, guard,
                           is_verbose, set_verbose)
from ..org import require_writable, resolve_organization
from ..rules import DEFAULT_ACCOUNT
from . import common, queue

__all__ = ["main"]

HELP = ("j/k move · a accept suggestion · e edit account · "
        "l accept + learn rule · s skip · q quit · ? help")


def _organization(args) -> str:
    return resolve_organization(args)


def _print_queue(organization: str) -> int:
    _, items = queue.classify_queue(organization)
    if not items:
        print("(queue empty — nothing uncategorized)")
        return 0
    for item in items:
        s = item.suggestion
        print(f"[{item.index}] {item.txn.date} {item.txn.description} "
              f"-> {s.account} ({s.source}, {s.confidence})")
    print(f"{len(items)} uncategorized")
    return 0


def _apply(args) -> int:
    organization = _organization(args)
    if not args.yes:
        raise AledgerError(
            "usage",
            "--apply needs --yes (hint: "
            "`aledger classify --apply N --account ACCT --yes`)")
    try:
        require_writable(organization)
    except ValueError as exc:
        raise AledgerError("archived", str(exc)) from exc
    result = queue.apply_classification(
        organization, args.apply, args.account, learn=args.learn)
    print(f"classified transaction {args.apply} -> {args.account}")
    if result["backup"]:
        print(f"backup: {result['backup']}")
    if args.learn:
        if result["rule_saved"]:
            print("learned rule saved to rules/learned.rules")
        else:
            print("no learned rule saved (an existing rule already "
                  "matches this description)")
    return 0


def _screen(stdscr, organization: str) -> int:
    import curses
    curses.curs_set(0)
    selected = 0
    message = ""
    while True:
        _, items = queue.classify_queue(organization)
        if not items:
            stdscr.erase()
            common.addstr(stdscr, 0, 0, "Classify — queue empty",
                          curses.A_BOLD)
            common.help_line(stdscr, "q quit")
            common.status(stdscr, "nothing uncategorized")
            stdscr.refresh()
            if stdscr.getch() in (ord("q"), 27):
                return 0
            continue
        selected = max(0, min(selected, len(items) - 1))
        stdscr.erase()
        h, w = stdscr.getmaxyx()
        common.addstr(stdscr, 0, 0,
                      f"Classify — {organization} "
                      f"({len(items)} uncategorized)", curses.A_BOLD)
        top = max(0, selected - (h - 5))
        for i, item in enumerate(items[top:top + h - 4]):
            y = i + 1
            s = item.suggestion
            line = (f"[{item.index}] {item.txn.date} "
                    f"{item.txn.description} -> {s.account} "
                    f"({s.source}, {s.confidence})")
            attr = curses.A_REVERSE if top + i == selected else 0
            common.addstr(stdscr, y, 0, common.truncate(line, w - 1), attr)
        common.help_line(stdscr, HELP)
        common.status(stdscr, message or "uncategorized transactions "
                                         "with categoriser suggestions")
        stdscr.refresh()
        key = stdscr.getch()
        if key in (ord("q"), 27):
            return 0
        if key in (ord("j"), curses.KEY_DOWN):
            selected += 1
        elif key in (ord("k"), curses.KEY_UP):
            selected -= 1
        elif key == ord("s"):
            selected += 1
        elif key == ord("?"):
            common.status(stdscr, HELP)
            stdscr.getch()
        elif key in (ord("a"), ord("e"), ord("l")):
            item = items[selected]
            if key == ord("a"):
                account = item.suggestion.account
                learn = False
            elif key == ord("l"):
                account = item.suggestion.account
                learn = True
            else:
                account = common.prompt(
                    stdscr, f"Account for {item.txn.description[:30]}: ",
                    item.suggestion.account)
                if not account:
                    message = "cancelled"
                    continue
                learn = False
            if account == DEFAULT_ACCOUNT:
                message = "still uncategorized — pick an account"
                continue
            confirm_text = (f"Classify as {account}"
                            + (" + save a learned rule" if learn else "")
                            + "?")
            if not common.confirm(stdscr, confirm_text):
                message = "cancelled"
                continue
            try:
                require_writable(organization)
                result = queue.apply_classification(
                    organization, item.index, account, learn=learn)
            except AledgerError as exc:
                message = str(exc)
                continue
            message = (f"classified -> {account}"
                       + (" (rule saved)" if result["rule_saved"] else ""))


def _build_parser() -> argparse.ArgumentParser:
    from ..org import add_organization_argument
    p = argparse.ArgumentParser(prog="aledger classify")
    p.add_argument("--list", action="store_true",
                   help="headless: print the uncategorized queue")
    p.add_argument("--dry-run", action="store_true",
                   help="headless: print the queue, write nothing")
    p.add_argument("--apply", type=int, metavar="N",
                   help="headless: classify transaction N (needs "
                        "--account and --yes)")
    p.add_argument("--account", metavar="ACCT",
                   help="account for --apply")
    p.add_argument("--learn", action="store_true",
                   help="with --apply: also save a learned rule")
    p.add_argument("--yes", action="store_true",
                   help="confirm a headless --apply write")
    p.add_argument("--verbose", action="store_true")
    add_organization_argument(p)
    return p


@guard
def main(argv: list[str] | None = None) -> int:
    """Entry point for `aledger classify ...`. Exit code."""
    if argv is None:
        argv = sys.argv[1:]
    _v, argv = extract_verbose(list(argv))
    if _v:
        set_verbose(True)
    args = _build_parser().parse_args(argv)
    if is_verbose():
        args.verbose = True
    organization = _organization(args)
    if args.list or args.dry_run:
        return _print_queue(organization)
    if args.apply is not None:
        if not args.account:
            raise AledgerError(
                "usage",
                "--apply needs --account (hint: "
                "`aledger classify --apply N --account ACCT --yes`)")
        return _apply(args)
    common.require_tty("`aledger classify --list`")
    common.curses_or_error("`aledger classify --list`")
    return common.run(lambda s: _screen(s, organization))


if __name__ == "__main__":
    sys.exit(main())
