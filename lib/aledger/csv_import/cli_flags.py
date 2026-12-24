"""csv_import.cli_flags — import CLI flags, disjoint by design.

The import subparser lives in cli_dispatch.build_parser (shared)
and its handler in cli._cmd_import (shared), so this slice does
not edit either. Coordinator wiring (two lines):

  cli_dispatch.build_parser, after the existing imp.* arguments:
      from .csv_import.cli_flags import add_import_arguments
      add_import_arguments(imp)
  cli._cmd_import: pass mapping=mapping_from_args(args),
      date_format=args.date_format to import_csv(...); when
      args.ai_suggest and not args.write, annotate the preview
      with annotate_ai_suggestions(rows, suggester) and print
      suggestions as suggestions only — never apply them.

--ai-suggest is preview-only by construction here: it annotates
rows, it cannot change an account or write anything.
"""
from __future__ import annotations

from .generic import FIELDS, CsvImportError

__all__ = ["add_import_arguments", "mapping_from_args",
           "annotate_ai_suggestions", "run_import"]


def add_import_arguments(parser) -> None:
    """Generic mapping + AI-suggest preview flags for `import`."""
    parser.add_argument(
        "--map", action="append", default=[], metavar="FIELD=COLUMN",
        help="map a field to a CSV column, repeatable; fields: "
             + ", ".join(FIELDS)
             + " (default: auto-detect, then remembered mapping)")
    parser.add_argument(
        "--date-format", default=None, metavar="FMT",
        help="strftime date format, e.g. %%d/%%m/%%Y "
             "(default: auto-detect)")
    parser.add_argument(
        "--bank-account", default=None, metavar="ACCOUNT",
        help="bank account postings land on "
             "(default: assets:bank:checking)")
    parser.add_argument(
        "--on-conflict", choices=("skip", "replace", "add", "ask"),
        default="ask",
        help="duplicate conflicts (near match, differing fields): "
             "ask per conflict 1 existing / 2 replace / 3 modify "
             "/ 4 add (default; headless ask skips + reports), "
             "skip keeps existing, replace takes the new row, "
             "add imports as not-a-duplicate. Exact duplicates "
             "always auto-skip.")
    parser.add_argument(
        "--conflict-ui", choices=("text", "tui"), default="text",
        help="chooser for --on-conflict ask: text prompts or "
             "the curses TUI card chooser")
    parser.add_argument(
        "--ai-suggest", action="store_true",
        help="preview only: ask the local AI for an account "
             "suggestion per low-confidence row; suggestions are "
             "shown, never applied, and nothing is written")


def mapping_from_args(args) -> dict | None:
    """--map date=Posted --map amount=Value -> mapping dict."""
    pairs = getattr(args, "map", None) or []
    if not pairs:
        return None
    mapping: dict[str, str] = {}
    for pair in pairs:
        field, sep, column = str(pair).partition("=")
        field, column = field.strip(), column.strip()
        if field == "account":  # Account name for legacy field
            field = "category"
        if not sep or field not in FIELDS or not column:
            raise CsvImportError(
                "csv-bad-mapping",
                f"--map expects FIELD=COLUMN, fields: "
                f"{', '.join(FIELDS)}")
        mapping[field] = column
    return mapping


def annotate_ai_suggestions(rows: list[dict], suggester,
                            candidates: list[str] | None = None
                            ) -> list[dict]:
    """Add ai_suggestion to low-confidence preview rows.

    suggester(description, candidates) -> str | dict | None is
    injected by the caller (the AI slice owns the transport).
    A suggestion is data for display only: row accounts are
    never mutated here, and a failing suggester annotates
    nothing rather than breaking the preview.
    """
    for row in rows:
        if row.get("duplicate") or \
                row.get("confidence", 1.0) >= 0.8:
            continue
        try:
            result = suggester(row["description"],
                               candidates or [])
        except Exception:
            result = None
        if isinstance(result, dict):
            result = (result.get("suggestion")
                      or result.get("category")
                      or result.get("account"))
        if isinstance(result, str) and result.strip():
            row["ai_suggestion"] = result.strip()
    return rows


