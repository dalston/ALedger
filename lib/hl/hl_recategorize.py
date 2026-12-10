"""hl_recategorize -- re-apply categorization rules to an hledger journal.

When you improve your rules file (add merchant matches, fix mis-categorizations,
restructure account hierarchies), those improvements only apply to future imports.
This tool retroactively re-categorizes historical transactions by re-matching
their descriptions against the current rules.

All non-balance-sheet postings are eligible for recategorization, including
expenses, income, and transfers.  Use ``--account`` to limit scope to a
specific account prefix.

It parses the journal and rules file directly -- no intermediate CSV export or
hledger import machinery is needed.
"""
from __future__ import annotations

import argparse
import logging
import os
import re
import shutil
import sys
import textwrap
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Optional

from hl.hl_csv import setup_logging, write_atomic
from hl.hl_rules_parser import (
    RuleBlock,
    has_regex_chars as _has_regex_chars,
    parse_rules_file as _parse_rules_file_canonical,
)

__all__ = [
    "Posting",
    "Transaction",
    "CategorizationRule",
    "CategoryChange",
    "Stats",
    "parse_journal",
    "parse_rules",
    "match_description",
    "compute_changes",
    "apply_changes",
    "compute_stats",
    "main",
]

CategorizationRule = RuleBlock

logger = logging.getLogger(__name__)

__version__ = "1.0.0"

_ZERO = Decimal("0")

# ── ANSI helpers ──────────────────────────────────────────────────────

_IS_TTY = sys.stdout.isatty() and not os.environ.get("NO_COLOR")


def _sgr(code: str) -> str:
    return f"\033[{code}m" if _IS_TTY else ""


BOLD = _sgr("1")
DIM = _sgr("2")
GREEN = _sgr("32")
YELLOW = _sgr("33")
RED = _sgr("31")
CYAN = _sgr("36")
MAGENTA = _sgr("35")
RESET = _sgr("0")

RULE_SINGLE = "─"
RULE_DOUBLE = "━"


# ── Data structures ───────────────────────────────────────────────────

@dataclass
class Posting:
    account: str
    amount_raw: str
    line_number: int
    indent: str = ""

    @property
    def amount(self) -> Decimal:
        cleaned = self.amount_raw.replace("$", "").replace(",", "").strip()
        try:
            return Decimal(cleaned)
        except InvalidOperation:
            return _ZERO


@dataclass
class Transaction:
    date: str
    description: str
    postings: list = field(default_factory=list)
    header_line: int = 0
    raw_lines: list = field(default_factory=list)
    status: str = ""
    code: str = ""
    comment: str = ""

    @property
    def categorizable_postings(self) -> list:
        """Postings eligible for recategorization (all non-balance-sheet accounts)."""
        return [p for p in self.postings if not p.account.startswith(("assets:", "equity:", "liabilities:"))]

    @property
    def total_amount(self) -> Decimal:
        return sum((p.amount for p in self.categorizable_postings), _ZERO)




@dataclass
class CategoryChange:
    transaction: Transaction
    posting: Posting
    old_account: str
    new_account: str
    amount: Decimal


# ── Journal parser ────────────────────────────────────────────────────

_TXN_HEADER = re.compile(
    r"^(\d{4}-\d{2}-\d{2})"
    r"(?:\s*=\s*\d{4}-\d{2}-\d{2})?"
    r"(?:\s+([*!]))?"
    r"(?:\s+\(([^)]*)\))?"
    r"\s+(.*?)$"
)
_POSTING = re.compile(
    r"^([ \t]+)"
    r"([A-Za-z][^\s]*(?::[^\s]+)*)"
    r"(?:\s{2,}(.+))?$"
)


