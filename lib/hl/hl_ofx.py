"""hl_ofx -- parse OFX/QFX/QIF bank statement files to CSV.

Converts OFX (Open Financial Exchange), QFX (Quicken Financial Exchange),
and QIF (Quicken Interchange Format) files into CSV suitable for the
hledger import pipeline.

OFX/QFX are XML-based formats containing ``<STMTTRN>`` transaction elements.
QIF is a line-based format using single-letter field codes (D, T, P, ^).

Usage::

    from hl.hl_ofx import parse_ofx, parse_qif, convert_to_csv, detect_format

    txns = parse_ofx("statement.ofx")
    convert_to_csv(txns, "statement.csv")
"""
from __future__ import annotations

import csv
import io
import logging
import os
import re
import sys
import tempfile
from datetime import datetime
from decimal import Decimal, InvalidOperation

__all__ = [
    "detect_format",
    "parse_ofx",
    "parse_qif",
    "convert_to_csv",
    "convert_statement_to_csv",
    "main",
]

logger = logging.getLogger(__name__)


# ── Format Detection ──────────────────────────────────────────────────


_FORMAT_EXTENSIONS = {
    ".ofx": "ofx",
    ".qfx": "ofx",
    ".qif": "qif",
    ".csv": "csv",
}


def detect_format(path: str) -> str:
    """Detect file format from extension.

    Returns ``'ofx'``, ``'qif'``, ``'csv'``, or ``'unknown'``.
    """
    ext = os.path.splitext(path)[1].lower()
    return _FORMAT_EXTENSIONS.get(ext, "unknown")


# ── OFX/QFX Parsing ──────────────────────────────────────────────────


_OFX_DATE_RE = re.compile(r"(\d{4})(\d{2})(\d{2})")


def _parse_ofx_date(raw: str) -> str:
    """Convert OFX date ``YYYYMMDD[HHmmss]`` to ISO ``YYYY-MM-DD``."""
    m = _OFX_DATE_RE.match(raw.strip())
    if not m:
        return raw.strip()[:10]
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"


def _strip_ofx_sgml_header(content: str) -> str:
    """Strip SGML header lines from OFX 1.x files, return XML portion."""
    lines = content.splitlines(keepends=True)
    xml_start = 0
    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("<?") or stripped.startswith("<OFX"):
            xml_start = i
            break
    xml_body = "".join(lines[xml_start:])
    if not xml_body.strip().startswith("<?xml"):
        xml_body = _close_ofx_tags(xml_body)
    return xml_body


def _close_ofx_tags(sgml: str) -> str:
    """Close unclosed SGML-style tags for OFX 1.x so ElementTree can parse.

    OFX 1.x uses SGML with unclosed leaf elements like ``<TRNAMT>-50.00``.
    This converts them to ``<TRNAMT>-50.00</TRNAMT>``.
    """
    tag_re = re.compile(r"<(/?)(\w+)>")
    lines = sgml.splitlines()
    result = []
    for line in lines:
        stripped = line.strip()
        if not stripped:
            result.append(line)
            continue

        tags = tag_re.findall(stripped)
        if len(tags) == 1 and tags[0][0] == "":
            tag_name = tags[0][1]
            after_tag = stripped[len(f"<{tag_name}>"):]
            if after_tag and not after_tag.startswith("<"):
                result.append(f"  <{tag_name}>{after_tag}</{tag_name}>")
                continue
        result.append(line)
    return "\n".join(result)


