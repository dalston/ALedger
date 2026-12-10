#!/usr/bin/env python3
"""hl_journal — journal parsing, file resolution, and account collection.

Reads hledger plain-text journal files, follows ``include`` directives,
and produces lists of Transaction objects.

Usage as library:
    from hl.hl_journal import parse_journal, resolve_journal, collect_all_transactions

Usage from CLI:
    python -m hl.hl_journal --help
    python -m hl.hl_journal -f main.journal --summary
    python -m hl.hl_journal -f main.journal --accounts
"""

from __future__ import annotations

import argparse
import logging
import os
import re
import subprocess
import sys
import textwrap
from typing import Optional

from hl.hl_models import Posting, Transaction, format_amount, ZERO

__all__ = [
    "parse_journal",
    "resolve_journal",
    "find_all_journal_files",
    "collect_accounts",
    "collect_all_transactions",
    "recategorize_transaction",
    "split_transaction",
    "update_transaction",
    "tag_transaction",
    "insert_transaction",
    "delete_transaction",
    "resolve_year_file",
    "hledger_accounts",
    "open_editor",
]

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Journal parsing
# ---------------------------------------------------------------------------

_HEADER_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2})"
    r"(?:=\d{4}-\d{2}-\d{2})?"
    r"\s+"
    r"([*!])?\s*"
    r"(?:\(([^)]*)\)\s*)?"
    r"(.+?)"
    r"(?:\s*;\s*(.*))?$"
)

_POSTING_RE = re.compile(
    r"^\s+"
    r"([^\s;][^\s]*(?:\s+[^\s$;][^\s]*)*)"
    r"(?:\s{2,}|\t+)"
    r"([\$€£]?\s*-?[\d,]+\.?\d*)"
)

_POSTING_NO_AMOUNT_RE = re.compile(
    r"^\s+([^\s;][^\s]*(?:\s+[^\s;][^\s]*)*)\s*$"
)


def parse_journal(filepath: str) -> list:
    """Parse a single journal file and return a list of Transactions."""
    transactions: list = []
    current_txn: Optional[Transaction] = None

    try:
        with open(filepath, "r") as f:
            lines = f.readlines()
    except OSError as e:
        logger.error("Failed to read journal file %s: %s", filepath, e)
        return []

    for i, line in enumerate(lines):
        lineno = i + 1
        stripped = line.rstrip()

        m = _HEADER_RE.match(stripped)
        if m:
            if current_txn:
                current_txn.end_line = lineno - 1
                transactions.append(current_txn)
            current_txn = Transaction(
                date=m.group(1),
                status=m.group(2) or "",
                code=m.group(3) or "",
                description=m.group(4).strip(),
                comment=m.group(5) or "",
                line_number=lineno,
                file_path=filepath,
                raw_lines=[line],
            )
            if current_txn.comment:
                for tag_m in re.finditer(
                    r"(\w+):\s*(\S+)", current_txn.comment
                ):
                    current_txn.tags[tag_m.group(1)] = tag_m.group(2)
            continue

        if current_txn and stripped and (
            stripped[0] == " " or stripped[0] == "\t"
        ):
            current_txn.raw_lines.append(line)
            pm = _POSTING_RE.match(stripped)
            if pm:
                current_txn.postings.append(
                    Posting(
                        account=pm.group(1).strip(),
                        amount=pm.group(2).strip(),
                        raw=stripped,
                    )
                )
            else:
                pm2 = _POSTING_NO_AMOUNT_RE.match(stripped)
                if pm2 and not stripped.lstrip().startswith(";"):
                    current_txn.postings.append(
                        Posting(
                            account=pm2.group(1).strip(),
                            amount="",
                            raw=stripped,
                        )
                    )
            continue

        if current_txn and not stripped:
            current_txn.raw_lines.append(line)
            continue

        if current_txn:
            current_txn.end_line = lineno - 1
            transactions.append(current_txn)
            current_txn = None

    if current_txn:
        current_txn.end_line = len(lines)
        transactions.append(current_txn)

    return transactions


# ---------------------------------------------------------------------------
# Journal file resolution
# ---------------------------------------------------------------------------


def resolve_journal(args_file: Optional[str] = None) -> str:
    """Determine which journal file to use.

    Delegates to :func:`hl.hl_csv.resolve_journal` which searches the
    explicit argument, ``$LEDGER_FILE``, ``main.journal`` in cwd and
    parent directories, and ``~/.hledger.journal``.
    """
    from hl.hl_csv import resolve_journal as _resolve  # noqa: F811

    result = _resolve(args_file, required=True)
    assert result is not None  # required=True guarantees exit or value
    return result


