"""initcmd — `aledger init` / `aledger status` (first-run setup).

Purpose: create the $ALEDGER_DATA organization layout, seed it from
  data-example/ (--example) or from commented templates (--empty),
  and report what is missing before first use.
Inputs: data_root (Path), organization id, flags example/empty/force.
Outputs: dict {ok, organization, root, journal, seeded, mode} or
  {ok: False, error, path}; status prints to stdout.
Invariants:
  - Never overwrites an existing journal without force=True.
  - Organization ids are slug-safe (aledger.core.paths).
  - Writes are atomic (aledger.core.atomic), mode 0600.
  - Seeded data is synthetic only (data-example/).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .core.atomic import atomic_write
from .core.config import load_config
from .core.errors import AledgerError, extract_verbose, guard, is_verbose, set_verbose
from .core.logging import redact
from .core.paths import (ORGANIZATION_DIRS, data_root, ensure_organization,
                         ensure_layout, organization_root, is_valid_organization_id,
                         journal_file)
from .journal import JournalError, parse_file

__all__ = ["init_organization", "init_household", "detect_missing",
           "missing_hint", "status", "main"]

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


def _default_organization() -> str:
    return str(load_config()["organizations"]["default"])


def init_organization(data_root, organization: str, example: bool = False,
                   empty: bool = False, force: bool = False) -> dict:
    """Create the organization layout; seed it (--example) or template it
    (--empty). Never overwrites an existing journal without force=True."""
    root = Path(data_root)
    if not is_valid_organization_id(organization):
        return {"ok": False, "error": f"invalid organization id: {organization!r}",
                "path": None}
    if example and empty:
        return {"ok": False, "error": "pick one of --example or --empty",
                "path": None}
    if not example and not empty:
        return {"ok": False, "error": "pick one of --example or --empty",
                "path": None}
    jpath = journal_file(organization, root)
    if jpath.is_file() and not force:
        return {"ok": False,
                "error": f"journal already exists: {jpath}",
                "path": str(jpath)}
    mode = "example" if example else "empty"
    ensure_layout(root)
    hroot = ensure_organization(organization, root)
    # An org created by init gets metadata too (unless it already has
    # one, e.g. created by `aledger org create`).
    from datetime import datetime, timezone
    from .org import metadata_path, save_metadata
    if not metadata_path(organization, root).is_file():
        save_metadata(organization, {
            "id": organization, "name": organization,
            "created_at": datetime.now(timezone.utc).isoformat(
                timespec="seconds"),
            "archived_at": None, "notes": ""}, root)
    seeded: list[str] = []
    if example:
        ex = _example_dir()
        if ex is None:
            return {"ok": False,
                    "error": "data-example/ not found next to the repo",
                    "path": None}
        seeds = [(ex / EXAMPLE_JOURNAL, hroot / "journal" / "main.journal"),
                 (ex / EXAMPLE_RULES, hroot / "rules" / EXAMPLE_RULES),
                 (ex / EXAMPLE_BUDGET, hroot / "journal" / EXAMPLE_BUDGET)]
        for src, dst in seeds:
            if not src.is_file():
                return {"ok": False,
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
    return {"ok": True, "organization": organization, "root": str(root),
            "journal": str(jpath), "seeded": seeded, "mode": mode}


# Deprecated alias (household -> organization rename).
init_household = init_organization


def detect_missing(data_root, organization: str) -> list[str]:
    """Missing pieces of an organization's layout (empty list = complete)."""
    root = Path(data_root)
    hroot = organization_root(organization, root)
    missing: list[str] = []
    if not journal_file(organization, root).is_file():
        missing.append(f"journal: {journal_file(organization, root)}")
    if not list((hroot / "rules").glob("*.rules")):
        missing.append(f"rules: no .rules file in {hroot / 'rules'}")
    budgets = [p for p in (hroot / "journal").glob("budget*.journal")
               if p.is_file()]
    if not budgets:
        missing.append(f"budget: no budget*.journal in {hroot / 'journal'}")
    for sub in ORGANIZATION_DIRS:
        if not (hroot / sub).is_dir():
            missing.append(f"directory: {hroot / sub}")
    return missing


def missing_hint(data_root, organization: str) -> str:
    """Exact command(s) that create the missing layout."""
    return (f"aledger init --example --organization {organization}\n"
            f"aledger quickstart FILE.csv --organization {organization}")


