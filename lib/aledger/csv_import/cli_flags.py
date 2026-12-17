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
           "annotate_ai_suggestions"]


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