def find_all_journal_files(root_file: str) -> list:
    """Collect all journal files reachable via ``include`` directives."""
    files: list = []
    visited: set = set()
    _collect_includes(root_file, files, visited)
    return files


def _collect_includes(filepath: str, files: list, visited: set):
    abspath = os.path.abspath(filepath)
    if abspath in visited:
        return
    visited.add(abspath)
    if not os.path.isfile(abspath):
        return
    files.append(abspath)
    base_dir = os.path.dirname(abspath)
    try:
        with open(abspath, "r") as f:
            for line in f:
                m = re.match(r"^include\s+(.+)", line.strip())
                if m:
                    inc = m.group(1).strip()
                    inc_path = os.path.join(base_dir, inc)
                    _collect_includes(inc_path, files, visited)
    except OSError as e:
        logger.error("Failed to read includes from %s: %s", abspath, e)


# ---------------------------------------------------------------------------
# Account collection
# ---------------------------------------------------------------------------


def collect_accounts(transactions: list) -> list:
    """Return a sorted list of all account paths (including parent paths)."""
    accts: set = set()
    for txn in transactions:
        for p in txn.postings:
            accts.add(p.account)
            parts = p.account.split(":")
            for i in range(1, len(parts)):
                accts.add(":".join(parts[:i]))
    return sorted(accts)


def collect_all_transactions(root_file: str) -> list:
    """Parse all included journal files and return transactions sorted by date."""
    all_txns: list = []
    for jf in find_all_journal_files(root_file):
        all_txns.extend(parse_journal(jf))
    all_txns.sort(key=lambda t: t.date)
    return all_txns


def hledger_accounts(journal_file: str | None = None) -> list[str]:
    """Return all accounts known to hledger, including ``account`` directives.

    Shells out to ``hledger accounts --flat``.  Falls back to an empty
    list when hledger is not installed or the command fails.
    """
    cmd = ['hledger', 'accounts', '--flat']
    if journal_file:
        cmd.extend(['-f', journal_file])
    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True, timeout=10,
        )
        if result.returncode != 0:
            return []
        flat = result.stdout.strip().splitlines()
        accts: set[str] = set()
        for a in flat:
            accts.add(a)
            parts = a.split(':')
            for i in range(1, len(parts)):
                accts.add(':'.join(parts[:i]))
        return sorted(accts)
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return []


# ---------------------------------------------------------------------------
# Transaction mutation (on-disk)
# ---------------------------------------------------------------------------

import tempfile


def recategorize_transaction(txn: Transaction, new_account: str) -> bool:
    """Rewrite the journal file to change a transaction's expense account.

    Returns True on success, False on failure.  Uses atomic write
    (write-to-temp then rename) to prevent data corruption.
    """
    idx = txn.expense_posting_index
    if idx < 0:
        return False

    old_posting = txn.postings[idx]
    try:
        with open(txn.file_path, "r") as f:
            lines = f.readlines()
    except OSError as exc:
        logger.error("Failed to read %s: %s", txn.file_path, exc)
        return False

    amt_col = None
    sib_count = 0
    for sli in range(txn.line_number, min(txn.end_line + 1, len(lines) + 1)):
        sline = lines[sli - 1]
        if sline.strip() and (sline[0] == " " or sline[0] == "\t"):
            if sline.lstrip().startswith(";"):
                continue
            if sib_count != idx:
                m_amt = re.search(r"\s{2,}(-?\$)", sline)
                if m_amt:
                    amt_col = m_amt.start() + len(m_amt.group(0)) - len(
                        m_amt.group(1)
                    )
                    break
            sib_count += 1

    posting_count = 0
    for li in range(txn.line_number, min(txn.end_line + 1, len(lines) + 1)):
        line = lines[li - 1]
        if line.strip() and (line[0] == " " or line[0] == "\t"):
            stripped = line.rstrip()
            if stripped.lstrip().startswith(";"):
                continue
            if posting_count == idx:
                old_acct = old_posting.account
                if old_acct in line:
                    amt_match = re.search(r"\s{2,}(-?\$\S+)", line)
                    if amt_match:
                        amt_str = amt_match.group(1)
                        indent = len(line) - len(line.lstrip())
                        indent_str = line[:indent]
                        if (
                            amt_col is not None
                            and indent + len(new_account) + 2 <= amt_col
                        ):
                            pad = amt_col - indent - len(new_account)
                            new_line = (
                                indent_str
                                + new_account
                                + " " * pad
                                + amt_str
                                + "\n"
                            )
                        else:
                            new_line = (
                                indent_str
                                + new_account
                                + "   "
                                + amt_str
                                + "\n"
                            )
                    else:
                        new_line = line.replace(old_acct, new_account, 1)
                    lines[li - 1] = new_line
                    target_dir = os.path.dirname(txn.file_path)
                    try:
                        tmp = tempfile.NamedTemporaryFile(
                            mode="w",
                            dir=target_dir,
                            delete=False,
                            suffix=".tmp",
                        )
                        try:
                            tmp.writelines(lines)
                            tmp.close()
                            os.rename(tmp.name, txn.file_path)
                        except BaseException:
                            tmp.close()
                            try:
                                os.unlink(tmp.name)
                            except OSError:
                                logger.debug("Failed to remove temp file %s", tmp.name, exc_info=True)
                            raise
                    except OSError as exc:
                        logger.error(
                            "Failed to write %s: %s", txn.file_path, exc
                        )
                        return False
                    txn.postings[idx] = Posting(
                        account=new_account,
                        amount=old_posting.amount,
                        raw=new_line.rstrip(),
                    )
                    try:
                        from hl.hl_import_learn import (
                            learn_from_recategorization,
                        )
                        learn_from_recategorization(
                            txn.description, new_account,
                        )
                    except (ImportError, OSError, ValueError):
                        logger.debug(
                            "Rule feedback skipped",
                            exc_info=True,
                        )
                    return True
            posting_count += 1

    return False