def parse_ofx(path: str) -> list[dict]:
    """Parse an OFX or QFX file, returning a list of transaction dicts.

    Each dict has keys: ``date``, ``amount``, ``description``, ``type``,
    ``fitid`` (unique bank ID), ``memo``.
    """
    import xml.etree.ElementTree as ET

    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        raw = fh.read()

    xml_content = _strip_ofx_sgml_header(raw)
    try:
        root = ET.fromstring(xml_content)
    except ET.ParseError:
        xml_content = _close_ofx_tags(raw)
        try:
            root = ET.fromstring(xml_content)
        except ET.ParseError as exc:
            logger.error("Cannot parse OFX file %s: %s", path, exc)
            return []

    transactions: list[dict] = []
    for elem in root.iter():
        if elem.tag.upper() == "STMTTRN":
            txn: dict = {
                "date": "",
                "amount": "",
                "description": "",
                "type": "",
                "fitid": "",
                "memo": "",
            }
            for child in elem:
                tag = child.tag.upper()
                text = (child.text or "").strip()
                if tag == "DTPOSTED":
                    txn["date"] = _parse_ofx_date(text)
                elif tag == "TRNAMT":
                    txn["amount"] = text
                elif tag == "NAME":
                    txn["description"] = text
                elif tag == "TRNTYPE":
                    txn["type"] = text
                elif tag == "FITID":
                    txn["fitid"] = text
                elif tag == "MEMO":
                    txn["memo"] = text
            if not txn["description"] and txn["memo"]:
                txn["description"] = txn["memo"]
            if txn["date"] and txn["amount"]:
                transactions.append(txn)
            else:
                logger.debug("Skipping incomplete OFX transaction: %s", txn)

    logger.info("Parsed %d transactions from OFX: %s", len(transactions), path)
    return transactions


# ── QIF Parsing ───────────────────────────────────────────────────────


_QIF_DATE_FORMATS = [
    "%m/%d/%Y",
    "%m/%d'%Y",
    "%m-%d-%Y",
    "%Y-%m-%d",
    "%m/%d/%y",
    "%d/%m/%Y",
]


def _parse_qif_date(raw: str) -> str:
    """Parse QIF date string to ISO ``YYYY-MM-DD``."""
    cleaned = raw.strip().replace("'", "/")
    for fmt in _QIF_DATE_FORMATS:
        try:
            dt = datetime.strptime(cleaned, fmt)
            return dt.strftime("%Y-%m-%d")
        except ValueError:
            continue
    return cleaned


def parse_qif(path: str) -> list[dict]:
    """Parse a QIF file, returning a list of transaction dicts.

    Each dict has keys: ``date``, ``amount``, ``description``, ``memo``,
    ``category``, ``check_num``.
    """
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        content = fh.read()

    transactions: list[dict] = []
    current: dict = {}

    for line in content.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("!"):
            continue
        code = line[0]
        value = line[1:]

        if code == "^":
            if current.get("date") and current.get("amount"):
                transactions.append(current)
            elif current:
                logger.debug("Skipping incomplete QIF record: %s", current)
            current = {}
        elif code == "D":
            current["date"] = _parse_qif_date(value)
        elif code == "T":
            current["amount"] = value.replace(",", "")
        elif code == "P":
            current["description"] = value
        elif code == "M":
            current["memo"] = value
        elif code == "L":
            current["category"] = value
        elif code == "N":
            current["check_num"] = value

    if current.get("date") and current.get("amount"):
        transactions.append(current)

    for txn in transactions:
        txn.setdefault("description", "")
        txn.setdefault("memo", "")
        txn.setdefault("category", "")
        txn.setdefault("check_num", "")
        if not txn["description"] and txn["memo"]:
            txn["description"] = txn["memo"]

    logger.info("Parsed %d transactions from QIF: %s", len(transactions), path)
    return transactions


# ── CSV Conversion ────────────────────────────────────────────────────


