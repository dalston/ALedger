"""rules_cmd — `aledger rules ...` subcommand. Wiring only; the logic
lives in rules/ and journal/.

  aledger rules list
  aledger rules show [FILE]
  aledger rules generate --from-journal [--household H] [--write]
  aledger rules edit [FILE]

Permission: generate --write is the ONLY way this module writes a
rules file, and only with the explicit --write flag. Without it,
generate prints the learned rules to stdout. edit opens $EDITOR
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
from .core.config import load_config
from .core.errors import AledgerError, guard, set_verbose, timed
from .core.logging import redact
from .core.paths import data_root, household_root, journal_file
from .journal import parse_file
from .rules import rules_from_history

__all__ = ["main"]

LEARNED_RULES_NAME = "learned.rules"
DEFAULT_RULES_NAME = "prosperity.rules"


def _household(args) -> str:
    return args.household or load_config()["households"]["default"]


def _rules_files() -> list[Path]:
    base = data_root() / "households"
    if not base.is_dir():
        return []
    return sorted(base.glob("*/rules/*.rules"))


def _resolve_rules_file(name: str | None, household: str) -> Path | None:
    """Resolve a rules file: explicit path, <household>/<name>, or a
    bare name searched in the household's (then every household's)
    rules dir. No name -> the household's default rules file."""
    if name:
        p = Path(name)
        if p.is_file():
            return p
        cand = data_root() / "households" / name
        if cand.is_file():
            return cand
        dirs = [household_root(household) / "rules"]
        dirs += [d for d in (data_root() / "households").glob("*/rules")
                 if d.is_dir() and d != dirs[0]]
        hits = [d / name for d in dirs if (d / name).is_file()]
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            raise AledgerError(
                "ambiguous-rules",
                f"ambiguous rules file {name!r}: "
                + ", ".join(str(h) for h in hits))
        return None
    default = household_root(household) / "rules" / DEFAULT_RULES_NAME
    return default if default.is_file() else None


def _cmd_list(args) -> int:
    files = _rules_files()
    if not files:
        print("(no rules files found)")
        return 0
    for f in files:
        print(f"{f.parent.parent.name}/{f.name}  {f}")
    return 0


def _cmd_show(args) -> int:
    path = _resolve_rules_file(args.file, _household(args))
    if path is None:
        raise AledgerError(
            "no-rules",
            f"no rules file found for {args.file!r}" if args.file
            else "no rules file found for this household")
    print(path.read_text(encoding="utf-8"), end="")
    return 0


def _cmd_generate(args) -> int:
    household = _household(args)
    path = journal_file(household)
    if not path.is_file():
        raise AledgerError("no-journal", f"no journal at {path}")
    # Learns from main.journal only; included files are not followed.
    text = rules_from_history(parse_file(path), source=str(path))
    if not args.write:
        print(text, end="")
        return 0
    out = household_root(household) / "rules" / LEARNED_RULES_NAME
    out.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(out, text)
    print(f"wrote {out}")
    return 0


def _cmd_edit(args) -> int:
    path = _resolve_rules_file(args.file, _household(args))
    if path is None:
        raise AledgerError(
            "no-rules",
            f"no rules file found for {args.file!r}" if args.file
            else "no rules file found for this household")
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
        raise AledgerError("editor",
                           f"cannot run editor {editor!r}: "
                           f"{redact(str(exc))} (rules file: {path})"
                           ) from exc


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="aledger rules")
    p.add_argument("-v", "--verbose", action="store_true",
                   help="verbose output (also ALEDGER_VERBOSE=1)")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="list rules files per household")
    show = sub.add_parser("show", help="print a rules file")
    show.add_argument("file", nargs="?")
    show.add_argument("--household")
    gen = sub.add_parser(
        "generate", help="learn rules from journal history")
    gen.add_argument("--from-journal", action="store_true", required=True)
    gen.add_argument("--household")
    gen.add_argument("--write", action="store_true",
                     help="write learned.rules (default: print to stdout)")
    edit = sub.add_parser("edit", help="open a rules file in $EDITOR")
    edit.add_argument("file", nargs="?")
    edit.add_argument("--household")
    return p


@guard
def main(argv: list[str] | None = None) -> int:
    """Entry point for `aledger rules ...`. Returns a process exit code."""
    args = _build_parser().parse_args(argv)
    if args.verbose:
        set_verbose(True)
    dispatch = {"list": _cmd_list, "show": _cmd_show,
                "generate": _cmd_generate, "edit": _cmd_edit}
    with timed(f"rules {args.cmd}"):
        return dispatch[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