def split_transaction(
    txn: Transaction,
    splits: list[tuple[str, str]],
) -> bool:
    """Replace the expense posting of *txn* with multiple postings.

    *splits* is a list of ``(account, amount_str)`` pairs where
    *amount_str* includes the currency symbol (e.g. ``"$45.00"``).
    The amounts must sum to the original expense posting's amount.

    Uses atomic write (tempfile + rename) to prevent corruption.
    Returns ``True`` on success.
    """
    import tempfile
    from decimal import Decimal, InvalidOperation

    idx = txn.expense_posting_index
    if idx < 0:
        return False
    if len(splits) < 2:
        return False

    old_posting = txn.postings[idx]
    old_numeric = old_posting.numeric_amount
    if old_numeric is None:
        return False

    split_total = Decimal(0)
    for _acct, amt_s in splits:
        clean = re.sub(r'[^0-9.\-]', '', amt_s)
        try:
            split_total += Decimal(clean)
        except InvalidOperation:
            return False
    if split_total != old_numeric:
        return False

    try:
        with open(txn.file_path, 'r') as f:
            lines = f.readlines()
    except OSError as exc:
        logger.error('Failed to read %s: %s', txn.file_path, exc)
        return False

    posting_count = 0
    for li in range(txn.line_number, min(txn.end_line + 1, len(lines) + 1)):
        line = lines[li - 1]
        if line.strip() and (line[0] == ' ' or line[0] == '\t'):
            if line.lstrip().startswith(';'):
                continue
            if posting_count == idx:
                indent = len(line) - len(line.lstrip())
                indent_str = line[:indent]
                new_lines = []
                for acct, amt_s in splits:
                    pad = max(2, 40 - len(acct))
                    new_lines.append(
                        f'{indent_str}{acct}{" " * pad}{amt_s}\n')
                lines[li - 1: li] = new_lines
                target_dir = os.path.dirname(txn.file_path)
                try:
                    tmp = tempfile.NamedTemporaryFile(
                        mode='w', dir=target_dir, delete=False,
                        suffix='.tmp',
                    )
                    try:
                        tmp.writelines(lines)
                        tmp.close()
                        os.rename(tmp.name, txn.file_path)
                    except BaseException:
                        tmp.close()
                        try:
                            os.unlink(tmp.name)
                        except OSError:
                            pass
                        raise
                except OSError as exc:
                    logger.error(
                        'Failed to write %s: %s', txn.file_path, exc)
                    return False
                new_postings = list(txn.postings)
                new_postings[idx: idx + 1] = [
                    Posting(account=acct, amount=amt_s,
                            raw=f'{indent_str}{acct}{" " * max(2, 40 - len(acct))}{amt_s}')
                    for acct, amt_s in splits
                ]
                txn.postings = new_postings
                return True
            posting_count += 1

    return False


