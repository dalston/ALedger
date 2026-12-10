"""Command-line surface for entry templates.

Subcommands::

    hl templates list
    hl templates show <name>
    hl templates delete <name>
    hl templates apply <name> [--commit] [--date YYYY-MM-DD]
                              [--day-of-month auto|N]
                              [--journal-root PATH]

``apply`` without ``--commit`` prints a journal preview to stdout.
``apply --commit`` is cron-friendly: silent on stdout for success,
non-zero exit with a single-line stderr message on validation failure.

Stdlib only.
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import date as _date, datetime
from typing import Optional

from hl import hl_templates
from hl.hl_entry import _format_transaction, commit_draft, validate_draft
from hl.hl_templates import TemplateError

__all__ = ["main"]


def _resolve_journal_root(explicit: Optional[str]) -> str:
    if explicit:
        return explicit
    env = os.environ.get("LEDGER_FILE")
    if env:
        return env
    here = os.path.dirname(os.path.abspath(__file__))
    candidate = os.path.normpath(os.path.join(here, "..", ".."))
    main_j = os.path.join(candidate, "main.journal")
    if os.path.isfile(main_j):
        return main_j
    return os.path.join(os.getcwd(), "main.journal")


def _parse_date(s: str) -> _date:
    return datetime.strptime(s, "%Y-%m-%d").date()


def _parse_day_of_month(s: str) -> Optional[int]:
    if s == "auto":
        return None  # use template's default
    try:
        n = int(s)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"--day-of-month must be 'auto' or 1..31, got {s!r}"
        ) from exc
    if not 1 <= n <= 31:
        raise argparse.ArgumentTypeError(
            f"--day-of-month out of range: {n}"
        )
    return n


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="hl templates",
        description="Manage entry templates.",
    )
    sub = p.add_subparsers(dest="action")

    sub.add_parser("list", help="List template names (one per line).")

    p_show = sub.add_parser("show", help="Print one template as YAML.")
    p_show.add_argument("name")

    p_del = sub.add_parser("delete", help="Delete a template by name.")
    p_del.add_argument("name")

    p_app = sub.add_parser(
        "apply",
        help="Render or commit a template as a journal entry.",
    )
    p_app.add_argument("name")
    p_app.add_argument(
        "--commit",
        action="store_true",
        help="Append the entry to the journal (cron-friendly: silent "
             "on success, non-zero with stderr on validation failure).",
    )
    p_app.add_argument(
        "--date",
        type=_parse_date,
        default=None,
        help="Override entry date (YYYY-MM-DD).",
    )
    p_app.add_argument(
        "--day-of-month",
        dest="day_of_month",
        type=str,
        default=None,
        help="'auto' (use template default) or 1..31.",
    )
    p_app.add_argument(
        "--journal-root",
        dest="journal_root",
        default=None,
        help="Path to main.journal (defaults to $LEDGER_FILE then "
             "project main.journal).",
    )
    p_app.add_argument(
        "--templates-path",
        dest="templates_path",
        default=None,
        help="Path to templates.yaml (defaults to "
             "$HL_TEMPLATES_PATH then etc/templates.yaml).",
    )
    return p


def _cmd_list(args: argparse.Namespace) -> int:
    try:
        names = hl_templates.list_names()
    except TemplateError as exc:
        print(f"hl templates: {exc}", file=sys.stderr)
        return 1
    for n in names:
        print(n)
    return 0


def _cmd_show(args: argparse.Namespace) -> int:
    try:
        templates = hl_templates.load()
    except TemplateError as exc:
        print(f"hl templates: {exc}", file=sys.stderr)
        return 1
    tpl = templates.get(args.name)
    if tpl is None:
        print(f"hl templates: no template named {args.name!r}",
              file=sys.stderr)
        return 1
    try:
        import yaml
    except ImportError:  # pragma: no cover
        print(f"name: {tpl.name}")
        print(f"description: {tpl.description}")
        print(f"amount: {tpl.amount}")
        print(f"expense_account: {tpl.expense_account}")
        print(f"asset_account: {tpl.asset_account}")
        print(f"note: {tpl.note}")
        print(f"tags: {tpl.tags}")
        print(f"default_day_of_month: {tpl.default_day_of_month}")
        return 0
    payload = {tpl.name: hl_templates._template_to_dict(tpl)}
    print(yaml.dump(
        payload,
        default_flow_style=False,
        sort_keys=False,
        allow_unicode=True,
    ).rstrip())
    return 0


def _cmd_delete(args: argparse.Namespace) -> int:
    try:
        ok = hl_templates.delete(args.name)
    except TemplateError as exc:
        print(f"hl templates: {exc}", file=sys.stderr)
        return 1
    if not ok:
        print(f"hl templates: no template named {args.name!r}",
              file=sys.stderr)
        return 1
    print(f"Deleted template {args.name!r}")
    return 0


def _cmd_apply(args: argparse.Namespace) -> int:
    path = args.templates_path
    dom = None
    if args.day_of_month is not None:
        try:
            dom = _parse_day_of_month(args.day_of_month)
        except argparse.ArgumentTypeError as exc:
            print(f"hl templates: {exc}", file=sys.stderr)
            return 2

    try:
        draft = hl_templates.apply(
            args.name,
            target_date=args.date,
            day_of_month=dom,
            path=path,
        )
    except TemplateError as exc:
        print(f"hl templates: {exc}", file=sys.stderr)
        return 1

    errors = validate_draft(draft)
    if errors:
        msg = "; ".join(f"{f}: {m}" for f, m in errors)
        print(f"hl templates: invalid template {args.name!r}: {msg}",
              file=sys.stderr)
        return 1

    if not args.commit:
        sys.stdout.write(_format_transaction(draft))
        return 0

    journal_root = _resolve_journal_root(args.journal_root)
    if not os.path.isfile(journal_root):
        print(
            f"hl templates: journal root not found: {journal_root}",
            file=sys.stderr,
        )
        return 1
    try:
        commit_draft(draft, journal_root)
    except (ValueError, OSError) as exc:
        print(f"hl templates: commit failed: {exc}", file=sys.stderr)
        return 1
    return 0


# ── Entry point ─────────────────────────────────────────────────────────


_HANDLERS = {
    "list": _cmd_list,
    "show": _cmd_show,
    "delete": _cmd_delete,
    "apply": _cmd_apply,
}


def main(argv: Optional[list] = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if not args.action:
        parser.print_help()
        return 0
    handler = _HANDLERS.get(args.action)
    if handler is None:  # pragma: no cover
        parser.print_help()
        return 2
    return handler(args)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