def status(data_root, organization: str | None = None) -> dict:
    """Print organizations, journal existence + txn count. Never silent
    about a missing journal: prints 'No journal found' + the fix.
    Archived orgs are listed separately, never as the active set; a
    legacy households/ layout is offered for migration, never moved."""
    from .org import (legacy_layout_exists, list_organizations)
    root = Path(data_root)
    organization = organization or _default_organization()
    all_orgs = list_organizations(root, include_archived=True)
    names = [m["id"] for m in all_orgs if not m.get("archived")]
    archived = [m["id"] for m in all_orgs if m.get("archived")]
    print(f"data_root: {root}")
    print(f"organizations: {', '.join(names) if names else '(none)'}")
    if archived:
        print(f"archived: {', '.join(archived)} "
              "(excluded from default lists and writes)")
    print(f"organization: {organization}")
    if legacy_layout_exists(root):
        print("legacy layout: $ALEDGER_DATA/households/ exists — "
              "run: aledger org migrate --yes")
    jpath = journal_file(organization, root)
    result: dict = {"organizations": names, "archived": archived,
                    "organization": organization,
                    "legacy_layout": legacy_layout_exists(root),
                    "journal": str(jpath), "journal_exists": jpath.is_file(),
                    "transactions": None,
                    "missing": detect_missing(root, organization)}
    from .services.journal_health import journal_health
    verdict = journal_health(organization, root)
    result["journal_ok"] = verdict["journal_ok"]
    result["journal_error"] = verdict["journal_error"]
    result["next_command"] = verdict["next_command"]
    if verdict["journal_ok"]:
        result["transactions"] = verdict["transactions"]
        print(f"journal: found, {verdict['transactions']} "
              f"transactions ({jpath})")
    else:
        err = verdict["journal_error"]
        result["error"] = err["message"]
        print(f"journal: DEGRADED [{err['error']}] {err['message']}")
        print(f"  hint: {err['hint']}")
        if verdict["next_command"]:
            print(f"  next: {verdict['next_command']}")
    if result["missing"]:
        print("missing:")
        for item in result["missing"]:
            print(f"  - {item}")
    return result


@guard
def main(argv: list[str] | None = None) -> int:
    """`aledger init [--organization H] (--example|--empty) [--force]`;
    `aledger status [--organization H]`."""
    from .org import add_organization_argument, resolve_organization
    p = argparse.ArgumentParser(prog="aledger")
    p.add_argument("--verbose", action="store_true",
                   help="show deprecation notes for --household")
    sub = p.add_subparsers(dest="cmd", required=True)
    ini = sub.add_parser("init")
    add_organization_argument(ini)
    ini.add_argument("--force", action="store_true")
    group = ini.add_mutually_exclusive_group(required=True)
    group.add_argument("--example", action="store_true")
    group.add_argument("--empty", action="store_true")
    sta = sub.add_parser("status")
    add_organization_argument(sta)
    if argv is None:
        argv = sys.argv[1:]
    _v, argv = extract_verbose(list(argv))
    if _v:
        set_verbose(True)
    args = p.parse_args(argv)
    if is_verbose():
        args.verbose = True
    root = data_root()
    if args.cmd == "init":
        organization = resolve_organization(args)
        from .org import is_archived
        if is_archived(organization, root):
            raise AledgerError(
                "archived",
                f"organization {organization!r} is archived")
        result = init_organization(root, organization, example=args.example,
                                empty=args.empty, force=args.force)
        if not result.get("ok"):
            raise AledgerError(
                result.get("code") or "bad-input",
                redact(str(result["error"]))
                + (f" (path: {result['path']})"
                   if result.get("path") else ""))
        print(f"organization {organization!r} ready ({result['mode']}): "
              f"{result['journal']}")
        for path in result["seeded"]:
            print(f"  seeded: {path}")
        from .services.demo import ensure_demo
        demo = ensure_demo(root)
        print("Demo organization: "
              + ("created (synthetic Dallas family-of-5 data)"
                 if demo["created"] else "present")
              + "; reset: aledger demo reset --yes")
        return 0
    status(root, resolve_organization(args))
    return 0


if __name__ == "__main__":
    sys.exit(main())
