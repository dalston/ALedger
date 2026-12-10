"""initcmd — `aledger init` / `aledger status` (first-run setup).

Purpose: create the $ALEDGER_DATA household layout, seed it from
  data-example/ (--example) or from commented templates (--empty),
  and report what is missing before first use.
Inputs: data_root (Path), household id, flags example/empty/force.
Outputs: dict {ok, household, root, journal, seeded, mode} or
  {ok: False, error, path}; status prints to stdout.
Invariants:
  - Never overwrites an existing journal without force=True.
  - Household ids are slug-safe (aledger.core.paths).
  - Writes are atomic (aledger.core.atomic), mode 0600.
  - Seeded data is synthetic only (data-example/).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .core.atomic import atomic_write
from .core.config import load_config
from .core.errors import AledgerError, guard, set_verbose, timed
from .core.logging import redact
from .core.paths import (HOUSEHOLD_DIRS, data_root, ensure_household,
                         ensure_layout, household_root, is_valid_household_id,
                         journal_file)
from .journal import JournalError, parse_file

__all__ = ["init_household", "detect_missing", "missing_hint",
           "status", "main"]

EXAMPLE_JOURNAL = "2026.journal"
EXAMPLE_RULES = "prosperity.rules"
EXAMPLE_BUDGET = "budget-2026.journal"

EMPTY_JOURNAL = """\
; ALedger journal -- created by `aledger init --empty`.
; Add transactions below, or import a bank CSV:
;   aledger quickstart FILE.csv
; hledger-compatible: every transaction must balance to zero.
"""

EMPTY_RULES = """\
# ALedger rules -- created by `aledger init --empty`.
# hledger CSV rules for Prosperity Bank exports.
# Uncomment an `if` / `account2` pair to map a merchant to an account.
fields date, description, check_number, amount, balance, order, category
date-format %m/%d/%Y
decimal-mark .
currency $
account1 assets:bank:checking
account2 expenses:uncategorized
# if WALMART|COSTCO|KROGER
#  account2 expenses:food:grocery
# if SHELL|CHEVRON
#  account2 expenses:auto:fuel
# if EXAMPLE CORP PAYROLL
#  account2 income:salary
"""

EMPTY_BUDGET = """\
; ALedger budget -- created by `aledger init --empty`.
; Monthly periodic budget. Example lines below; edit amounts, or
; comment a line out with `;` to drop it from the budget.
; Usage: hledger -f journal/main.journal -f journal/budget.journal bal --budget
~ monthly
    expenses:housing:mortgage              $2,000.00
    expenses:food:grocery                  $1,150.00
    expenses:utilities:electric            $180.00
    ; expenses:auto:fuel                   $200.00
    ; expenses:insurance:auto              $185.00
"""


def _example_dir() -> Path | None:
    """Repo data-example/ dir (walks up from this file). None if absent."""
    for parent in Path(__file__).resolve().parents:
        cand = parent / "data-example"
        if cand.is_dir():
            return cand
    return None


def _default_household() -> str:
    return str(load_config()["households"]["default"])


def init_household(data_root, household: str, example: bool = False,
                   empty: bool = False, force: bool = False) -> dict:
    """Create the household layout; seed it (--example) or template it
    (--empty). Never overwrites an existing journal without force=True."""
    root = Path(data_root)
    if not is_valid_household_id(household):
        return {"ok": False, "code": "bad-household",
                "error": f"invalid household id: {household!r}",
                "path": None}
    if example and empty:
        return {"ok": False, "code": "init-usage",
                "error": "pick one of --example or --empty",
                "path": None}
    if not example and not empty:
        return {"ok": False, "code": "init-usage",
                "error": "pick one of --example or --empty",
                "path": None}
    jpath = journal_file(household, root)
    if jpath.is_file() and not force:
        return {"ok": False, "code": "init-exists",
                "error": f"journal already exists: {jpath}",
                "path": str(jpath)}
    mode = "example" if example else "empty"
    ensure_layout(root)
    hroot = ensure_household(household, root)
    seeded: list[str] = []
    if example:
        ex = _example_dir()
        if ex is None:
            return {"ok": False, "code": "no-example-data",
                    "error": "data-example/ not found next to the repo",
                    "path": None}
        seeds = [(ex / EXAMPLE_JOURNAL, hroot / "journal" / "main.journal"),
                 (ex / EXAMPLE_RULES, hroot / "rules" / EXAMPLE_RULES),
                 (ex / EXAMPLE_BUDGET, hroot / "journal" / EXAMPLE_BUDGET)]
        for src, dst in seeds:
            if not src.is_file():
                return {"ok": False, "code": "seed-missing",
                        "error": f"seed file missing: {src}",
                        "path": str(src)}
            atomic_write(dst, src.read_text(encoding="utf-8"))
            seeded.append(str(dst))
        for csv in sorted(ex.glob("prosperity-*.csv")):
            dst = hroot / "import" / csv.name
            atomic_write(dst, csv.read_text(encoding="utf-8"))
            seeded.append(str(dst))
    else:
        for dst, text in [
                (hroot / "journal" / "main.journal", EMPTY_JOURNAL),
                (hroot / "rules" / EXAMPLE_RULES, EMPTY_RULES),
                (hroot / "journal" / "budget.journal", EMPTY_BUDGET)]:
            atomic_write(dst, text)
            seeded.append(str(dst))
    return {"ok": True, "household": household, "root": str(root),
            "journal": str(jpath), "seeded": seeded, "mode": mode}


def detect_missing(data_root, household: str) -> list[str]:
    """Missing pieces of a household's layout (empty list = complete)."""
    root = Path(data_root)
    hroot = household_root(household, root)
    missing: list[str] = []
    if not journal_file(household, root).is_file():
        missing.append(f"journal: {journal_file(household, root)}")
    if not list((hroot / "rules").glob("*.rules")):
        missing.append(f"rules: no .rules file in {hroot / 'rules'}")
    budgets = [p for p in (hroot / "journal").glob("budget*.journal")
               if p.is_file()]
    if not budgets:
        missing.append(f"budget: no budget*.journal in {hroot / 'journal'}")
    for sub in HOUSEHOLD_DIRS:
        if not (hroot / sub).is_dir():
            missing.append(f"directory: {hroot / sub}")
    return missing


