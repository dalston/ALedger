"""edit_cmd — `aledger edit`: Journal Editing IDE in nvim/vim.

Thin adapter: linting is services.lint (slice A contract:
lint_tree(root), format_quickfix(items)); file/secret policy mirrors
services.files. This module only finds the editor, generates the
session vimscript (cache dir, never the data dir), and launches.

  aledger edit [FILE] [--organization H] [--ignore-errors]
               [--no-ignore-errors] [--print-vimscript] [--lint-only]

Editor: nvim > vim. $EDITOR is honoured only when it names nvim or
vim (marks/registers/windows/vimdiff are the point); any other
$EDITOR is ignored with a one-line note. Neither installed -> coded
`editor` error with install hint.

--ignore-errors: session-scoped degraded mode. Writes a visible
flag file in the cache dir (edit-ignore-errors.json; web/CLI may
honour it), opens without auto-jump to the first error, quickfix
still populated, statusline/title marked. Removed when the editor
exits; `--no-ignore-errors` revokes a stale flag without opening.
Lint is never suppressed: --lint-only still reports and exits 1.
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

from .core.errors import AledgerError, guard
from .core.paths import data_root, organization_root
from .edit_session import build_vimscript

__all__ = ["main", "find_editor", "build_vimscript", "is_secret_path",
           "cache_dir", "vim_runtime", "SECRET_BASENAMES"]

# Editor-side mirror of services.files secret exclusions: never in
# the tree, never in quickfix, opening refused (CLI) / read-only
# + warned (inside vim, e.g. via :e).
SECRET_BASENAMES = (".web-token", "users.yaml", ".env")
SECRET_SUFFIXES = (".pem", ".key")
IGNORE_FLAG = "edit-ignore-errors.json"


def is_secret_path(path: str | Path) -> bool:
    name = Path(path).name
    return name in SECRET_BASENAMES or name.endswith(SECRET_SUFFIXES)


def cache_dir() -> Path:
    """Session vimscript/backups/swap/undo + ignore flag live here,
    NOT in $ALEDGER_DATA (data dir stays journals only)."""
    base = os.environ.get("XDG_CACHE_HOME", "").strip()
    root = Path(base).expanduser() if base else Path.home() / ".cache"
    return root / "aledger"


def vim_runtime() -> Path | None:
    """share/vim: $ALEDGER_VIM_RUNTIME, repo checkout, installed."""
    env = os.environ.get("ALEDGER_VIM_RUNTIME", "").strip()
    cands = [Path(env).expanduser()] if env else []
    cands.append(Path(__file__).resolve().parents[2] / "share" / "vim")
    cands.append(Path(sys.prefix) / "share" / "aledger" / "vim")
    for cand in cands:
        if (cand / "syntax" / "hledger.vim").is_file():
            return cand
    return None


def find_editor(env=None, which=shutil.which):
    """(argv, note). Honours $EDITOR only if it names nvim/vim."""
    env = os.environ if env is None else env
    raw = (env.get("EDITOR") or "").strip()
    note = None
    if raw:
        parts = shlex.split(raw)
        if parts and Path(parts[0]).name in ("nvim", "vim"):
            found = which(parts[0])
            if found:
                return [found] + parts[1:], None
            note = f"EDITOR={raw} not found; falling back"
        else:
            note = (f"EDITOR={raw} ignored: aledger edit needs "
                    "nvim/vim (marks/registers/windows/vimdiff)")
    for name in ("nvim", "vim"):
        found = which(name)
        if found:
            if note:
                note += f"; using {name}"
            return [found], note
    raise AledgerError(
        "editor", "neither nvim nor vim found on PATH",
        hint="install neovim (`sudo apt install neovim`) or vim, "
             "then re-run `aledger edit`")


def _lint(root: Path):
    """(items, quickfix_lines, available) via services.lint."""
    try:
        from .services import lint as lint_svc
        items = lint_svc.lint_tree(root)
        items = [i for i in items if not is_secret_path(i["file"])]
        return items, lint_svc.format_quickfix(items), True
    except ImportError:
        return [], [], False


def _resolve_root(args) -> Path:
    if getattr(args, "organization", None):
        root = organization_root(args.organization)
    else:
        root = data_root()
    if not root.is_dir():
        raise AledgerError(
            "not-found", f"data root not found: {root}",
            hint="run `aledger init --example` or set ALEDGER_DATA")
    return root.resolve()


def _resolve_file(name: str | None, root: Path, items: list,
                  ignore_errors: bool) -> Path:
    if name:
        raw = Path(name).expanduser()
        cands = [raw] if raw.is_absolute() else [Path.cwd() / raw,
                                                  root / raw]
        chosen = next((c for c in cands if c.is_file()), cands[-1])
        chosen = chosen.resolve()
        if is_secret_path(chosen):
            raise AledgerError(
                "editor", f"refusing to open secret file: {chosen.name}",
                hint="secrets are excluded from the journal editor; "
                     "see SECURITY.md")
        if not chosen.is_relative_to(root):
            raise AledgerError(
                "bad-input", f"file outside data root: {chosen}",
                hint=f"pass a path under {root} "
                     "(or --organization to narrow the root)")
        return chosen
    if not ignore_errors:
        for item in items:
            if item.get("severity") == "error":
                p = Path(item["file"])
                return p if p.is_absolute() else root / p
    if (root / "journal" / "main.journal").parent.is_dir():
        return root / "journal" / "main.journal"
    mains = sorted(root.glob("organizations/*/journal/main.journal"))
    return mains[0] if mains else root / "main.journal"


def _flag_path() -> Path:
    return cache_dir() / IGNORE_FLAG


def _parser() -> argparse.ArgumentParser:
    from .org import add_organization_argument
    p = argparse.ArgumentParser(
        prog="aledger edit",
        description="Journal Editing IDE: file tree + quickfix + "
                    "syntax/lint in nvim (fallback vim). $EDITOR "
                    "honoured only if it names nvim/vim; otherwise "
                    "nvim > vim is used and a note printed.")
    p.add_argument("file", nargs="?",
                   help="file under the data root (default: first "
                        "lint error, else main.journal)")
    add_organization_argument(p)
    p.add_argument("--ignore-errors", action="store_true",
                   help="degraded session: no auto-jump, visible "
                        "flag file, removed on exit")
    p.add_argument("--no-ignore-errors", action="store_true",
                   help="revoke the ignore-errors flag (alone: "
                        "clear it and exit, no editor)")
    p.add_argument("--print-vimscript", action="store_true",
                   help="print generated session vimscript; exit 0")
    p.add_argument("--lint-only", action="store_true",
                   help="print quickfix lint lines; exit 1 on errors")
    return p


@guard
def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    flag = _flag_path()
    if args.no_ignore_errors and not (args.file or args.print_vimscript
                                      or args.lint_only):
        flag.unlink(missing_ok=True)
        print("aledger edit: ignore-errors flag cleared")
        return 0
    root = _resolve_root(args)
    items, qf_lines, available = _lint(root)
    ignore = bool(args.ignore_errors
                  or (flag.is_file() and not args.no_ignore_errors))
    if args.lint_only:
        if not available:
            raise AledgerError(
                "internal", "lint service unavailable "
                "(services/lint.py not merged)",
                hint="run `aledger check` meanwhile")
        if ignore:
            print("aledger edit: ignore-errors session flag active; "
                  "lint still reported", file=sys.stderr)
        for line in qf_lines:
            print(line)
        return 1 if any(i.get("severity") == "error"
                        for i in items) else 0
    main_file = _resolve_file(args.file, root, items, ignore)
    runtime = vim_runtime()
    if runtime is None:
        print("aledger edit: share/vim runtime not found; syntax "
              "highlighting off (set ALEDGER_VIM_RUNTIME)",
              file=sys.stderr)
    script = build_vimscript(root=root, main_file=main_file,
                             items=items, qf_lines=qf_lines,
                             runtime=runtime, cache=cache_dir(),
                             ignore_errors=ignore,
                             lint_available=available)
    if args.print_vimscript:
        print(script, end="")
        return 0
    editor, note = find_editor()
    if note:
        print(f"aledger edit: {note}", file=sys.stderr)
    if not available:
        print("aledger edit: lint service unavailable "
              "(services/lint.py not merged); quickfix empty",
              file=sys.stderr)
    cache = cache_dir()
    cache.mkdir(parents=True, exist_ok=True)
    session = cache / f"edit-session-{os.getpid()}.vim"
    session.write_text(script)
    wrote_flag = False
    if ignore and not flag.is_file():
        flag.write_text(json.dumps(
            {"ignore_errors": True, "root": str(root),
             "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
             "pid": os.getpid(), "source": "cli"}) + "\n")
        wrote_flag = True
    try:
        return subprocess.run(
            editor + ["-S", str(session), str(main_file)]).returncode
    finally:
        session.unlink(missing_ok=True)
        if ignore:  # session-scoped: flag dies with the session
            flag.unlink(missing_ok=True)
        _ = wrote_flag


if __name__ == "__main__":
    raise SystemExit(main())
