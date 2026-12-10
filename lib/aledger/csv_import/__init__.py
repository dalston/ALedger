"""csv_import — bank CSV profiles. Prosperity is canonical.

Purpose: parse a bank CSV into normalised rows for the import pipeline.
Inputs: CSV text/path, profile name.
Outputs: list[BankRow] (date, description, check_number, amount,
  balance, order, category) — amount is Decimal, never float.
Invariants:
  - Prosperity fields: date,description,check_number,amount,balance,
    order,category ; date %m/%d/%Y.
  - Unknown columns are ignored; missing required columns raise.
  - Amount sign is preserved exactly as the bank wrote it.
"""
from __future__ import annotations

import csv
import io
import shutil
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from ..categorize import Categoriser
from ..core.atomic import atomic_write
from ..core.money import Money
from ..journal import Posting, Transaction, parse_file, render_transaction
from ..rules import Rules, generate_rules_text, learn_mappings

__all__ = ["BankRow", "PROSPERITY_FIELDS", "parse_csv", "parse_prosperity",
           "import_csv", "DEFAULT_BANK_ACCOUNT"]

DEFAULT_BANK_ACCOUNT = "assets:bank:checking"

PROSPERITY_FIELDS = ("date", "description", "check_number", "amount",
                     "balance", "order", "category")
PROSPERITY_DATE_FMT = "%m/%d/%Y"


@dataclass(frozen=True)
class BankRow:
    date: date
    description: str
    check_number: str
    amount: Money
    balance: Money | None
    order: str
    category: str


def _money(text: str) -> Money:
    cleaned = (text or "").strip().replace("$", "").replace(",", "")
    return Money(Decimal(cleaned or "0"))


def parse_csv(text: str, date_fmt: str = PROSPERITY_DATE_FMT,
              required: tuple[str, ...] = PROSPERITY_FIELDS) -> list[BankRow]:
    """Parse CSV text with a header row. Raises ValueError on bad input."""
    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames is None:
        raise ValueError("CSV has no header row")
    missing = [f for f in required if f not in reader.fieldnames]
    if missing:
        raise ValueError(f"missing CSV columns: {missing}")
    rows: list[BankRow] = []
    for lineno, raw in enumerate(reader, 2):
        try:
            d = datetime.strptime(
                (raw["date"] or "").strip(), date_fmt).date()
        except ValueError as exc:
            raise ValueError(f"line {lineno}: bad date {raw.get('date')!r}") \
                from exc
        balance = _money(raw["balance"]) if (raw.get("balance") or "").strip() \
            else None
        rows.append(BankRow(
            date=d,
            description=(raw.get("description") or "").strip(),
            check_number=(raw.get("check_number") or "").strip(),
            amount=_money(raw.get("amount") or "0"),
            balance=balance,
            order=(raw.get("order") or "").strip(),
            category=(raw.get("category") or "").strip()))
    return rows


def parse_prosperity(path: str | Path) -> list[BankRow]:
    """Parse a Prosperity Bank CSV file."""
    return parse_csv(Path(path).read_text(encoding="utf-8-sig"))


# --- import: CSV -> journal ----------------------------------------------

def _dedupe_keys(journal_path: Path, bank_account: str
                 ) -> set[tuple[date, str, Decimal]]:
    """(date, description, amount) of existing bank postings."""
    if not journal_path.is_file():
        return set()
    keys: set[tuple[date, str, Decimal]] = set()
    for txn in parse_file(journal_path):
        for p in txn.postings:
            if p.account == bank_account and p.money is not None:
                keys.add((txn.date, txn.description, p.money.amount))
    return keys


def _transaction_for_row(row: BankRow, account: str,
                         bank_account: str) -> Transaction:
    """Balanced two-posting transaction: bank amount as written,
    counter-posting the negation to the categorised account."""
    return Transaction(date=row.date, description=row.description,
                       postings=[Posting(bank_account, row.amount),
                                 Posting(account, -row.amount)])


