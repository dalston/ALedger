"""recategorize_cmd — `aledger recategorize`. Wired into cli.py by
the coordinator; this module owns the subcommand, not the dispatch.

Purpose: re-apply the categoriser (rules -> learned -> keyword, no
  LLM) in bulk to expenses:uncategorized transactions; with --all,
  also to already-categorised expense transactions.
Inputs: organization journal + rules under $ALEDGER_DATA.
Outputs: change report (human or --json); on --yes, a text-level
  journal rewrite plus a correction-history append.
Invariants:
  - Dry-run by default: nothing is written without --yes, and
    --dry-run with --yes is a usage error.
  - Overwriting an existing category (--all) needs a rules/learned
    suggestion (confidence >= 0.9); a keyword guess (0.7) only fills
    expenses:uncategorized. Never moves anything TO uncategorized.
  - Write = backup -> atomic_write -> re-parse balance check; a
    failed re-parse restores the backup. Split transactions (no
    single counter-account) are never touched.
  - No descriptions or amounts in any output or history file.
    Correction history (organizations/<id>/config/corrections.jsonl,
    the user's own data dir) holds date, old/new account, source,
    confidence, and a SHA-256 of the description — nothing else.
  - Colour only when stdout is a TTY and NO_COLOR is unset; never
    in --json output.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from .categorize import Categoriser, Categorization
from .core.atomic import atomic_write
from .core.errors import AledgerError, guard, set_verbose
from .core.paths import organization_root
from .journal import Transaction, parse_file
from .rules import DEFAULT_ACCOUNT, learn_mappings
from .tui.logic import (BARE_POST_RE, POST_RE, backup_journal,
                        counter_account, load_journal, load_rules,
                        txn_block_bounds)
from .tui.queue import save_learned_rule

__all__ = ["main", "plan_changes"]

# Keyword suggestions (0.7) may fill uncategorized only; replacing a
# real category requires rules/learned confidence.
_MIN_CONFIDENCE = {"uncategorized": 0.7, "categorized": 0.9}


def _bold(text: str) -> str:
    """Bold when colour is allowed: TTY stdout and NO_COLOR unset."""
    if sys.stdout.isatty() and "NO_COLOR" not in os.environ:
        return f"\033[1m{text}\033[0m"
    return text


def _merchant_key(description: str) -> str:
    """Normalised merchant key, matching rules.learn_mappings keys
    (uppercase, trailing store number dropped)."""
    key = re.sub(r"\s+#\S+$", "", (description or "").upper().strip())
    key = re.sub(r"\s+\d+$", "", key)
    return re.sub(r"\s+", " ", key).replace("|", " ").strip()


def _suggest(cat: Categoriser, learned: dict[str, str],
             description: str) -> Categorization:
    """Categoriser suggestion, with a learned-map fallback keyed by
    merchant key (the categoriser itself keys learned by exact
    description, which misses store-number variants)."""
    result = cat.categorise(description)
    if result.account == DEFAULT_ACCOUNT:
        account = learned.get(_merchant_key(description))
        if account and account != DEFAULT_ACCOUNT:
            return Categorization(account, "learned", 0.9)
    return result


def plan_changes(txns: list[Transaction], cat: Categoriser,
                 learned: dict[str, str], *, all_: bool = False
                 ) -> list[dict]:
    """Planned changes: {index, date, description, old_account,
    new_account, source, confidence}. Pure; writes nothing."""
    changes: list[dict] = []
    for i, txn in enumerate(txns):
        old = counter_account(txn)
        if old is None:
            continue  # split / bank-only / opening: never touched
        if old == DEFAULT_ACCOUNT:
            floor = _MIN_CONFIDENCE["uncategorized"]
        elif all_ and old.startswith("expenses:"):
            floor = _MIN_CONFIDENCE["categorized"]
        else:
            continue
        suggestion = _suggest(cat, learned, txn.description)
        if suggestion.account in (old, DEFAULT_ACCOUNT):
            continue
        if suggestion.confidence < floor:
            continue
        changes.append({
            "index": i, "date": txn.date.isoformat(),
            "description": txn.description, "old_account": old,
            "new_account": suggestion.account,
            "source": suggestion.source,
            "confidence": suggestion.confidence,
        })
    return changes


def _apply(text: str, txns: list[Transaction],
           changes: list[dict]) -> str:
    """Text-level rewrite of the planned counter-accounts, so
    comments, includes and formatting survive."""
    bounds = txn_block_bounds(text)
    if len(bounds) != len(txns):
        raise AledgerError(
            "internal",
            "transaction blocks do not align with parsed journal; "
            "nothing written")
    lines = text.splitlines()
    for change in changes:
        start, end = bounds[change["index"]]
        for i in range(start, end):
            if lines[i].lstrip().startswith(";"):
                continue
            m = POST_RE.match(lines[i]) or BARE_POST_RE.match(lines[i])
            if m and lines[i].startswith((" ", "\t")) \
                    and m.group(1).strip() == change["old_account"]:
                indent = lines[i][:len(lines[i])
                                   - len(lines[i].lstrip())]
                rest = m.group(2) if m.lastindex and m.lastindex >= 2 \
                    and m.group(2) else ""
                lines[i] = f"{indent}{change['new_account']}" + \
                    (f"  {rest}" if rest else "")
    return "\n".join(lines) + ("\n" if text.endswith("\n") else "")


def _history_record(change: dict, ts: str) -> dict:
    """One corrections.jsonl record: no description, no amount."""
    digest = hashlib.sha256(
        change["description"].encode("utf-8")).hexdigest()
    return {"ts": ts, "date": change["date"],
            "old_account": change["old_account"],
            "new_account": change["new_account"],
            "source": change["source"],
            "confidence": change["confidence"],
            "description_sha256": digest}


def _append_history(path: Path, records: list[dict]) -> None:
    existing = path.read_text(encoding="utf-8") if path.is_file() else ""
    if existing and not existing.endswith("\n"):
        existing += "\n"
    atomic_write(path, existing + "".join(
        json.dumps(r, sort_keys=True) + "\n" for r in records))


def _build_parser() -> argparse.ArgumentParser:
    from .org import add_organization_argument
    p = argparse.ArgumentParser(
        prog="aledger recategorize",
        description="Re-apply rules/learned/keyword categorisation "
                    "to uncategorized transactions. Dry-run unless "
                    "--yes.")
    p.add_argument("--dry-run", action="store_true",
                   help="report only (the default without --yes)")
    p.add_argument("--yes", action="store_true",
                   help="apply the changes (backup + atomic write)")
    p.add_argument("--all", action="store_true",
                   help="also re-check categorised expenses:* "
                        "(rules/learned suggestions only)")
    p.add_argument("--learn", action="store_true",
                   help="with --yes, save learned rules for the "
                        "changed merchants")
    p.add_argument("--json", action="store_true",
                   help="JSON output (no descriptions or amounts)")
    p.add_argument("--verbose", action="store_true")
    add_organization_argument(p)
    return p


@guard
def main(argv: list[str] | None = None) -> int:
    """Entry point for `aledger recategorize ...`. Exit code."""
    from .core.errors import extract_verbose
    from .org import require_writable, resolve_organization
    if argv is None:
        argv = sys.argv[1:]
    verbose, argv = extract_verbose(list(argv))
    if verbose:
        set_verbose(True)
    args = _build_parser().parse_args(argv)
    if args.dry_run and args.yes:
        raise AledgerError("usage", "--dry-run and --yes conflict")
    organization = resolve_organization(args)
    path, text, txns = load_journal(organization)
    rules = load_rules(organization)
    learned = {k: v for k, (v, _n) in
               learn_mappings(txns, rules).items()}
    cat = Categoriser(rules, learned)
    changes = plan_changes(txns, cat, learned, all_=args.all)
    dry_run = not args.yes
    result: dict = {
        "organization": organization, "dry_run": dry_run,
        "all": bool(args.all), "scanned": len(txns),
        "changed": len(changes),
        "by_source": dict(sorted(Counter(
            c["source"] for c in changes).items())),
        "changes": [{k: v for k, v in _history_record(c, "").items()
                     if k != "ts"} for c in changes],
        "backup": None, "corrections_file": None,
        "learned_rules_saved": 0,
    }
    if not dry_run and changes:
        try:
            require_writable(organization)
        except ValueError as exc:
            raise AledgerError("archived", str(exc)) from exc
        new_text = _apply(text, txns, changes)
        backup = backup_journal(path)
        result["backup"] = str(backup)
        atomic_write(path, new_text)
        try:
            parse_file(path)  # re-parse: balance check
        except Exception as exc:
            atomic_write(path, backup.read_text(encoding="utf-8"))
            raise AledgerError(
                "bad-journal",
                "rewrite failed balance check; backup restored") \
                from exc
        history = organization_root(organization) / "config" \
            / "corrections.jsonl"
        ts = datetime.now(timezone.utc).isoformat(timespec="seconds")
        try:
            _append_history(history,
                            [_history_record(c, ts) for c in changes])
            result["corrections_file"] = str(history)
        except OSError:
            # Journal is correct and backed up; history is advisory.
            result["corrections_warning"] = \
                "could not append correction history"
        if args.learn:
            seen: set[tuple[str, str]] = set()
            for c in changes:
                key = (c["description"], c["new_account"])
                if key in seen:
                    continue
                seen.add(key)
                if save_learned_rule(organization, *key) is not None:
                    result["learned_rules_saved"] += 1
    if args.json:
        print(json.dumps(result, indent=2))
        return 0
    mode = "dry-run" if dry_run else "applied"
    print(_bold(f"Recategorize ({mode}) — {len(changes)} change(s) "
                f"of {len(txns)} transaction(s)"))
    for c in changes:
        print(f"{c['date']}  {c['old_account']} -> "
              f"{c['new_account']}  ({c['source']}, "
              f"{c['confidence']:.1f})")
    if result["backup"]:
        print(f"backup: {result['backup']}")
    if result["corrections_file"]:
        print(f"corrections: {result['corrections_file']}")
    if result["learned_rules_saved"]:
        print(f"learned rules saved: {result['learned_rules_saved']}")
    if dry_run and changes:
        print("re-run with --yes to apply")
    return 0


if __name__ == "__main__":
    sys.exit(main())
