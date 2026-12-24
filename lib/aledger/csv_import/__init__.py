"""csv_import — bank CSV profiles + generic header mapping.

Prosperity is canonical (date,description,check_number,amount,
balance,order,category; %m/%d/%Y); any other bank CSV is parsed
by csv_import.generic (auto-detected or explicitly mapped
columns, debit/credit, detected date format). Preview/confirm/
undo for the web live in csv_import.pipeline; CLI flags in
csv_import.cli_flags. Amounts are Decimal, never float; sign is
preserved exactly as the bank wrote it.
"""
from __future__ import annotations

import csv
import io
import shutil
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from ..categorize import Categoriser
from ..core.money import Money
from ..journal import Posting, Transaction, clean_description
from ..services.import_apply import (load_journal_tree,
                                     resolve_plan, write_plan)
from ..services.import_conflicts import (ConflictError,
                                         ConflictMatcher,
                                         normalize_resolutions,
                                         valid_import_account)
from ..rules import Rules, generate_rules_text, learn_mappings
from .generic import (MAX_CSV_BYTES, BankRow, CsvImportError,
                      detect_mapping, parse_amount, parse_generic,
                      sanitize_filename)
from .pipeline import (DEFAULT_BANK_ACCOUNT, confirm_import,
                       preview_import, undo_import, _learned)

__all__ = ["BankRow", "CsvImportError", "PROSPERITY_FIELDS",
           "parse_csv", "parse_prosperity", "parse_generic",
           "detect_mapping", "import_csv", "preview_import",
           "confirm_import", "undo_import", "sanitize_filename",
           "DEFAULT_BANK_ACCOUNT", "MAX_CSV_BYTES"]

PROSPERITY_FIELDS = ("date", "description", "check_number", "amount",
                     "balance", "order", "category")
PROSPERITY_DATE_FMT = "%m/%d/%Y"


def _money(text: str) -> Money:
    cleaned = (text or "").strip()
    return Money(parse_amount(cleaned) if cleaned else Decimal(0))


def parse_csv(text: str, date_fmt: str = PROSPERITY_DATE_FMT,
              required: tuple[str, ...] = PROSPERITY_FIELDS
              ) -> list[BankRow]:
    """Parse Prosperity CSV text. Raises ValueError on bad input."""
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    if reader.fieldnames is None:
        raise ValueError("CSV has no header row")
    missing = [f for f in required if f not in reader.fieldnames]
    if missing:
        raise ValueError(f"missing CSV columns: {missing}")
    rows: list[BankRow] = []
    try:
        raw_rows = list(enumerate(reader, 2))
    except csv.Error as exc:
        raise CsvImportError("csv-bad-format",
                             f"CSV unreadable: {exc}") from exc
    for lineno, raw in raw_rows:
        if not any((v or "").strip() for v in raw.values()
                   if isinstance(v, str)):
            continue
        try:
            day = datetime.strptime(
                (raw["date"] or "").strip(), date_fmt).date()
        except ValueError as exc:
            raise ValueError(f"line {lineno}: bad date") from exc
        balance = _money(raw["balance"]) \
            if (raw.get("balance") or "").strip() else None
        check = clean_description(raw.get("check_number") or "")
        desc = clean_description(raw.get("description") or "") or (
            f"Check {check}" if check else "Bank transaction")
        rows.append(BankRow(
            date=day,
            description=desc,
            check_number=check,
            amount=_money(raw.get("amount") or "0"),
            balance=balance,
            order=(raw.get("order") or "").strip(),
            account=(raw.get("category") or "").strip()))
    return rows


def parse_prosperity(path: str | Path) -> list[BankRow]:
    """Parse a Prosperity Bank CSV file."""
    return parse_csv(Path(path).read_text(encoding="utf-8-sig"))


def _rows_for(text: str, mapping=None, date_format=None):
    """Prosperity profile when its header is present, else the
    generic header-mapped parser (explicit mapping forces it)."""
    first = text.lstrip("\ufeff").splitlines()[:1]
    headers = [h.strip() for h in first[0].split(",")] if first else []
    if mapping is None and date_format is None and all(
            f in headers for f in PROSPERITY_FIELDS):
        return parse_csv(text)
    rows, _used, _fmt, _headers = parse_generic(
        text, mapping, date_format)
    return rows


def _archive_csv(csv_path: Path, archive_dir: Path) -> Path:
    """Move the CSV into the archive dir (never copy); a name
    clash gets a -1, -2, ... suffix."""
    archive_dir.mkdir(parents=True, exist_ok=True)
    target = archive_dir / sanitize_filename(csv_path.name)
    n = 1
    while target.exists():
        target = archive_dir / f"{target.stem}-{n}{target.suffix}"
        n += 1
    shutil.move(str(csv_path), str(target))
    return target


