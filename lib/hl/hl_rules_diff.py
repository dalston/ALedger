#!/usr/bin/env python3
"""hl_rules_diff -- Compare two hledger CSV rules files.

Parses both files into settings (skip, fields, date-format, currency,
account1, account2, etc.) and conditional rules (if blocks), then displays
a structured diff grouped by section.

Exit codes:
  0  files are equivalent
  1  differences found
  2  usage / file error
"""
from __future__ import annotations

import argparse
import logging
import os
import re
import sys
import textwrap

from hl.hl_csv import setup_logging
from hl.hl_rules_parser import (
    RuleBlock as Rule,
    ParsedRulesFile as ParsedRules,
    parse_rules_file,
    KNOWN_SETTINGS,
)

__all__ = [
    "Rule",
    "ParsedRules",
    "parse_rules_file",
    "diff_settings",
    "diff_rules",
    "format_report",
    "format_condition_diff",
    "main",
]

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# ANSI helpers
# ---------------------------------------------------------------------------

_COLOR = {
    "red": "\033[31m",
    "green": "\033[32m",
    "yellow": "\033[33m",
    "cyan": "\033[36m",
    "dim": "\033[2m",
    "bold": "\033[1m",
    "reset": "\033[0m",
}


def _c(name: str, text: str, *, use_color: bool = True) -> str:
    if not use_color:
        return text
    return f"{_COLOR[name]}{text}{_COLOR['reset']}"


# ---------------------------------------------------------------------------
# Parsing — delegated to hl_rules_parser
# ---------------------------------------------------------------------------
# Rule, ParsedRules, parse_rules_file, and KNOWN_SETTINGS are imported
# from hl.hl_rules_parser at the top of this module.


# ---------------------------------------------------------------------------
# Diffing
# ---------------------------------------------------------------------------

def _label(path: str) -> str:
    return os.path.basename(path)


def diff_settings(a: ParsedRules, b: ParsedRules) -> list[tuple]:
    """Return diff tuples for top-level settings."""
    all_keys = sorted(set(a.settings) | set(b.settings))
    diffs: list[tuple] = []
    for key in all_keys:
        va = a.settings.get(key)
        vb = b.settings.get(key)
        if va == vb:
            continue
        if va is None:
            diffs.append(("added", key, None, vb))
        elif vb is None:
            diffs.append(("removed", key, va, None))
        else:
            diffs.append(("changed", key, va, vb))
    return diffs


def diff_rules(
    a: ParsedRules, b: ParsedRules
) -> tuple[list[Rule], list[Rule], list[tuple[Rule, Rule]]]:
    """Diff conditional rules between two files.

    Returns ``(only_a, only_b, changed)`` where *changed* is a list of
    ``(rule_a, rule_b)`` pairs with same pattern but different actions.
    """
    a_by_key: dict[str, list[Rule]] = {}
    for r in a.rules:
        a_by_key.setdefault(r.key, []).append(r)

    b_by_key: dict[str, list[Rule]] = {}
    for r in b.rules:
        b_by_key.setdefault(r.key, []).append(r)

    all_keys = list(
        dict.fromkeys([r.key for r in a.rules] + [r.key for r in b.rules])
    )

    only_a: list[Rule] = []
    only_b: list[Rule] = []
    changed: list[tuple[Rule, Rule]] = []

    for key in all_keys:
        ra_list = a_by_key.get(key, [])
        rb_list = b_by_key.get(key, [])

        if not rb_list:
            only_a.extend(ra_list)
        elif not ra_list:
            only_b.extend(rb_list)
        else:
            for ra in ra_list:
                matched = False
                for rb in rb_list:
                    if ra.action_text() == rb.action_text():
                        matched = True
                        break
                if not matched and rb_list:
                    changed.append((ra, rb_list[0]))

    return only_a, only_b, changed


# ---------------------------------------------------------------------------
# Formatting
# ---------------------------------------------------------------------------

