"""csv_import.pipeline — preview / confirm for imports.
Preview writes nothing and classifies every row exact /
conflict / clean via services.import_conflicts (exact
auto-skipped + counted; conflicts carry existing/new/modified
renderings + diffs for the chooser). Confirm re-parses,
re-classifies after account overrides, refuses unresolved
conflicts with coded import-conflict-unresolved (nothing
written), then applies appends+replacements through
services.import_apply (backup, validate, atomic, re-parse,
one undo manifest). Mapping remembered, source archived,
rules learned only with learn_rules=True. Undo lives in
csv_import.import_undo (re-exported here)."""
from __future__ import annotations

import hashlib
import json
import re
import secrets
from pathlib import Path

from ..categorize import KEYWORD_TABLE, Categoriser
from ..core.atomic import atomic_write
from ..journal import Posting, Transaction, render_transaction
from ..rules import DEFAULT_ACCOUNT, Rules
from ..services.import_apply import (load_journal_tree,
                                     resolve_plan, write_plan)
from ..services.import_conflicts import (ConflictError,
                                         ConflictMatcher,
                                         normalize_resolutions,
                                         valid_import_account)
from .generic import (BankRow, CsvImportError, csv_headers,
                      parse_generic, sanitize_filename)
from .import_undo import undo_import  # noqa: F401  (re-exported)
from .learn_rules_file import learn_rules_file as _learn
from .mapping_memory import load_remembered_mapping, remember_mapping

__all__ = ["DEFAULT_BANK_ACCOUNT", "LOW_CONFIDENCE", "preview_import",
           "confirm_import", "undo_import", "account_candidates",
           "category_candidates", "valid_account"]

DEFAULT_BANK_ACCOUNT = "assets:bank:checking"
LOW_CONFIDENCE = 0.8
valid_account = valid_import_account

def _learned(txns, bank_account: str) -> dict[str, str]:
    seen: dict[str, set[str]] = {}
    for txn in txns:
        counters = {p.account for p in txn.postings
                    if p.account != bank_account}
        if len(counters) == 1:
            seen.setdefault(txn.description.lower(),
                            set()).update(counters)
    return {d: next(iter(a)) for d, a in seen.items() if len(a) == 1}

def account_candidates(txns, rules: Rules) -> list[str]:
    accounts = {p.account for t in txns for p in t.postings}
    accounts |= {r.account for r in rules.rules}
    accounts |= {a for _, a in KEYWORD_TABLE}
    accounts.add(DEFAULT_ACCOUNT)
    return sorted(a for a in accounts
                  if not a.startswith("assets:bank:"))

category_candidates = account_candidates  # legacy name

def _categorise(cat: Categoriser, row: BankRow):
    result = cat.categorise(row.description)
    if result.source == "uncategorized" and row.account:
        raw = row.account.strip()
        if valid_account(raw) and ":" in raw:
            return raw, "csv", 0.8
        slug = re.sub(r"[^a-z0-9]+", "-", raw.lower()).strip("-")
        if slug and slug not in ("other", "uncategorized"):
            return f"expenses:{slug}", "csv", 0.8
    return result.account, result.source, result.confidence

def _parse(text, filename, mapping, date_format, config_dir,
           errors=None):
    """Explicit mapping > remembered mapping > auto-detect."""
    if mapping or date_format:
        rows, used, fmt, headers = parse_generic(
            text, mapping, date_format, errors=errors)
        return rows, used, fmt, headers, "explicit"
    if config_dir is not None:
        remembered = load_remembered_mapping(
            config_dir, csv_headers(text), filename)
        if remembered:
            try:
                rows, used, fmt, headers = parse_generic(
                    text, remembered["mapping"],
                    remembered["date_format"], errors=errors)
                return rows, used, fmt, headers, "remembered"
            except CsvImportError:
                pass  # stale memory: fall through to auto-detect
    rows, used, fmt, headers = parse_generic(text, errors=errors)
    return rows, used, fmt, headers, "auto"

def _incoming(row: BankRow, account: str,
              bank_account: str) -> Transaction:
    return Transaction(
        date=row.date, description=row.description,
        postings=[Posting(bank_account, row.amount),
                  Posting(account, -row.amount)])