def _archive_csv(csv_path: Path, archive_dir: Path) -> Path:
    """Move the CSV into the archive dir (never copy). A name clash
    gets a -1, -2, ... suffix."""
    archive_dir.mkdir(parents=True, exist_ok=True)
    target = archive_dir / csv_path.name
    n = 1
    while target.exists():
        target = archive_dir / f"{csv_path.stem}-{n}{csv_path.suffix}"
        n += 1
    shutil.move(str(csv_path), str(target))
    return target


def import_csv(path: str | Path, journal_path: str | Path,
               rules: Rules, write: bool = False,
               learn_rules: bool = False, *,
               bank_account: str = DEFAULT_BANK_ACCOUNT,
               archive_dir: str | Path | None = None,
               min_learn_count: int = 2) -> dict:
    """Import a Prosperity CSV into the journal.

    Preview (write=False, the default): categorise every row, report
    counts, write nothing — the CSV stays put, the journal untouched.

    Write (write=True): back up the journal first
    (<journal>.<YYYYMMDD-HHMMSS>.bak), append new balanced
    transactions atomically, dedupe on (date, description, amount),
    and move the CSV to <organization>/imported/ (or `archive_dir`).

    learn_rules=True only learns from the newly imported transactions
    and returns the generated .rules text in the result — it never
    writes a rules file. Writing rules needs the caller's explicit
    --write (see rules_cmd.generate). Permission is the explicit
    flag; there is no auto-learning by default.

    Returns counts: rows, imported, skipped_duplicates,
    uncategorised (among rows to import), plus preview entries,
    backup / archived_to paths (write mode), and learned_rules text.
    """
    csv_path = Path(path)
    journal_path = Path(journal_path)
    rows = parse_prosperity(csv_path)
    cat = Categoriser(rules)
    seen = _dedupe_keys(journal_path, bank_account)
    preview: list[dict] = []
    new_txns: list[Transaction] = []
    skipped = 0
    uncategorised = 0
    for row in rows:
        c = cat.categorise(row.description)
        key = (row.date, row.description, row.amount.amount)
        duplicate = key in seen
        if not duplicate:
            seen.add(key)
        preview.append({"date": row.date.isoformat(),
                        "description": row.description,
                        "amount": str(row.amount),
                        "account": c.account,
                        "source": c.source,
                        "duplicate": duplicate})
        if duplicate:
            skipped += 1
            continue
        if c.source == "uncategorized":
            uncategorised += 1
        new_txns.append(_transaction_for_row(row, c.account, bank_account))
    result: dict = {
        "rows": len(rows),
        "imported": len(new_txns),
        "skipped_duplicates": skipped,
        "uncategorised": uncategorised,
        "preview": preview,
        "backup": None,
        "archived_to": None,
        "learned_rules": None,
    }
    if learn_rules:
        result["learned_rules"] = generate_rules_text(
            learn_mappings(new_txns, existing_rules=rules,
                           min_count=min_learn_count),
            source=f"import {csv_path.name}")
    if not write:
        return result
    if new_txns:
        if journal_path.is_file():
            ts = datetime.now().strftime("%Y%m%d-%H%M%S")
            backup = journal_path.with_name(
                f"{journal_path.name}.{ts}.bak")
            shutil.copy2(journal_path, backup)
            result["backup"] = str(backup)
        existing = journal_path.read_text(encoding="utf-8") \
            if journal_path.is_file() else ""
        body = "\n\n".join(render_transaction(t) for t in new_txns)
        new_text = (existing.rstrip("\n") + "\n\n" + body + "\n") \
            if existing.strip() else (body + "\n")
        atomic_write(journal_path, new_text)
    target_dir = Path(archive_dir) if archive_dir is not None \
        else journal_path.parent.parent / "imported"
    result["archived_to"] = str(_archive_csv(csv_path, target_dir))
    return result
