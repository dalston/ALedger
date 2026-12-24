"""pipeline.ofx_cli — `aledger ofx FILE` preview/import.
Duplicate conflicts follow --on-conflict skip|replace|add|ask
(default ask on write: text chooser; headless ask skips +
reports; preview never prompts). Writes need --write --yes,
back up touched journal files, atomic-write + re-parse via
services.import_apply.write_plan (replacements land in the
file owning the existing block, includes included)."""
from __future__ import annotations

import sys
from pathlib import Path

from ..cli_helpers import emit_result
from ..core.errors import AledgerError
from ..core.paths import journal_file, organization_root
from ..rules import parse_rules
from ..services.import_apply import load_journal_tree, write_plan
from .ofx import OfxError, parse_ofx_file
from .ofx_import import ofx_import_plan_full

__all__ = ["cmd_ofx"]


def cmd_ofx(args, organization, require_yes,
            require_writable) -> int:
    if not Path(args.file).is_file():
        raise AledgerError("not-found", f"no such file: {args.file}")
    try:
        ofx_txns = parse_ofx_file(args.file)
    except OfxError as exc:
        raise AledgerError("bad-input", str(exc),
                           hint="check the OFX/QFX statement") \
            from exc
    path = journal_file(organization)
    rules_path = organization_root(organization) / "rules" \
        / "prosperity.rules"
    rules = parse_rules(rules_path.read_text(encoding="utf-8")) \
        if rules_path.is_file() else parse_rules("")
    tree = load_journal_tree(path)
    on_conflict = getattr(args, "on_conflict", "ask")
    resolutions = None
    # First pass with ask = unresolved, to feed the chooser.
    full = ofx_import_plan_full(
        ofx_txns, tree.transactions, rules, args.bank_account,
        args.account, on_conflict="ask")
    conflicts = full["report"]["conflicts"]
    cancelled = headless = False
    if conflicts and on_conflict == "ask" and args.write:
        if sys.stdin.isatty() and sys.stdout.isatty() \
                and not getattr(args, "json", False):
            from ..services.import_chooser import choose_conflicts
            resolutions = choose_conflicts(conflicts)
            cancelled = resolutions is None
        else:
            headless = True
    if cancelled:
        report = {**full["report"], "cancelled": True,
                  "to_import": 0}
        return emit_result(
            args, report,
            ["import cancelled — nothing written"])
    effective = "skip" if headless else on_conflict
    if effective != "ask" or resolutions is not None:
        full = ofx_import_plan_full(
            ofx_txns, tree.transactions, rules, args.bank_account,
            args.account, resolutions=resolutions,
            on_conflict=effective)
    report = full["report"]
    if headless:
        report["headless_conflicts_skipped"] = \
            report["conflict_count"]
    lines = [f"{report['rows']} rows: {report['to_import']} to "
             f"import, {report['exact_duplicates']} exact "
             f"duplicates, {report['conflict_count']} "
             f"conflict(s) ({report['kept_existing']} kept, "
             f"{report['replaced']} replaced, "
             f"{report['modified']} modified, "
             f"{report['added_not_duplicate']} added), "
             f"{report['uncategorised']} uncategorised"]
    lines += [f"  {p['date']} {p['amount']:>12}  "
              f"{p['description']}  -> {p['account']}"
              + ("  (exact duplicate)" if p["duplicate"] else
                 "  (duplicate conflict)" if p["conflict"] else "")
              for p in report["preview"]]
    if headless:
        lines.append("headless --on-conflict ask: conflicts "
                     "skipped (kept existing); re-run "
                     "interactively or pass --on-conflict "
                     "replace|add")
    if not args.write:
        lines.append("(preview only; use --write --yes to import)")
        return emit_result(args, report, lines)
    require_yes(args)
    require_writable(args)
    if full["unresolved"]:
        raise AledgerError(
            "import-conflict-unresolved",
            f"{len(full['unresolved'])} duplicate conflict(s) "
            "need a choice; nothing written")
    applied = write_plan(tree, full["appends"],
                         full["replacements"]) \
        if full["appends"] or full["replacements"] else None
    backup = applied["backups"].get(str(path.resolve())) \
        if applied else None
    report.update({"written": str(path), "backup": backup,
                   "backups": applied["backups"] if applied
                   else {}})
    lines.append(f"imported {report['to_import']} into {path}"
                 + (f" (backup: {backup})" if backup else ""))
    return emit_result(args, report, lines)
