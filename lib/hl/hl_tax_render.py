"""Render a :class:`hl.hl_tax_export.TaxBundle` to CSV + summary text.

Output layout under ``out_dir``::

    charity.csv
    medical.csv
    interest.csv
    1099_candidates.csv
    summary.txt
    receipts/                   (only when ``include_receipts=True``)
        <date>_<payee>_<basename>

Stdlib only — no PDF backend.  ``reportlab`` is intentionally not
imported; the plain-text summary is the canonical cover page.
"""
from __future__ import annotations

import csv
import os
import shutil
import sys
from typing import Iterable

from hl.hl_tax_export import PayeeAggregate, TaxBundle, aggregate_to_rows

__all__ = [
    "render_csv_files",
    "render_summary_text",
    "copy_receipts",
    "render_bundle",
]

CSV_HEADER = [
    "payee",
    "total",
    "count",
    "first_date",
    "last_date",
    "accounts",
    "receipts",
]


def _ensure_dir(path: str) -> None:
    try:
        os.makedirs(path, exist_ok=True)
    except OSError as exc:
        raise OSError(f"Cannot create output directory {path}: {exc}") from exc


def _write_csv(
    path: str, aggregates: Iterable[PayeeAggregate],
) -> None:
    rows = aggregate_to_rows(list(aggregates))
    try:
        with open(path, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=CSV_HEADER)
            writer.writeheader()
            for row in rows:
                writer.writerow(row)
    except OSError as exc:
        raise OSError(f"Failed to write {path}: {exc}") from exc


def render_csv_files(bundle: TaxBundle, out_dir: str) -> list[str]:
    """Write the four CSV section files. Return list of paths written."""
    _ensure_dir(out_dir)
    written: list[str] = []
    sections = [
        ("charity.csv", bundle.charity),
        ("medical.csv", bundle.medical),
        ("interest.csv", bundle.interest_by_payee),
        ("1099_candidates.csv", bundle.candidates_1099),
    ]
    for filename, aggregates in sections:
        path = os.path.join(out_dir, filename)
        _write_csv(path, aggregates)
        written.append(path)
    return written


def _format_currency(amount) -> str:
    return f"${amount:,.2f}"


def render_summary_text(bundle: TaxBundle, out_dir: str) -> str:
    """Write ``summary.txt`` cover page. Return the path written."""
    _ensure_dir(out_dir)
    path = os.path.join(out_dir, "summary.txt")
    lines: list[str] = []
    lines.append(f"Tax-Time Export Bundle — {bundle.year}")
    lines.append("=" * 60)
    lines.append("")
    lines.append("Section totals")
    lines.append("-" * 60)
    lines.append(
        f"  Charitable giving (Schedule A):   "
        f"{_format_currency(bundle.charity_total):>14s}  "
        f"({len(bundle.charity)} payees)"
    )
    lines.append(
        f"  Medical expenses (Schedule A):    "
        f"{_format_currency(bundle.medical_total):>14s}  "
        f"({len(bundle.medical)} payees)"
    )
    lines.append(
        f"  Interest income:                  "
        f"{_format_currency(bundle.interest_income):>14s}  "
        f"({len(bundle.interest_by_payee)} sources)"
    )
    lines.append(
        f"  1099 candidates "
        f"(>= {_format_currency(bundle.threshold_1099)}):"
        f"   {_format_currency(bundle.candidates_1099_total):>14s}  "
        f"({len(bundle.candidates_1099)} payees)"
    )
    lines.append("")
    lines.append(
        "  1099 source accounts: " + ", ".join(bundle.accounts_1099)
    )
    lines.append("")
    lines.append("Files in this bundle")
    lines.append("-" * 60)
    lines.append("  charity.csv          Itemized charitable giving")
    lines.append("  medical.csv          Itemized medical expenses")
    lines.append("  interest.csv         Interest income by source")
    lines.append("  1099_candidates.csv  Payees meeting 1099 threshold")
    lines.append("  summary.txt          This cover page")
    if bundle.receipts:
        lines.append(
            "  receipts/            Copied receipt files "
            f"({len(bundle.receipts)} referenced)"
        )
    lines.append("")
    lines.append("Top payees by section")
    lines.append("-" * 60)
    _append_section(lines, "Charity", bundle.charity)
    _append_section(lines, "Medical", bundle.medical)
    _append_section(lines, "Interest", bundle.interest_by_payee)
    _append_section(lines, "1099 Candidates", bundle.candidates_1099)

    content = "\n".join(lines) + "\n"
    try:
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(content)
    except OSError as exc:
        raise OSError(f"Failed to write {path}: {exc}") from exc
    return path