def parse_journal(path: str) -> tuple[list[Transaction], list[str]]:
    with open(path, "r", encoding="utf-8") as f:
        lines = f.readlines()

    transactions: list[Transaction] = []
    current: Optional[Transaction] = None
    raw_block: list[str] = []

    for i, line in enumerate(lines, 1):
        stripped = line.rstrip("\n")

        header = _TXN_HEADER.match(stripped)
        if header:
            if current is not None:
                current.raw_lines = list(raw_block)
                transactions.append(current)
            current = Transaction(
                date=header.group(1),
                status=header.group(2) or "",
                code=header.group(3) or "",
                description=header.group(4).strip(),
                header_line=i,
            )
            raw_block = [line]
            continue

        if current is not None:
            posting = _POSTING.match(stripped)
            if posting:
                current.postings.append(Posting(
                    account=posting.group(2),
                    amount_raw=posting.group(3) or "",
                    line_number=i,
                    indent=posting.group(1),
                ))
                raw_block.append(line)
                continue

            if stripped.strip().startswith(";"):
                raw_block.append(line)
                continue

            if stripped.strip() == "":
                raw_block.append(line)
                current.raw_lines = list(raw_block)
                transactions.append(current)
                current = None
                raw_block = []
                continue

        raw_block.append(line)

    if current is not None:
        current.raw_lines = list(raw_block)
        transactions.append(current)

    return transactions, lines


# ── Rules parser ──────────────────────────────────────────────────────

def parse_rules(path: str) -> tuple[list[RuleBlock], str]:
    """Parse an hledger rules file using the canonical parser."""
    parsed = _parse_rules_file_canonical(path)
    default = parsed.default_account or "expenses:uncategorized"
    return parsed.rules, default


# ── Matching engine ───────────────────────────────────────────────────

def _embed_match(description: str) -> Optional[str]:
    """Try to categorize via embeddings cascade. Returns account or None.

    Lazy-imports ``hl.hl_embed`` so the module is optional. Any import or
    runtime failure logs a warning and returns ``None`` (caller falls back
    to the rules-based default).
    """
    try:
        import importlib
        hl_embed = importlib.import_module("hl.hl_embed")  # type: ignore
    except ImportError:
        logger.warning(
            "--use-embeddings requested but hl_embed is unavailable; "
            "falling back to default account"
        )
        return None
    try:
        suggest = getattr(hl_embed, "suggest_account", None)
        if suggest is None:
            return None
        return suggest(description)
    except Exception as exc:
        logger.warning("embedding lookup failed for %r: %s", description, exc)
        return None


def match_description(
    description: str,
    rules: list[RuleBlock],
    default: str,
    use_embeddings: bool = False,
) -> str:
    for rule in rules:
        if rule.matches(description):
            return rule.account
    if use_embeddings:
        suggested = _embed_match(description)
        if suggested:
            return suggested
    return default


# ── Diffing ───────────────────────────────────────────────────────────

def compute_changes(
    transactions: list[Transaction],
    rules: list[RuleBlock],
    default_account: str,
    account_filter: Optional[str] = None,
    date_begin: Optional[str] = None,
    date_end: Optional[str] = None,
    search: str = "",
    use_embeddings: bool = False,
) -> list[CategoryChange]:
    search_pat = re.compile(re.escape(search), re.IGNORECASE) if search else None
    changes: list[CategoryChange] = []
    for txn in transactions:
        if date_begin and txn.date < date_begin:
            continue
        if date_end and txn.date >= date_end:
            continue
        if search_pat and not search_pat.search(txn.description):
            continue

        new_account = match_description(
            txn.description, rules, default_account,
            use_embeddings=use_embeddings,
        )

        for posting in txn.categorizable_postings:
            if account_filter and not posting.account.startswith(account_filter):
                continue
            if posting.account != new_account:
                changes.append(CategoryChange(
                    transaction=txn,
                    posting=posting,
                    old_account=posting.account,
                    new_account=new_account,
                    amount=posting.amount,
                ))
    return changes


# ── Journal rewriter ──────────────────────────────────────────────────

def apply_changes(lines: list[str], changes: list[CategoryChange]) -> list[str]:
    change_map: dict[int, CategoryChange] = {}
    for c in changes:
        change_map[c.posting.line_number] = c

    new_lines: list[str] = []
    for i, line in enumerate(lines):
        line_num = i + 1
        if line_num in change_map:
            c = change_map[line_num]
            new_lines.append(_rewrite_posting_line(line, c.old_account, c.new_account))
        else:
            new_lines.append(line)
    return new_lines


def _rewrite_posting_line(line: str, old_account: str, new_account: str) -> str:
    idx = line.find(old_account)
    if idx == -1:
        return line

    after_account = idx + len(old_account)
    prefix = line[:idx]
    suffix = line[after_account:]

    len_diff = len(new_account) - len(old_account)
    if suffix and suffix[0] == " " and len_diff != 0:
        spaces_start = 0
        while spaces_start < len(suffix) and suffix[spaces_start] == " ":
            spaces_start += 1
        new_spaces = max(2, spaces_start - len_diff)
        suffix = " " * new_spaces + suffix[spaces_start:]

    return prefix + new_account + suffix


