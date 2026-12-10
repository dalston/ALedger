"""quickstart — `aledger quickstart FILE.csv` (first import).

Purpose: take a first bank CSV from zero to a previewed import:
  create the organization layout if missing (only with --yes or a TTY
  y/N confirmation), then preview the import pipeline in dry-run.
Inputs: CSV path (Prosperity format), data_root, organization, flags.
Outputs: dict {ok, created, csv, rows, preview, ...}; prints preview
  rows + next steps. Writes nothing to the journal (preview only),
  except --learn-rules writes the learned rules file.
Invariants:
  - Never creates a layout silently in non-interactive mode without
    --yes; without a TTY and without --yes, creates nothing.
  - CSV parsing / import is delegated to aledger.csv_import (never
    re-implemented); rule learning to aledger.rules; budget
    generation to aledger.budget.
  - --learn-rules is explicit permission: only then is a rules file
    written (organizations/<id>/rules/learned.rules).
"""
from __future__ import annotations

import argparse
import re
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

from .budget import budget_from_actuals, recommend_period
from .core.atomic import atomic_write
from .core.money import Money
from .core.errors import AledgerError, extract_verbose, guard, is_verbose, set_verbose
from .core.logging import redact
from .core.paths import data_root, organization_root, journal_file
from .csv_import import import_csv
from .initcmd import init_organization, missing_hint
from .journal import Posting, Transaction
from .rules import parse_rules

__all__ = ["quickstart", "main"]


def _amount(text: str) -> Decimal:
    """Parse a Money string ('$-90.41', '90.41 USD') back to Decimal."""
    cleaned = re.sub(r"[^0-9.\-]", "", str(text))
    return Decimal(cleaned or "0")


def _transactions_from_preview(preview: list[dict]) -> list[Transaction]:
    """Balanced Transactions for the non-duplicate preview rows, so
    a starter budget can be generated without writing the journal."""
    txns: list[Transaction] = []
    for row in preview:
        if row.get("duplicate"):
            continue
        amount = _amount(row["amount"])
        txns.append(Transaction(
            date=date.fromisoformat(row["date"]),
            description=row["description"],
            postings=[Posting("assets:bank:checking", Money(amount)),
                      Posting(row["account"], Money(-amount))]))
    return txns


def _confirm_create(csv_path: Path) -> bool:
    """Ask on a TTY; False (no creation) when stdin is not a TTY."""
    if not sys.stdin.isatty():
        return False
    try:
        answer = input("No journal found. Create an empty organization "
                       "layout first? [y/N] ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        return False
    return answer in ("y", "yes")


def quickstart(csv_path, data_root, organization: str, yes: bool = False,
               learn_rules: bool = False) -> dict:
    """Preview-import a CSV, creating the layout first if missing."""
    from .org import is_archived
    root = Path(data_root)
    if is_archived(organization, root):
        return {"ok": False, "created": False, "csv": str(csv_path),
                "organization": organization, "rows": 0, "preview": [],
                "error": f"organization {organization!r} is archived; "
                         "restore it first: "
                         f"aledger org restore {organization}"}
    csv = Path(csv_path)
    result: dict = {"ok": False, "created": False, "csv": str(csv),
                    "organization": organization, "rows": 0, "preview": []}
    if not csv.is_file():
        result["error"] = f"CSV not found: {csv}"
        return result
    jpath = journal_file(organization, root)
    if not jpath.is_file():
        if not yes and not _confirm_create(csv):
            result["error"] = ("no journal found; nothing created "
                               "(non-interactive run needs --yes)")
            result["hint"] = missing_hint(root, organization)
            return result
        created = init_organization(root, organization, empty=True)
        if not created.get("ok"):
            result["error"] = created.get("error", "init failed")
            result["path"] = created.get("path")
            return result
        result["created"] = True
        print(f"created empty organization layout: {jpath}")
    rules_path = organization_root(organization, root) / "rules" / "prosperity.rules"
    rules = parse_rules(rules_path.read_text(encoding="utf-8")) \
        if rules_path.is_file() else parse_rules("")
    result_imp = import_csv(csv, jpath, rules, write=False,
                            learn_rules=learn_rules)
    preview = result_imp["preview"]
    for row in preview:
        print(f"{row['date']} {row['description'][:40]:40} "
              f"{row['amount']} -> {row['account']} "
              f"({row['source']}{', duplicate' if row['duplicate'] else ''})")
    print(f"{len(preview)} rows (preview only — nothing written to the journal)")
    print(f"  to import: {result_imp['imported']}, "
          f"duplicates skipped: {result_imp['skipped_duplicates']}, "
          f"uncategorised: {result_imp['uncategorised']}")
    result.update({"ok": True, "rows": len(preview), "preview": preview,
                   "journal": str(jpath),
                   "imported": result_imp["imported"],
                   "skipped_duplicates": result_imp["skipped_duplicates"],
                   "uncategorised": result_imp["uncategorised"]})
    if learn_rules and result_imp.get("learned_rules"):
        out = organization_root(organization, root) / "rules" / "learned.rules"
        atomic_write(out, result_imp["learned_rules"])
        result["learned_rules"] = result_imp["learned_rules"]
        result["learned_rules_path"] = str(out)
        print(f"learned rules written to {out} "
              f"(edit it by hand — it is plain text)")
    else:
        result["learned_rules"] = result_imp.get("learned_rules")
    # Starter budget from the imported range (in-memory only; the
    # journal is not written in preview mode).
    txns = _transactions_from_preview(preview)
    if txns:
        start = min(t.date for t in txns)
        end = max(t.date for t in txns)
        period, reason = recommend_period(start, end)
        text = budget_from_actuals(txns, start, end, period=period)
        result["budget"] = text
        print(f"starter budget ({period}, {start} to {end}): {reason}")
        print(text, end="")
        print("to save it, run:")
        print("  aledger budget init --from "
              f"{start} --to {end} --period {period} --write")
    else:
        result["budget"] = None
    print("next steps:")
    print("  - review rows above; fix any expenses:uncategorized")
    print("  - add rules to "
          f"{organization_root(organization, root) / 'rules' / 'prosperity.rules'}")
    print(f"  - re-run: aledger import {csv} --organization {organization} --write")
    return result


@guard
def main(argv: list[str] | None = None) -> int:
    """`aledger quickstart FILE.csv [--organization H] [--yes]
    [--learn-rules]`."""
    from .org import add_organization_argument, resolve_organization
    p = argparse.ArgumentParser(prog="aledger")
    p.add_argument("--verbose", action="store_true",
                   help="show deprecation notes for --household")
    sub = p.add_subparsers(dest="cmd", required=True)
    qs = sub.add_parser("quickstart")
    qs.add_argument("file")
    add_organization_argument(qs)
    qs.add_argument("--yes", action="store_true",
                    help="create the organization layout without asking")
    qs.add_argument("--learn-rules", action="store_true",
                    help="learn rules from this import (needs permission)")
    if argv is None:
        argv = sys.argv[1:]
    _v, argv = extract_verbose(list(argv))
    if _v:
        set_verbose(True)
    args = p.parse_args(argv)
    if is_verbose():
        args.verbose = True
    organization = resolve_organization(args)
    result = quickstart(args.file, data_root(), organization,
                        yes=args.yes, learn_rules=args.learn_rules)
    if not result.get("ok"):
        raise AledgerError(
            result.get("code") or "bad-input",
            redact(str(result["error"]))
            + (f" (hint: {result['hint']})" if result.get("hint") else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