def _append_section(
    lines: list[str], title: str, aggs: list[PayeeAggregate],
    limit: int = 10,
) -> None:
    lines.append(f"  {title}:")
    if not aggs:
        lines.append("    (none)")
        lines.append("")
        return
    for agg in aggs[:limit]:
        lines.append(
            f"    {_format_currency(agg.total):>12s}  "
            f"{agg.count:>3d}x  {agg.payee}"
        )
    if len(aggs) > limit:
        lines.append(f"    ... and {len(aggs) - limit} more")
    lines.append("")


def copy_receipts(
    bundle: TaxBundle, journal_dir: str, out_dir: str,
) -> tuple[int, list[str]]:
    """Copy receipt files referenced via ``receipt:`` tags.

    Receipts are resolved relative to *journal_dir* (or absolute).
    Returns ``(copied_count, missing_paths)``.  Missing receipts emit a
    warning to stderr but do not raise.
    """
    if not bundle.receipts:
        return 0, []
    dest_dir = os.path.join(out_dir, "receipts")
    _ensure_dir(dest_dir)
    copied = 0
    missing: list[str] = []
    seen_basenames: set[str] = set()
    for section, payee, receipt in bundle.receipts:
        candidate = (
            receipt if os.path.isabs(receipt)
            else os.path.join(journal_dir, receipt)
        )
        if not os.path.isfile(candidate):
            missing.append(receipt)
            print(
                f"[WARN] Receipt not found: {receipt}",
                file=sys.stderr,
            )
            continue
        safe_payee = "".join(
            c if c.isalnum() or c in ("-", "_") else "_"
            for c in payee.replace(" ", "_")
        )[:40] or "payee"
        basename = os.path.basename(candidate)
        target_name = f"{section}_{safe_payee}_{basename}"
        # Disambiguate duplicates.
        original_target = target_name
        idx = 1
        while target_name in seen_basenames:
            stem, ext = os.path.splitext(original_target)
            target_name = f"{stem}_{idx}{ext}"
            idx += 1
        seen_basenames.add(target_name)
        target = os.path.join(dest_dir, target_name)
        try:
            shutil.copy2(candidate, target)
            copied += 1
        except OSError as exc:
            print(
                f"[WARN] Failed to copy receipt {candidate}: {exc}",
                file=sys.stderr,
            )
            missing.append(receipt)
    return copied, missing


def render_bundle(
    bundle: TaxBundle,
    out_dir: str,
    *,
    include_receipts: bool = False,
    journal_dir: str | None = None,
) -> dict:
    """Render *bundle* to *out_dir* and return a result dict."""
    csv_paths = render_csv_files(bundle, out_dir)
    summary_path = render_summary_text(bundle, out_dir)
    result = {
        "csv_files": csv_paths,
        "summary": summary_path,
        "receipts_copied": 0,
        "receipts_missing": [],
    }
    if include_receipts:
        if not journal_dir:
            journal_dir = os.getcwd()
        copied, missing = copy_receipts(bundle, journal_dir, out_dir)
        result["receipts_copied"] = copied
        result["receipts_missing"] = missing
    return result