def missing_hint(data_root, household: str) -> str:
    """Exact command(s) that create the missing layout."""
    return (f"aledger init --example --household {household}\n"
            f"aledger quickstart FILE.csv --household {household}")


def status(data_root, household: str | None = None) -> dict:
    """Print households, journal existence + txn count. Never silent
    about a missing journal: prints 'No journal found' + the fix."""
    root = Path(data_root)
    household = household or _default_household()
    base = root / "households"
    names = sorted(p.name for p in base.iterdir() if p.is_dir()) \
        if base.is_dir() else []
    print(f"data_root: {root}")
    print(f"households: {', '.join(names) if names else '(none)'}")
    print(f"household: {household}")
    jpath = journal_file(household, root)
    result: dict = {"households": names, "household": household,
                    "journal": str(jpath), "journal_exists": jpath.is_file(),
                    "transactions": None,
                    "missing": detect_missing(root, household)}
    if jpath.is_file():
        try:
            txns = parse_file(jpath)
            result["transactions"] = len(txns)
            print(f"journal: found, {len(txns)} transactions ({jpath})")
        except JournalError as exc:
            print(f"journal: found but UNREADABLE: {redact(str(exc))}")
            result["error"] = str(exc)
    else:
        print(f"No journal found at {jpath}")
        print("To create one, run one of:")
        print(missing_hint(root, household))
    if result["missing"]:
        print("missing:")
        for item in result["missing"]:
            print(f"  - {item}")
    return result


@guard
def main(argv: list[str] | None = None) -> int:
    """`aledger init [--household H] (--example|--empty) [--force]`;
    `aledger status [--household H]`."""
    p = argparse.ArgumentParser(prog="aledger")
    p.add_argument("-v", "--verbose", action="store_true",
                   help="verbose output (also ALEDGER_VERBOSE=1)")
    sub = p.add_subparsers(dest="cmd", required=True)
    ini = sub.add_parser("init")
    ini.add_argument("--household")
    ini.add_argument("--force", action="store_true")
    group = ini.add_mutually_exclusive_group(required=True)
    group.add_argument("--example", action="store_true")
    group.add_argument("--empty", action="store_true")
    sta = sub.add_parser("status")
    sta.add_argument("--household")
    args = p.parse_args(argv)
    if args.verbose:
        set_verbose(True)
    root = data_root()
    if args.cmd == "init":
        household = args.household or _default_household()
        with timed(f"init {household}"):
            result = init_household(root, household, example=args.example,
                                    empty=args.empty, force=args.force)
        if not result.get("ok"):
            raise AledgerError(
                result.get("code") or "bad-input",
                redact(str(result["error"]))
                + (f" (path: {result['path']})"
                   if result.get("path") else ""))
        print(f"household {household!r} ready ({result['mode']}): "
              f"{result['journal']}")
        for path in result["seeded"]:
            print(f"  seeded: {path}")
        return 0
    status(root, args.household)
    return 0


if __name__ == "__main__":
    sys.exit(main())