def convert_to_csv(
    transactions: list[dict],
    output_path: str | None = None,
) -> str:
    """Write transactions to CSV file suitable for hledger import pipeline.

    If *output_path* is ``None``, creates a temp file.
    Returns the path written.
    """
    if not transactions:
        logger.warning("No transactions to convert")
        if output_path:
            with open(output_path, "w", newline="") as fh:
                writer = csv.writer(fh)
                writer.writerow(["Date", "Description", "Amount"])
            return output_path
        fd, output_path = tempfile.mkstemp(suffix=".csv", prefix="hl_converted_")
        os.close(fd)
        with open(output_path, "w", newline="") as fh:
            writer = csv.writer(fh)
            writer.writerow(["Date", "Description", "Amount"])
        return output_path

    if output_path is None:
        fd, output_path = tempfile.mkstemp(suffix=".csv", prefix="hl_converted_")
        os.close(fd)

    with open(output_path, "w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["Date", "Description", "Amount"])
        for txn in transactions:
            writer.writerow([
                txn.get("date", ""),
                txn.get("description", ""),
                txn.get("amount", ""),
            ])

    logger.info("Wrote %d transactions to CSV: %s", len(transactions), output_path)
    return output_path


# ── High-level conversion ────────────────────────────────────────────


def convert_statement_to_csv(path: str, output_path: str | None = None) -> str:
    """Auto-detect format and convert to CSV.

    Raises ``ValueError`` if format cannot be detected or parsed.
    Returns path to the CSV file.
    """
    fmt = detect_format(path)
    if fmt == "ofx":
        txns = parse_ofx(path)
    elif fmt == "qif":
        txns = parse_qif(path)
    elif fmt == "csv":
        return path
    else:
        raise ValueError(
            f"Unknown statement format for {path!r}. "
            f"Supported: .ofx, .qfx, .qif, .csv"
        )

    if not txns:
        raise ValueError(f"No transactions parsed from {path!r}")

    return convert_to_csv(txns, output_path)


# ── CLI ───────────────────────────────────────────────────────────────


def _build_parser():
    import argparse

    p = argparse.ArgumentParser(
        prog="hl ofx",
        description="Convert OFX/QFX/QIF bank statements to CSV.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""\
examples:
  hl ofx statement.ofx                # convert OFX to CSV (auto-named)
  hl ofx statement.qif -o out.csv     # convert QIF to specific CSV file
  hl ofx statement.qfx --dry-run      # preview without writing
""",
    )
    p.add_argument("file", help="OFX, QFX, or QIF file to convert")
    p.add_argument("-o", "--output", metavar="CSV", help="Output CSV path (default: auto)")
    p.add_argument("-d", "--dry-run", action="store_true", help="Preview without writing")
    p.add_argument("-v", "--verbose", action="store_true", help="Verbose output")
    return p


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for OFX/QFX/QIF to CSV conversion."""
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.verbose:
        logging.basicConfig(level=logging.DEBUG, format="%(message)s")
    else:
        logging.basicConfig(level=logging.WARNING, format="%(message)s")

    path = args.file
    if not os.path.isfile(path):
        print(f"Error: File not found: {path}", file=sys.stderr)
        return 1

    fmt = detect_format(path)
    if fmt == "csv":
        print(f"File is already CSV: {path}")
        return 0
    if fmt == "unknown":
        print(f"Error: Unsupported format: {path}", file=sys.stderr)
        print("Supported: .ofx, .qfx, .qif", file=sys.stderr)
        return 1

    if fmt == "ofx":
        txns = parse_ofx(path)
    elif fmt == "qif":
        txns = parse_qif(path)
    else:
        print(f"Error: Unexpected format: {fmt}", file=sys.stderr)
        return 1

    if not txns:
        print(f"Error: No transactions found in {path}", file=sys.stderr)
        return 1

    print(f"Parsed {len(txns)} transactions from {fmt.upper()} file")

    if args.dry_run:
        for txn in txns[:10]:
            print(f"  {txn['date']}  {txn.get('description', '')[:40]:40s}  {txn['amount']}")
        if len(txns) > 10:
            print(f"  ... and {len(txns) - 10} more")
        return 0

    output = args.output
    if not output:
        base = os.path.splitext(path)[0]
        output = f"{base}.csv"

    csv_path = convert_to_csv(txns, output)
    print(f"Wrote {len(txns)} transactions to: {csv_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
