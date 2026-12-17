"""services.lint — shared lint engine for the journal editor.

Purpose: ONE lint implementation behind the web editor, the TUI
  editor, and `aledger lint`. Forced linting means findings are
  always surfaced (on open, on save, in quickfix) — never that a
  save is blocked; repairing a broken file requires saving it.
Public contract (sibling slices depend on these exactly):
  lint_text(relpath, text) -> list[dict]
  lint_file(root, relpath) -> list[dict]
  lint_tree(root, relpaths=None) -> list[dict]
  format_quickfix(items) -> str
Each diagnostic: {file, line, col, severity, code, message,
  hint}; severity error|warning|info; line/col 1-based.
Coverage by type (detail in lint_journal / lint_formats):
  .journal/.ledger/.j  parse, balance, dates, accounts, amounts,
                       includes, best-practice warnings/info;
                       budget (~ period) blocks included
  .rules               parse, duplicates/shadowing, accounts
  .yaml/.yml           parse, duplicate keys, unknown keys in
                       known config files (warning)
  .csv                 ragged rows, mapped date/amount columns
  .json/.toml          parse errors
  .md                  never linted: []
  anything else        []
Locked files (services.files exclusions) lint as one error and
  are skipped by lint_tree; binary content is one error.
Invariants: messages never embed amounts, descriptions, account
  names, patterns, or raw lines. Per-file cap MAX_DIAGNOSTICS
  findings plus one truncation info item.
Depends on: services.files (exclusions/confinement), lint_journal,
  lint_formats, lint_diag. Never imports an interface.
"""
from __future__ import annotations

import posixpath
from pathlib import Path, PurePosixPath

from ..core.errors import AledgerError
from . import files
from .lint_diag import MAX_DIAGNOSTICS, diag
from .lint_formats import lint_csv, lint_json, lint_toml, lint_yaml
from .lint_rules import lint_rules
from .lint_journal import include_targets, lint_journal

__all__ = ["lint_text", "lint_file", "lint_tree",
           "format_quickfix", "summarize"]

_JOURNAL_SUFFIXES = {".journal", ".ledger", ".j"}


def lint_text(relpath: str, text: str) -> list[dict]:
    """Lint in-memory text (editor buffer). relpath decides the
    checks by suffix/name and is echoed as each item's `file`."""
    relpath = str(relpath)
    if files.is_locked_relpath(relpath):
        return [diag(relpath, 1, 1, "error", "locked-file",
                     "file is locked and cannot be linted")]
    suffix = PurePosixPath(relpath).suffix.lower()
    if suffix not in _JOURNAL_SUFFIXES | {
            ".rules", ".yaml", ".yml", ".csv", ".json", ".toml"}:
        return []  # .md and unknown text: deliberately no linting
    if "\x00" in text:
        return [diag(relpath, 1, 1, "error", "binary-content",
                     "content is binary, not text")]
    if suffix in _JOURNAL_SUFFIXES:
        items = lint_journal(relpath, text)
    elif suffix == ".rules":
        items = lint_rules(relpath, text)
    elif suffix in (".yaml", ".yml"):
        items = lint_yaml(relpath, text)
    elif suffix == ".csv":
        items = lint_csv(relpath, text)
    elif suffix == ".json":
        items = lint_json(relpath, text)
    else:  # .toml (suffix set checked above)
        items = lint_toml(relpath, text)
    items.sort(key=lambda d: (d["line"], d["col"]))
    if len(items) > MAX_DIAGNOSTICS:
        items = items[:MAX_DIAGNOSTICS] + [diag(
            relpath, items[MAX_DIAGNOSTICS]["line"], 1, "info",
            "lint-truncated",
            f"more than {MAX_DIAGNOSTICS} findings; "
            "fix these and re-lint")]
    return items


