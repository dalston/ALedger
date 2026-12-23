"""csv_import.pipeline — preview / confirm / undo for imports.
Preview writes nothing. Confirm re-parses/re-dedupes, backs up,
validates the new journal text BEFORE appending atomically,
remembers mapping, archives source to imported/, learns rules
only with learn_rules=True. Undo removes exactly one confirm.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import shutil
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from ..categorize import KEYWORD_TABLE, Categoriser
from ..core.atomic import atomic_write, backup_file

def _backup(journal_path):
    return backup_file(journal_path, style="stamp-bak")
from ..journal import (Posting, Transaction, parse_file,
                       parse_journal, render_transaction)
from ..rules import DEFAULT_ACCOUNT, Rules, generate_rules_text, \
    learn_mappings, parse_rules
from .generic import (BankRow, CsvImportError, csv_headers,
                      parse_generic, sanitize_filename)
from .mapping_memory import load_remembered_mapping, remember_mapping

__all__ = ["DEFAULT_BANK_ACCOUNT", "LOW_CONFIDENCE", "preview_import",
           "confirm_import", "undo_import", "account_candidates",
           "category_candidates", "valid_account"]

DEFAULT_BANK_ACCOUNT = "assets:bank:checking"
LOW_CONFIDENCE = 0.8
_ACCOUNT_RE = re.compile(
    r"^[A-Za-z][A-Za-z0-9_-]*(:[A-Za-z0-9][A-Za-z0-9_-]*)*$")
_IMPORT_ID_RE = re.compile(r"^imp-[0-9a-f]{16}$")

def valid_account(account) -> bool:
    return isinstance(account, str) and len(account) <= 120 \
        and bool(_ACCOUNT_RE.match(account.strip()))

def _journal_txns(journal_path: Path):
    return parse_file(journal_path) if journal_path.is_file() else []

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
        slug = re.sub(r"[^a-z0-9]+", "-",
                      raw.lower()).strip("-")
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

def preview_import(text: str, journal_path, rules: Rules, *,
                   filename: str | None = None, mapping=None,
                   date_format=None, config_dir=None,
                   bank_account: str = DEFAULT_BANK_ACCOUNT) -> dict:
    """Categorised preview; writes nothing, remembers nothing."""
    journal_path = Path(journal_path)
    row_errors: list = []
    rows, used, fmt, headers, source = _parse(
        text, filename, mapping, date_format, config_dir,
        errors=row_errors)
    txns = _journal_txns(journal_path)
    cat = Categoriser(rules, _learned(txns, bank_account))
    seen = {(t.date, t.description, p.money.amount)
            for t in txns for p in t.postings
            if p.account == bank_account and p.money is not None}
    out, duplicates, low, uncategorised = [], 0, 0, 0
    for index, row in enumerate(rows):
        account, src, confidence = _categorise(cat, row)
        key = (row.date, row.description, row.amount.amount)
        duplicate = key in seen
        seen.add(key)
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
            "duplicate": duplicate, "include": not duplicate})
    return {
        "filename": sanitize_filename(filename), "headers": headers,
        "mapping": used, "mapping_source": source,
        "date_format": fmt, "bank_account": bank_account,
        "rows": out, "accounts": account_candidates(txns, rules),
        # Legacy alias (pre-Account terminology).
        "categories": account_candidates(txns, rules),
        "errors": row_errors,
        "catch_all": DEFAULT_ACCOUNT, "rules_default": rules.default_account,
        "counts": {"rows": len(out), "duplicates": duplicates,
                   "low_confidence": low,
                   "uncategorised": uncategorised,
                   "errors": len(row_errors),
                   "to_import": len(out) - duplicates}}

def _append(journal_path: Path, txns: list[Transaction]) -> str:
    existing = journal_path.read_text(encoding="utf-8") \
        if journal_path.is_file() else ""
    body = "\n\n".join(render_transaction(t) for t in txns)
    new_text = (existing.rstrip("\n") + "\n\n" + body + "\n") \
        if existing.strip() else (body + "\n")
    parse_journal(new_text)  # validate BEFORE write: never poison
    atomic_write(journal_path, new_text)
    return new_text

def _learn(org_root: Path, txns, rules: Rules) -> int:
    """Merge learned rules; caller checked explicit permission."""
    mappings = learn_mappings(
        txns, existing_rules=rules, min_count=1,
        confirmed={t.description for t in txns})
    if not mappings:
        return 0
    path = org_root / "rules" / "learned.rules"
    merged: dict[str, tuple[str, int]] = {}
    if path.is_file():
        for rule in parse_rules(
                path.read_text(encoding="utf-8")).rules:
            if not rule.regex:
                merged[rule.pattern] = (rule.account, 0)
    merged.update(mappings)
    atomic_write(path, generate_rules_text(
        merged, source="web import (explicitly confirmed)"))
    return len(mappings)

def confirm_import(text: str, journal_path, rules: Rules, *,
                   org_root, filename=None, mapping=None,
                   date_format=None, overrides=None,
                   learn_rules: bool = False, source_file=None,
                   bank_account: str = DEFAULT_BANK_ACCOUNT) -> dict:
    """Write the confirmed import. overrides {index:{account,
    include}}; learn_rules explicit, off by default; source_file
    archives to imported/ on success, undo restores it."""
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
    preview = preview_import(text, journal_path, rules,
                             filename=filename, mapping=used,
                             date_format=fmt, bank_account=bank_account)
    overrides = overrides or {}
    txns: list[Transaction] = []
    excluded = 0
    for row, info in zip(rows, preview["rows"]):
        over = overrides.get(info["index"],
                             overrides.get(str(info["index"]), {}))
        if isinstance(over, str):
            over = {"account": over}
        if info["duplicate"]:
            continue
        if over.get("include") is False:
            excluded += 1
            continue
        account = (over.get("account") or over.get("category")
                   or info["account"]).strip()
        if not valid_account(account) or account == bank_account:
            raise CsvImportError(
                "csv-bad-category",
                f"row {info['index'] + 1}: invalid account")
        txns.append(Transaction(
            date=row.date, description=row.description,
            postings=[Posting(bank_account, row.amount),
                      Posting(account, -row.amount)]))
    backup = _backup(journal_path) if txns else None
    new_text = _append(journal_path, txns) if txns else (
        journal_path.read_text(encoding="utf-8")
        if journal_path.is_file() else "")
    archived_to = None
    if source_file:
        from ..services.import_files import archive_import_file
        archived_to = archive_import_file(org_root, source_file)
    import_id = "imp-" + secrets.token_hex(8)
    manifest_dir = config_dir / "imports"
    manifest_dir.mkdir(parents=True, exist_ok=True)
    atomic_write(manifest_dir / f"{import_id}.json", json.dumps({
        "import_id": import_id, "filename":
        sanitize_filename(filename), "count": len(txns),
        "blocks": [render_transaction(t) for t in txns],
        "journal_sha256": hashlib.sha256(
            new_text.encode()).hexdigest(),
        "backup": backup.name if backup else None,
        "source_file": source_file, "archived_to": archived_to,
        "undone": False}, indent=2))
    remember_mapping(config_dir, headers, filename, used, fmt)
    learned = _learn(org_root, txns, rules) if learn_rules else 0
    counts = preview["counts"]
    return {"import_id": import_id, "imported": len(txns),
            "skipped_duplicates": counts["duplicates"],
            "excluded": excluded,
            "uncategorised": counts["uncategorised"],
            "learned_rules": learned, "mapping_remembered": True,
            "source_file": source_file,
            "archived_to": archived_to,
            "mapping": used, "date_format": fmt,
            "undo_available": bool(txns)}

def undo_import(org_root, journal_path, import_id: str) -> dict:
    """Remove exactly one confirmed import's transactions."""
    if not _IMPORT_ID_RE.match(import_id or ""):
        raise CsvImportError("import-bad-id", "invalid import id")
    org_root, journal_path = Path(org_root), Path(journal_path)
    path = org_root / "config" / "imports" / f"{import_id}.json"
    if not path.is_file():
        raise CsvImportError("import-not-found",
                             "no such import to undo")
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if manifest.get("undone"):
        raise CsvImportError("import-already-undone",
                             "this import was already undone")
    blocks = manifest.get("blocks") or []
    if not blocks:
        raise CsvImportError("import-nothing-to-undo",
                             "that import added no transactions")
    text = journal_path.read_text(encoding="utf-8") \
        if journal_path.is_file() else ""
    new_text = text
    for block in blocks:  # last occurrence; all-or-nothing
        pos = new_text.rfind(block)
        if pos < 0:
            raise CsvImportError(
                "import-undo-conflict",
                "journal changed since import; undo refused, "
                "nothing removed")
        new_text = new_text[:pos] + new_text[pos + len(block):]
    new_text = re.sub(r"\n{3,}", "\n\n", new_text).strip("\n")
    new_text = new_text + "\n" if new_text else ""
    _backup(journal_path)
    atomic_write(journal_path, new_text)
    manifest["undone"] = True
    atomic_write(path, json.dumps(manifest, indent=2))
    restored = None
    if manifest.get("archived_to"):
        from ..services.import_files import restore_import_file
        restored = restore_import_file(
            org_root, manifest["archived_to"])
    return {"import_id": import_id, "removed": len(blocks),
            "restored_file": restored}