def update_transaction(
    txn: Transaction,
    *,
    new_date: str | None = None,
    new_description: str | None = None,
    new_amount: str | None = None,
    new_account: str | None = None,
) -> bool:
    """Rewrite the journal file to update transaction fields.

    Supports changing date, description, amount (on the asset posting),
    and/or the expense account.  Uses atomic write to prevent corruption.
    Returns True on success, False on failure.
    """
    if not any([new_date, new_description, new_amount, new_account]):
        return False

    try:
        with open(txn.file_path, "r") as f:
            lines = f.readlines()
    except OSError as exc:
        logger.error("Failed to read %s: %s", txn.file_path, exc)
        return False

    header_idx = txn.line_number - 1
    if header_idx < 0 or header_idx >= len(lines):
        return False

    if new_date or new_description:
        header_line = lines[header_idx]
        m = _HEADER_RE.match(header_line)
        if not m:
            logger.error("Header line %d does not match pattern", txn.line_number)
            return False
        date_part = new_date if new_date else m.group(1)
        sec_date = ""
        eq_pos = header_line.find("=", len(m.group(1)))
        if eq_pos >= 0 and eq_pos < header_line.find(" ", len(m.group(1))):
            end_eq = header_line.find(" ", eq_pos)
            sec_date = header_line[eq_pos:end_eq]
        status_part = m.group(2) or ""
        if status_part:
            status_part = " " + status_part
        code_part = m.group(3) or ""
        if code_part:
            code_part = " " + code_part
        desc_part = new_description if new_description else m.group(4)
        comment_part = ""
        if m.group(5):
            comment_part = "  ;" + m.group(5)
        new_header = f"{date_part}{sec_date}{status_part}{code_part} {desc_part}{comment_part}\n"
        lines[header_idx] = new_header

    if new_amount is not None or new_account is not None:
        amt_col = None
        posting_lines = []
        for li in range(txn.line_number, min(txn.end_line + 1, len(lines) + 1)):
            line = lines[li - 1]
            if line.strip() and (line[0] == " " or line[0] == "\t"):
                stripped = line.lstrip()
                if stripped.startswith(";"):
                    continue
                posting_lines.append(li - 1)
                m_amt = re.search(r"\s{2,}(-?\$\S+)", line)
                if m_amt and amt_col is None:
                    amt_col = m_amt.start() + len(m_amt.group(0)) - len(m_amt.group(1))

        for pidx, posting in enumerate(txn.postings):
            if pidx >= len(posting_lines):
                break
            li = posting_lines[pidx]
            line = lines[li]
            is_asset = posting.account.startswith("assets:") or posting.account.startswith("liabilities:")

            need_rewrite = False
            acct = posting.account
            if new_account is not None and not is_asset:
                acct = new_account
                need_rewrite = True

            if new_amount is not None:
                need_rewrite = True

            if not need_rewrite:
                continue

            m_amt = re.search(r"\s{2,}(-?\$\S+)", line)
            if m_amt:
                if new_amount is not None:
                    from decimal import Decimal, InvalidOperation
                    try:
                        clean = new_amount.replace("$", "").replace(",", "").strip()
                        val = Decimal(clean)
                    except (InvalidOperation, ValueError):
                        logger.error("Invalid amount: %s", new_amount)
                        return False
                    if is_asset:
                        amt_str = f"$-{val:,.2f}" if val > 0 else f"${abs(val):,.2f}"
                    else:
                        amt_str = f"${val:,.2f}" if val > 0 else f"$-{abs(val):,.2f}"
                else:
                    amt_str = m_amt.group(1)

                indent = len(line) - len(line.lstrip())
                indent_str = line[:indent]
                if amt_col is not None and indent + len(acct) + 2 <= amt_col:
                    pad = amt_col - indent - len(acct)
                    new_line = indent_str + acct + " " * pad + amt_str + "\n"
                else:
                    new_line = indent_str + acct + "   " + amt_str + "\n"
                lines[li] = new_line
            elif new_account is not None and not is_asset:
                lines[li] = line.replace(posting.account, acct, 1)

    target_dir = os.path.dirname(txn.file_path)
    try:
        tmp = tempfile.NamedTemporaryFile(
            mode="w", dir=target_dir, delete=False, suffix=".tmp",
        )
        try:
            tmp.writelines(lines)
            tmp.close()
            os.rename(tmp.name, txn.file_path)
        except BaseException:
            tmp.close()
            try:
                os.unlink(tmp.name)
            except OSError:
                logger.debug("Failed to remove temp file %s", tmp.name, exc_info=True)
            raise
    except OSError as exc:
        logger.error("Failed to write %s: %s", txn.file_path, exc)
        return False

    if new_date:
        txn.date = new_date
    if new_description:
        txn.description = new_description
    if new_account:
        idx = txn.expense_posting_index
        if idx >= 0:
            old_p = txn.postings[idx]
            txn.postings[idx] = Posting(
                account=new_account, amount=old_p.amount, raw=old_p.raw,
            )
    return True


