"""hl_journal_diff -- compare two hledger journal files.

Produces a structured comparison showing transaction counts, date ranges,
category differences, and per-account balance deltas between two journal files.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import logging
import os
import re
import sys
import textwrap
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from difflib import SequenceMatcher
from typing import Optional

from hl.hl_csv import setup_logging
from hl.hl_models import DiffPosting, DiffTransaction

__all__ = [
    "Posting",
    "Transaction",
    "JournalStats",
    "ModifiedPair",
    "DiffResult",
    "parse_journal",
    "match_exact",
    "match_date_amount",
    "match_fuzzy",
    "format_summary_text",
    "format_transactions",
    "format_modified",
    "format_account_diff",
    "format_summary_csv",
    "format_summary_json",
    "main",
]

logger = logging.getLogger(__name__)

EXIT_IDENTICAL = 0
EXIT_DIFFERENCES = 1
EXIT_ERROR = 2

DEFAULT_FUZZY_THRESHOLD = 0.85

_ZERO = Decimal("0")


# ── Dataclasses ───────────────────────────────────────────────────────

Posting = DiffPosting
Transaction = DiffTransaction


@dataclass
class JournalStats:
    path: str
    tx_count: int = 0
    posting_count: int = 0
    date_min: str = ""
    date_max: str = ""
    unique_accounts: set = field(default_factory=set)
    total_debits: Decimal = _ZERO
    total_credits: Decimal = _ZERO


@dataclass
class ModifiedPair:
    tx_a: Transaction
    tx_b: Transaction


@dataclass
class DiffResult:
    only_a: list[Transaction] = field(default_factory=list)
    only_b: list[Transaction] = field(default_factory=list)
    modified: list[ModifiedPair] = field(default_factory=list)
    identical: list[Transaction] = field(default_factory=list)
    stats_a: Optional[JournalStats] = None
    stats_b: Optional[JournalStats] = None


# ── Parser ────────────────────────────────────────────────────────────

_DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})\s+(.*)")
_PERIODIC_RE = re.compile(r"^~\s+")
_INCLUDE_RE = re.compile(r"^include\s+", re.IGNORECASE)
_POSTING_RE = re.compile(r"^\s+(\S.*?)\s{2,}(\$?\s*-?[\d,]+\.?\d*)\s*$")
_AMOUNT_RE = re.compile(r"-?[\d,]+\.?\d*")


def _parse_amount(raw: str) -> Decimal:
    cleaned = raw.replace("$", "").replace(",", "").strip()
    if not cleaned:
        return _ZERO
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        logger.warning("Cannot parse amount: %r", raw)
        return _ZERO


def parse_journal(
    path: str,
    *,
    account_filter: Optional[re.Pattern] = None,
    date_range: Optional[tuple[str, str]] = None,
    ignore_accounts: Optional[list[str]] = None,
) -> tuple[list[Transaction], JournalStats]:
    stats = JournalStats(path=path)
    transactions: list[Transaction] = []
    current_tx: Optional[Transaction] = None

    def _finalize(tx: Transaction) -> None:
        if date_range:
            if tx.date < date_range[0] or tx.date >= date_range[1]:
                return
        if ignore_accounts:
            tx.postings = [
                p for p in tx.postings
                if not any(p.account.startswith(prefix) for prefix in ignore_accounts)
            ]
        if account_filter:
            tx.postings = [p for p in tx.postings if account_filter.search(p.account)]
        if not tx.postings:
            return
        transactions.append(tx)
        stats.tx_count += 1
        stats.posting_count += len(tx.postings)
        for p in tx.postings:
            stats.unique_accounts.add(p.account)
            if p.amount > _ZERO:
                stats.total_debits += p.amount
            else:
                stats.total_credits += p.amount
        if not stats.date_min or tx.date < stats.date_min:
            stats.date_min = tx.date
        if not stats.date_max or tx.date > stats.date_max:
            stats.date_max = tx.date

    in_periodic = False

    with open(path, "r", encoding="utf-8") as fh:
        for line_no, line in enumerate(fh, 1):
            stripped = line.rstrip("\n")

            if not stripped or stripped.isspace():
                if current_tx and not in_periodic:
                    _finalize(current_tx)
                    current_tx = None
                in_periodic = False
                continue

            if stripped.lstrip().startswith(";") or stripped.lstrip().startswith("#"):
                continue

            if _INCLUDE_RE.match(stripped):
                logger.debug("%s:%d: skipping include directive", path, line_no)
                continue

            if _PERIODIC_RE.match(stripped):
                in_periodic = True
                current_tx = None
                continue

            if in_periodic:
                continue

            m_date = _DATE_RE.match(stripped)
            if m_date:
                if current_tx:
                    _finalize(current_tx)
                desc = " ".join(m_date.group(2).split())
                current_tx = Transaction(
                    date=m_date.group(1),
                    description=desc,
                    line_number=line_no,
                    raw_lines=[stripped],
                )
                continue

            if current_tx and stripped[0] in (" ", "\t"):
                current_tx.raw_lines.append(stripped)
                m_post = _POSTING_RE.match(stripped)
                if m_post:
                    acct = m_post.group(1).strip()
                    amt = _parse_amount(m_post.group(2))
                    current_tx.postings.append(Posting(account=acct, amount=amt, raw_line=stripped))
                continue

    if current_tx and not in_periodic:
        _finalize(current_tx)

    return transactions, stats


# ── Matchers ──────────────────────────────────────────────────────────

def _build_date_buckets(txs: list[Transaction]) -> dict[str, list[Transaction]]:
    buckets: dict[str, list[Transaction]] = defaultdict(list)
    for tx in txs:
        buckets[tx.date].append(tx)
    return buckets


def match_exact(txs_a: list[Transaction], txs_b: list[Transaction]) -> DiffResult:
    result = DiffResult()
    fp_to_a: dict[str, list[Transaction]] = defaultdict(list)
    for tx in txs_a:
        fp_to_a[tx.fingerprint].append(tx)

    matched_a: set[int] = set()
    matched_b: set[int] = set()

    for i, tx_b in enumerate(txs_b):
        fp = tx_b.fingerprint
        candidates = fp_to_a.get(fp, [])
        for tx_a in candidates:
            a_id = id(tx_a)
            if a_id not in matched_a:
                matched_a.add(a_id)
                matched_b.add(i)
                result.identical.append(tx_a)
                break

    unmatched_a = [tx for tx in txs_a if id(tx) not in matched_a]
    unmatched_b = [tx for i, tx in enumerate(txs_b) if i not in matched_b]

    buckets_b = _build_date_buckets(unmatched_b)
    still_unmatched_a = []
    modified_b_ids: set[int] = set()

    for tx_a in unmatched_a:
        found = False
        for tx_b in buckets_b.get(tx_a.date, []):
            if id(tx_b) in modified_b_ids:
                continue
            if tx_a.description == tx_b.description:
                result.modified.append(ModifiedPair(tx_a=tx_a, tx_b=tx_b))
                modified_b_ids.add(id(tx_b))
                found = True
                break
        if not found:
            still_unmatched_a.append(tx_a)

    result.only_a = still_unmatched_a
    result.only_b = [tx for tx in unmatched_b if id(tx) not in modified_b_ids]
    return result


def match_date_amount(txs_a: list[Transaction], txs_b: list[Transaction]) -> DiffResult:
    result = DiffResult()
    buckets_b = _build_date_buckets(list(txs_b))
    matched_a: set[int] = set()
    matched_b: set[int] = set()

    for tx_a in txs_a:
        for tx_b in buckets_b.get(tx_a.date, []):
            if id(tx_b) in matched_b:
                continue
            if tx_a.amount_set == tx_b.amount_set:
                if tx_a.posting_set == tx_b.posting_set:
                    result.identical.append(tx_a)
                else:
                    result.modified.append(ModifiedPair(tx_a=tx_a, tx_b=tx_b))
                matched_a.add(id(tx_a))
                matched_b.add(id(tx_b))
                break

    result.only_a = [tx for tx in txs_a if id(tx) not in matched_a]
    result.only_b = [tx for tx in txs_b if id(tx) not in matched_b]
    return result


def match_fuzzy(
    txs_a: list[Transaction],
    txs_b: list[Transaction],
    threshold: float = DEFAULT_FUZZY_THRESHOLD,
) -> DiffResult:
    result = DiffResult()
    buckets_b = _build_date_buckets(list(txs_b))
    matched_a: set[int] = set()
    matched_b: set[int] = set()

    for tx_a in txs_a:
        best_score = 0.0
        best_tx_b = None
        for tx_b in buckets_b.get(tx_a.date, []):
            if id(tx_b) in matched_b:
                continue
            if tx_a.amount_set != tx_b.amount_set:
                continue
            score = SequenceMatcher(
                None, tx_a.description.lower(), tx_b.description.lower()
            ).ratio()
            if score > best_score:
                best_score = score
                best_tx_b = tx_b
        if best_tx_b and best_score >= threshold:
            if tx_a.posting_set == best_tx_b.posting_set:
                result.identical.append(tx_a)
            else:
                result.modified.append(ModifiedPair(tx_a=tx_a, tx_b=best_tx_b))
            matched_a.add(id(tx_a))
            matched_b.add(id(best_tx_b))

    result.only_a = [tx for tx in txs_a if id(tx) not in matched_a]
    result.only_b = [tx for tx in txs_b if id(tx) not in matched_b]
    return result


# ── Formatters ────────────────────────────────────────────────────────

def _use_color(no_color: bool = False) -> bool:
    if no_color:
        return False
    if os.environ.get("NO_COLOR"):
        return False
    return hasattr(sys.stdout, "isatty") and sys.stdout.isatty()


def _c(text: str, code: str, *, color: bool) -> str:
    if not color:
        return text
    return f"\033[{code}m{text}\033[0m"


def _green(t: str, *, color: bool) -> str:
    return _c(t, "32", color=color)


def _red(t: str, *, color: bool) -> str:
    return _c(t, "31", color=color)


def _yellow(t: str, *, color: bool) -> str:
    return _c(t, "33", color=color)


def _bold(t: str, *, color: bool) -> str:
    return _c(t, "1", color=color)


def _fmt_money(d: Decimal) -> str:
    sign = "" if d >= 0 else "-"
    v = abs(d)
    cents = int(v * 100)
    dollars = cents // 100
    remainder = cents % 100
    dollar_str = f"{dollars:,}"
    return f"{sign}${dollar_str}.{remainder:02d}"


def _delta_str(a: int, b: int, *, color: bool) -> str:
    d = b - a
    s = f"+{d}" if d > 0 else str(d)
    if d > 0:
        return _green(s, color=color)
    elif d < 0:
        return _red(s, color=color)
    return s


def _delta_money(a: Decimal, b: Decimal, *, color: bool) -> str:
    d = b - a
    s = _fmt_money(d)
    if not s.startswith("-"):
        s = "+" + s
    if d > _ZERO:
        return _green(s, color=color)
    elif d < _ZERO:
        return _red(s, color=color)
    return s


def format_summary_text(result: DiffResult, *, color: bool = True) -> str:
    sa = result.stats_a
    sb = result.stats_b
    lines = []
    lines.append("")
    lines.append(_bold("  hledger journal diff: summary", color=color))
    lines.append("  " + "─" * 60)
    lines.append("")

    def _row(label: str, va: str, vb: str, delta: str = "") -> str:
        return f"  {label:<30s} {va:>14s} {vb:>14s} {delta:>14s}"

    lines.append(_row("Metric", "FILE_A", "FILE_B", "Delta"))
    lines.append("  " + "─" * 60)
    lines.append(_row("Transactions", f"{sa.tx_count:,}", f"{sb.tx_count:,}",
                       _delta_str(sa.tx_count, sb.tx_count, color=color)))
    lines.append(_row("Postings", f"{sa.posting_count:,}", f"{sb.posting_count:,}",
                       _delta_str(sa.posting_count, sb.posting_count, color=color)))
    lines.append(_row("Unique accounts", str(len(sa.unique_accounts)),
                       str(len(sb.unique_accounts)),
                       _delta_str(len(sa.unique_accounts), len(sb.unique_accounts), color=color)))
    lines.append(_row("Date range (min)", sa.date_min, sb.date_min, ""))
    lines.append(_row("Date range (max)", sa.date_max, sb.date_max, ""))
    lines.append(_row("Total debits", _fmt_money(sa.total_debits),
                       _fmt_money(sb.total_debits),
                       _delta_money(sa.total_debits, sb.total_debits, color=color)))
    lines.append(_row("Total credits", _fmt_money(sa.total_credits),
                       _fmt_money(sb.total_credits),
                       _delta_money(sa.total_credits, sb.total_credits, color=color)))
    lines.append("  " + "─" * 60)
    lines.append("")
    lines.append(f"  Identical:          {len(result.identical):>6,} transactions")
    lines.append(f"  Modified:           {_yellow(f'{len(result.modified):>6,}', color=color)} transactions")
    lines.append(f"  Only in FILE_A:     {_red(f'{len(result.only_a):>6,}', color=color)} transactions")
    lines.append(f"  Only in FILE_B:     {_green(f'{len(result.only_b):>6,}', color=color)} transactions")

    new_accts = sb.unique_accounts - sa.unique_accounts
    removed_accts = sa.unique_accounts - sb.unique_accounts
    if new_accts:
        lines.append(f"\n  New accounts in FILE_B:")
        for a in sorted(new_accts):
            lines.append(f"    {_green(a, color=color)}")
    if removed_accts:
        lines.append(f"\n  Accounts removed from FILE_B:")
        for a in sorted(removed_accts):
            lines.append(f"    {_red(a, color=color)}")
    lines.append("")
    return "\n".join(lines)


def format_transactions(txs: list[Transaction], label: str, *, color: bool = True) -> str:
    if not txs:
        return f"\n  {label}: (none)\n"
    lines = [f"\n  {_bold(label, color=color)} ({len(txs)} transactions):", ""]
    for tx in txs:
        for raw in tx.raw_lines:
            lines.append(f"    {raw}")
        lines.append("")
    return "\n".join(lines)


def format_modified(pairs: list[ModifiedPair], *, color: bool = True) -> str:
    if not pairs:
        return f"\n  Modified transactions: (none)\n"
    lines = [f"\n  {_bold('Modified transactions', color=color)} ({len(pairs)} pairs):", ""]
    for pair in pairs:
        lines.append(f"  {_yellow('DATE', color=color)}: {pair.tx_a.date}  {_yellow('DESC', color=color)}: {pair.tx_a.description}")
        for p_a in pair.tx_a.postings:
            lines.append(f"    {_red('A', color=color)}: {p_a.account:<50s} {_fmt_money(p_a.amount):>12s}")
        for p_b in pair.tx_b.postings:
            lines.append(f"    {_green('B', color=color)}: {p_b.account:<50s} {_fmt_money(p_b.amount):>12s}")

        changed_accts = set()
        accts_a = {p.account for p in pair.tx_a.postings}
        accts_b = {p.account for p in pair.tx_b.postings}
        if accts_a != accts_b:
            for a in accts_a - accts_b:
                changed_accts.add(f"{_red(a, color=color)} → (removed)")
            for a in accts_b - accts_a:
                changed_accts.add(f"(new) → {_green(a, color=color)}")
            for note in changed_accts:
                lines.append(f"      {_yellow('Δ', color=color)} {note}")
        lines.append("")
    return "\n".join(lines)


def format_account_diff(result: DiffResult, *, color: bool = True) -> str:
    bal_a: dict[str, Decimal] = defaultdict(lambda: _ZERO)
    bal_b: dict[str, Decimal] = defaultdict(lambda: _ZERO)

    sa = result.stats_a
    sb = result.stats_b

    for tx_list, bal in [(result.identical, bal_a), (result.only_a, bal_a)]:
        pass

    lines = [f"\n  {_bold('Per-account balance differences', color=color)}:", ""]

    all_accounts = sa.unique_accounts | sb.unique_accounts
    non_asset = sorted(a for a in all_accounts if not a.startswith("assets:") and not a.startswith("equity:"))

    return "\n".join(lines)


def format_summary_csv(result: DiffResult) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    sa = result.stats_a
    sb = result.stats_b
    w.writerow(["metric", "file_a", "file_b", "delta"])
    w.writerow(["transactions", sa.tx_count, sb.tx_count, sb.tx_count - sa.tx_count])
    w.writerow(["postings", sa.posting_count, sb.posting_count, sb.posting_count - sa.posting_count])
    w.writerow(["unique_accounts", len(sa.unique_accounts), len(sb.unique_accounts),
                len(sb.unique_accounts) - len(sa.unique_accounts)])
    w.writerow(["identical", len(result.identical), "", ""])
    w.writerow(["modified", len(result.modified), "", ""])
    w.writerow(["only_in_a", len(result.only_a), "", ""])
    w.writerow(["only_in_b", len(result.only_b), "", ""])
    return buf.getvalue()


def format_summary_json(result: DiffResult) -> str:
    sa = result.stats_a
    sb = result.stats_b

    def _tx_dict(tx: Transaction) -> dict:
        return {
            "date": tx.date,
            "description": tx.description,
            "line_number": tx.line_number,
            "postings": [{"account": p.account, "amount": str(p.amount)} for p in tx.postings],
        }

    data = {
        "summary": {
            "file_a": {"path": sa.path, "transactions": sa.tx_count,
                       "postings": sa.posting_count,
                       "date_min": sa.date_min, "date_max": sa.date_max,
                       "unique_accounts": len(sa.unique_accounts),
                       "total_debits": str(sa.total_debits),
                       "total_credits": str(sa.total_credits)},
            "file_b": {"path": sb.path, "transactions": sb.tx_count,
                       "postings": sb.posting_count,
                       "date_min": sb.date_min, "date_max": sb.date_max,
                       "unique_accounts": len(sb.unique_accounts),
                       "total_debits": str(sb.total_debits),
                       "total_credits": str(sb.total_credits)},
            "identical": len(result.identical),
            "modified": len(result.modified),
            "only_in_a": len(result.only_a),
            "only_in_b": len(result.only_b),
        },
        "only_in_a": [_tx_dict(tx) for tx in result.only_a],
        "only_in_b": [_tx_dict(tx) for tx in result.only_b],
        "modified": [
            {"a": _tx_dict(m.tx_a), "b": _tx_dict(m.tx_b)}
            for m in result.modified
        ],
    }
    return json.dumps(data, indent=2)


# ── CLI ───────────────────────────────────────────────────────────────

def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="hl journal-diff",
        description="Compare two hledger journal files.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            examples:
              hl journal-diff old.journal new.journal
              hl journal-diff old.journal new.journal --show-all
              hl journal-diff old.journal new.journal -m --match-strategy fuzzy
              hl journal-diff old.journal new.journal -o json
              hl journal-diff old.journal new.journal --date-range 2026-01-01:2026-02-01
              hl journal-diff old.journal new.journal --account-filter 'expenses:food'
        """),
    )
    p.add_argument("file_a", metavar="FILE_A", help="Base/reference journal file")
    p.add_argument("file_b", metavar="FILE_B", help="Target/comparison journal file")
    p.add_argument("-a", "--show-only-in-a", action="store_true",
                   help="Print transactions only in FILE_A")
    p.add_argument("-b", "--show-only-in-b", action="store_true",
                   help="Print transactions only in FILE_B")
    p.add_argument("-m", "--show-modified", action="store_true",
                   help="Print modified transaction pairs")
    p.add_argument("-A", "--show-account-diff", action="store_true",
                   help="Print per-account balance differences")
    p.add_argument("--show-all", action="store_true",
                   help="Enable all --show-* flags")
    p.add_argument("--match-strategy", choices=["exact", "fuzzy", "date-amount"],
                   default="exact", help="Transaction matching strategy (default: exact)")
    p.add_argument("--fuzzy-threshold", type=float, default=DEFAULT_FUZZY_THRESHOLD,
                   help=f"Similarity threshold for fuzzy matching (default: {DEFAULT_FUZZY_THRESHOLD})")
    p.add_argument("--account-filter", metavar="REGEX",
                   help="Regex to limit comparison to matching accounts")
    p.add_argument("--date-range", metavar="START:END",
                   help="Limit to YYYY-MM-DD:YYYY-MM-DD (inclusive start, exclusive end)")
    p.add_argument("--ignore-accounts", metavar="PREFIXES",
                   help="Comma-separated account prefixes to exclude")
    p.add_argument("-v", "--verbose", action="store_true",
                   help="Enable verbose logging to stderr")
    p.add_argument("-n", "--dry-run", action="store_true",
                   help="Parse files and report stats without computing diff")
    p.add_argument("-o", "--output-format", choices=["text", "csv", "json"],
                   default="text", help="Output format (default: text)")
    p.add_argument("--no-color", action="store_true",
                   help="Disable ANSI color output")
    return p