def _classify(rows, accounts, tree, bank_account):
    matcher = ConflictMatcher(tree.transactions, bank_account)
    return [matcher.classify(
        i, _incoming(row, accounts[i], bank_account),
        check_number=row.check_number)
        for i, row in enumerate(rows)]

def preview_import(text: str, journal_path, rules: Rules, *,
                   filename: str | None = None, mapping=None,
                   date_format=None, config_dir=None,
                   bank_account: str = DEFAULT_BANK_ACCOUNT) -> dict:
    """Categorised preview; writes nothing, remembers nothing.
    Exact duplicates are marked duplicate/include=False;
    conflicts stay included pending a 1-4 choice."""
    journal_path = Path(journal_path)
    row_errors: list = []
    rows, used, fmt, headers, source = _parse(
        text, filename, mapping, date_format, config_dir,
        errors=row_errors)
    tree = load_journal_tree(journal_path)
    txns = tree.transactions
    cat = Categoriser(rules, _learned(txns, bank_account))
    categorised = [_categorise(cat, row) for row in rows]
    classes = _classify(rows, [c[0] for c in categorised], tree,
                        bank_account)
    out, duplicates, low, uncategorised = [], 0, 0, 0
    conflicts = []
    for index, (row, (account, src, confidence), cls) in enumerate(
            zip(rows, categorised, classes)):
        duplicate = cls["kind"] == "exact"
        conflict = cls["conflict"]
        if conflict:
            conflicts.append(conflict)
        duplicates += duplicate
        low += confidence < LOW_CONFIDENCE and not duplicate
        uncategorised += src == "uncategorized" and not duplicate
        out.append({
            "index": index, "date": row.date.isoformat(),
            "description": row.description,
            "amount": str(row.amount.amount),
            "balance": (str(row.balance.amount)
                        if row.balance else None),
            "check_number": row.check_number,
            "account": account, "category": account,
            "source": src, "confidence": confidence,
            "low_confidence": confidence < LOW_CONFIDENCE,
            "duplicate": duplicate,
            "conflict": conflict,
            "existing_index": cls["existing_index"],
            "include": not duplicate})
    candidates = account_candidates(txns, rules)
    return {"filename": sanitize_filename(filename),
            "headers": headers, "mapping": used,
            "mapping_source": source, "date_format": fmt,
            "bank_account": bank_account, "rows": out,
            "accounts": candidates, "categories": candidates,
            "errors": row_errors, "conflicts": conflicts,
            "conflict_count": len(conflicts),
            "exact_duplicates": duplicates,
            "skipped_includes": tree.skipped_includes,
            "catch_all": DEFAULT_ACCOUNT,
            "rules_default": rules.default_account,
            "counts": {"rows": len(out), "duplicates": duplicates,
                       "low_confidence": low,
                       "uncategorised": uncategorised,
                       "errors": len(row_errors),
                       "to_import": len(out) - duplicates}}

