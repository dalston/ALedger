"""tui.categories — `aledger accounts` (legacy: `categories`):
browse/edit the account tree.

  aledger accounts                      # interactive tree (curses)
  aledger accounts --list               # headless: tree + balances
  aledger accounts --rename OLD NEW --yes
  aledger accounts --merge OLD NEW --yes  # merge OLD into NEW
  (`categories` still works as a legacy alias)

Keys: j/k or arrows move · Enter collapse/expand · r rename ·
m merge · q quit · ? help. Rename/merge ask for confirmation,
back up main.journal, rewrite journal postings + rules files
(text-level, so includes/comments/directives survive), then re-parse
to verify the journal still balances.
"""
from __future__ import annotations

from ..cli_helpers import organization_arg

import argparse
import sys

from ..core.errors import (AledgerError, extract_verbose, guard,
                           is_verbose, set_verbose)
from ..core.paths import data_root
from ..org import require_writable, resolve_organization
from . import common, logic

__all__ = ["main"]

HELP = ("j/k move · Enter collapse/expand · r rename · m merge · "
        "q quit · ? help")


def _print_tree(organization: str) -> int:
    _, _, txns = logic.load_journal(organization)
    rows = logic.flatten_tree(logic.build_tree(txns))
    for node, depth in rows:
        print(f"{'  ' * depth}{node.name}  "
              f"{logic.format_balances(node.balances)}  "
              f"({node.count})")
    print(f"{len(txns)} transactions")
    return 0


def _cmd_list(args) -> int:
    return _print_tree(organization_arg(args))


def _write(args, old: str, new: str, verb: str) -> int:
    organization = organization_arg(args)
    if not args.yes:
        raise AledgerError(
            "usage",
            f"{verb} needs --yes (hint: "
            f"`aledger accounts --{verb} {old} {new} --yes`)")
    try:
        require_writable(organization)
    except ValueError as exc:
        raise AledgerError("archived", str(exc)) from exc
    result = logic.rename_account(organization, old, new)
    print(f"{verb}d {result['postings']} postings: {old} -> {new}")
    print(f"backup: {result['backup']}")
    if result["rules_changed"]:
        print(f"rules updated: {result['rules_changed']} rules")
    return 0


def _screen(stdscr, organization: str) -> int:
    import curses
    curses.curs_set(0)
    collapsed: set[str] = set()
    selected = 0
    message = ""
    while True:
        _, _, txns = logic.load_journal(organization)
        rows = logic.flatten_tree(logic.build_tree(txns), collapsed)
        if not rows:
            common.status(stdscr, "(no accounts yet)")
            stdscr.refresh()
            if stdscr.getch() in (ord("q"), 27):
                return 0
            continue
        selected = max(0, min(selected, len(rows) - 1))
        stdscr.erase()
        h, w = stdscr.getmaxyx()
        common.addstr(stdscr, 0, 0, f"Accounts — {organization}",
                      curses.A_BOLD)
        top = max(0, selected - (h - 5))
        for i, (node, depth) in enumerate(rows[top:top + h - 4]):
            y = i + 1
            marker = "▸" if node.children and node.name in collapsed \
                else "▾" if node.children else " "
            line = (f"{'  ' * depth}{marker} {node.name}  "
                    f"{logic.format_balances(node.balances)}")
            attr = curses.A_REVERSE if top + i == selected else 0
            common.addstr(stdscr, y, 0, common.truncate(line, w - 1), attr)
        common.help_line(stdscr, HELP)
        common.status(stdscr, message or f"{len(rows)} accounts · "
                                         f"{len(txns)} transactions")
        stdscr.refresh()
        key = stdscr.getch()
        if key in (ord("q"), 27):
            return 0
        if key in (ord("j"), curses.KEY_DOWN):
            selected += 1
        elif key in (ord("k"), curses.KEY_UP):
            selected -= 1
        elif key in (10, 13, curses.KEY_RIGHT, curses.KEY_LEFT):
            node = rows[selected][0]
            if node.children:
                if node.name in collapsed:
                    collapsed.discard(node.name)
                else:
                    collapsed.add(node.name)
        elif key == ord("?"):
            common.status(stdscr, HELP)
            stdscr.getch()
        elif key in (ord("r"), ord("m")):
            node = rows[selected][0]
            verb = "rename" if key == ord("r") else "merge"
            prompt = (f"Rename {node.name} to: " if key == ord("r")
                      else f"Merge {node.name} into: ")
            new = common.prompt(stdscr, prompt)
            if not new:
                message = "cancelled"
                continue
            if not common.confirm(
                    stdscr, f"{verb} {node.name} -> {new}?"):
                message = "cancelled"
                continue
            try:
                require_writable(organization)
                result = logic.rename_account(organization, node.name, new)
            except AledgerError as exc:
                message = str(exc)
                continue
            message = (f"{verb}d {result['postings']} postings "
                       f"({node.name} -> {new})")
        elif key == ord("R"):
            message = "reloaded"


def _build_parser() -> argparse.ArgumentParser:
    from ..org import add_organization_argument
    p = argparse.ArgumentParser(prog="aledger accounts",
        description="Browse/edit accounts (legacy alias: categories)")
    p.add_argument("--list", action="store_true",
                   help="headless: print the account tree + balances")
    p.add_argument("--rename", nargs=2, metavar=("OLD", "NEW"),
                   help="rename an account (headless; needs --yes)")
    p.add_argument("--merge", nargs=2, metavar=("OLD", "NEW"),
                   help="merge OLD into NEW (headless; needs --yes)")
    p.add_argument("--yes", action="store_true",
                   help="confirm a headless rename/merge write")
    p.add_argument("--verbose", action="store_true")
    add_organization_argument(p)
    return p


@guard
def main(argv: list[str] | None = None) -> int:
    """Entry point for `aledger accounts ...`. Exit code."""
    if argv is None:
        argv = sys.argv[1:]
    _v, argv = extract_verbose(list(argv))
    if _v:
        set_verbose(True)
    args = _build_parser().parse_args(argv)
    if is_verbose():
        args.verbose = True
    if args.list:
        return _cmd_list(args)
    if args.rename:
        return _write(args, args.rename[0], args.rename[1], "rename")
    if args.merge:
        return _write(args, args.merge[0], args.merge[1], "merge")
    common.require_tty("`aledger accounts --list`")
    common.curses_or_error("`aledger accounts --list`")
    organization = organization_arg(args)
    if not (data_root() / "organizations" / organization
            / "journal" / "main.journal").is_file():
        from ..core.errors import AledgerError as _E
        raise _E("no-journal", "no journal for this organization")
    return common.run(lambda s: _screen(s, organization))


if __name__ == "__main__":
    sys.exit(main())