# ── Statistics ────────────────────────────────────────────────────────

@dataclass
class Stats:
    total_transactions: int = 0
    total_filtered: int = 0
    changes_count: int = 0
    unchanged_count: int = 0
    flow_counter: Counter = field(default_factory=Counter)
    category_delta: Counter = field(default_factory=Counter)
    total_amount_moved: Decimal = _ZERO
    elapsed_seconds: float = 0.0


def compute_stats(
    transactions: list[Transaction],
    changes: list[CategoryChange],
    account_filter: Optional[str],
    date_begin: Optional[str],
    date_end: Optional[str],
) -> Stats:
    stats = Stats()
    stats.total_transactions = len(transactions)

    filtered = transactions
    if date_begin:
        filtered = [t for t in filtered if t.date >= date_begin]
    if date_end:
        filtered = [t for t in filtered if t.date < date_end]
    stats.total_filtered = len(filtered)

    stats.changes_count = len(changes)
    stats.unchanged_count = stats.total_filtered - stats.changes_count

    for c in changes:
        key = (c.old_account, c.new_account)
        stats.flow_counter[key] += 1
        stats.category_delta[c.old_account] -= 1
        stats.category_delta[c.new_account] += 1
        stats.total_amount_moved += abs(c.amount)

    return stats


# ── Output formatting ─────────────────────────────────────────────────

def _hr(char: str = RULE_DOUBLE, width: int = 78) -> str:
    return char * width


def _fmt_money(amount: Decimal) -> str:
    return f"${amount:,.2f}"


def _fmt_pct(part: int, whole: int) -> str:
    if whole == 0:
        return "0.0%"
    return f"{part / whole * 100:.1f}%"


def _col(text: str, color: str) -> str:
    return f"{color}{text}{RESET}"


def _shorten(account: str, max_len: int) -> str:
    if len(account) <= max_len:
        return account
    parts = account.split(":")
    while len(":".join(parts)) > max_len - 1 and len(parts) > 2:
        parts = [parts[0], "…"] + parts[2:]
        if len(":".join(parts)) <= max_len:
            break
        parts = [parts[0]] + parts[2:]
    result = ":".join(parts)
    if len(result) > max_len:
        return result[: max_len - 1] + "…"
    return result


def _err(msg: str) -> None:
    print(f"  {RED}error:{RESET} {msg}", file=sys.stderr)


def print_header(args: argparse.Namespace, num_txns: int, num_rules: int) -> None:
    print()
    print(f"  {BOLD}hl recategorize v{__version__}{RESET}")
    print(f"  {_hr()}")
    print()
    print(f"  {'Source':<12} {_col(args.source, CYAN)} ({num_txns:,} transactions)")
    print(f"  {'Rules':<12} {_col(args.rules, CYAN)} ({num_rules:,} rules)")

    mode_label = args.mode
    if args.dry_run:
        mode_label += f"  {_col('[dry run]', YELLOW)}"
    elif args.mode == "replace" and args.backup:
        mode_label += f"  (backup → {args.source}.bak)"
    print(f"  {'Mode':<12} {mode_label}")

    if args.account:
        print(f"  {'Filter':<12} account = {_col(args.account, MAGENTA)}")
    if args.date_begin:
        print(f"  {'From':<12} {args.date_begin}")
    if args.date_end:
        print(f"  {'Until':<12} {args.date_end}")
    print()


def print_progress(label: str, detail: str = "") -> None:
    tail = f" {DIM}{detail}{RESET}" if detail else ""
    print(f"  {label} …{tail}", end="", flush=True)


def print_done() -> None:
    print(f" {GREEN}done{RESET}")


