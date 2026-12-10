"""Review routing for the staged import pipeline.

Routes classified transactions based on confidence scores:
- Auto-approve high-confidence matches (no user interaction).
- Present low-confidence / unmatched items for manual review.
- Preserve SKIPPED status from dedup stage.

Provides both automatic routing and an interactive TTY review UI.
"""
from __future__ import annotations

import logging
import sys
from decimal import Decimal

from hl.hl_pipeline import Confidence, ImportRun, ReviewStatus, TransactionRecord

__all__ = ['auto_route', 'review_summary', 'interactive_review']

logger = logging.getLogger(__name__)


# ── Auto-routing ────────────────────────────────────────────────────────

def auto_route(run: ImportRun, threshold: float = 0.85) -> None:
    """Auto-approve transactions with confidence at or above *threshold*.

    Transactions already marked SKIPPED (e.g. journal duplicates from the
    dedup stage) are left untouched.  Everything else either gets APPROVED
    (score >= threshold) or stays PENDING for manual review.

    Appends ``'review'`` to ``run.stages_completed`` (idempotent).
    """
    for txn in run.transactions:
        if txn.review_status == ReviewStatus.SKIPPED:
            continue
        if txn.confidence_score >= threshold:
            txn.review_status = ReviewStatus.APPROVED
    if 'review' not in run.stages_completed:
        run.stages_completed.append('review')


# ── Summary ─────────────────────────────────────────────────────────────

def review_summary(run: ImportRun) -> str:
    """Return a human-readable summary of review routing decisions.

    Example output::

        43 auto-approved, 7 need review, 2 skipped (52 total)
    """
    approved = sum(
        1 for t in run.transactions
        if t.review_status == ReviewStatus.APPROVED
    )
    pending = sum(
        1 for t in run.transactions
        if t.review_status == ReviewStatus.PENDING
    )
    skipped = sum(
        1 for t in run.transactions
        if t.review_status == ReviewStatus.SKIPPED
    )
    corrected = sum(
        1 for t in run.transactions
        if t.review_status == ReviewStatus.CORRECTED
    )
    total = len(run.transactions)
    parts = []
    if approved:
        parts.append(f'{approved} auto-approved')
    if pending:
        parts.append(f'{pending} need review')
    if corrected:
        parts.append(f'{corrected} corrected')
    if skipped:
        parts.append(f'{skipped} skipped')
    if not parts:
        parts.append('0 transactions')
    return f'{", ".join(parts)} ({total} total)'


# ── Interactive Review ──────────────────────────────────────────────────

_HEADER_FMT = '{:<4} {:<12} {:>10}  {:<30}  {}'
_ROW_FMT = '{:<4} {:<12} {:>10}  {:<30}  {}'


def _format_amount(amount: Decimal) -> str:
    """Format a Decimal as a dollar amount."""
    return f'${amount:,.2f}'


def _truncate(text: str, width: int) -> str:
    if len(text) <= width:
        return text
    return text[:width - 3] + '...'


def _print_table(pending_txns: list[TransactionRecord],
                 approved_count: int) -> None:
    """Print the review table header and pending transactions."""
    print(f'\nImport Review — {len(pending_txns)} transactions need '
          f'attention ({approved_count} auto-approved)\n')
    print(_HEADER_FMT.format('#', 'Date', 'Amount', 'Category', 'Description'))
    print('-' * 90)
    for i, txn in enumerate(pending_txns, 1):
        cat = txn.account or 'expenses:uncategorized'
        if txn.confidence in (Confidence.LLM_LOW, Confidence.UNMATCHED):
            cat += ' ?'
        desc = txn.raw_description or txn.description
        if getattr(txn, 'is_manual_overlap', False):
            desc = '(MANUAL) ' + desc
        print(_ROW_FMT.format(
            i,
            txn.date,
            _format_amount(txn.amount),
            _truncate(cat, 30),
            _truncate(desc, 40),
        ))
    print()


def _pick_account(accounts: list[str], prompt_text: str = 'Account: ') -> str:
    """Simple account picker — accepts partial match or exact input."""
    while True:
        try:
            choice = input(prompt_text).strip()
        except EOFError:
            return ''
        if not choice:
            continue
        lower = choice.lower()
        matches = [a for a in accounts if lower in a.lower()]
        if len(matches) == 1:
            return matches[0]
        if choice in accounts:
            return choice
        if matches:
            for m in matches[:10]:
                print(f'  {m}')
            if len(matches) > 10:
                print(f'  ... and {len(matches) - 10} more')
            continue
        print(f'  No match for "{choice}". Try again.')


def _review_single(txn: TransactionRecord, idx: int,
                   accounts: list[str]) -> str:
    """Review a single transaction interactively.

    Returns the action taken: 'accept', 'skip', 'categorize', 'quit'.
    """
    cat = txn.account or 'expenses:uncategorized'
    desc = txn.raw_description or txn.description
    print(f'  #{idx}  {txn.date}  {_format_amount(txn.amount)}  '
          f'{cat}  {_truncate(desc, 50)}')
    if getattr(txn, 'is_manual_overlap', False):
        print('  (replaces manual entry)')
        if getattr(txn, 'manual_note', ''):
            print(f'  orig-note: {txn.manual_note}')

    while True:
        try:
            key = input('  [a]ccept  [c]ategorize  [s]kip  [q]uit+save > ').strip().lower()
        except (EOFError, KeyboardInterrupt):
            return 'quit'
        if key in ('a', 'accept'):
            txn.review_status = ReviewStatus.APPROVED
            return 'accept'
        if key in ('s', 'skip'):
            txn.review_status = ReviewStatus.SKIPPED
            return 'skip'
        if key in ('c', 'categorize'):
            new_acct = _pick_account(accounts)
            if new_acct:
                txn.user_correction = new_acct
                txn.review_status = ReviewStatus.CORRECTED
                return 'categorize'
        if key in ('q', 'quit'):
            return 'quit'


