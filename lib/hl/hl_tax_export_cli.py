"""CLI: ``hl tax-export <year>`` — generate Schedule A / 1099 bundle."""
from __future__ import annotations

import argparse
import os
import sys
from decimal import Decimal, InvalidOperation

from hl.hl_journal import collect_all_transactions, resolve_journal
from hl.hl_tax_export import (
    DEFAULT_1099_ACCOUNTS,
    DEFAULT_THRESHOLD_1099,
    build_tax_bundle,
)
from hl.hl_tax_render import render_bundle

__all__ = ["main"]


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hl tax-export",
        description=(
            "Generate a tax-time export bundle for a given year: "
            "Schedule A charity, medical expenses, interest income, "
            "and 1099 candidate payees, written as CSV files plus a "
            "plain-text summary cover page."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "year",
        type=int,
        help="Tax year to export (e.g. 2025).",
    )
    parser.add_argument(
        "-f", "--journal",
        default=None,
        help="Journal file (default: $LEDGER_FILE or main.journal).",
    )
    parser.add_argument(
        "--out",
        default=None,
        help=(
            "Output directory. Default: <journal-dir>/reports/tax/<year>/"
        ),
    )
    parser.add_argument(
        "--include-receipts",
        action="store_true",
        help="Copy referenced receipt files into <out>/receipts/.",
    )
    parser.add_argument(
        "--accounts-1099",
        default=",".join(DEFAULT_1099_ACCOUNTS),
        help=(
            "Comma-separated account prefixes to scan for 1099 "
            f"candidates (default: {','.join(DEFAULT_1099_ACCOUNTS)})."
        ),
    )
    parser.add_argument(
        "--threshold",
        default=str(DEFAULT_THRESHOLD_1099),
        help=(
            "1099 reporting threshold as a decimal "
            f"(default: {DEFAULT_THRESHOLD_1099})."
        ),
    )
    parser.add_argument(
        "-q", "--quiet",
        action="store_true",
        help="Suppress non-error output.",
    )
    return parser


def _parse_threshold(value: str) -> Decimal:
    try:
        return Decimal(value)
    except (InvalidOperation, ValueError) as exc:
        raise SystemExit(
            f"hl tax-export: invalid --threshold {value!r}: {exc}",
        ) from exc


def _parse_accounts(value: str) -> tuple[str, ...]:
    parts = [p.strip() for p in value.split(",") if p.strip()]
    if not parts:
        raise SystemExit(
            "hl tax-export: --accounts-1099 must list at least one prefix",
        )
    return tuple(parts)


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.year < 1900 or args.year > 9999:
        print(
            f"[ERROR] year {args.year} out of range",
            file=sys.stderr,
        )
        return 2

    threshold = _parse_threshold(args.threshold)
    accounts_1099 = _parse_accounts(args.accounts_1099)

    try:
        journal_path = resolve_journal(args.journal)
    except SystemExit:
        raise
    except OSError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1

    journal_dir = os.path.dirname(os.path.abspath(journal_path))

    if args.out:
        out_dir = os.path.abspath(args.out)
    else:
        out_dir = os.path.join(
            journal_dir, "reports", "tax", str(args.year),
        )

    try:
        transactions = collect_all_transactions(journal_path)
    except OSError as exc:
        print(
            f"[ERROR] Failed to read journal {journal_path}: {exc}",
            file=sys.stderr,
        )
        return 1

    try:
        bundle = build_tax_bundle(
            transactions,
            args.year,
            accounts_1099=accounts_1099,
            threshold=threshold,
        )
    except (ValueError, ArithmeticError) as exc:
        print(f"[ERROR] Failed to build bundle: {exc}", file=sys.stderr)
        return 1

    try:
        result = render_bundle(
            bundle,
            out_dir,
            include_receipts=args.include_receipts,
            journal_dir=journal_dir,
        )
    except OSError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1

    if not args.quiet:
        print(f"Tax export bundle written to: {out_dir}")
        for path in result["csv_files"]:
            print(f"  {os.path.relpath(path, out_dir)}")
        print(f"  {os.path.relpath(result['summary'], out_dir)}")
        if args.include_receipts:
            copied = result["receipts_copied"]
            missing = len(result["receipts_missing"])
            print(
                f"  receipts/  ({copied} copied, "
                f"{missing} missing)"
            )
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nAborted.", file=sys.stderr)
        sys.exit(130)
    except BrokenPipeError:
        sys.exit(0)