def print_results(stats: Stats, changes: list[CategoryChange], args: argparse.Namespace) -> None:
    print()
    print(f"  {BOLD}RESULTS{RESET}")
    print(f"  {_hr()}")
    print()

    w = 30
    print(f"  {'Transactions processed':<{w}} {stats.total_filtered:>7,}")
    pct = _fmt_pct(stats.changes_count, stats.total_filtered)
    color = GREEN if stats.changes_count > 0 else DIM
    print(f"  {'Categories changed':<{w}} {color}{stats.changes_count:>7,}{RESET}  ({pct})")
    print(f"  {'Categories unchanged':<{w}} {stats.unchanged_count:>7,}")
    print(f"  {'Total amount moved':<{w}} {_fmt_money(stats.total_amount_moved):>12}")
    print()

    if stats.flow_counter:
        print(f"  {BOLD}Top category changes:{RESET}")
        print()
        for (old, new), count in stats.flow_counter.most_common(10):
            amt = sum(
                abs(c.amount) for c in changes
                if c.old_account == old and c.new_account == new
            )
            old_short = _shorten(old, 30)
            new_short = _shorten(new, 30)
            print(f"    {DIM}{old_short:<30}{RESET}  →  {GREEN}{new_short:<30}{RESET}  {count:>4}  ({_fmt_money(amt)})")
        print()

    if stats.category_delta:
        print(f"  {BOLD}Net category impact:{RESET}")
        print()
        for cat, delta in sorted(stats.category_delta.items(), key=lambda x: x[1]):
            sign = "+" if delta > 0 else ""
            color = GREEN if delta > 0 else RED if delta < 0 else DIM
            cat_short = _shorten(cat, 40)
            print(f"    {cat_short:<40}  {color}{sign}{delta} txns{RESET}")
        print()


def print_footer(stats: Stats, args: argparse.Namespace, output_path: Optional[str]) -> None:
    print(f"  {_hr(RULE_SINGLE)}")

    if args.dry_run:
        print(f"  {YELLOW}Dry run — no files modified.{RESET}")
    elif output_path:
        print(f"  {GREEN}Output written{RESET}  {output_path}")
        if args.mode == "replace" and args.backup:
            print(f"  {'Backup':<16}{args.source}.bak")

    print(f"  {'Elapsed':<16}{stats.elapsed_seconds:.2f}s")
    print()


def print_verbose_changes(changes: list[CategoryChange]) -> None:
    if not changes:
        return
    print()
    print(f"  {BOLD}Changed transactions:{RESET}")
    print()
    for c in changes:
        desc = c.transaction.description[:55]
        print(
            f"    {CYAN}{c.transaction.date}{RESET}  {desc:<55}  {_fmt_money(abs(c.amount)):>10}"
        )
        print(
            f"             {RED}{_shorten(c.old_account, 35)}{RESET}"
            f"  →  {GREEN}{_shorten(c.new_account, 35)}{RESET}"
        )
    print()


def print_diff_table(changes: list[CategoryChange]) -> None:
    if not changes:
        print(f"\n  {DIM}No category changes found.{RESET}\n")
        return

    print()
    hdr = f"  {'Date':<12}{'Description':<35}{'Amount':>10}  {'Old Category':<30}  {'New Category':<30}"
    print(f"  {BOLD}{hdr.strip()}{RESET}")
    print(f"  {'─' * 12}{'─' * 35}{'─' * 10}  {'─' * 30}  {'─' * 30}")
    for c in changes:
        desc = c.transaction.description[:33]
        print(
            f"  {c.transaction.date:<12}{desc:<35}{_fmt_money(abs(c.amount)):>10}"
            f"  {RED}{_shorten(c.old_account, 30):<30}{RESET}"
            f"  {GREEN}{_shorten(c.new_account, 30):<30}{RESET}"
        )
    print()


# ── CLI ───────────────────────────────────────────────────────────────

