"""rules_cmd — `aledger rules ...` subcommand. Wiring only; the logic
lives in rules/ and journal/.

  aledger rules list
  aledger rules show [FILE]
  aledger rules generate --from-journal [--organization H] [--write]
  aledger rules edit [FILE]
  aledger rules suggest PATTERN [--organization H] [--allow-new]
                        [--candidate ACCT]... [--json]

Permission: generate --write is the ONLY way this module writes a
rules file, and only with the explicit --write flag. Without it,
generate prints the learned rules to stdout. suggest asks local
Ollama (only when run) for a category proposal for PATTERN and
prints it with a paste-ready rule snippet — it writes NOTHING;
saving the rule stays an explicit edit / classify accept+learn.
edit opens $EDITOR
(default vi); if EDITOR is unset and stdin is not a TTY, it prints
the path instead of opening an editor.
"""
from __future__ import annotations

import argparse
import os
import shlex
import subprocess
import sys
from pathlib import Path

from .core.atomic import atomic_write
from .core.errors import (AledgerError, extract_verbose, guard,
                          is_verbose, set_verbose)
from .core.logging import redact
from .core.paths import data_root, organization_root, journal_file
from .journal import parse_file
from .rules import rules_from_history

__all__ = ["main"]

LEARNED_RULES_NAME = "learned.rules"
DEFAULT_RULES_NAME = "prosperity.rules"


def _organization(args) -> str:
    from .org import resolve_organization
    return resolve_organization(args)


def _rules_files() -> list[Path]:
    base = data_root() / "organizations"
    if not base.is_dir():
        return []
    return sorted(base.glob("*/rules/*.rules"))


def _resolve_rules_file(name: str | None, organization: str) -> Path | None:
    """Resolve a rules file: explicit path, <organization>/<name>, or a
    bare name searched in the organization's (then every organization's)
    rules dir. No name -> the organization's default rules file."""
    if name:
        p = Path(name)
        if p.is_file():
            return p
        cand = data_root() / "organizations" / name
        if cand.is_file():
            return cand
        dirs = [organization_root(organization) / "rules"]
        dirs += [d for d in (data_root() / "organizations").glob("*/rules")
                 if d.is_dir() and d != dirs[0]]
        hits = [d / name for d in dirs if (d / name).is_file()]
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            print(f"ambiguous rules file {name!r}:", file=sys.stderr)
            for h in hits:
                print(f"  {h}", file=sys.stderr)
        return None
    default = organization_root(organization) / "rules" / DEFAULT_RULES_NAME
    return default if default.is_file() else None


def _print_available() -> None:
    files = _rules_files()
    if files:
        print("available rules files:", file=sys.stderr)
        for f in files:
            print(f"  {f.parent.parent.name}/{f.name}", file=sys.stderr)


def _cmd_list(args) -> int:
    files = _rules_files()
    if not files:
        print("(no rules files found)")
        return 0
    for f in files:
        print(f"{f.parent.parent.name}/{f.name}  {f}")
    return 0


def _cmd_show(args) -> int:
    path = _resolve_rules_file(args.file, _organization(args))
    if path is None:
        _print_available()
        raise AledgerError("no-rules",
                           f"no rules file found for {args.file!r}")
    print(path.read_text(encoding="utf-8"), end="")
    return 0


def _cmd_generate(args) -> int:
    organization = _organization(args)
    if args.write:
        from .org import require_writable
        try:
            require_writable(organization)
        except ValueError as exc:
            raise AledgerError("archived", redact(str(exc))) from exc
    path = journal_file(organization)
    if not path.is_file():
        raise AledgerError("no-journal", f"no journal at {path}")
    # Learns from main.journal only; included files are not followed.
    text = rules_from_history(parse_file(path), source=str(path))
    if not args.write:
        print(text, end="")
        return 0
    out = organization_root(organization) / "rules" / LEARNED_RULES_NAME
    out.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(out, text)
    print(f"wrote {out}")
    return 0


def _cmd_edit(args) -> int:
    path = _resolve_rules_file(args.file, _organization(args))
    if path is None:
        _print_available()
        raise AledgerError("no-rules",
                           f"no rules file found for {args.file!r}")
    editor = os.environ.get("EDITOR", "").strip()
    if not editor:
        if not sys.stdin.isatty():
            print("EDITOR is not set and stdin is not a TTY; "
                  f"rules file: {path}")
            return 0
        editor = "vi"
    try:
        return subprocess.run(shlex.split(editor) + [str(path)]).returncode
    except OSError as exc:
        raise AledgerError(
            "editor",
            f"cannot run editor {editor!r}: {redact(str(exc))} "
            f"(rules file: {path})") from exc


def _cmd_suggest(args) -> int:
    """`rules suggest PATTERN`: AI proposal + paste-ready snippet.
    Read-only: no rules file, journal, or learned map is touched.
    Only the pattern + candidate accounts reach the local model."""
    from .ai.suggest import SuggestError, run_suggest_cli
    pattern = " ".join(args.pattern).strip()
    try:
        return run_suggest_cli(
            pattern, organization=_organization(args),
            candidates=args.candidate or None,
            allow_new=args.allow_new, json_out=args.json,
            rule_pattern=pattern)
    except SuggestError as exc:
        code = {"ollama-model-missing": "ollama-model",
                "bad-input": "bad-input"}.get(exc.code, "ollama")
        raise AledgerError(code, exc.message, hint=exc.hint) from exc


def _build_parser() -> argparse.ArgumentParser:
    from .org import add_organization_argument
    p = argparse.ArgumentParser(prog="aledger rules")
    p.add_argument("--verbose", action="store_true",
                   help="show deprecation notes for --household")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="list rules files per organization")
    show = sub.add_parser("show", help="print a rules file")
    show.add_argument("file", nargs="?")
    add_organization_argument(show)
    gen = sub.add_parser(
        "generate", help="learn rules from journal history")
    gen.add_argument("--from-journal", action="store_true", required=True)
    add_organization_argument(gen)
    gen.add_argument("--write", action="store_true",
                     help="write learned.rules (default: print to stdout)")
    edit = sub.add_parser("edit", help="open a rules file in $EDITOR")
    edit.add_argument("file", nargs="?")
    add_organization_argument(edit)
    sug = sub.add_parser(
        "suggest", help="AI category proposal for a pattern "
                        "(local Ollama; proposal only, writes nothing)")
    sug.add_argument("pattern", nargs="+",
                     help="description pattern, e.g. ZEBRA MART")
    add_organization_argument(sug)
    sug.add_argument("--allow-new", action="store_true",
                     help="allow proposing a category that does not "
                          "exist yet (flagged as new)")
    sug.add_argument("--candidate", action="append", default=[],
                     metavar="ACCT",
                     help="candidate account (repeatable; default: "
                          "the organization's categories)")
    sug.add_argument("--json", action="store_true")
    return p


@guard
def main(argv: list[str] | None = None) -> int:
    """Entry point for `aledger rules ...`. Returns a process exit code."""
    if argv is None:
        argv = sys.argv[1:]
    _v, argv = extract_verbose(list(argv))
    if _v:
        set_verbose(True)
    args = _build_parser().parse_args(argv)
    if is_verbose():
        args.verbose = True
    dispatch = {"list": _cmd_list, "show": _cmd_show,
                "generate": _cmd_generate, "edit": _cmd_edit,
                "suggest": _cmd_suggest}
    return dispatch[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
