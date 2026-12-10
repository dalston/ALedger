"""hl_import_learn -- learn new categorization rules from user corrections.

When a user corrects a transaction during review, this module extracts a
pattern from the raw description, deduplicates it against existing rules,
and appends novel rules to the rules file.  The pipeline calls this after
review and before archiving.
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
import tempfile
import textwrap
from pathlib import Path

from hl.hl_pipeline import ImportRun, ReviewStatus
from hl.hl_rules_gen import _escape_for_hledger, find_minimal_match
from hl.hl_rules_parser import parse_rules_file

__all__ = ["learn_from_corrections", "learn_from_recategorization"]

logger = logging.getLogger(__name__)

SECTION_HEADER = "# --- Rules learned from import corrections ---"


# ── Core ──────────────────────────────────────────────────────────────


def learn_from_corrections(
    run: ImportRun,
    rules_path: str,
    *,
    dry_run: bool = False,
) -> list[str]:
    """Derive new rules from corrected transactions and append to *rules_path*.

    For every transaction in *run* that was CORRECTED with a ``user_correction``,
    derive a match pattern via ``find_minimal_match`` on the raw description,
    deduplicate against the existing rules file, and append novel rules.

    Returns a list of ``"pattern -> account"`` strings describing what was
    (or would be, in dry-run mode) appended.
    """
    corrections = _collect_corrections(run)
    if not corrections:
        logger.debug("No corrections to learn from")
        if "learn" not in run.stages_completed:
            run.stages_completed.append("learn")
        return []

    existing_patterns = _existing_pattern_set(rules_path)
    novel: list[tuple[str, str]] = []

    for pattern, account in corrections:
        if pattern.lower() in existing_patterns:
            logger.debug("Skipping duplicate pattern: %s", pattern)
            continue
        existing_patterns.add(pattern.lower())
        novel.append((pattern, account))

    if not novel:
        logger.debug("All corrections already covered by existing rules")
        if "learn" not in run.stages_completed:
            run.stages_completed.append("learn")
        return []

    lines = _format_rule_lines(novel)
    display = [f"{pat} -> {acct}" for pat, acct in novel]

    if dry_run:
        for entry in display:
            logger.info("Would append rule: %s", entry)
    else:
        _append_rules(rules_path, lines)
        for entry in display:
            logger.info("Appended rule: %s", entry)

    if "learn" not in run.stages_completed:
        run.stages_completed.append("learn")

    return display


# ── Helpers ───────────────────────────────────────────────────────────


def _collect_corrections(run: ImportRun) -> list[tuple[str, str]]:
    """Return (pattern, account) pairs for corrected transactions."""
    results: list[tuple[str, str]] = []
    seen: set[str] = set()
    for txn in run.transactions:
        if txn.review_status != ReviewStatus.CORRECTED:
            continue
        if not txn.user_correction:
            continue
        pattern = find_minimal_match(txn.raw_description)
        if not pattern:
            logger.debug(
                "Could not derive pattern for: %s", txn.raw_description
            )
            continue
        key = pattern.lower()
        if key in seen:
            continue
        seen.add(key)
        results.append((pattern, txn.user_correction))
    return results


def _existing_pattern_set(rules_path: str) -> set[str]:
    """Load existing rules and return a set of lowercased first-patterns."""
    if not os.path.exists(rules_path):
        return set()
    parsed = parse_rules_file(rules_path)
    patterns: set[str] = set()
    for rule in parsed.rules:
        if rule.patterns:
            patterns.add(rule.patterns[0].lower())
    return patterns


def _format_rule_lines(novel: list[tuple[str, str]]) -> list[str]:
    """Format novel (pattern, account) pairs as hledger rule blocks."""
    lines: list[str] = []
    lines.append("")
    lines.append(SECTION_HEADER)
    for pattern, account in novel:
        escaped = _escape_for_hledger(pattern)
        lines.append("")
        lines.append(f"if {escaped}")
        lines.append(f"  account2 {account}")
    lines.append("")
    return lines


def _append_rules(rules_path: str, lines: list[str]) -> None:
    """Atomically append rule lines to the rules file."""
    path = Path(rules_path)
    existing = ""
    if path.exists():
        existing = path.read_text(encoding="utf-8")

    new_content = existing.rstrip("\n") + "\n" + "\n".join(lines)

    dir_path = path.parent
    fd, tmp = tempfile.mkstemp(
        dir=str(dir_path), prefix=".rules-", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(new_content)
        os.replace(tmp, str(path))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            logger.debug("Failed to remove temp file %s", tmp, exc_info=True)
        raise


# ── Standalone rule learning ──────────────────────────────────────────


def _resolve_default_rules_path() -> str | None:
    """Find the default rules file by scanning for rules/*.rules."""
    for candidate in (".", os.environ.get("LEDGER_DIR", "")):
        rules_dir = os.path.join(candidate, "rules")
        if os.path.isdir(rules_dir):
            files = sorted(
                f for f in os.listdir(rules_dir) if f.endswith(".rules")
            )
            if files:
                return os.path.join(rules_dir, files[0])
    return None


def learn_from_recategorization(
    description: str,
    new_account: str,
    rules_path: str | None = None,
) -> str | None:
    """Learn a single rule from a manual recategorization.

    Extracts a match pattern from *description* via ``find_minimal_match``,
    checks for duplicates against the existing rules, and appends a new
    rule block if novel.

    If *rules_path* is ``None``, attempts to find the default rules file.

    Returns the ``"pattern -> account"`` string if a rule was appended,
    or ``None`` if the pattern was already covered or could not be derived.
    """
    if not description or not new_account:
        return None
    if new_account.startswith("expenses:uncategorized"):
        return None

    if rules_path is None:
        rules_path = _resolve_default_rules_path()
        if rules_path is None:
            logger.debug("No rules file found for feedback learning")
            return None

    pattern = find_minimal_match(description)
    if not pattern:
        logger.debug(
            "Could not derive pattern for: %s", description
        )
        return None

    existing = _existing_pattern_set(rules_path)
    if pattern.lower() in existing:
        logger.debug("Pattern already exists: %s", pattern)
        return None

    lines = _format_rule_lines([(pattern, new_account)])
    _append_rules(rules_path, lines)
    result = f"{pattern} -> {new_account}"
    logger.info("Learned rule from recategorization: %s", result)
    return result


# ── CLI ───────────────────────────────────────────────────────────────


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hl_import_learn",
        description="Learn new rules from import corrections.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            examples:
              %(prog)s --state-csv state.csv --rules rules/prosperity-checking-x0697.rules
              %(prog)s --state-csv state.csv --rules rules/prosperity-checking-x0697.rules --dry-run
        """),
    )
    parser.add_argument(
        "--state-csv", required=True,
        help="Path to pipeline state CSV from review stage",
    )
    parser.add_argument(
        "--rules", required=True,
        help="Path to hledger rules file to append to",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Show what would be appended without modifying the file",
    )
    parser.add_argument(
        "-v", "--verbose", action="store_true",
        help="Enable verbose output",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    from hl.hl_csv import setup_logging

    parser = _build_parser()
    args = parser.parse_args(argv)
    setup_logging(__name__, verbose=args.verbose)

    if not os.path.exists(args.state_csv):
        print(f"Error: State CSV not found: {args.state_csv}", file=sys.stderr)
        return 1

    run = ImportRun.from_state_csv(args.state_csv)

    learned = learn_from_corrections(
        run, args.rules, dry_run=args.dry_run,
    )

    if learned:
        action = "Would append" if args.dry_run else "Appended"
        print(f"{action} {len(learned)} new rule(s):")
        for entry in learned:
            print(f"  {entry}")
    else:
        print("No new rules to learn.")

    return 0


if __name__ == "__main__":
    sys.exit(main())