# ---------------------------------------------------------------------------
# Tag management
# ---------------------------------------------------------------------------


def tag_transaction(
    txn: Transaction,
    tags: dict[str, str],
    *,
    remove: list[str] | None = None,
) -> bool:
    """Add, update, or remove tags on a transaction's header comment line.

    *tags* is a dict of ``{name: value}`` pairs to set.  *remove* is an
    optional list of tag names to delete.  Uses atomic write.
    Returns True on success, False on failure.
    """
    try:
        with open(txn.file_path, "r") as f:
            lines = f.readlines()
    except OSError as exc:
        logger.error("Failed to read %s: %s", txn.file_path, exc)
        return False

    header_idx = txn.line_number - 1
    if header_idx < 0 or header_idx >= len(lines):
        return False

    header = lines[header_idx].rstrip("\n")

    existing: dict[str, str] = {}
    comment_pos = -1
    m = _HEADER_RE.match(header)
    if m and m.group(5):
        comment_pos = header.index(";")
        for tag_m in re.finditer(r"(\w[\w-]*):\s*(\S+)", m.group(5)):
            existing[tag_m.group(1)] = tag_m.group(2)

    for key in (remove or []):
        existing.pop(key, None)
    existing.update(tags)

    if existing:
        tag_str = ", ".join(f"{k}: {v}" for k, v in sorted(existing.items()))
        if comment_pos >= 0:
            base = header[:comment_pos].rstrip()
        else:
            base = header.rstrip()
        lines[header_idx] = f"{base}  ; {tag_str}\n"
    elif comment_pos >= 0:
        lines[header_idx] = header[:comment_pos].rstrip() + "\n"

    import tempfile
    try:
        dirn = os.path.dirname(os.path.abspath(txn.file_path))
        with tempfile.NamedTemporaryFile(
            mode="w", dir=dirn, delete=False, suffix=".tmp",
        ) as tmp:
            try:
                tmp.writelines(lines)
                tmp.close()
                os.rename(tmp.name, txn.file_path)
            except BaseException:
                tmp.close()
                try:
                    os.unlink(tmp.name)
                except OSError:
                    pass
                raise
    except OSError as exc:
        logger.error("Failed to write %s: %s", txn.file_path, exc)
        return False

    txn.tags = dict(existing)
    return True


# ---------------------------------------------------------------------------
# Insert / delete / year-file routing
# ---------------------------------------------------------------------------


def _atomic_write(path: str, content: str) -> None:
    """Atomic write: tempfile in same dir → fsync → rename."""
    import tempfile
    target_dir = os.path.dirname(os.path.abspath(path)) or "."
    tmp = tempfile.NamedTemporaryFile(
        mode="w", dir=target_dir, delete=False, suffix=".tmp",
    )
    try:
        tmp.write(content)
        tmp.flush()
        os.fsync(tmp.fileno())
        tmp.close()
        os.rename(tmp.name, path)
    except BaseException:
        try:
            tmp.close()
        except OSError:
            pass
        try:
            os.unlink(tmp.name)
        except OSError:
            pass
        raise


def _locked_read(path: str) -> str:
    """Read file content under shared flock."""
    import fcntl
    with open(path, "r") as f:
        try:
            fcntl.flock(f.fileno(), fcntl.LOCK_SH)
        except OSError:
            pass
        try:
            return f.read()
        finally:
            try:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass


def _exclusive_write(path: str, content: str) -> None:
    """Atomic write under exclusive flock on the existing file (if any)."""
    import fcntl
    lock_fh = None
    if os.path.isfile(path):
        try:
            lock_fh = open(path, "r")
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
        except OSError:
            if lock_fh is not None:
                try:
                    lock_fh.close()
                except OSError:
                    pass
                lock_fh = None
    try:
        _atomic_write(path, content)
    finally:
        if lock_fh is not None:
            try:
                fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
            try:
                lock_fh.close()
            except OSError:
                pass


