"""entry cli — `aledger entry ...` manual transaction entry.

  aledger entry add --description DESC --account ACCT --amount N
      [--date YYYY-MM-DD|today] [--from-account ACCT]
      [--tag T]... [--yes] [--json]
  aledger entry list [--limit N] [--json]
  aledger entry edit N [--description D] [--account A]
      [--amount N] [--date D] --yes [--json]
  aledger entry delete N --yes [--json]
  aledger entry undo --yes [--json]
  aledger entry tag N TAG --yes [--json]
  aledger entry untag N TAG --yes [--json]

N is the 1-based index `entry list` prints. Amount is the signed
amount on --account (the counter posting); --from-account (default
assets:bank:checking) gets its negation. Mutations ask on a TTY and
need --yes when stdin is not a TTY. --organization/--household pick
the organization (default: configured default). Wiring only; logic
lives in entry.logic.
"""
from __future__ import annotations

import argparse
import json
import sys

from ..core.errors import AledgerError, guard
from ..org.flags import add_organization_argument, resolve_organization
from . import logic

__all__ = ["main", "build_parser"]


def _confirm(prompt: str, yes: bool) -> bool:
    if yes:
        return True
    if not sys.stdin.isatty():
        return False
    try:
        answer = input(f"{prompt} [y/N] ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        return False
    return answer in ("y", "yes")


def _require_yes(args, prompt: str) -> None:
    if not _confirm(prompt, args.yes):
        raise AledgerError(
            "usage",
            "cancelled (confirm on a TTY, or pass --yes when "
            "non-interactive)")


def _emit(args, result: dict, human: str) -> int:
    if getattr(args, "json", False):
        print(json.dumps(result, indent=2))
    else:
        print(human)
    return 0


def _entry_line(entry: dict) -> str:
    tags = "".join(f" [tag:{t}]" for t in entry["tags"])
    postings = entry["postings"]
    counter = next((p for p in postings
                    if not p["account"].startswith("assets:bank:")),
                   postings[-1] if postings else None)
    tail = (f"  {counter['account']}  {counter['amount']} "
            f"{counter['commodity'] or ''}".rstrip()
            if counter and counter["amount"] is not None
            else f"  ({len(postings)} postings)")
    return (f"{entry['index']:>4}  {entry['date']}  "
            f"{entry['description']}{tags}{tail}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="aledger entry",
        description="Manual transaction add/edit/delete/undo + tags")
    common = argparse.ArgumentParser(add_help=False)
    add_organization_argument(common)
    common.add_argument("--json", action="store_true",
                        help="machine-readable output")
    mutate = argparse.ArgumentParser(add_help=False, parents=[common])
    mutate.add_argument("--yes", action="store_true",
                        help="confirm the write (required non-TTY)")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("add", parents=[mutate], help="add a transaction")
    p.add_argument("--date", default=None,
                   help="YYYY-MM-DD, today or yesterday (default today)")
    p.add_argument("--description", required=True)
    p.add_argument("--account", required=True,
                   help="counter account, e.g. expenses:food:grocery")
    p.add_argument("--amount", required=True,
                   help="signed amount on --account, e.g. 12.50")
    p.add_argument("--from-account", default=logic.DEFAULT_FROM_ACCOUNT,
                   help="funding account (default %(default)s)")
    p.add_argument("--tag", action="append", default=[],
                   help="tag name; repeatable")

    p = sub.add_parser("list", parents=[common],
                       help="list recent entries with indexes")
    p.add_argument("--limit", type=int, default=20)

    p = sub.add_parser("edit", parents=[mutate], help="edit entry N")
    p.add_argument("index", type=int)
    p.add_argument("--description")
    p.add_argument("--account")
    p.add_argument("--amount")
    p.add_argument("--date")

    p = sub.add_parser("delete", parents=[mutate], help="delete entry N")
    p.add_argument("index", type=int)

    sub.add_parser("undo", parents=[mutate],
                   help="undo the last entry operation")

    for name in ("tag", "untag"):
        p = sub.add_parser(name, parents=[mutate],
                           help=f"{name} entry N")
        p.add_argument("index", type=int)
        p.add_argument("tag")
    return parser


def _run(args) -> int:
    organization = resolve_organization(args)
    cmd = args.command
    if cmd == "list":
        entries = logic.list_entries(organization, args.limit)
        if args.json:
            print(json.dumps({"organization": organization,
                              "entries": entries}, indent=2))
        elif not entries:
            print("(no entries)")
        else:
            for entry in entries:
                print(_entry_line(entry))
        return 0
    _require_yes(args, f"entry {cmd} on organization "
                       f"{organization!r}?")
    if cmd == "add":
        result = logic.add_transaction(
            organization, description=args.description,
            account=args.account, amount=args.amount, date=args.date,
            from_account=args.from_account, tags=args.tag)
        human = f"added {_entry_line(result['entry']).strip()}"
    elif cmd == "edit":
        result = logic.edit_transaction(
            organization, args.index, description=args.description,
            account=args.account, amount=args.amount, date=args.date)
        human = (f"edited {_entry_line(result['entry']).strip()}"
                 if result["changed"] else "no change")
    elif cmd == "delete":
        result = logic.delete_transaction(organization, args.index)
        human = f"deleted entry {args.index} (undo: aledger entry undo)"
    elif cmd == "undo":
        result = logic.undo_last(organization)
        human = f"undid {result['undone']} of entry {result['index']}"
    elif cmd in ("tag", "untag"):
        fn = logic.tag_transaction if cmd == "tag" \
            else logic.untag_transaction
        result = fn(organization, args.index, args.tag)
        human = (f"{cmd}ged {_entry_line(result['entry']).strip()}"
                 if result["changed"] else "no change")
    else:  # pragma: no cover - argparse restricts commands
        raise AledgerError("usage", f"unknown entry command {cmd!r}")
    return _emit(args, {"organization": organization, **result}, human)


@guard
def main(argv: list[str] | None = None) -> int:
    return _run(build_parser().parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