def import_csv(path: str | Path, journal_path: str | Path,
               rules: Rules, write: bool = False,
               learn_rules: bool = False, *,
               bank_account: str = DEFAULT_BANK_ACCOUNT,
               archive_dir: str | Path | None = None,
               min_learn_count: int = 2, mapping=None,
               date_format: str | None = None,
               on_conflict: str = "skip",
               conflict_resolutions=None, chooser=None) -> dict:
    """Import a bank CSV (Prosperity or generic) into the journal.

    Preview (write=False) categorises + classifies every row
    exact/conflict/clean and writes nothing. Exact duplicates
    auto-skip (counted); conflicts follow on_conflict:
    skip (keep existing, default — legacy/headless safe),
    replace (new replaces), add (not a duplicate), or ask
    (chooser callable, else terminal chooser on a TTY, else
    skip + report). Cancel from the chooser writes/archives
    nothing. Write backs up touched journal files, applies
    appends+replacements atomically with re-parse, archives
    the CSV. learn_rules returns .rules text, never writes it.
    """
    if on_conflict not in ("skip", "replace", "add", "ask"):
        raise CsvImportError("import-conflict-resolution",
                             "on_conflict must be skip, replace, "
                             "add or ask")
    csv_path, journal_path = Path(path), Path(journal_path)
    rows = _rows_for(csv_path.read_text(encoding="utf-8-sig"),
                     mapping, date_format)
    tree = load_journal_tree(journal_path)
    cat = Categoriser(rules, _learned(tree.transactions,
                                      bank_account))
    categorised = [cat.categorise(row.description) for row in rows]
    incoming = {i: Transaction(
        date=row.date, description=row.description,
        postings=[Posting(bank_account, row.amount),
                  Posting(categorised[i].account, -row.amount)])
        for i, row in enumerate(rows)}
    matcher = ConflictMatcher(tree.transactions, bank_account)
    classes = [matcher.classify(i, incoming[i],
                                check_number=rows[i].check_number)
               for i in range(len(rows))]
    conflicts = [c["conflict"] for c in classes if c["conflict"]]
    preview, uncategorised = [], 0
    for i, (row, c, cls) in enumerate(
            zip(rows, categorised, classes)):
        duplicate = cls["kind"] == "exact"
        uncategorised += c.source == "uncategorized" \
            and not duplicate
        preview.append({"index": i, "date": row.date.isoformat(),
                        "description": row.description,
                        "amount": str(row.amount),
                        "account": c.account, "category": c.account,
                        "source": c.source,
                        "confidence": c.confidence,
                        "duplicate": duplicate,
                        "conflict": cls["conflict"],
                        "include": not duplicate})
    try:
        resolutions = normalize_resolutions(conflict_resolutions)
    except ConflictError as exc:
        raise CsvImportError(exc.code, str(exc)) from exc
    cancelled = headless_skipped = 0
    effective = on_conflict
    if write and conflicts and on_conflict == "ask" \
            and not resolutions:
        if chooser is None:
            import sys
            if sys.stdin.isatty() and sys.stdout.isatty():
                from ..services.import_chooser import \
                    choose_conflicts
                chooser = choose_conflicts
            else:  # headless ask: skip + report, never hang
                effective = "skip"
                headless_skipped = len(conflicts)
        if chooser is not None:
            chosen = chooser(conflicts)
            if chosen is None:
                cancelled = 1
            else:
                resolutions = normalize_resolutions(chosen)
    plan = resolve_plan(classes, incoming, tree.transactions,
                        bank_account, resolutions=resolutions,
                        on_conflict=effective
                        if effective != "ask" else None)
    if write and plan["unresolved"] and not cancelled:
        raise CsvImportError(
            "import-conflict-unresolved",
            f"{len(plan['unresolved'])} duplicate conflict(s) "
            "need a choice; nothing written")
    summary = plan["summary"]
    imported_txns = plan["appends"] + list(
        plan["replacements"].values())
    for txn in imported_txns:
        for posting in txn.postings:
            if posting.account != bank_account and not \
                    valid_import_account(posting.account):
                raise CsvImportError(
                    "csv-bad-category",
                    "invalid account from rules")
    result: dict = {
        "rows": len(rows),
        "imported": 0 if cancelled else summary["imported"],
        "appended": summary["appended"],
        "replaced": summary["replaced"],
        "modified": summary["modified"],
        "kept_existing": summary["kept_existing"],
        "added_not_duplicate": summary["added_not_duplicate"],
        "exact_duplicates": summary["exact_skipped"],
        "conflicts": conflicts, "conflict_count": len(conflicts),
        "conflict_summary": summary,
        "unresolved_conflicts": len(plan["unresolved"]),
        "headless_conflicts_skipped": headless_skipped,
        "cancelled": bool(cancelled),
        "skipped_duplicates": summary["exact_skipped"]
        + summary["kept_existing"],
        "uncategorised": uncategorised, "preview": preview,
        "backup": None, "backups": {}, "archived_to": None,
        "learned_rules": None}
    if learn_rules and not cancelled:
        result["learned_rules"] = generate_rules_text(
            learn_mappings(imported_txns, existing_rules=rules,
                           min_count=min_learn_count),
            source=f"import {csv_path.name}")
    if not write or cancelled:
        return result
    try:
        applied = write_plan(tree, plan["appends"],
                             plan["replacements"])
    except ConflictError as exc:
        raise CsvImportError(exc.code, str(exc)) from exc
    result["backups"] = applied["backups"]
    result["backup"] = applied["backups"].get(
        str(journal_path.resolve()))
    target_dir = Path(archive_dir) if archive_dir is not None \
        else journal_path.parent.parent / "imported"
    result["archived_to"] = str(_archive_csv(csv_path, target_dir))
    return result