def resolve_year_file(d, journal_root: str) -> str:
    """Return the journal file appropriate for date *d*'s year.

    If *journal_root* matches the pattern ``<dir>/data/YYYY*.journal``,
    a different year is routed to ``<dir>/data/<YYYY>.journal``.
    Otherwise *journal_root* is returned unchanged.

    The target file is auto-created if missing, and an ``include``
    directive added to ``main.journal`` (sibling of the data dir) when
    that file exists and doesn't already reference it.

    *d* may be a ``datetime.date`` or an ISO ``YYYY-MM-DD`` string.
    """
    if hasattr(d, "year"):
        year = int(d.year)
    else:
        year = int(str(d)[:4])

    abs_root = os.path.abspath(journal_root)
    root_dir = os.path.dirname(abs_root)
    base = os.path.basename(abs_root)

    m = re.match(r"^(\d{4})(.*)\.journal$", base)
    if not m:
        # Not a year-named file; keep using the supplied root.
        return journal_root

    if int(m.group(1)) == year:
        return journal_root

    new_base = f"{year}{m.group(2)}.journal"
    target = os.path.join(root_dir, new_base)

    if not os.path.isfile(target):
        try:
            os.makedirs(root_dir, exist_ok=True)
            with open(target, "w") as f:
                f.write(f"; Auto-created for year {year}\n")
        except OSError as exc:
            logger.error("Failed to create %s: %s", target, exc)
            return journal_root

        # Add include directive to main.journal if present.
        parent_dir = os.path.dirname(root_dir) or root_dir
        for cand in (
            os.path.join(parent_dir, "main.journal"),
            os.path.join(root_dir, "main.journal"),
        ):
            if os.path.isfile(cand):
                try:
                    with open(cand, "r") as f:
                        existing = f.read()
                    rel = os.path.relpath(target, os.path.dirname(cand))
                    if rel not in existing:
                        sep = "" if existing.endswith("\n") else "\n"
                        with open(cand, "a") as f:
                            f.write(f"{sep}include {rel}\n")
                except OSError as exc:
                    logger.warning(
                        "Failed to update includes in %s: %s", cand, exc)
                break

    return target


def _detect_amount_column(lines: list) -> int:
    """Scan posting lines to detect the most common amount column."""
    cols: dict = {}
    for line in lines:
        m = re.search(r"\s{2,}(-?\$\S+)", line)
        if m:
            col = m.start() + len(m.group(0)) - len(m.group(1))
            cols[col] = cols.get(col, 0) + 1
    if not cols:
        return 0
    return max(cols.items(), key=lambda kv: kv[1])[0]


def _render_transaction_lines(txn, amount_col: int = 0) -> list:
    """Render a Transaction to a list of journal lines (with newlines).

    Reuses ``txn.raw_lines`` when present; otherwise builds header +
    postings.  When *amount_col* > 0, posting amounts are aligned at
    that column.
    """
    if txn.raw_lines:
        out = []
        for line in txn.raw_lines:
            if not line.endswith("\n"):
                line = line + "\n"
            out.append(line)
        # Ensure trailing newline-only line is not included.
        while out and out[-1].strip() == "":
            out.pop()
        return out

    # Build header.
    note_part = ""
    tag_parts = [f"{k}:{v}" for k, v in (txn.tags or {}).items()]
    bits = []
    if getattr(txn, "comment", ""):
        bits.append(txn.comment.strip())
    if tag_parts:
        bits.append(" ".join(tag_parts))
    if bits:
        note_part = "  ; " + "  ".join(bits)
    header = f"{txn.date} {txn.description.strip()}{note_part}\n"

    out = [header]
    for p in txn.postings:
        acct = p.account
        amt = p.amount or ""
        if amount_col and amt:
            pad = max(2, amount_col - 4 - len(acct))
        else:
            pad = max(2, 50 - len(acct))
        if amt:
            out.append(f"    {acct}{' ' * pad}{amt}\n")
        else:
            out.append(f"    {acct}\n")
    return out


