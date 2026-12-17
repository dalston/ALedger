"""lint_cmd — `aledger lint`. Thin adapter over services.lint.

Purpose: lint the data tree (default) or named paths, for shell
  and vim-quickfix use. All checks live in services.lint; this
  module only resolves paths and formats output.
Usage: aledger lint [PATH...] [--fix] [--quickfix] [--json]
  [--root DIR]. --fix first auto-fixes journal date order
  (services.lint fix_tree/fix_text: stable sort by date,
  undated entries last, backup-first atomic write, info
  "reordered N transactions"; corrupt files untouched), then
  reports the post-fix lint. Zero amounts and out-of-order
  dates are never errors.
  PATH may be relative to the data root, a directory under it
  (linted as a subtree), or an existing file outside it (linted
  by content; locked basenames still refused). No PATH lints
  every lintable file under the root.
Output: default `file:line:col: severity: message (hint: ...)`
  lines on stdout plus a one-line summary on stderr; --quickfix
  is the exact services.lint.format_quickfix form for
  `vim -q <(aledger lint --quickfix)`; --json is a JSON list of
  diagnostic dicts. Exit 1 when any error-severity finding
  exists, else 0 (warnings/info do not fail the command).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .core.atomic import atomic_write, backup_file
from .core.errors import AledgerError, extract_verbose, set_verbose
from .core.paths import data_root
from .services import files, lint

__all__ = ["main"]


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="aledger lint",
        description="Lint journal/rules/config/CSV files under "
                    "$ALEDGER_DATA (or named paths).")
    p.add_argument("paths", nargs="*", metavar="PATH",
                   help="files/dirs to lint (default: whole "
                        "data tree)")
    p.add_argument("--fix", action="store_true",
                   help="auto-fix journal date order first "
                        "(backup kept), then report lint")
    p.add_argument("--quickfix", action="store_true",
                   help="vim quickfix format: "
                        "file:line:col: severity: message")
    p.add_argument("--json", action="store_true",
                   help="JSON list of diagnostics")
    p.add_argument("--root", default="",
                   help="data root (default $ALEDGER_DATA)")
    return p


def _read_outside(path: Path) -> str:
    """Existing file outside the data root, read by content.
    Editor confinement does not apply to a path the user named
    in their own shell; locked basenames + size cap still do."""
    if files.is_locked_relpath(path.name):
        raise AledgerError("locked-file",
                           "file is locked and cannot be linted")
    if path.stat().st_size > files.MAX_FILE_BYTES:
        raise AledgerError("file-too-large",
                           "file exceeds the editor size cap")
    try:
        return path.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        raise AledgerError("binary-file",
                           "file is not valid UTF-8 text") from None


def _lint_outside(path: Path, fix: bool = False) -> list[dict]:
    text = _read_outside(path)
    fixed = lint.fix_text(path.name, text) if fix else None
    if fixed and fixed["changed"]:
        backup_file(path)  # backup first, then atomic write
        atomic_write(path, fixed["text"],
                     mode=path.stat().st_mode & 0o777)
        text = fixed["text"]
    items = lint.lint_text(path.name, text)
    if fixed:
        items += fixed["diagnostics"]
    for item in items:
        item["file"] = str(path)
    return items


def _collect(root: Path, paths: list[str],
             fix: bool = False) -> list[dict]:
    if not paths:
        return lint.fix_tree(root)["lint"] if fix \
            else lint.lint_tree(root)
    items: list[dict] = []
    inside: list[str] = []
    for raw in paths:
        candidate = Path(raw).expanduser()
        absolute = candidate if candidate.is_absolute() \
            else (Path.cwd() / candidate)
        resolved = absolute.resolve()
        if resolved == root or root in resolved.parents:
            inside.append(resolved.relative_to(root).as_posix()
                          if resolved != root else ".")
        elif not candidate.is_absolute() and (root / raw).exists():
            inside.append(raw)
        elif resolved.is_file():
            items.extend(_lint_outside(resolved, fix))
        elif resolved.is_dir():
            for sub in sorted(resolved.rglob("*")):
                if sub.is_file() and \
                        files.is_lintable_relpath(sub.name):
                    items.extend(_lint_outside(sub, fix))
        else:
            raise AledgerError("not-found",
                               f"no such path: {raw}")
    if inside:
        items.extend(lint.fix_tree(root, inside)["lint"] if fix
                     else lint.lint_tree(root, inside))
    return items


def main(argv: list[str] | None = None) -> int:
    """Entry point for `aledger lint ...`. Returns an exit code."""
    if argv is None:
        argv = sys.argv[1:]
    verbose, argv = extract_verbose(list(argv))
    if verbose:
        set_verbose(True)
    args = _parser().parse_args(argv)
    root = Path(args.root).expanduser().resolve() if args.root \
        else data_root()
    if not root.is_dir() and not args.paths:
        raise AledgerError("not-found",
                           "data root does not exist; run "
                           "`aledger init --example` first")
    items = _collect(root, args.paths, args.fix)
    counts = lint.summarize(items)
    if args.json:
        print(json.dumps(items, indent=2))
    elif args.quickfix:
        sys.stdout.write(lint.format_quickfix(items))
    else:
        for d in items:
            hint = f" (hint: {d['hint']})" if d["hint"] else ""
            print(f"{d['file']}:{d['line']}:{d['col']}: "
                  f"{d['severity']}: {d['message']}{hint}")
        print(f"aledger lint: {counts['error']} error(s), "
              f"{counts['warning']} warning(s), "
              f"{counts['info']} info", file=sys.stderr)
    return 1 if counts["error"] else 0


if __name__ == "__main__":
    sys.exit(main())
