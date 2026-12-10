#!/usr/bin/env python3
"""hl_web_api — JSON API layer for the hledger web interface.

Wraps hl_journal, hl_stats, and hl_models to serve structured data
to the single-page web frontend.  All monetary values use Decimal
internally and serialize to strings in JSON responses.

Usage as library:
    from hl.hl_web_api import WebDataProvider, DecimalEncoder
"""
from __future__ import annotations

import csv
import io
import json
import logging
import os
import subprocess
import time
from collections import Counter, defaultdict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from hl.hl_journal import (
    collect_accounts,
    collect_all_transactions,
    recategorize_transaction,
    resolve_journal,
    update_transaction,
)
from hl.hl_models import (
    CategoryNode,
    Transaction,
    build_category_tree,
    flatten_tree,
    format_amount,
    ZERO,
)
from hl.hl_filter import filter_transactions
from hl.hl_state import RingBuffer
from hl.hl_stats import compute_stats
from hl.hl_burndown import (
    entry_status,
    fetch_budget_csv,
    load_burndown_from_csv,
)

__all__ = [
    "WebDataProvider",
    "DecimalEncoder",
    "transaction_to_dict",
    "category_node_to_dict",
]

logger = logging.getLogger(__name__)


def _ocr_available() -> bool:
    """Return True when the optional OCR stack (pytesseract + PIL) is importable."""
    try:
        import pytesseract  # noqa: F401
        import PIL  # noqa: F401
    except ImportError:
        return False
    return True


# ── JSON helpers ─────────────────────────────────────────────────────


class DecimalEncoder(json.JSONEncoder):
    """Encode Decimal and date objects for JSON serialization."""

    def default(self, o):
        if isinstance(o, Decimal):
            return str(o)
        if isinstance(o, (date, datetime)):
            return o.isoformat()
        return super().default(o)


def transaction_to_dict(txn: Transaction) -> dict:
    """Serialize a Transaction dataclass to a JSON-friendly dict."""
    return {
        "date": txn.date,
        "description": txn.description,
        "status": txn.status,
        "code": txn.code,
        "category": txn.category,
        "amount": txn.amount,
        "numeric_amount": str(txn.numeric_amount),
        "is_uncategorized": txn.is_uncategorized,
        "postings": [
            {"account": p.account, "amount": p.amount}
            for p in txn.postings
        ],
        "line_number": txn.line_number,
        "file_path": os.path.basename(txn.file_path),
        "comment": txn.comment,
        "tags": txn.tags,
    }


def category_node_to_dict(node: CategoryNode, depth: int = 0) -> dict:
    """Serialize a CategoryNode tree to a nested dict."""
    return {
        "name": node.name,
        "full_path": node.full_path,
        "depth": node.depth,
        "transaction_count": node.transaction_count,
        "total_amount": str(node.total_amount),
        "expanded": node.expanded,
        "children": {
            k: category_node_to_dict(v, depth + 1)
            for k, v in sorted(node.children.items())
        },
    }


# ── Data provider ────────────────────────────────────────────────────