def _find_insert_index(lines: list, target_date: str) -> int:
    """Return the line index where a transaction with *target_date*
    should be inserted.

    Strategy: walk lines, track the last header whose date is
    ``<= target_date``.  Insert *after* that transaction's block
    (header + body + a single trailing blank line).  If no such
    transaction exists, insert at file end.
    """
    last_end = None  # exclusive end index of the most recent qualifying block
    in_txn = False
    cur_qualifies = False

    def is_blank(s: str) -> bool:
        return s.strip() == ""

    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        m = _HEADER_RE.match(line.rstrip())
        if m:
            in_txn = True
            cur_qualifies = m.group(1) <= target_date
            i += 1
            continue
        if in_txn:
            if is_blank(line) or not (line.startswith(" ") or line.startswith("\t")):
                # Block boundary — line i is the first non-body line.
                if cur_qualifies:
                    last_end = i
                in_txn = False
                cur_qualifies = False
                # Don't advance past blank — let outer loop handle.
                if is_blank(line):
                    i += 1
                continue
            i += 1
            continue
        i += 1

    if in_txn and cur_qualifies:
        last_end = n

    if last_end is None:
        # No prior transaction; insert at end (after any leading
        # comments / includes).
        return n
    return last_end


def insert_transaction(
    journal_file: str,
    txn,
    *,
    keep_chronological: bool = True,
) -> tuple:
    """Insert *txn* into *journal_file* at the chronologically-correct spot.

    Returns ``(line_number, end_line)`` of the inserted block (1-based,
    inclusive).  Atomic: write tempfile + fsync + rename, under an
    exclusive ``flock``.
    """
    import fcntl

    if not os.path.isfile(journal_file):
        # Create empty file so locking has something to grab.
        try:
            with open(journal_file, "w") as f:
                pass
        except OSError as exc:
            logger.error("Failed to create %s: %s", journal_file, exc)
            raise

    lock_fh = open(journal_file, "r+")
    try:
        try:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
        except OSError:
            pass

        content = lock_fh.read()
        lines = content.splitlines(keepends=True)

        amt_col = _detect_amount_column(lines)
        block = _render_transaction_lines(txn, amount_col=amt_col)

        if keep_chronological:
            insert_idx = _find_insert_index(lines, txn.date)
        else:
            insert_idx = len(lines)

        # Ensure single blank line separator before/after.
        before = lines[:insert_idx]
        after = lines[insert_idx:]

        # Trim trailing blanks from `before`.
        while before and before[-1].strip() == "":
            before.pop()
        # Trim leading blanks from `after`.
        while after and after[0].strip() == "":
            after.pop(0)

        prefix = before
        if prefix and not prefix[-1].endswith("\n"):
            prefix[-1] = prefix[-1] + "\n"
        if prefix:
            prefix = prefix + ["\n"]

        suffix = ["\n"] + after if after else ["\n"]

        new_lines = prefix + block + suffix
        new_content = "".join(new_lines)

        line_number = len(prefix) + 1
        end_line = line_number + len(block) - 1

        _atomic_write(journal_file, new_content)
        return (line_number, end_line)
    finally:
        try:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            lock_fh.close()
        except OSError:
            pass


def delete_transaction(txn, *, force: bool = False) -> bool:
    """Remove the entire transaction block (header + postings + comments).

    Refuses unless ``txn.tags.get('manual') == 'true'`` or *force* is
    True.  Atomic write under exclusive flock.
    """
    import fcntl

    if not force and (txn.tags or {}).get("manual") != "true":
        logger.warning(
            "Refusing to delete non-manual transaction at %s:%s",
            txn.file_path, txn.line_number,
        )
        return False

    if not txn.file_path or not os.path.isfile(txn.file_path):
        return False

    lock_fh = open(txn.file_path, "r+")
    try:
        try:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
        except OSError:
            pass

        content = lock_fh.read()
        lines = content.splitlines(keepends=True)

        start = max(0, txn.line_number - 1)
        end = min(len(lines), txn.end_line)
        if start >= end:
            return False

        # Verify the block looks like the right transaction.
        head = lines[start].rstrip()
        m = _HEADER_RE.match(head)
        if not m or m.group(1) != txn.date:
            logger.warning(
                "Header mismatch at %s:%s; refusing delete.",
                txn.file_path, txn.line_number,
            )
            return False

        before = lines[:start]
        after = lines[end:]

        # Collapse adjacent blank lines around the removal point.
        while after and after[0].strip() == "":
            after.pop(0)
        while before and before[-1].strip() == "":
            before.pop()

        if before and after:
            new_lines = before + ["\n"] + after
        else:
            new_lines = before + after

        _atomic_write(txn.file_path, "".join(new_lines))
        return True
    except OSError as exc:
        logger.error("Failed to delete from %s: %s", txn.file_path, exc)
        return False
    finally:
        try:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            lock_fh.close()
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Editor integration
# ---------------------------------------------------------------------------