def confirm_import(text: str, journal_path, rules: Rules, *,
                   org_root, filename=None, mapping=None,
                   date_format=None, overrides=None,
                   learn_rules: bool = False, source_file=None,
                   bank_account: str = DEFAULT_BANK_ACCOUNT,
                   conflict_resolutions=None,
                   on_conflict: str | None = None) -> dict:
    """Write the confirmed import. overrides {index:{account,
    include}}; conflict_resolutions {index:{choice 1-4,
    modified}} or on_conflict skip|replace|add as a default.
    Unresolved conflicts raise import-conflict-unresolved and
    write nothing (cancel/chooser path)."""
    journal_path, org_root = Path(journal_path), Path(org_root)
    config_dir = org_root / "config"
    row_errors: list = []
    rows, used, fmt, headers, _src = _parse(
        text, filename, mapping, date_format, config_dir,
        errors=row_errors)
    if row_errors:  # hard errors: write nothing, report all
        first = row_errors[0]
        raise CsvImportError(
            first["code"],
            f"{first['message']} (+{len(row_errors) - 1} more "
            f"row errors; fix and re-import)"
            if len(row_errors) > 1 else first["message"])
    if on_conflict not in (None, "skip", "replace", "add", "ask"):
        raise CsvImportError("import-conflict-resolution",
                             "on_conflict must be skip, replace, "
                             "add or ask")
    try:
        resolutions = normalize_resolutions(conflict_resolutions)
    except ConflictError as exc:
        raise CsvImportError(exc.code, str(exc)) from exc
    preview = preview_import(text, journal_path, rules,
                             filename=filename, mapping=used,
                             date_format=fmt,
                             bank_account=bank_account)
    overrides = overrides or {}
    accounts, included = [], {}
    for info in preview["rows"]:
        over = overrides.get(info["index"],
                             overrides.get(str(info["index"]), {}))
        if isinstance(over, str):
            over = {"account": over}
        account = (over.get("account") or over.get("category")
                   or info["account"]).strip()
        included[info["index"]] = over.get("include") is not False
        if included[info["index"]] and (
                not valid_account(account)
                or account == bank_account):
            raise CsvImportError(
                "csv-bad-category",
                f"row {info['index'] + 1}: invalid account")
        accounts.append(account)
    tree = load_journal_tree(journal_path)
    incoming = {i: _incoming(row, accounts[i], bank_account)
                for i, row in enumerate(rows)}
    classes = _classify(rows, accounts, tree, bank_account)
    try:
        plan = resolve_plan(classes, incoming, tree.transactions,
                            bank_account, resolutions=resolutions,
                            on_conflict=on_conflict,
                            included=included)
    except ConflictError as exc:
        raise CsvImportError(exc.code, str(exc)) from exc
    if plan["unresolved"]:
        raise CsvImportError(
            "import-conflict-unresolved",
            f"{len(plan['unresolved'])} duplicate conflict(s) "
            "need a choice: 1 keep existing, 2 new replaces, "
            "3 modify values, 4 not a duplicate; nothing written")
    try:
        applied = write_plan(tree, plan["appends"],
                             plan["replacements"])
    except ConflictError as exc:
        raise CsvImportError(exc.code, str(exc)) from exc
    archived_to = None
    if source_file:
        from ..services.import_files import archive_import_file
        archived_to = archive_import_file(org_root, source_file)
    import_id = "imp-" + secrets.token_hex(8)
    manifest_dir = config_dir / "imports"
    manifest_dir.mkdir(parents=True, exist_ok=True)
    main_text = journal_path.read_text(encoding="utf-8") \
        if journal_path.is_file() else ""
    appended_blocks = [b for f in applied["files"]
                       for b in f["appended"]]
    main_backup = applied["backups"].get(
        str(journal_path.resolve()))
    atomic_write(manifest_dir / f"{import_id}.json", json.dumps({
        "import_id": import_id, "filename":
        sanitize_filename(filename),
        "count": plan["summary"]["imported"],
        "blocks": appended_blocks, "files": applied["files"],
        "summary": plan["summary"],
        "journal_sha256": hashlib.sha256(
            main_text.encode()).hexdigest(),
        "backup": Path(main_backup).name if main_backup else None,
        "backups": applied["backups"],
        "source_file": source_file, "archived_to": archived_to,
        "undone": False}, indent=2))
    remember_mapping(config_dir, headers, filename, used, fmt)
    imported_txns = plan["appends"] + list(
        plan["replacements"].values())
    learned = _learn(org_root, imported_txns, rules) \
        if learn_rules else 0
    summary = plan["summary"]
    return {"import_id": import_id, **{
                k: summary[k] for k in
                ("imported", "appended", "replaced", "modified",
                 "kept_existing", "added_not_duplicate",
                 "conflicts", "excluded")},
            "exact_duplicates": summary["exact_skipped"],
            "conflict_summary": summary,
            "skipped_duplicates": summary["exact_skipped"]
            + summary["kept_existing"],
            "uncategorised": preview["counts"]["uncategorised"],
            "learned_rules": learned, "mapping_remembered": True,
            "source_file": source_file, "archived_to": archived_to,
            "mapping": used, "date_format": fmt,
            "undo_available": applied["changed"]}