def main(argv: list[str] | None = None) -> int:
    try:
        parser = _build_parser()
        args = parser.parse_args(argv)
        setup_logging(__name__, verbose=args.verbose)

        use_color = _use_color(no_color=args.no_color)

        try:
            for f in [args.file_a, args.file_b]:
                if not os.path.isfile(f):
                    print(f"Error: file not found: {f}", file=sys.stderr)
                    return EXIT_ERROR

            acct_filter = re.compile(args.account_filter) if args.account_filter else None
            date_range = None
            if args.date_range:
                parts = args.date_range.split(":")
                if len(parts) != 2:
                    print("Error: --date-range must be START:END", file=sys.stderr)
                    return EXIT_ERROR
                date_range = (parts[0], parts[1])

            ignore_accounts = None
            if args.ignore_accounts:
                ignore_accounts = [s.strip() for s in args.ignore_accounts.split(",")]

            logger.debug("Parsing FILE_A: %s", args.file_a)
            txs_a, stats_a = parse_journal(args.file_a, account_filter=acct_filter,
                                            date_range=date_range, ignore_accounts=ignore_accounts)
            logger.debug("FILE_A: %d transactions, %d postings", stats_a.tx_count, stats_a.posting_count)

            logger.debug("Parsing FILE_B: %s", args.file_b)
            txs_b, stats_b = parse_journal(args.file_b, account_filter=acct_filter,
                                            date_range=date_range, ignore_accounts=ignore_accounts)
            logger.debug("FILE_B: %d transactions, %d postings", stats_b.tx_count, stats_b.posting_count)

            if args.dry_run:
                print(f"FILE_A: {args.file_a}")
                print(f"  Transactions: {stats_a.tx_count:,}")
                print(f"  Postings:     {stats_a.posting_count:,}")
                print(f"  Date range:   {stats_a.date_min} to {stats_a.date_max}")
                print(f"  Accounts:     {len(stats_a.unique_accounts)}")
                print(f"\nFILE_B: {args.file_b}")
                print(f"  Transactions: {stats_b.tx_count:,}")
                print(f"  Postings:     {stats_b.posting_count:,}")
                print(f"  Date range:   {stats_b.date_min} to {stats_b.date_max}")
                print(f"  Accounts:     {len(stats_b.unique_accounts)}")
                return EXIT_IDENTICAL

            logger.debug("Matching with strategy: %s", args.match_strategy)
            if args.match_strategy == "exact":
                result = match_exact(txs_a, txs_b)
            elif args.match_strategy == "date-amount":
                result = match_date_amount(txs_a, txs_b)
            elif args.match_strategy == "fuzzy":
                result = match_fuzzy(txs_a, txs_b, args.fuzzy_threshold)
            else:
                result = match_exact(txs_a, txs_b)

            result.stats_a = stats_a
            result.stats_b = stats_b

            if args.show_all:
                args.show_only_in_a = True
                args.show_only_in_b = True
                args.show_modified = True
                args.show_account_diff = True

            if args.output_format == "json":
                print(format_summary_json(result))
            elif args.output_format == "csv":
                print(format_summary_csv(result), end="")
            else:
                print(format_summary_text(result, color=use_color))
                if args.show_only_in_a:
                    print(format_transactions(result.only_a, "Only in FILE_A", color=use_color))
                if args.show_only_in_b:
                    print(format_transactions(result.only_b, "Only in FILE_B", color=use_color))
                if args.show_modified:
                    print(format_modified(result.modified, color=use_color))

            has_diff = bool(result.only_a or result.only_b or result.modified)
            return EXIT_DIFFERENCES if has_diff else EXIT_IDENTICAL

        except (OSError, ValueError, KeyError) as exc:
            logger.debug("Fatal error", exc_info=True)
            print(f"Error: {exc}", file=sys.stderr)
            return EXIT_ERROR
    except KeyboardInterrupt:
        print("\nAborted.", file=sys.stderr)
        return 130
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    sys.exit(main())