def _include_checks(root: Path, relpath: str,
                    text: str) -> list[dict]:
    """Include targets exist (lint_text has no root to check)."""
    items = []
    parent = PurePosixPath(relpath).parent
    for lineno, target in include_targets(text):
        if PurePosixPath(target).is_absolute():
            items.append(diag(
                relpath, lineno, 1, "warning",
                "journal-include-outside",
                "include target is an absolute path",
                "use a path relative to this file, inside the "
                "data root"))
            continue
        joined = posixpath.normpath(
            posixpath.join(parent.as_posix(), target))
        if joined.startswith("../") or joined == "..":
            items.append(diag(
                relpath, lineno, 1, "warning",
                "journal-include-outside",
                "include target escapes the data root"))
        elif files.is_locked_relpath(joined):
            items.append(diag(
                relpath, lineno, 1, "error", "locked-file",
                "include target is a locked file"))
        elif not (root / joined).is_file():
            items.append(diag(
                relpath, lineno, 1, "error",
                "journal-include-missing",
                "include target does not exist",
                "create the file or fix the include path"))
    return items


def lint_file(root, relpath: str) -> list[dict]:
    """Lint one confined file. Raises coded AledgerError for
    locked/binary/oversize/missing/escaping paths (files.read_file);
    content problems come back as diagnostics, never exceptions."""
    base = Path(root).expanduser().resolve()
    got = files.read_file(base, relpath)
    items = lint_text(got["relpath"], got["text"])
    if PurePosixPath(got["relpath"]).suffix.lower() \
            in _JOURNAL_SUFFIXES:
        items += _include_checks(base, got["relpath"], got["text"])
        items.sort(key=lambda d: (d["line"], d["col"]))
    return items


def _lint_one(base: Path, relpath: str) -> list[dict]:
    """lint_file that converts coded file errors to diagnostics,
    so one bad file never sinks a whole-tree lint."""
    if files.is_locked_relpath(relpath):
        return [diag(relpath, 1, 1, "error", "locked-file",
                     "file is locked and cannot be linted")]
    try:
        return lint_file(base, relpath)
    except AledgerError as exc:
        return [diag(relpath, 1, 1, "error", exc.code, exc.message,
                     exc.hint)]


def lint_tree(root, relpaths=None) -> list[dict]:
    """Lint the data tree. Default: every lintable file under
    root (services.files.iter_lintable exclusions: locked,
    binary, backups, cache/logs/trash/.git). Explicit relpaths
    may name files or directories (expanded to their lintable
    subtree); locked/binary/oversize become error diagnostics
    instead of raising."""
    base = Path(root).expanduser().resolve()
    if relpaths is None:
        targets = files.iter_lintable(base)
    else:
        targets = []
        lintable = None
        for rel in relpaths:
            rel = str(rel).strip("/")
            try:
                path = files.resolve_relpath(base, rel or ".")
            except AledgerError as exc:
                targets.append((rel, [diag(rel, 1, 1, "error",
                                           exc.code, exc.message,
                                           exc.hint)]))
                continue
            if path.is_dir():
                if lintable is None:
                    lintable = files.iter_lintable(base)
                prefix = (rel + "/") if rel else ""
                targets.extend((r, None) for r in lintable
                               if r.startswith(prefix))
            else:
                targets.append((rel, None))
        seen: set[str] = set()
        deduped = []
        for rel, preset in targets:
            if rel not in seen:
                seen.add(rel)
                deduped.append((rel, preset))
        targets = deduped
    items: list[dict] = []
    for entry in targets:
        rel, preset = entry if isinstance(entry, tuple) \
            else (entry, None)
        items.extend(preset if preset is not None
                     else _lint_one(base, rel))
    return items


def format_quickfix(items) -> str:
    """Vim quickfix lines: `file:line:col: severity: message`,
    one per diagnostic, trailing newline; "" when clean."""
    return "".join(
        f"{d['file']}:{d['line']}:{d['col']}: "
        f"{d['severity']}: {d['message']}\n" for d in items)


def summarize(items) -> dict:
    """{error, warning, info, total} counts for status lines."""
    counts = {"error": 0, "warning": 0, "info": 0}
    for d in items:
        counts[d["severity"]] = counts.get(d["severity"], 0) + 1
    counts["total"] = len(items)
    return counts
