"""demo_cmd — `aledger demo reset --yes` / `aledger demo`.

Demo organization is always provided (auto-provisioned on
init/web startup). Reset trashes prior Demo state and
recreates the synthetic Dallas family-of-5 dataset; only the
Demo org is affected. Confirmation: --yes, or interactive
prompt naming exactly what happens.
"""
from __future__ import annotations

import argparse
import sys

from .core.errors import guard

__all__ = ["main"]


@guard
def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="aledger demo",
        description="Demo organization (synthetic Dallas "
                    "family-of-5 dataset, always provided).")
    sub = parser.add_subparsers(dest="cmd")
    reset = sub.add_parser(
        "reset", help="reset Demo data to the example dataset "
                      "(prior Demo state moves to trash/)")
    reset.add_argument("--yes", action="store_true",
                       help="confirm reset without prompting")
    args = parser.parse_args(argv)
    from .services.demo import ensure_demo, reset_demo
    if args.cmd != "reset":
        result = ensure_demo()
        print(f"Demo organization: "
              f"{'created' if result['created'] else 'present'} "
              f"(id demo). Reset: aledger demo reset --yes")
        return 0
    if not args.yes:
        if not sys.stdin.isatty():
            print("aledger: demo: reset needs confirmation; "
                  "run: aledger demo reset --yes",
                  file=sys.stderr)
            return 2
        answer = input(
            "Reset the Demo organization to the synthetic "
            "example dataset? Prior Demo state moves to "
            "trash/organizations/; real organizations are "
            "untouched. [y/N] ")
        if answer.strip().lower() not in ("y", "yes"):
            print("Demo reset cancelled; nothing changed.")
            return 0
    result = reset_demo()
    print(f"Demo organization reset: {result['transactions']} "
          f"transactions, {len(result['files'])} files "
          f"(journal, budget, rules, import CSVs).")
    if result["trashed_to"]:
        print(f"Prior Demo state: {result['trashed_to']}")
    return 0