def interactive_review(run: ImportRun, accounts: list[str]) -> None:
    """Present PENDING transactions to the user for approval/correction.

    **TTY mode** (stdin is a terminal): shows a table and per-transaction
    prompts with ``[A]ccept all / [a]ccept / [c]ategorize / [s]kip /
    [q]uit+save`` keys.

    **Pipe mode** (stdin is not a terminal): iterates through pending
    transactions with simple ``y/n/ACCOUNT`` prompts.

    Updates ``review_status`` and ``user_correction`` on each
    ``TransactionRecord`` in place.
    """
    pending = [t for t in run.transactions
               if t.review_status == ReviewStatus.PENDING]
    if not pending:
        print('No transactions need review.')
        return

    approved_count = sum(
        1 for t in run.transactions
        if t.review_status == ReviewStatus.APPROVED
    )
    is_tty = hasattr(sys.stdin, 'isatty') and sys.stdin.isatty()

    if is_tty:
        _interactive_review_tty(pending, approved_count, accounts)
    else:
        _interactive_review_pipe(pending, accounts)


def _interactive_review_tty(
    pending: list[TransactionRecord],
    approved_count: int,
    accounts: list[str],
) -> None:
    """TTY interactive review with table display."""
    _print_table(pending, approved_count)

    print('[A]ccept all  [a]ccept  [c]ategorize  [s]kip  [q]uit+save')
    try:
        first = input('> ').strip()
    except (EOFError, KeyboardInterrupt):
        print('\nAborted.', file=sys.stderr)
        return

    if first.upper() == 'A':
        for txn in pending:
            txn.review_status = ReviewStatus.APPROVED
        print(f'Approved all {len(pending)} transactions.')
        return

    for i, txn in enumerate(pending, 1):
        if i == 1 and first:
            key = first.lower()
            if key in ('a', 'accept'):
                txn.review_status = ReviewStatus.APPROVED
            elif key in ('s', 'skip'):
                txn.review_status = ReviewStatus.SKIPPED
            elif key in ('c', 'categorize'):
                new_acct = _pick_account(accounts)
                if new_acct:
                    txn.user_correction = new_acct
                    txn.review_status = ReviewStatus.CORRECTED
            elif key in ('q', 'quit'):
                return
            continue

        action = _review_single(txn, i, accounts)
        if action == 'quit':
            return


def _interactive_review_pipe(
    pending: list[TransactionRecord],
    accounts: list[str],
) -> None:
    """Non-TTY review: line-by-line y/n/account."""
    for txn in pending:
        cat = txn.account or 'expenses:uncategorized'
        desc = txn.raw_description or txn.description
        print(f'{txn.date}  {_format_amount(txn.amount)}  {cat}  {desc}')
        try:
            line = input('y/n/account> ').strip()
        except EOFError:
            return
        lower = line.lower()
        if lower in ('y', 'yes'):
            txn.review_status = ReviewStatus.APPROVED
        elif lower in ('n', 'no'):
            txn.review_status = ReviewStatus.SKIPPED
        elif line:
            matched = [a for a in accounts if lower in a.lower()]
            if len(matched) == 1:
                txn.user_correction = matched[0]
                txn.review_status = ReviewStatus.CORRECTED
            elif line in accounts:
                txn.user_correction = line
                txn.review_status = ReviewStatus.CORRECTED
            else:
                txn.review_status = ReviewStatus.SKIPPED


# ── CLI ─────────────────────────────────────────────────────────────────

def _build_parser():
    """Build argument parser for standalone use."""
    import argparse
    parser = argparse.ArgumentParser(
        prog='hl_import_review',
        description='Review routing for import pipeline.',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='''examples:
  python -m hl.hl_import_review --state-csv cache/state.csv
  python -m hl.hl_import_review --state-csv cache/state.csv --threshold 0.90
''',
    )
    parser.add_argument('--state-csv', required=True,
                        help='Path to state CSV from a previous stage')
    parser.add_argument('--threshold', type=float, default=0.85,
                        help='Confidence threshold for auto-approval (default: 0.85)')
    parser.add_argument('--verbose', '-v', action='store_true')
    parser.add_argument('--dry-run', action='store_true',
                        help='Show routing decisions without modifying state')
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for review routing."""
    parser = _build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format='%(levelname)s: %(message)s',
    )

    try:
        from pathlib import Path
        run = ImportRun.from_state_csv(Path(args.state_csv))
    except FileNotFoundError:
        print(f'Error: Cannot read {args.state_csv}: file not found',
              file=sys.stderr)
        return 1
    except (OSError, ValueError) as exc:
        print(f'Error: Cannot read {args.state_csv}: {exc}',
              file=sys.stderr)
        return 1

    auto_route(run, threshold=args.threshold)
    print(review_summary(run))

    if args.dry_run:
        return 0

    pending = [t for t in run.transactions
               if t.review_status == ReviewStatus.PENDING]
    if pending:
        accounts: list[str] = []
        interactive_review(run, accounts)

    return 0


if __name__ == '__main__':
    sys.exit(main())