def format_report(
    a: ParsedRules,
    b: ParsedRules,
    *,
    color: bool = True,
    quiet: bool = False,
) -> tuple[str, bool]:
    """Build the full diff report.  Returns ``(text, has_differences)``."""
    la = _label(a.path)
    lb = _label(b.path)
    parts: list[str] = []
    has_diff = False

    parts.append(_c("bold", f"--- {la}", use_color=color))
    parts.append(_c("bold", f"+++ {lb}", use_color=color))
    parts.append("")

    sdiffs = diff_settings(a, b)
    if sdiffs:
        has_diff = True
        parts.append(_c("cyan", "Settings", use_color=color))
        parts.append("")
        kw = max((len(d[1]) for d in sdiffs), default=0)
        for kind, key, va, vb in sdiffs:
            pad = key.ljust(kw)
            if kind == "removed":
                parts.append(_c("red", f"  - {pad}  {va}", use_color=color))
            elif kind == "added":
                parts.append(_c("green", f"  + {pad}  {vb}", use_color=color))
            else:
                parts.append(_c("red", f"  - {pad}  {va}", use_color=color))
                parts.append(_c("green", f"  + {pad}  {vb}", use_color=color))
        parts.append("")

    only_a, only_b, changed = diff_rules(a, b)

    if not only_a and not only_b and not changed:
        if not sdiffs:
            parts.append(_c("dim", "Files are equivalent.", use_color=color))
        else:
            parts.append(
                _c("dim", "Conditional rules are identical.", use_color=color)
            )
        return "\n".join(parts), has_diff

    has_diff = True

    if not quiet:
        counts = []
        if changed:
            counts.append(f"{len(changed)} changed")
        if only_a:
            counts.append(f"{len(only_a)} only in {la}")
        if only_b:
            counts.append(f"{len(only_b)} only in {lb}")
        parts.append(
            _c("cyan", f"Rules  ({', '.join(counts)})", use_color=color)
        )
        parts.append("")

    if changed:
        parts.append(_c("yellow", "  Changed:", use_color=color))
        parts.append("")
        for ra, rb in changed:
            pat = (
                ra.patterns[0]
                if len(ra.patterns) == 1
                else ra.patterns[0] + " \u2026"
            )
            parts.append(f"    if {pat}")
            parts.append(
                _c("red", f"      - {ra.action_text()}", use_color=color)
            )
            parts.append(
                _c("green", f"      + {rb.action_text()}", use_color=color)
            )
            parts.append("")

    if only_a:
        parts.append(_c("red", f"  Only in {la}:", use_color=color))
        parts.append("")
        for r in only_a:
            pat = (
                r.patterns[0]
                if len(r.patterns) == 1
                else r.patterns[0] + " \u2026"
            )
            parts.append(_c("red", f"    - if {pat}", use_color=color))
            parts.append(
                _c("red", f"        {r.action_text()}", use_color=color)
            )
        parts.append("")

    if only_b:
        parts.append(_c("green", f"  Only in {lb}:", use_color=color))
        parts.append("")
        for r in only_b:
            pat = (
                r.patterns[0]
                if len(r.patterns) == 1
                else r.patterns[0] + " \u2026"
            )
            parts.append(_c("green", f"    + if {pat}", use_color=color))
            parts.append(
                _c("green", f"        {r.action_text()}", use_color=color)
            )
        parts.append("")

    if not quiet:
        a_accts = sorted({r.account for r in a.rules if r.account})
        b_accts = sorted({r.account for r in b.rules if r.account})
        only_a_accts = sorted(set(a_accts) - set(b_accts))
        only_b_accts = sorted(set(b_accts) - set(a_accts))
        if only_a_accts or only_b_accts:
            parts.append(
                _c("cyan", "Account coverage", use_color=color)
            )
            parts.append("")
            for acct in only_a_accts:
                parts.append(_c("red", f"  - {acct}", use_color=color))
            for acct in only_b_accts:
                parts.append(_c("green", f"  + {acct}", use_color=color))
            parts.append("")

    return "\n".join(parts), has_diff