class WebDataProvider:
    """Loads, caches, and serves journal data for the web interface."""

    def __init__(self, journal_path: str | None = None, *, currency: str = "$"):
        self._journal_path: str = ""
        self._transactions: list[Transaction] = []
        self._accounts: list[str] = []
        self._load_time: float = 0
        self._error: str = ""
        self._currency: str = currency
        self._resolve_and_load(journal_path)

    def _resolve_and_load(self, journal_path: str | None) -> None:
        try:
            self._journal_path = resolve_journal(journal_path)
        except SystemExit:
            self._error = "No journal file found. Use -f or set $LEDGER_FILE."
            return
        self.reload()

    def reload(self) -> None:
        """Re-read journal data from disk."""
        if not self._journal_path:
            return
        try:
            start = time.monotonic()
            self._transactions = collect_all_transactions(self._journal_path)
            self._accounts = collect_accounts(self._transactions)
            self._load_time = time.monotonic() - start
            self._error = ""
            logger.info(
                "Loaded %d transactions from %s in %.2fs",
                len(self._transactions),
                self._journal_path,
                self._load_time,
            )
        except (OSError, ValueError, KeyError) as exc:
            self._error = f"Failed to load journal: {exc}"
            logger.error(self._error)

    @property
    def journal_path(self) -> str:
        return self._journal_path

    @property
    def error(self) -> str:
        return self._error

    # ── Query methods ────────────────────────────────────────────

    def get_status(self) -> dict:
        """Server and journal status info."""
        return {
            "journal_path": self._journal_path,
            "transaction_count": len(self._transactions),
            "account_count": len(self._accounts),
            "load_time_ms": round(self._load_time * 1000),
            "error": self._error,
            "currency": self._currency,
            "ocr_enabled": _ocr_available(),
        }

    def get_transactions(
        self,
        search: str = "",
        date_begin: str = "",
        date_end: str = "",
        category: str = "",
        sort: str = "date",
        sort_dir: str = "desc",
        offset: int = 0,
        limit: int = 100,
    ) -> dict:
        """Return filtered, sorted, paginated transactions."""
        txns = self._transactions

        txns = filter_transactions(
            txns,
            query=search,
            begin=date_begin,
            end=date_end,
            category_filter=category,
        )

        reverse = sort_dir == "desc"
        if sort == "date":
            txns = sorted(txns, key=lambda t: t.date, reverse=reverse)
        elif sort == "amount":
            txns = sorted(txns, key=lambda t: t.numeric_amount, reverse=reverse)
        elif sort == "description":
            txns = sorted(txns, key=lambda t: t.description.lower(), reverse=reverse)
        elif sort == "category":
            txns = sorted(txns, key=lambda t: t.category.lower(), reverse=reverse)

        total = len(txns)
        page = txns[offset: offset + limit]

        return {
            "total": total,
            "offset": offset,
            "limit": limit,
            "transactions": [transaction_to_dict(t) for t in page],
        }

    def get_accounts(self) -> dict:
        """Return the account list and category tree."""
        tree = build_category_tree(self._transactions)
        return {
            "accounts": self._accounts,
            "tree": category_node_to_dict(tree),
        }

    def get_stats(
        self,
        search: str = "",
        date_begin: str = "",
        date_end: str = "",
        category: str = "",
    ) -> dict:
        """Compute stats for the current filter set."""
        txns = self._transactions

        txns = filter_transactions(
            txns,
            query=search,
            begin=date_begin,
            end=date_end,
            category_filter=category,
        )

        raw = compute_stats(txns)

        amounts = raw.get("amounts", {})
        categories = raw.get("categories", {})
        dates = raw.get("dates", {})
        descriptions = raw.get("descriptions", {})

        def _serialize_cat_pair(pair):
            if isinstance(pair, tuple) and len(pair) == 2:
                return [pair[0], str(pair[1])]
            return pair

        def _serialize_categories(cats: dict) -> dict:
            result = {}
            for k, v in cats.items():
                if k == "top":
                    result[k] = [[n, str(a)] for n, a in v]
                elif k == "unique_count":
                    result[k] = v
                else:
                    result[k] = _serialize_cat_pair(v)
            return result

        return {
            "count": raw["count"],
            "amounts": {k: str(v) for k, v in amounts.items()} if amounts else {},
            "categories": _serialize_categories(categories) if categories else {},
            "dates": {
                k: list(v) if isinstance(v, tuple) else v
                for k, v in dates.items()
            } if dates else {},
            "descriptions": {
                "top_10": [
                    [desc, count] for desc, count in descriptions.get("top_10", [])
                ]
            } if descriptions else {},
        }

    def _get_budget_entries(self) -> list[dict]:
        """Parse ``~ monthly`` periodic entries from budget files."""
        if not self._journal_path:
            return []
        journal_dir = os.path.dirname(os.path.abspath(self._journal_path))
        entries: list[dict] = []
        try:
            with open(self._journal_path, encoding="utf-8") as fh:
                for line in fh:
                    stripped = line.strip()
                    if stripped.startswith("include "):
                        inc = stripped[8:].strip()
                        if "budget" in inc.lower():
                            budget_path = os.path.join(journal_dir, inc)
                            entries.extend(
                                self._parse_periodic_entries(budget_path)
                            )
        except OSError:
            pass
        return entries

    @staticmethod
    def _parse_periodic_entries(path: str) -> list[dict]:
        """Extract ``~ monthly`` postings from a budget journal file."""
        results: list[dict] = []
        try:
            with open(path, encoding="utf-8") as fh:
                lines = fh.readlines()
        except OSError:
            return results
        i = 0
        while i < len(lines):
            line = lines[i].rstrip()
            if line.startswith("~ monthly"):
                desc = line[9:].strip() or "budget"
                i += 1
                while i < len(lines):
                    posting = lines[i].rstrip()
                    if not posting or not posting[0].isspace():
                        break
                    posting = posting.strip()
                    if posting.startswith(";"):
                        i += 1
                        continue
                    acct = posting.split()[0]
                    acct = acct.strip("()")
                    parts = posting.split()
                    amt = ""
                    for p in parts[1:]:
                        p = p.strip()
                        if p.startswith("$") or p.startswith("-$"):
                            amt = p
                            break
                    if acct and amt:
                        results.append({
                            "description": f"[forecast] {desc}",
                            "category": acct,
                            "amount": amt,
                            "is_forecast": True,
                        })
                    i += 1
            else:
                i += 1
        return results

    def get_calendar_data(
        self,
        year: int | None = None,
        month: int | None = None,
        forecast: bool = False,
    ) -> dict:
        """Transaction data grouped by date for calendar views."""
        now = date.today()
        year = year or now.year
        month = month or now.month

        txns = self._transactions
        prefix = f"{year}-{month:02d}"
        month_txns = [t for t in txns if t.date.startswith(prefix)]

        by_day: dict[str, list] = defaultdict(list)
        for t in month_txns:
            by_day[t.date].append({
                "description": t.description,
                "amount": t.amount,
                "category": t.category,
            })

        forecast_entries: list[dict] = []
        if forecast:
            budget_entries = self._get_budget_entries()
            first_day = f"{year}-{month:02d}-01"
            for entry in budget_entries:
                by_day[first_day].append(entry)
            forecast_entries = budget_entries

        cat_totals: dict[str, Decimal] = defaultdict(lambda: ZERO)
        for t in month_txns:
            if t.category:
                top = t.category.split(":")[0]
                cat_totals[top] += t.numeric_amount

        return {
            "year": year,
            "month": month,
            "total_transactions": len(month_txns),
            "total_amount": str(sum(t.numeric_amount for t in month_txns)),
            "by_day": {d: txns for d, txns in sorted(by_day.items())},
            "category_totals": {
                k: str(v) for k, v in sorted(
                    cat_totals.items(), key=lambda x: x[1], reverse=True
                )
            },
            "forecast_entries": forecast_entries,
        }

    def get_monthly_summary(
        self,
        search: str = "",
        date_begin: str = "",
        date_end: str = "",
        category: str = "",
    ) -> dict:
        """Monthly totals across all time for sparkline/chart views."""
        txns = self._transactions

        txns = filter_transactions(
            txns,
            query=search,
            begin=date_begin,
            end=date_end,
            category_filter=category,
        )

        month_totals: dict[str, Decimal] = defaultdict(lambda: ZERO)
        month_counts: Counter = Counter()
        income_totals: dict[str, Decimal] = defaultdict(lambda: ZERO)

        for t in txns:
            if len(t.date) >= 7:
                ym = t.date[:7]
                cat = t.category
                if cat.startswith("income:"):
                    income_totals[ym] += t.numeric_amount
                elif cat.startswith("expenses:"):
                    month_totals[ym] += t.numeric_amount
                month_counts[ym] += 1

        months = sorted(set(list(month_totals.keys()) + list(income_totals.keys())))
        return {
            "months": months,
            "expenses": {m: str(month_totals.get(m, ZERO)) for m in months},
            "income": {m: str(income_totals.get(m, ZERO)) for m in months},
            "counts": {m: month_counts.get(m, 0) for m in months},
        }

    def get_balance_history(
        self,
        date_begin: str = "",
        date_end: str = "",
    ) -> dict:
        """Compute daily running balances for all assets:bank accounts.

        Returns a dict with ``dates`` (sorted list of YYYY-MM-DD strings)
        and ``accounts`` mapping each account name to a parallel list of
        cumulative balance strings (Decimal-serialised).  A ``total`` key
        gives the aggregate across all bank accounts.
        """
        # Collect all postings into bank accounts
        bank_postings: list[tuple[str, str, Decimal]] = []
        bank_accounts: set[str] = set()
        for t in self._transactions:
            for p in t.postings:
                if p.account.startswith("assets:bank:"):
                    bank_accounts.add(p.account)
                    bank_postings.append((t.date, p.account, p.numeric_amount))

        if not bank_postings:
            return {"dates": [], "accounts": {}, "total": []}

        bank_postings.sort(key=lambda x: x[0])

        # Build per-account running balance by date
        acct_by_date: dict[str, dict[str, Decimal]] = defaultdict(
            lambda: defaultdict(lambda: ZERO)
        )
        for d, acct, amt in bank_postings:
            acct_by_date[acct][d] += amt

        # Determine date range
        all_dates = sorted({d for d, _, _ in bank_postings})
        if date_begin:
            all_dates = [d for d in all_dates if d >= date_begin]
        if date_end:
            all_dates = [d for d in all_dates if d <= date_end]
        if not all_dates:
            return {"dates": [], "accounts": {}, "total": []}

        # Compute cumulative balances
        sorted_accounts = sorted(bank_accounts)
        result_accounts: dict[str, list[str]] = {a: [] for a in sorted_accounts}
        totals: list[str] = []
        running: dict[str, Decimal] = {a: ZERO for a in sorted_accounts}

        # Include all postings up to date_begin to get correct starting balance
        if date_begin:
            for d, acct, amt in bank_postings:
                if d < date_begin:
                    running[acct] += amt

        for d in all_dates:
            for acct in sorted_accounts:
                running[acct] += acct_by_date[acct].get(d, ZERO)
            day_total = sum(running[a] for a in sorted_accounts)
            for acct in sorted_accounts:
                result_accounts[acct].append(str(running[acct]))
            totals.append(str(day_total))

        return {
            "dates": all_dates,
            "accounts": result_accounts,
            "total": totals,
        }

    def recategorize(self, line_number: int, file_path: str, new_account: str) -> dict:
        """Recategorize a transaction and reload."""
        txn = None
        for t in self._transactions:
            if t.line_number == line_number and os.path.basename(t.file_path) == file_path:
                txn = t
                break
        if txn is None:
            return {"ok": False, "error": "Transaction not found"}
        old_cat = txn.category
        ok = recategorize_transaction(txn, new_account)
        if ok:
            self.reload()
            return {"ok": True, "old": old_cat, "new": new_account}
        return {"ok": False, "error": "Failed to write change"}

    def update(
        self,
        line_number: int,
        file_path: str,
        *,
        new_date: str | None = None,
        new_description: str | None = None,
        new_amount: str | None = None,
        new_account: str | None = None,
    ) -> dict:
        """Update one or more fields on a transaction and reload."""
        txn = None
        for t in self._transactions:
            if t.line_number == line_number and os.path.basename(t.file_path) == file_path:
                txn = t
                break
        if txn is None:
            return {"ok": False, "error": "Transaction not found"}
        ok = update_transaction(
            txn,
            new_date=new_date,
            new_description=new_description,
            new_amount=new_amount,
            new_account=new_account,
        )
        if ok:
            self.reload()
            return {"ok": True}
        return {"ok": False, "error": "Failed to write change"}

    def batch_update(self, updates: list[dict]) -> dict:
        """Update multiple transactions, reloading once at the end."""
        count = 0
        errors = []
        for upd in updates:
            line_number = upd.get("line_number")
            file_path = upd.get("file_path", "")
            txn = None
            for t in self._transactions:
                if t.line_number == line_number and os.path.basename(t.file_path) == file_path:
                    txn = t
                    break
            if txn is None:
                errors.append(f"Transaction not found: line {line_number} in {file_path}")
                continue
            kwargs: dict = {}
            if "date" in upd:
                kwargs["new_date"] = upd["date"]
            if "description" in upd:
                kwargs["new_description"] = upd["description"]
            if "amount" in upd:
                kwargs["new_amount"] = upd["amount"]
            if "account" in upd:
                kwargs["new_account"] = upd["account"]
            if kwargs:
                ok = update_transaction(txn, **kwargs)
                if ok:
                    count += 1
                else:
                    errors.append(f"Failed to write: line {line_number} in {file_path}")
        self.reload()
        result: dict = {"ok": True, "count": count}
        if errors:
            result["errors"] = errors
        return result

    def rename_category(self, old_name: str, new_name: str) -> dict:
        """Rename a category (and all subcategories) across all transactions."""
        count = 0
        for t in list(self._transactions):
            cat = t.category
            if cat == old_name:
                new_cat = new_name
            elif cat.startswith(old_name + ":"):
                new_cat = new_name + cat[len(old_name):]
            else:
                continue
            ok = recategorize_transaction(t, new_cat)
            if ok:
                count += 1
        self.reload()
        return {"ok": True, "count": count}

    # ── Config ────────────────────────────────────────────────────────

    def get_config(self) -> dict:
        """Return current configuration with sensitive fields redacted."""
        from hl.hl_config import (
            EDITABLE_KEYS,
            load_ai_config,
            sanitize_config,
        )
        config = load_ai_config()
        sanitized = sanitize_config(config)
        return {
            "ok": True,
            "config": sanitized,
            "editable_keys": list(EDITABLE_KEYS),
        }

    def update_config(self, updates: dict) -> dict:
        """Update configuration values and persist to disk."""
        from hl.hl_config import EDITABLE_KEYS, persist_config
        rejected = [k for k in updates if k not in EDITABLE_KEYS]
        if rejected:
            return {
                "ok": False,
                "error": f"Unknown config keys: {', '.join(rejected)}",
            }
        if not updates:
            return {"ok": False, "error": "No updates provided"}
        ok = persist_config(updates)
        if not ok:
            return {"ok": False, "error": "Failed to persist configuration"}
        return {"ok": True, "updated": list(updates)}

    # ── Date parsing ──────────────────────────────────────

    @staticmethod
    def parse_date(query: str) -> dict:
        """Parse a fuzzy date string using the system date command."""
        import subprocess  # noqa: PLC0415

        if not query or not query.strip():
            return {"ok": False, "error": "No date string provided"}
        try:
            result = subprocess.run(
                ["date", "-d", query.strip(), "+%Y-%m-%d"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if result.returncode == 0:
                return {"ok": True, "date": result.stdout.strip()}
            return {"ok": False, "error": result.stderr.strip() or "Invalid date"}
        except (OSError, subprocess.SubprocessError) as exc:
            return {"ok": False, "error": str(exc)}
        except Exception as exc:
            logger.warning("Unexpected error in parse_date: %s", exc)
            return {"ok": False, "error": str(exc)}

    # ── Budget ────────────────────────────────────────────

    @staticmethod
    def _parse_dollar(val: str) -> Decimal:
        """Parse a dollar string like '$1,234.56' or '0' to Decimal."""
        if not val or val == "0":
            return Decimal("0")
        return Decimal(val.replace("$", "").replace(",", ""))

    def get_budget(
        self,
        months: int = 6,
        date_begin: str = "",
        date_end: str = "",
        category: str = "",
    ) -> dict:
        """Return budget-vs-actual data from hledger.

        Runs ``hledger bal --budget -M -O csv`` and parses the CSV
        into structured JSON.  When *date_begin*/*date_end* are
        provided they override the *months*-based range calculation.
        *category* filters to a specific account subtree.
        """
        if not self._journal_path:
            return {"ok": False, "error": "No journal loaded"}

        if date_begin and date_end:
            b_begin = date_begin[:7]
            b_end = date_end[:7]
            end_parts = b_end.split("-")
            ey, em = int(end_parts[0]), int(end_parts[1])
            em += 1
            if em > 12:
                em = 1
                ey += 1
            b_end = f"{ey}-{em:02d}"
        else:
            today = date.today()
            begin_month = today.month - months + 1
            begin_year = today.year
            while begin_month < 1:
                begin_month += 12
                begin_year -= 1
            b_begin = f"{begin_year}-{begin_month:02d}"

            end_month = today.month + 1
            end_year = today.year
            if end_month > 12:
                end_month = 1
                end_year += 1
            b_end = f"{end_year}-{end_month:02d}"

        cmd = [
            "hledger", "bal", "--budget", "-M", "-O", "csv",
            "-f", self._journal_path,
            "-b", b_begin, "-e", b_end,
        ]
        if category:
            cmd.append(f"acct:{category}")
        try:
            result = subprocess.run(
                cmd, capture_output=True, text=True, timeout=30,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            logger.error("hledger budget command failed: %s", exc)
            return {"ok": False, "error": str(exc)}

        if result.returncode != 0:
            msg = result.stderr.strip() or "hledger exited non-zero"
            logger.error("hledger budget error: %s", msg)
            return {"ok": False, "error": msg}

        if not result.stdout.strip():
            return {"ok": True, "months": [], "accounts": [],
                    "totals": {}}

        reader = csv.reader(io.StringIO(result.stdout))
        header = next(reader)

        month_cols: list[str] = []
        for i in range(1, len(header), 2):
            month_cols.append(header[i])

        accounts: list[dict] = []
        totals_row: dict | None = None

        for row in reader:
            name = row[0]
            if not name:
                continue

            actuals: dict[str, str] = {}
            budgets: dict[str, str] = {}
            for j, month in enumerate(month_cols):
                ai = 1 + j * 2
                bi = ai + 1
                actual = self._parse_dollar(row[ai] if ai < len(row) else "")
                budget = self._parse_dollar(row[bi] if bi < len(row) else "")
                actuals[month] = str(actual)
                budgets[month] = str(budget)

            entry = {
                "name": name,
                "actuals": actuals,
                "budgets": budgets,
                "unbudgeted": name == "<unbudgeted>",
            }
            if name == "expenses":
                totals_row = entry
            else:
                accounts.append(entry)

        return {
            "ok": True,
            "months": month_cols,
            "accounts": accounts,
            "totals": totals_row or {},
        }

    def get_burndown(self, month: str = "") -> dict:
        """Return per-category burn-down data for *month* (``YYYY-MM``).

        Empty *month* defaults to the current calendar month.  Delegates
        to :mod:`hl.hl_burndown` for hledger invocation, CSV parsing,
        and pace/projection arithmetic.  Each category record carries a
        ``status`` token (``"green"``/``"yellow"``/``"red"``) for
        traffic-light rendering on the client.
        """
        if not self._journal_path:
            return {"ok": False, "error": "No journal loaded"}

        today = date.today()
        m = (month or "").strip() or today.strftime("%Y-%m")
        try:
            year_s, month_s = m.split("-", 1)
            year = int(year_s)
            month_num = int(month_s)
            if not (1 <= month_num <= 12):
                raise ValueError("month out of range")
        except (ValueError, AttributeError):
            return {"ok": False, "error": f"Invalid month: {m!r}"}

        try:
            csv_text = fetch_budget_csv(self._journal_path, m)
        except subprocess.CalledProcessError as exc:
            err = (exc.stderr or "").strip() or f"hledger exited {exc.returncode}"
            logger.error("hledger burndown error: %s", err)
            return {"ok": False, "error": err}
        except (OSError, subprocess.TimeoutExpired) as exc:
            logger.error("hledger burndown command failed: %s", exc)
            return {"ok": False, "error": str(exc)}

        try:
            records = load_burndown_from_csv(
                csv_text, year=year, month=month_num, today=today,
            )
        except Exception as exc:  # noqa: BLE001 — defensive parse guard
            logger.error("burndown parse failed: %s", exc)
            return {"ok": False, "error": f"Parse error: {exc}"}

        days_in_month = records[0].days_in_month if records else 0
        days_elapsed = records[0].days_elapsed if records else 0

        categories = []
        for rec in records:
            categories.append({
                "account": rec.account,
                "spent": str(rec.spent),
                "budget": str(rec.budget),
                "pace": (str(rec.pace) if rec.pace is not None else None),
                "projected_eom": str(rec.projected_eom),
                "overshoot": str(rec.overshoot),
                "status": entry_status(rec.pace),
            })

        return {
            "ok": True,
            "month": m,
            "today": today.isoformat(),
            "days_elapsed": days_elapsed,
            "days_in_month": days_in_month,
            "categories": categories,
        }

    def get_export(self, fmt: str = "csv") -> dict:
        """Export transactions as CSV or journal text."""
        if fmt == "journal":
            cmd = [
                "hledger", "print", "-f", self._journal_path,
            ]
            try:
                result = subprocess.run(
                    cmd, capture_output=True, text=True, timeout=30,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                return {"ok": False, "error": str(exc)}
            if result.returncode != 0:
                return {"ok": False, "error": result.stderr.strip()}
            return {
                "ok": True,
                "format": "journal",
                "content_type": "text/plain",
                "data": result.stdout,
            }

        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(["date", "description", "account", "amount"])
        for txn in self._transactions:
            writer.writerow([
                str(txn.date),
                txn.description,
                txn.category,
                str(txn.numeric_amount),
            ])
        return {
            "ok": True,
            "format": "csv",
            "content_type": "text/csv",
            "data": out.getvalue(),
        }

    # ── Quick Data Entry ─────────────────────────────────────────

    def _entry_index(self) -> dict:
        from hl.hl_entry import get_index
        return get_index(self._journal_path, self._transactions)

    @staticmethod
    def _parse_entry_date(s: str) -> date:
        if not s:
            return date.today()
        try:
            return datetime.strptime(s, "%Y-%m-%d").date()
        except (ValueError, TypeError):
            return date.today()

    @staticmethod
    def _parse_entry_amount(v) -> Decimal | None:
        if v is None or v == "":
            return None
        try:
            return Decimal(str(v))
        except (InvalidOperation, ValueError, TypeError):
            return None

    def _dict_to_draft(self, body: dict):
        from hl.hl_entry import (
            EntryDraft,
            DEFAULT_ASSET_ACCOUNT,
        )
        tags = body.get("tags")
        if not isinstance(tags, dict):
            tags = {"manual": "true", "source": "manual"}
        else:
            tags = {str(k): str(v) for k, v in tags.items()}
            tags.setdefault("manual", "true")
            tags.setdefault("source", "manual")
        receipt_path = str(body.get("receipt_path") or "").strip()
        if receipt_path:
            tags["receipt"] = receipt_path
        return EntryDraft(
            date=self._parse_entry_date(body.get("date", "")),
            description=str(body.get("description", "") or "").strip(),
            amount=self._parse_entry_amount(body.get("amount")),
            asset_account=str(
                body.get("asset_account") or DEFAULT_ASSET_ACCOUNT
            ),
            expense_account=str(body.get("expense_account") or ""),
            note=str(body.get("note") or ""),
            tags=tags,
            source_hint=str(body.get("source_hint") or ""),
            confidence=float(body.get("confidence") or 0.0),
            suggested_account=str(body.get("suggested_account") or ""),
        )

    @staticmethod
    def _draft_to_dict(draft) -> dict:
        return {
            "date": draft.date.isoformat(),
            "description": draft.description,
            "amount": str(draft.amount) if draft.amount is not None else "",
            "asset_account": draft.asset_account,
            "expense_account": draft.expense_account,
            "note": draft.note,
            "tags": dict(draft.tags or {}),
            "source_hint": draft.source_hint,
            "confidence": draft.confidence,
            "suggested_account": draft.suggested_account,
        }

    def get_entry_defaults(
        self, date_str: str = "", category: str = "",
    ) -> dict:
        """Build a fresh EntryDraft with categorization applied."""
        from hl.hl_entry import EntryDraft, categorize
        try:
            d = self._parse_entry_date(date_str) if date_str else date.today()
            draft = EntryDraft(date=d)
            if category:
                draft.expense_account = category
            index = self._entry_index()
            account, confidence, alternates = categorize(draft, index)
            draft.suggested_account = account
            draft.confidence = confidence
            if not draft.expense_account:
                draft.expense_account = account
            return {
                "ok": True,
                "draft": self._draft_to_dict(draft),
                "suggested_account": account,
                "confidence": confidence,
                "alternates": list(alternates),
            }
        except (OSError, ValueError) as exc:
            logger.error("get_entry_defaults failed: %s", exc)
            return {"ok": False, "error": str(exc)}

    def entry_autocomplete(
        self, field: str, query: str, context: dict | None = None,
    ) -> dict:
        """Return ranked suggestions for one of: description, account,
        expense_account, asset_account, amount."""
        from hl.hl_entry import (
            autocomplete_description,
            autocomplete_account,
            autocomplete_amount,
        )
        ctx = context or {}
        try:
            index = self._entry_index()
        except (OSError, ValueError) as exc:
            return {"ok": False, "error": str(exc)}
        f = (field or "").strip().lower()
        try:
            if f == "description":
                items = autocomplete_description(query, index)
                return {"ok": True, "field": f, "suggestions": list(items)}
            if f in ("account", "expense_account"):
                prefix = ctx.get("prefix", "expenses:")
                items = autocomplete_account(query, prefix, index)
                return {"ok": True, "field": f, "suggestions": list(items)}
            if f == "asset_account":
                prefix = ctx.get("prefix", "assets:")
                items = autocomplete_account(query, prefix, index)
                return {"ok": True, "field": f, "suggestions": list(items)}
            if f == "amount":
                desc = ctx.get("description") or query or ""
                amt = autocomplete_amount(desc, index)
                suggestions = [str(amt)] if amt is not None else []
                return {"ok": True, "field": f, "suggestions": suggestions}
            return {"ok": False, "error": f"Unknown field: {field}"}
        except (KeyError, ValueError) as exc:
            return {"ok": False, "error": str(exc)}

    def entry_preview(self, body: dict) -> dict:
        """Return rendered journal text + validation errors (no write)."""
        from hl.hl_entry import (
            _format_transaction,
            categorize,
            validate_draft,
        )
        try:
            draft = self._dict_to_draft(body or {})
            index = self._entry_index()
            account, confidence, alternates = categorize(draft, index)
            if not draft.expense_account:
                draft.expense_account = account
                draft.suggested_account = account
                draft.confidence = confidence
            errors = validate_draft(draft)
            try:
                journal_text = _format_transaction(draft)
            except (ValueError, AttributeError):
                journal_text = ""
            return {
                "ok": not errors,
                "journal_text": journal_text,
                "errors": [
                    {"field": f, "message": m} for f, m in errors
                ],
                "confidence": confidence,
                "suggested_account": account,
                "alternates": list(alternates),
            }
        except (ValueError, KeyError) as exc:
            return {"ok": False, "error": str(exc)}

    def entry_commit(self, body: dict, client_uuid: str = "") -> dict:
        """Validate, flock-serialize, append, and reload.

        If ``client_uuid`` is provided and was previously committed, returns
        the cached payload as a no-op (offline replay protection).
        """
        from hl.hl_entry import commit_draft
        if not self._journal_path:
            return {"ok": False, "error": "No journal loaded"}
        client_uuid = (client_uuid or "").strip()
        ring = None
        if client_uuid:
            ring = RingBuffer(
                _entry_uuids_path(self._journal_path), maxlen=500,
            )
            for entry in ring.read():
                if (isinstance(entry, dict)
                        and entry.get("uuid") == client_uuid):
                    return {
                        "ok": True,
                        "transaction": entry.get("transaction"),
                        "undo_token": entry.get("undo_token", ""),
                        "replayed": True,
                    }
        try:
            draft = self._dict_to_draft(body or {})
        except (ValueError, KeyError) as exc:
            return {"ok": False, "error": f"Invalid draft: {exc}"}
        lock_fd = _acquire_entry_lock(self._journal_path)
        try:
            try:
                txn = commit_draft(draft, self._journal_path)
            except ValueError as exc:
                return {"ok": False, "error": str(exc)}
            except OSError as exc:
                return {"ok": False, "error": f"Write failed: {exc}"}
        finally:
            _release_entry_lock(lock_fd)
        self.reload()
        token = _make_undo_token(txn)
        txn_dict = transaction_to_dict(txn)
        if ring is not None:
            try:
                ring.append({
                    "uuid": client_uuid,
                    "transaction": txn_dict,
                    "undo_token": token,
                })
            except OSError as exc:
                logger.warning("Failed to record client_uuid: %s", exc)
        return {
            "ok": True,
            "transaction": txn_dict,
            "undo_token": token,
        }

    def entry_undo(self, token: str = "") -> dict:
        """Pop the matching commit (LIFO; token validated)."""
        from hl.hl_entry import undo_last_commit, _load_undo_ring, _undo_path
        if not self._journal_path:
            return {"ok": False, "error": "No journal loaded"}
        ring = _load_undo_ring(_undo_path(self._journal_path))
        if not ring:
            return {"ok": False, "error": "Nothing to undo"}
        if token:
            tail = ring[-1]
            expected = _make_undo_token_from_entry(tail)
            if token != expected:
                return {
                    "ok": False,
                    "error": "Undo token does not match latest entry",
                }
        lock_fd = _acquire_entry_lock(self._journal_path)
        try:
            try:
                txn = undo_last_commit(self._journal_path)
            except OSError as exc:
                return {"ok": False, "error": f"Undo failed: {exc}"}
        finally:
            _release_entry_lock(lock_fd)
        if txn is None:
            return {"ok": False, "error": "Undo target not found"}
        self.reload()
        return {"ok": True, "removed": transaction_to_dict(txn)}

    def get_recent_entries(self, limit: int = 10) -> dict:
        """Return last N transactions tagged manual:true, newest first."""
        try:
            limit = max(1, min(int(limit), 100))
        except (ValueError, TypeError):
            limit = 10
        results = []
        for txn in self._transactions:
            tags = getattr(txn, "tags", None) or {}
            if str(tags.get("manual", "")).lower() == "true":
                results.append(txn)
        results.sort(
            key=lambda t: (t.date, t.line_number or 0), reverse=True,
        )
        results = results[:limit]
        return {
            "ok": True,
            "entries": [transaction_to_dict(t) for t in results],
        }

    def process_receipt(self, image_bytes: bytes, filename: str) -> dict:
        """OCR an uploaded receipt image and return a parsed candidate.

        Saves the image under data/receipts/<YYYY>/ and returns the
        archive-relative filename plus extracted merchant/date/amount/
        line-items.  Caller is expected to embed the returned
        ``receipt_path`` as a tag on the eventual transaction.
        """
        if not self._journal_path:
            return {"ok": False, "error": "No journal loaded"}
        if not image_bytes:
            return {"ok": False, "error": "Empty upload"}
        import tempfile
        from hl.hl_receipt import (
            extract_text,
            save_receipt_image,
            OCRUnavailableError,
            SUPPORTED_EXTENSIONS,
        )
        from hl.hl_receipt_parse import parse_receipt
        ext = os.path.splitext(filename or "")[1].lower()
        if ext not in SUPPORTED_EXTENSIONS:
            return {
                "ok": False,
                "error": f"Unsupported file type: {ext or '(none)'}",
            }
        tmp = tempfile.NamedTemporaryFile(suffix=ext, delete=False)
        tmp_path = tmp.name
        try:
            try:
                tmp.write(image_bytes)
                tmp.flush()
            finally:
                tmp.close()
            try:
                text = extract_text(tmp_path)
            except OCRUnavailableError as exc:
                return {
                    "ok": False,
                    "error": str(exc),
                    "code": "ocr_unavailable",
                }
            except (FileNotFoundError, OSError) as exc:
                return {"ok": False, "error": f"OCR failed: {exc}"}
            cand = parse_receipt(text)
            try:
                _abs, rel = save_receipt_image(
                    tmp_path,
                    self._journal_path,
                    cand.date,
                    cand.merchant or "receipt",
                )
            except OSError as exc:
                return {"ok": False, "error": f"Archive failed: {exc}"}
            return {
                "ok": True,
                "candidate": cand.to_dict(),
                "receipt_path": rel,
            }
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


# ── Entry locking & undo tokens ─────────────────────────────────────


def _entry_lock_path(journal_root: str) -> str:
    base = os.path.dirname(os.path.abspath(journal_root)) or "."
    return os.path.join(base, "state", "entry.lock")


def _entry_uuids_path(journal_root: str) -> str:
    base = os.path.dirname(os.path.abspath(journal_root)) or "."
    return os.path.join(base, "state", "entry_uuids.json")


def _acquire_entry_lock(journal_root: str):
    """Return a locked file descriptor or None on platforms without fcntl."""
    try:
        import fcntl
    except ImportError:
        return None
    path = _entry_lock_path(journal_root)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    except OSError as exc:
        logger.warning("Could not open entry lock %s: %s", path, exc)
        return None
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
    except OSError as exc:
        logger.warning("Could not flock %s: %s", path, exc)
        try:
            os.close(fd)
        except OSError:
            pass
        return None
    return fd


def _release_entry_lock(fd) -> None:
    if fd is None:
        return
    try:
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_UN)
    except (ImportError, OSError):
        pass
    try:
        os.close(fd)
    except OSError:
        pass


def _make_undo_token(txn) -> str:
    fp = os.path.basename(getattr(txn, "file_path", "") or "")
    line = getattr(txn, "line_number", 0) or 0
    return f"{fp}:{line}"


def _make_undo_token_from_entry(entry: dict) -> str:
    fp = os.path.basename(entry.get("file", "") or "")
    line = int(entry.get("line", 0) or 0)
    return f"{fp}:{line}"
