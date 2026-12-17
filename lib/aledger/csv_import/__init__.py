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
from ..core.atomic import atomic_write, backup_file
from ..core.money import Money
from ..journal import (Posting, Transaction, clean_description,
                       parse_file, parse_journal,
                       render_transaction)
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


def _dedupe_keys(journal_path: Path, bank_account: str):
    """(date, description, amount) of existing bank postings."""
    if not journal_path.is_file():
        return set()
    return {(txn.date, txn.description, p.money.amount)
            for txn in parse_file(journal_path)
            for p in txn.postings
            if p.account == bank_account and p.money is not None}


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
               date_format: str | None = None) -> dict:
    """Import a bank CSV (Prosperity or generic) into the journal.

    Preview (write=False, default) categorises every row —
    rules -> learned (journal history) -> keyword, with source
    and confidence — and writes nothing. Write backs up the
    journal, appends balanced transactions atomically, dedupes
    on (date, description, amount), and archives the CSV.
    learn_rules=True returns generated .rules text in the result;
    it never writes a rules file (explicit permission upstream).
    """
    csv_path, journal_path = Path(path), Path(journal_path)
    rows = _rows_for(csv_path.read_text(encoding="utf-8-sig"),
                     mapping, date_format)
    txns = parse_file(journal_path) if journal_path.is_file() else []
    cat = Categoriser(rules, _learned(txns, bank_account))
    seen = _dedupe_keys(journal_path, bank_account)
    preview, new_txns, skipped, uncategorised = [], [], 0, 0
    for row in rows:
        c = cat.categorise(row.description)
        key = (row.date, row.description, row.amount.amount)
        duplicate = key in seen
        seen.add(key)
        preview.append({"date": row.date.isoformat(),
                        "description": row.description,
                        "amount": str(row.amount),
                        "account": c.account, "category": c.account,
                        "source": c.source,
                        "confidence": c.confidence,
                        "duplicate": duplicate})
        if duplicate:
            skipped += 1
            continue
        uncategorised += c.source == "uncategorized"
        from .pipeline import valid_account
        if not valid_account(c.account):
            raise CsvImportError(
                "csv-bad-category",
                f"row {len(preview)}: invalid account from rules")
        new_txns.append(Transaction(
            date=row.date, description=row.description,
            postings=[Posting(bank_account, row.amount),
                      Posting(c.account, -row.amount)]))
    result: dict = {"rows": len(rows), "imported": len(new_txns),
                    "skipped_duplicates": skipped,
                    "uncategorised": uncategorised,
                    "preview": preview, "backup": None,
                    "archived_to": None, "learned_rules": None}
    if learn_rules:
        result["learned_rules"] = generate_rules_text(
            learn_mappings(new_txns, existing_rules=rules,
                           min_count=min_learn_count),
            source=f"import {csv_path.name}")
    if not write:
        return result
    if new_txns:
        if journal_path.is_file():
            backup = backup_file(journal_path, style="stamp-bak")
            result["backup"] = str(backup)
        existing = journal_path.read_text(encoding="utf-8") \
            if journal_path.is_file() else ""
        body = "\n\n".join(render_transaction(t) for t in new_txns)
        new_text = (existing.rstrip("\n") + "\n\n" + body + "\n") \
            if existing.strip() else (body + "\n")
        parse_journal(new_text)  # validate BEFORE write
        atomic_write(journal_path, new_text)
    target_dir = Path(archive_dir) if archive_dir is not None \
        else journal_path.parent.parent / "imported"
    result["archived_to"] = str(_archive_csv(csv_path, target_dir))
    return result