def annotate_preview_ai(organization, preview) -> None:
    """CLI --ai-suggest: annotate low-confidence rows, display only."""
    import sys
    from ..ai.suggest import (SuggestError, default_candidates,
                              suggest_each)
    rows = [r for r in preview if not r["duplicate"]
            and r.get("confidence", 1.0) < 0.8]
    if not rows:
        return
    try:
        cands = default_candidates(organization)
        sugg = suggest_each([r["description"] for r in rows], cands)
    except SuggestError as exc:
        print(f"ai-suggest: {exc.code}: {exc.message} "
              f"(hint: {exc.hint})", file=sys.stderr)
        return
    by_desc = {r["description"]: s.suggestion
               for r, s in zip(rows, sugg)}
    annotate_ai_suggestions(preview, lambda d, c: by_desc.get(d),
                            cands)


def run_import(args, organization, jpath, rules, learn,
               chooser=None) -> int:
    """`aledger import` body: preview/write + conflict summary.
    chooser (text/TUI) is selected by the CLI composition root;
    headless ask skips conflicts and reports them."""
    import sys
    from pathlib import Path

    from ..core.atomic import atomic_write
    from ..core.errors import AledgerError
    from ..core.logging import redact
    from ..core.paths import organization_root
    from . import import_csv
    try:
        result = import_csv(
            args.file, jpath, rules, write=args.write,
            learn_rules=learn, mapping=mapping_from_args(args),
            date_format=getattr(args, "date_format", None),
            bank_account=getattr(args, "bank_account", None)
            or "assets:bank:checking",
            on_conflict=getattr(args, "on_conflict", "ask"),
            chooser=chooser)
    except ValueError as exc:
        raise AledgerError(
            getattr(exc, "code", "bad-csv"),
            redact(str(exc))) from exc
    except FileNotFoundError as exc:
        raise AledgerError("no-csv", redact(str(exc))) from exc
    if getattr(args, "ai_suggest", False) and not args.write:
        annotate_preview_ai(organization, result["preview"])
    for row in result["preview"]:
        mark = (", exact duplicate" if row["duplicate"] else
                ", duplicate conflict" if row.get("conflict")
                else "")
        ai = (f" [AI suggestion: {row['ai_suggestion']}]"
              if row.get("ai_suggestion") else "")
        print(f"{row['date']} {row['description'][:40]:40} "
              f"{row['amount']} -> {row['account']} "
              f"({row['source']}{mark}){ai}")
    if result.get("cancelled"):
        print("import cancelled — nothing written or archived")
        return 0
    print(f"{result['rows']} rows: {result['imported']} imported, "
          f"{result['exact_duplicates']} exact duplicates skipped, "
          f"{result['conflict_count']} conflict(s) "
          f"({result['kept_existing']} kept existing, "
          f"{result['replaced']} replaced, "
          f"{result['modified']} modified, "
          f"{result['added_not_duplicate']} added as new), "
          f"{result['uncategorised']} uncategorised")
    if result.get("headless_conflicts_skipped"):
        print(f"headless --on-conflict ask: "
              f"{result['headless_conflicts_skipped']} conflict(s) "
              "skipped (kept existing); re-run interactively or "
              "pass --on-conflict replace|add to resolve",
              file=sys.stderr)
    if result.get("unresolved_conflicts") and not args.write:
        print(f"{result['unresolved_conflicts']} conflict(s) need "
              "a choice on --write (1 existing, 2 replace, "
              "3 modify, 4 add)")
    if args.write:
        if result["backup"]:
            print(f"backup: {result['backup']}")
        print(f"archived CSV to {result['archived_to']}")
    else:
        print("(preview only — nothing written; use --write to import)")
    if learn and result.get("learned_rules") \
            and "if " in result["learned_rules"]:
        out = organization_root(organization) / "rules" \
            / "learned.rules"
        atomic_write(out, result["learned_rules"])
        print(f"learned rules written to {out} "
              "(edit it by hand — it is plain text)")
    return 0