def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="hl recategorize",
        description=(
            "Re-apply categorization rules to an existing hledger journal.\n\n"
            "When you improve your rules file, this tool retroactively applies\n"
            "the new rules to historical transactions, fixing stale categories."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            examples:
              hl recategorize -s data/2026.journal -r rules/prosperity-checking-x0697.rules --dry-run
              hl recategorize -s data/2026.journal -r rules/prosperity-checking-x0697.rules --verbose
              hl recategorize -s data/2026.journal -r rules/prosperity-checking-x0697.rules --account expenses:uncategorized
              hl recategorize -s data/2026.journal -r rules/prosperity-checking-x0697.rules --diff --dry-run
        """),
    )
    p.add_argument("-s", "--source", required=True, help="source journal to recategorize")
    p.add_argument("-r", "--rules", required=True, help="rules file for categorization")
    p.add_argument("-o", "--output", default=None, help="output path (default: overwrite source)")
    p.add_argument(
        "--mode", choices=["replace", "append"], default="replace",
        help="write mode: replace source or append (default: replace)",
    )
    p.add_argument("--backup", action="store_true", default=True, help="create .bak before overwriting (default)")
    p.add_argument("--no-backup", action="store_false", dest="backup", help="skip backup creation")
    p.add_argument("--dry-run", action="store_true", help="preview changes without writing files")
    p.add_argument("-v", "--verbose", action="store_true", help="show each changed transaction")
    p.add_argument("--diff", action="store_true", help="show compact diff table of changes")
    p.add_argument("--date-begin", metavar="DATE", help="only process transactions on/after DATE (YYYY-MM-DD)")
    p.add_argument("--date-end", metavar="DATE", help="only process transactions before DATE (YYYY-MM-DD)")
    p.add_argument("--account", metavar="PATTERN",
                   help="only recategorize postings whose account starts with PATTERN "
                        "(all non-balance-sheet account types are eligible)")
    p.add_argument("--search", default="",
                   help="filter transactions by description text")
    p.add_argument(
        "--use-embeddings", action="store_true", default=False,
        dest="use_embeddings",
        help="fall back to embedding-based category suggestions when no "
             "regex rule matches (default: off — deterministic rebuilds)",
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return p


def validate_args(args: argparse.Namespace) -> bool:
    ok = True
    if not os.path.isfile(args.source):
        _err(f"Source journal not found: {args.source}")
        ok = False
    if not os.path.isfile(args.rules):
        _err(f"Rules file not found: {args.rules}")
        ok = False
    if args.date_begin and not re.match(r"^\d{4}-\d{2}-\d{2}$", args.date_begin):
        _err(f"Invalid --date-begin format (expected YYYY-MM-DD): {args.date_begin}")
        ok = False
    if args.date_end and not re.match(r"^\d{4}-\d{2}-\d{2}$", args.date_end):
        _err(f"Invalid --date-end format (expected YYYY-MM-DD): {args.date_end}")
        ok = False
    return ok


# ── Main ──────────────────────────────────────────────────────────────

def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    setup_logging(__name__, verbose=args.verbose)

    try:
        if not validate_args(args):
            return 1

        logger.info(
            "recategorize start source=%s rules=%s mode=%s dry_run=%s",
            args.source, args.rules, args.mode, args.dry_run,
        )

        t0 = time.monotonic()

        print_progress("Parsing journal")
        transactions, lines = parse_journal(args.source)
        print_done()

        print_progress("Parsing rules")
        rules, default_account = parse_rules(args.rules)
        print_done()

        print_header(args, len(transactions), len(rules))

        print_progress("Matching descriptions", f"{len(transactions):,} transactions × {len(rules):,} rules")
        changes = compute_changes(
            transactions, rules, default_account,
            account_filter=args.account,
            date_begin=args.date_begin,
            date_end=args.date_end,
            search=args.search,
            use_embeddings=args.use_embeddings,
        )
        print_done()

        stats = compute_stats(transactions, changes, args.account, args.date_begin, args.date_end)
        stats.elapsed_seconds = time.monotonic() - t0

        if args.verbose:
            print_verbose_changes(changes)
        if args.diff:
            print_diff_table(changes)

        print_results(stats, changes, args)

        output_path = None
        if not args.dry_run and changes:
            new_lines = apply_changes(lines, changes)
            output_path = args.output or args.source

            if args.mode == "replace":
                if args.backup:
                    backup_path = args.source + ".bak"
                    shutil.copy2(args.source, backup_path)
                    logger.info("backup created: %s", backup_path)

                def _writer(fh):
                    fh.writelines(new_lines)

                write_atomic(output_path, _writer)
                logger.info("journal written: %s (%d changes)", output_path, len(changes))

            elif args.mode == "append":
                with open(output_path, "a", encoding="utf-8") as f:
                    f.writelines(new_lines)
                logger.info("journal appended: %s (%d changes)", output_path, len(changes))

        stats.elapsed_seconds = time.monotonic() - t0
        print_footer(stats, args, output_path)

        logger.info(
            "recategorize complete changes=%d unchanged=%d elapsed=%.2fs",
            stats.changes_count, stats.unchanged_count, stats.elapsed_seconds,
        )
        return 0
    except KeyboardInterrupt:
        print("\nAborted.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