def format_condition_diff(
    a: ParsedRules, b: ParsedRules, *, mode: str
) -> str:
    """Simple condition-only diff output.

    *mode*: ``'first'`` — conditions unique to file a;
    ``'second'`` — conditions unique to file b;
    ``'side-by-side'`` — all conditions aligned with ``< >`` markers.
    """
    a_conds = [p for r in a.rules for p in r.patterns]
    b_conds = [p for r in b.rules for p in r.patterns]
    set_a = set(a_conds)
    set_b = set(b_conds)

    lines: list[str] = []
    if mode == "first":
        for c in a_conds:
            if c not in set_b:
                lines.append(c)
    elif mode == "second":
        for c in b_conds:
            if c not in set_a:
                lines.append(c)
    elif mode == "side-by-side":
        only_a = [c for c in a_conds if c not in set_b]
        only_b = [c for c in b_conds if c not in set_a]
        common = [c for c in a_conds if c in set_b]
        width = max((len(c) for c in a_conds), default=30) + 2
        for c in common:
            lines.append(f"{c:<{width}}  {c}")
        for c in only_a:
            lines.append(f"{c:<{width}}  <")
        for c in only_b:
            lines.append(f"{'>':<{width}}  {c}")
    return "\n".join(lines) + "\n" if lines else ""


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hl_rules_diff",
        description="Compare two hledger CSV rules files.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            examples:
              hl rules-diff rules/old.rules rules/new.rules
              hl rules-diff --no-color rules/a.rules rules/b.rules
              hl rules-diff -q rules/a.rules rules/b.rules
              hl rules-diff -f rules/a.rules rules/b.rules   # unique to first
              hl rules-diff -s rules/a.rules rules/b.rules   # unique to second
              hl rules-diff -y rules/a.rules rules/b.rules   # side-by-side

            exit codes:
              0  files are equivalent
              1  differences found
              2  usage / file error
        """),
    )
    parser.add_argument("file_a", metavar="FILE_A", help="first rules file")
    parser.add_argument("file_b", metavar="FILE_B", help="second rules file")
    parser.add_argument(
        "--no-color", action="store_true", help="disable colored output"
    )
    parser.add_argument(
        "-q",
        "--quiet",
        action="store_true",
        help="show only differences, skip summary sections",
    )
    parser.add_argument(
        "--verbose", "-v", action="store_true", help="enable debug logging"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="no-op (read-only tool, included for interface consistency)",
    )

    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "-f",
        "--first",
        action="store_true",
        help="show only conditions unique to the first file",
    )
    mode_group.add_argument(
        "-s",
        "--second",
        action="store_true",
        help="show only conditions unique to the second file",
    )
    mode_group.add_argument(
        "-y",
        "--side-by-side",
        action="store_true",
        help="show conditions from both files side by side",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        parser = _build_parser()
        args = parser.parse_args(argv)
        setup_logging(__name__, verbose=args.verbose)

        color = not args.no_color and sys.stdout.isatty() and not os.environ.get("NO_COLOR")

        for path in (args.file_a, args.file_b):
            if not os.path.isfile(path):
                print(f"Error: {path}: not found", file=sys.stderr)
                return 2

        a = parse_rules_file(args.file_a)
        b = parse_rules_file(args.file_b)

        if args.first or args.second or args.side_by_side:
            mode = (
                "first"
                if args.first
                else "second"
                if args.second
                else "side-by-side"
            )
            output = format_condition_diff(a, b, mode=mode)
            if output:
                sys.stdout.write(output)
            return 0

        report, has_diff = format_report(a, b, color=color, quiet=args.quiet)
        print(report)
        return 1 if has_diff else 0
    except KeyboardInterrupt:
        print("\nAborted.", file=sys.stderr)
        return 130
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    sys.exit(main())
