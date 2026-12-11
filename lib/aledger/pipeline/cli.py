"""pipeline.cli — `aledger pipeline ...`: reconcile/dedupe/overlap/
merge/preprocess/latest/journal-diff/rules-diff/ofx. Read-only by
default; --json and --organization on all. Writes need --write/
--out AND --yes. Coordinator wires main(argv) -> int into dispatch.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from ..core.atomic import atomic_write
from ..core.errors import AledgerError, extract_verbose, guard, set_verbose
from ..core.paths import (is_valid_organization_id, journal_file,
                          organization_root)
from ..csv_import import DEFAULT_BANK_ACCOUNT
from ..rules import parse_rules
from .compare import (dedupe_report, entries_from_transactions,
                      journal_diff_report, overlap_report,
                      section_lines, summary_line)
from .ofx import OfxError, parse_ofx_file
from .ops import (append_transactions, backup_file,
                  dedupe_transactions, has_directives, latest_report,
                  load_journal, load_statement, merge_journals,
                  ofx_import_plan, preprocess_csv, reconcile_report,
                  rewrite_journal, rules_diff_report)

__all__ = ["main"]


def _organization(args) -> str:
    from ..org import resolve_organization
    org = resolve_organization(args)
    if not is_valid_organization_id(org):
        raise AledgerError("bad-organization", f"bad org id {org!r}")
    return org


def _require_yes(args) -> None:
    if not args.yes:
        raise AledgerError("usage", "write requested without --yes",
                           hint="preview first, then --write --yes")


def _require_writable_org(args) -> None:
    from ..org import require_writable
    try:
        require_writable(_organization(args))
    except ValueError as exc:
        raise AledgerError("archived", str(exc)) from exc


def _emit(args, report: dict, lines: list[str]) -> int:
    print(json.dumps(report, indent=2) if args.json
          else "\n".join(lines))
    return 0


def _report(args, report, summary, sections=()) -> int:
    lines = [summary] + [line for title, entries in sections
                         for line in section_lines(title, entries)]
    return _emit(args, report, lines)


def _wrote(report, target, backup, verb) -> str:
    report.update({"written": str(target),
                   "backup": str(backup) if backup else None})
    return f"{verb} {target}" + (f" (backup: {backup})" if backup else "")


def _cmd_reconcile(args) -> int:
    journal = load_journal(journal_file(_organization(args)))
    r = reconcile_report(journal, load_statement(args.file),
                         args.bank_account)
    if journal and not r["journal_count"]:
        raise AledgerError("bad-input",
                           f"no postings to {args.bank_account}",
                           hint="pass --bank-account for the journal")
    return _report(args, r, summary_line(r, "matched missing extra"),
                   [("missing", r["missing"]), ("extra", r["extra"])])


def _cmd_overlap(args) -> int:
    journal = load_journal(journal_file(_organization(args)))
    if Path(args.file).suffix == ".journal":
        mine = entries_from_transactions(journal)
        other = entries_from_transactions(load_journal(args.file))
    else:
        mine = entries_from_transactions(journal, args.bank_account)
        other = load_statement(args.file)
    r = overlap_report(mine, other)
    w = r["overlap_range"]
    summary = summary_line(
        r, "journal=a_count other=b_count common "
           "only_journal=only_a_count only_other=only_b_count")
    summary += "\noverlap window: " + (
        f"{w['from']}..{w['to']}" if w else "none")
    return _report(args, r, summary, [("only in other", r["only_b"])])


def _cmd_journal_diff(args) -> int:
    r = journal_diff_report(
        load_journal(journal_file(_organization(args))),
        load_journal(args.file))
    return _report(args, r, summary_line(r, "common added removed"),
                   [("added", r["added"]), ("removed", r["removed"])])


def _cmd_latest(args) -> int:
    path = args.file or journal_file(_organization(args))
    r = latest_report(load_journal(path))
    return _emit(args, r, [f"latest: {r['latest'] or '(empty journal)'} "
                           f"({r['transactions']} transactions)"])


def _cmd_rules_diff(args) -> int:
    parsed = []
    for name in (args.file_a, args.file_b):
        if not Path(name).is_file():
            raise AledgerError("not-found", f"no such file: {name}")
        try:
            parsed.append(parse_rules(Path(name).read_text("utf-8")))
        except ValueError as exc:
            raise AledgerError("bad-rules", str(exc)) from exc
    r = rules_diff_report(parsed[0], parsed[1])
    lines = [summary_line(r, "added removed changed")]
    lines += [f"  + {x['pattern']} -> {x['account']}" for x in r["added"]]
    lines += [f"  - {x['pattern']} -> {x['account']}" for x in r["removed"]]
    lines += [f"  ~ {x['pattern']}: {x['from']} -> {x['to']}"
              for x in r["changed"]]
    if r["default_change"]:
        d = r["default_change"]
        lines.append(f"  default: {d['from']} -> {d['to']}")
    return _emit(args, r, lines)


def _cmd_dedupe(args) -> int:
    path = Path(args.file) if args.file \
        else journal_file(_organization(args))
    txns = load_journal(path)
    r = dedupe_report(txns)
    summary = (f"{r['total']} transactions, "
               f"{r['duplicate_count']} duplicates, {r['kept']} kept")
    sections = [("duplicates", r["duplicates"])]
    if not (args.write or args.out):
        return _report(args, r, summary + "\n(preview only; "
                       "use --write --yes to dedupe)", sections)
    _require_yes(args)
    kept, _dups = dedupe_transactions(txns)
    if not args.out:
        if not args.file:
            _require_writable_org(args)
        if has_directives(path.read_text(encoding="utf-8")):
            raise AledgerError(
                "bad-input", "directives/includes would be dropped",
                hint="write the deduped journal with --out FILE --yes")
    target = Path(args.out) if args.out else path
    backup = rewrite_journal(target, kept)
    done = _wrote(r, target, backup, f"wrote {len(kept)} to")
    return _report(args, r, summary + "\n" + done, sections)


def _cmd_merge(args) -> int:
    path = journal_file(_organization(args))
    mine = load_journal(path, required=False)
    other = load_journal(args.file)
    merged, added, skipped = merge_journals(mine, other)
    r = {"journal_count": len(mine), "other_count": len(other),
         "merged_count": len(merged), "added_count": len(added),
         "skipped_duplicates": skipped}
    summary = summary_line(
        r, "journal=journal_count other=other_count to_add=added_count "
           "merged=merged_count duplicates_skipped=skipped_duplicates")
    if not (args.write or args.out):
        return _report(args, r, summary + "\n(preview only; "
                       "use --write --yes to merge)")
    _require_yes(args)
    if args.out:  # full merged journal, deduped + date-sorted
        backup = rewrite_journal(Path(args.out), merged)
        done = _wrote(r, args.out, backup, "wrote merged journal to")
    else:  # append new only, preserving existing journal text
        _require_writable_org(args)
        backup = append_transactions(path, added) if added else None
        done = _wrote(r, path, backup, f"appended {len(added)} to")
    return _emit(args, r, [summary, done])


def _cmd_preprocess(args) -> int:
    path = Path(args.file)
    if not path.is_file():
        raise AledgerError("not-found", f"no such file: {args.file}")
    try:
        new_text, r = preprocess_csv(path.read_text("utf-8-sig"))
    except ValueError as exc:
        raise AledgerError("bad-csv", str(exc)) from exc
    lines = [f"{r['rows']} rows, {r['changed_count']} normalised"]
    lines += [f"  {c['before']}  ->  {c['after']}" for c in r["changed"]]
    if not (args.write or args.out):
        lines.append("(preview only; use --write --yes to rewrite)")
        return _emit(args, r, lines)
    _require_yes(args)
    target = Path(args.out) if args.out else path
    backup = backup_file(target)
    atomic_write(target, new_text)
    preprocess_csv(target.read_text(encoding="utf-8"))  # re-parse
    lines.append(_wrote(r, target, backup, "wrote"))
    return _emit(args, r, lines)


def _cmd_ofx(args) -> int:
    if not Path(args.file).is_file():
        raise AledgerError("not-found", f"no such file: {args.file}")
    try:
        ofx_txns = parse_ofx_file(args.file)
    except OfxError as exc:
        raise AledgerError("bad-input", str(exc),
                           hint="check the OFX/QFX statement") from exc
    org = _organization(args)
    path = journal_file(org)
    rules_path = organization_root(org) / "rules" / "prosperity.rules"
    rules = parse_rules(rules_path.read_text(encoding="utf-8")) \
        if rules_path.is_file() else parse_rules("")
    new_txns, r = ofx_import_plan(
        ofx_txns, load_journal(path, required=False), rules,
        args.bank_account, args.account)
    lines = [f"{r['rows']} rows: {r['to_import']} to import, "
             f"{r['skipped_duplicates']} duplicates, "
             f"{r['uncategorised']} uncategorised"]
    lines += [f"  {p['date']} {p['amount']:>12}  {p['description']}  "
              f"-> {p['account']}"
              + ("  (duplicate)" if p["duplicate"] else "")
              for p in r["preview"]]
    if not args.write:
        lines.append("(preview only; use --write --yes to import)")
        return _emit(args, r, lines)
    _require_yes(args)
    _require_writable_org(args)
    backup = append_transactions(path, new_txns) if new_txns else None
    lines.append(_wrote(r, path, backup,
                        f"imported {len(new_txns)} into"))
    return _emit(args, r, lines)


def _build_parser() -> argparse.ArgumentParser:
    from ..org import add_organization_argument
    p = argparse.ArgumentParser(prog="aledger pipeline")
    p.add_argument("--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)
    # name, help, file arg, flags (w=write, o=--out, b=--bank-account)
    specs = [
        ("reconcile", "journal vs statement", "file", "b"),
        ("dedupe", "find/remove duplicates", "?", "wo"),
        ("overlap", "journal vs file overlap", "file", "b"),
        ("merge", "merge another journal in", "file", "wo"),
        ("preprocess", "normalise CSV descriptions", "file", "wo"),
        ("latest", "latest transaction date", "?", ""),
        ("journal-diff", "diff against another journal", "file", ""),
        ("ofx", "preview/import OFX/QFX statement", "file", "wb"),
    ]
    for name, help_text, file_arg, flags in specs:
        cmd = sub.add_parser(name, help=help_text)
        cmd.add_argument("file", nargs="?" if file_arg == "?" else None)
        add_organization_argument(cmd)
        cmd.add_argument("--json", action="store_true")
        if "b" in flags:
            cmd.add_argument("--bank-account", default=DEFAULT_BANK_ACCOUNT)
        if "w" in flags:
            cmd.add_argument("--write", action="store_true",
                             help="write (requires --yes)")
            cmd.add_argument("--yes", action="store_true")
        if "o" in flags:
            cmd.add_argument("--out", help="write result to this file")
        if name == "ofx":
            cmd.add_argument("--account", help="counter-account for all "
                             "rows (default: categorise via rules)")
    rules = sub.add_parser("rules-diff", help="compare two rules files")
    rules.add_argument("file_a"); rules.add_argument("file_b")
    add_organization_argument(rules)
    rules.add_argument("--json", action="store_true")
    return p


@guard
def main(argv: list[str] | None = None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    verbose, argv = extract_verbose(list(argv))
    if verbose:
        set_verbose(True)
    args = _build_parser().parse_args(argv)
    handler = globals()["_cmd_" + args.cmd.replace("-", "_")]
    return handler(args)


if __name__ == "__main__":
    sys.exit(main())