def open_editor(filepath: str, line: int):
    """Open the user's preferred editor at the given file and line."""
    editor = os.environ.get("EDITOR") or os.environ.get("VISUAL") or ""
    if not editor:
        for candidate in ("nano", "vim", "vi"):
            try:
                if (
                    subprocess.run(
                        ["which", candidate], capture_output=True
                    ).returncode
                    == 0
                ):
                    editor = candidate
                    break
            except OSError:
                continue
    if not editor:
        editor = "vi"

    if "vim" in editor or "vi" == editor or "nvim" in editor:
        cmd = [editor, f"+{line}", filepath]
    elif "nano" in editor:
        cmd = [editor, f"+{line}", filepath]
    elif "emacs" in editor or "emacsclient" in editor:
        cmd = [editor, f"+{line}", filepath]
    elif "code" in editor:
        cmd = [editor, "-g", f"{filepath}:{line}"]
    else:
        cmd = [editor, filepath]

    try:
        subprocess.call(cmd)
    except OSError as exc:
        logger.error("Failed to launch editor %s: %s", editor, exc)


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hl_journal",
        description="Parse and inspect hledger journal files.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            examples:
              hl_journal -f main.journal --summary     Show transaction counts
              hl_journal -f main.journal --accounts    List all accounts
              hl_journal -f main.journal --files       List included files
              hl_journal --verbose --summary           With extra detail
        """),
    )
    parser.add_argument(
        "-f",
        "--file",
        help="path to hledger journal file (or set $LEDGER_FILE)",
    )
    action = parser.add_mutually_exclusive_group()
    action.add_argument(
        "--summary",
        action="store_true",
        help="show transaction summary statistics",
    )
    action.add_argument(
        "--accounts",
        action="store_true",
        help="list all accounts found in the journal",
    )
    action.add_argument(
        "--files",
        action="store_true",
        help="list all included journal files",
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="show detailed output",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="read-only mode (default behavior for this module)",
    )
    return parser


def main(argv: list = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    level = logging.DEBUG if args.verbose else logging.WARNING
    logging.basicConfig(
        level=level, format="%(levelname)s: %(message)s", stream=sys.stderr
    )

    if not args.summary and not args.accounts and not args.files:
        parser.print_help()
        return 0

    filepath = resolve_journal(args.file)
    if not os.path.isfile(filepath):
        print(f"Error: file not found: {filepath}", file=sys.stderr)
        return 1

    if args.files:
        files = find_all_journal_files(filepath)
        print(f"\n  Journal files ({len(files)}):")
        print(f"  {'─' * 50}")
        for f in files:
            rel = os.path.relpath(f)
            print(f"    {rel}")
        return 0

    txns = collect_all_transactions(filepath)

    if args.accounts:
        accts = collect_accounts(txns)
        print(f"\n  Accounts ({len(accts)}):")
        print(f"  {'─' * 50}")
        for a in accts:
            depth = a.count(":")
            indent = "  " * depth
            name = a.rsplit(":", 1)[-1] if ":" in a else a
            if args.verbose:
                print(f"    {indent}{name:<30s}  ({a})")
            else:
                print(f"    {indent}{name}")
        return 0

    if args.summary:
        n_files = len(find_all_journal_files(filepath))
        n_txns = len(txns)
        n_postings = sum(len(t.postings) for t in txns)
        accts = collect_accounts(txns)
        n_uncat = sum(1 for t in txns if t.is_uncategorized)
        dates = [t.date for t in txns if t.date]
        date_range = f"{min(dates)} to {max(dates)}" if dates else "none"
        total_expense = sum(
            t.numeric_amount for t in txns if t.category.startswith("expenses:")
        )

        print(f"\n  {'─' * 45}")
        print(f"  Journal Summary")
        print(f"  {'─' * 45}")
        print(f"    Files:          {n_files}")
        print(f"    Transactions:   {n_txns}")
        print(f"    Postings:       {n_postings}")
        print(f"    Accounts:       {len(accts)}")
        print(f"    Date range:     {date_range}")
        print(f"    Uncategorized:  {n_uncat}")
        print(f"    Total expenses: {format_amount(total_expense)}")
        print(f"  {'─' * 45}")
        return 0

    return 0


if __name__ == "__main__":
    sys.exit(main())
