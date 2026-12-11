"""receipts cli — EXPERIMENTAL `aledger receipt ...` front end.

  aledger receipt add FILE [--yes] [--account ACCT] [--json]
      [--amount N] [--date YYYY-MM-DD] [--description DESC]
      [--organization ID]
  aledger receipt list [--json] [--organization ID]

EXPERIMENTAL: OCR fields are heuristics — `add` always prints a
preview first and only creates a journal entry with --yes (via
entry.logic, tagged tag:receipt). The receipt file is copied into
organizations/<id>/receipts/YYYY/ under a sanitised name; identical
content (sha256) is deduped to the existing copy. YYYY comes from
the OCR/override date, else today. If tesseract is missing the
file is still stored and the coded OCR error is reported; pass
--amount/--date/--description to create the entry anyway.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
from datetime import date
from pathlib import Path

from ..core.errors import AledgerError, guard
from ..core.paths import journal_file, organization_root
from ..entry import logic as entry_logic
from ..org.flags import add_organization_argument, resolve_organization
from .ocr import ReceiptData, ReceiptError, ocr_receipt

__all__ = ["main", "build_parser", "store_receipt", "list_receipts",
           "sanitise_receipt_name", "receipts_root"]

RECEIPT_EXTENSIONS = (".png", ".jpg", ".jpeg", ".gif", ".webp",
                      ".tif", ".tiff", ".pdf", ".txt")
_SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_UNSAFE_RUN = re.compile(r"[^A-Za-z0-9._-]+")


def sanitise_receipt_name(name: object) -> str:
    """Safe bare receipt filename or ReceiptError. Traversal,
    separators, and control characters are rejected outright;
    other unsafe characters collapse to "-"."""
    raw = str(name or "")
    if not raw.strip() or any(ord(c) < 32 or ord(c) == 127
                              for c in raw) \
            or "/" in raw or "\\" in raw or ".." in raw \
            or raw.strip().startswith("."):
        raise ReceiptError(
            "receipt-bad-filename",
            "receipt filename must be a bare name, not a path",
            hint="pass e.g. receipt.jpg, with no directories")
    cleaned = _UNSAFE_RUN.sub("-", raw.strip()).strip("-.")
    cleaned = re.sub(r"-+\.", ".", cleaned)
    stem, dot, ext = cleaned.rpartition(".")
    if ".." in cleaned or not _SAFE_NAME.match(cleaned) \
            or not dot or not stem \
            or f".{ext.lower()}" not in RECEIPT_EXTENSIONS:
        raise ReceiptError(
            "receipt-bad-filename",
            "receipt filename/type is not supported",
            hint="allowed: " + " ".join(RECEIPT_EXTENSIONS))
    return f"{stem}.{ext.lower()}"


def receipts_root(organization: str,
                  root: Path | None = None) -> Path:
    """organizations/<id>/receipts (created on demand by add)."""
    return organization_root(organization, root) / "receipts"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _find_by_hash(base: Path, digest: str, size: int) -> Path | None:
    if not base.is_dir():
        return None
    for candidate in sorted(base.glob("*/*")):
        if candidate.is_file() and candidate.stat().st_size == size \
                and _sha256(candidate) == digest:
            return candidate
    return None


def store_receipt(organization: str, source: str | Path, *,
                  year: int | None = None,
                  root: Path | None = None) -> dict:
    """Copy a receipt into receipts/YYYY/ (sanitised, hash-deduped).

    Identical content already stored returns the existing path
    with deduped=True and copies nothing. A same-name/different-
    content file gets a -<hash8> suffix. Never moves the source.
    """
    src = Path(source)
    if not src.is_file():
        raise ReceiptError("receipt-not-found",
                           "receipt file does not exist",
                           hint="pass an existing receipt file path")
    name = sanitise_receipt_name(src.name)
    digest, size = _sha256(src), src.stat().st_size
    base = receipts_root(organization, root)
    existing = _find_by_hash(base, digest, size)
    if existing is not None:
        return {"path": str(existing), "deduped": True,
                "sha256": digest, "size": size}
    year_dir = base / f"{year or date.today().year:04d}"
    year_dir.mkdir(parents=True, exist_ok=True)
    target = year_dir / name
    if target.exists():
        stem, _, ext = name.rpartition(".")
        target = year_dir / f"{stem}-{digest[:8]}.{ext}"
    if target.resolve().parent != year_dir.resolve():
        raise ReceiptError("receipt-bad-filename",
                           "receipt target escapes receipts/")
    shutil.copyfile(src, target)
    return {"path": str(target), "deduped": False,
            "sha256": digest, "size": size}


def list_receipts(organization: str,
                  root: Path | None = None) -> list[dict]:
    """Stored receipts, oldest year first: path/name/year/size."""
    base = receipts_root(organization, root)
    out = []
    if base.is_dir():
        for path in sorted(base.glob("*/*")):
            if path.is_file():
                out.append({"path": str(path), "name": path.name,
                            "year": path.parent.name,
                            "size": path.stat().st_size})
    return out


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="aledger receipt",
        description="EXPERIMENTAL receipt storage + OCR entry")
    common = argparse.ArgumentParser(add_help=False)
    add_organization_argument(common)
    common.add_argument("--json", action="store_true",
                        help="machine-readable output")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("add", parents=[common],
                       help="store a receipt, OCR-preview it, and "
                            "with --yes create a journal entry")
    p.add_argument("file")
    p.add_argument("--yes", action="store_true",
                   help="create the journal entry (tag:receipt)")
    p.add_argument("--account", default="expenses:uncategorized",
                   help="expense account (default %(default)s)")
    p.add_argument("--amount", default=None,
                   help="override OCR amount, e.g. 12.50")
    p.add_argument("--date", default=None,
                   help="override OCR date, YYYY-MM-DD")
    p.add_argument("--description", default=None,
                   help="override OCR merchant")
    sub.add_parser("list", parents=[common],
                   help="list stored receipts")
    return parser


def _preview(data: ReceiptData | None, args) -> dict:
    return {
        "merchant": args.description
        or (data.merchant if data else None),
        "date": args.date
        or (data.date.isoformat() if data and data.date else None),
        "amount": args.amount
        or (str(data.amount)
            if data and data.amount is not None else None),
        "account": args.account}


def _run_add(args) -> int:
    organization = resolve_organization(args)
    if args.yes and not journal_file(organization).is_file():
        raise AledgerError(
            "no-journal",
            "no journal for this organization; receipt not stored")
    data: ReceiptData | None = None
    ocr_error: ReceiptError | None = None
    try:
        data = ocr_receipt(args.file)
    except ReceiptError as exc:
        if exc.code in ("receipt-not-found",):
            raise
        ocr_error = exc  # store anyway; entry needs overrides
    preview = _preview(data, args)
    year = None
    if preview["date"]:
        try:
            year = date.fromisoformat(str(preview["date"])).year
        except ValueError:
            raise AledgerError("bad-date",
                               "date must be YYYY-MM-DD") from None
    stored = store_receipt(organization, args.file, year=year)
    result = {"experimental": True, "organization": organization,
              "stored": stored, "preview": preview,
              "ocr_error": ({"code": ocr_error.code,
                             "message": ocr_error.message,
                             "hint": ocr_error.hint}
                            if ocr_error else None),
              "entry": None}
    exit_code = 0
    if args.yes:
        if not preview["amount"]:
            result["entry_error"] = (
                "no amount from OCR or --amount; entry not created "
                "(receipt is stored)")
            exit_code = 1
        else:
            created = entry_logic.add_transaction(
                organization,
                description=preview["merchant"] or "Receipt",
                account=args.account, amount=str(preview["amount"]),
                date=preview["date"], tags=["receipt"])
            result["entry"] = created["entry"]
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print("EXPERIMENTAL receipt OCR — check the preview.")
        print(f"stored: {stored['path']}"
              + (" (duplicate; already stored)"
                 if stored["deduped"] else ""))
        if ocr_error:
            print(f"aledger: {ocr_error.code}: {ocr_error.message} "
                  f"(hint: {ocr_error.hint})", file=sys.stderr)
        print(f"preview: {preview['date'] or '?'} "
              f"{preview['merchant'] or '?'} "
              f"amount={preview['amount'] or '?'} "
              f"account={preview['account']}")
        if result["entry"]:
            print(f"entry created: #{result['entry']['index']} "
                  "tag:receipt")
        elif args.yes:
            print(result["entry_error"], file=sys.stderr)
        else:
            print("no entry created; re-run with --yes to create it")
    return exit_code


def _run_list(args) -> int:
    organization = resolve_organization(args)
    receipts = list_receipts(organization)
    if args.json:
        print(json.dumps({"organization": organization,
                          "receipts": receipts}, indent=2))
    elif not receipts:
        print("(no receipts)")
    else:
        for item in receipts:
            print(f"{item['year']}/{item['name']}  "
                  f"{item['size']} bytes")
    return 0


def _run(args) -> int:
    if args.command == "add":
        return _run_add(args)
    if args.command == "list":
        return _run_list(args)
    raise AledgerError("usage",  # pragma: no cover - argparse
                       f"unknown receipt command {args.command!r}")


@guard
def main(argv: list[str] | None = None) -> int:
    try:
        return _run(build_parser().parse_args(argv))
    except ReceiptError as exc:
        hint = f" (hint: {exc.hint})" if exc.hint else ""
        print(f"aledger: {exc.code}: {exc.message}{hint}",
              file=sys.stderr)
        return exc.exit_code


if __name__ == "__main__":
    sys.exit(main())
