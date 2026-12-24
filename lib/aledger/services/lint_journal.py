"""services.lint_journal — journal + budget-journal lint checks.

Purpose: multi-diagnostic scan of .journal text (the parser in
  aledger.journal stops at the first error; an editor needs every
  problem at once, e.g. the orphan line left by a multi-line CSV
  description). Grammar mirrors journal.parse_journal exactly —
  same directives, same posting split, same amount parser — so a
  clean lint means the app can parse the file. Budget journals
  (`~ monthly` periodic blocks) get account/amount checks without
  the balance requirement.
Checks: unparseable/orphan lines, bad or missing dates, future
  dates (info), empty description, no/single-posting
  transactions, unbalanced per commodity (Decimal, `@` cost
  counts at cost), >1 balancing posting, invalid accounts,
  unparseable amounts, amount separated by a single space,
  uncategorized postings (warning), duplicate includes,
  indented comment lines (the parser
  reads them as postings), undeclared accounts when `account`
  declarations exist (warning, hledger --strict style), and
  non-USD commodities with no `commodity`/`D` declaration
  (warning). Messages never embed amounts/descriptions/accounts.
Depends on: lint_posting, core.accounts, lint_diag.
"""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal

from ..core.accounts import is_valid_account
from .lint_diag import diag
from .lint_posting import lint_posting

__all__ = ["lint_journal", "include_targets"]

_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})\s+(.*)$")
_DATE_ONLY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}\s*$")
_DATE_LIKE_RE = re.compile(r"^\d{2,4}[-/]\d{1,2}[-/]\d{1,4}\b")
_INCLUDE_RE = re.compile(r"^include\s+(.+?)\s*$")
_PERIOD_WORDS = {"daily", "weekly", "monthly", "quarterly",
                 "yearly", "every", "from", "in"}
_SYMBOL_COMMODITY = {"$": "USD", "₪": "ILS", "€": "EUR", "£": "GBP"}
_DIRECTIVES = ("D ", "Y ", "alias ", "apply ", "end ", "P ")


def include_targets(text: str) -> list[tuple[int, str]]:
    """(line, target) for each include directive. lint_file uses
    this to check existence against the data root; lint_text has
    no root and only checks duplicates."""
    out = []
    for lineno, raw in enumerate(text.splitlines(), 1):
        m = _INCLUDE_RE.match(raw.rstrip())
        if m:
            out.append((lineno, m.group(1).strip().strip('"')))
    return out


def _declared_commodity(rest: str) -> str | None:
    """'commodity $1,000.00' -> USD; 'commodity 0.00 BTC' -> BTC."""
    for symbol, code in _SYMBOL_COMMODITY.items():
        if symbol in rest:
            return code
    words = [w for w in re.split(r"[\s,]+", rest)
             if w.isalpha() and w.isupper()]
    return words[-1] if words else None


class _Scan:
    def __init__(self, relpath: str, today: date):
        self.file, self.today = relpath, today
        self.items: list[dict] = []
        self.txn: dict | None = None  # current txn / periodic block
        self.declared_accounts: set[str] = set()
        self.declared_commodities: set[str] = set()
        self.used_accounts: dict[str, int] = {}
        self.used_commodities: dict[str, int] = {}
        self.includes: dict[str, int] = {}

    def add(self, line, col, severity, code, message, hint=""):
        self.items.append(diag(self.file, line, col, severity,
                               code, message, hint))

    def finish_txn(self):
        txn, self.txn = self.txn, None
        if txn is None or txn["periodic"] \
                or txn.get("automated"):
            return
        postings = txn["postings"]
        if not postings:
            self.add(txn["line"], 1, "warning", "journal-no-postings",
                     "transaction has no postings",
                     "add indented posting lines or delete it")
            return
        if len(postings) == 1:
            self.add(txn["line"], 1, "warning",
                     "journal-single-posting",
                     "transaction has only one posting",
                     "double-entry needs at least two postings")
        amountless = [p for p in postings if p[2] is None]
        if len(amountless) > 1:
            self.add(amountless[1][0], 1, "error",
                     "journal-balancing-postings",
                     "more than one posting has no amount",
                     "only one posting may omit its amount "
                     "(the balancing posting)")
            return
        if amountless or txn["bad"]:
            return  # inferred balance, or errors already reported
        totals: dict[str, Decimal] = {}
        for _line, _acct, eff in postings:
            totals[eff.commodity] = totals.get(
                eff.commodity, Decimal(0)) + eff.amount
        for commodity, total in sorted(totals.items()):
            if total != 0:
                self.add(txn["line"], 1, "error",
                         "journal-unbalanced",
                         f"transaction does not balance "
                         f"({commodity})",
                         "postings must sum to zero per commodity")

    def directive(self, lineno: int, line: str) -> bool:
        """True when line is a col-0 directive (ends any txn)."""
        if line.startswith("~"):
            self.finish_txn()
            words = line[1:].strip().split()
            if not words or (words[0].lower() not in _PERIOD_WORDS
                             and not words[0][0].isdigit()):
                self.add(lineno, 1, "warning", "journal-period",
                         "unrecognised periodic-transaction period",
                         "use e.g. '~ monthly' or '~ every month'")
            self.txn = {"line": lineno, "periodic": True,
                        "postings": [], "bad": False}
            return True
        if line.startswith("= ") or line == "=":
            self.finish_txn()
            if line == "=":
                self.add(lineno, 1, "warning", "journal-automated",
                         "automated-transaction rule has no query",
                         "use '= QUERY' followed by indented "
                         "postings")
            self.txn = {"line": lineno, "periodic": False,
                        "automated": True, "postings": [],
                        "bad": False}
            return True
        m = _INCLUDE_RE.match(line)
        if m or line == "include":
            self.finish_txn()
            if not m:
                self.add(lineno, 1, "error", "journal-include",
                         "include directive has no target")
            else:
                target = m.group(1).strip().strip('"')
                if target in self.includes:
                    self.add(lineno, 1, "warning",
                             "journal-duplicate-include",
                             "duplicate include (first included on "
                             f"line {self.includes[target]})",
                             "including a file twice double-counts "
                             "its transactions")
                else:
                    self.includes[target] = lineno
            return True
        if line.startswith(("commodity ", "D ")):
            self.finish_txn()
            code = _declared_commodity(line.split(None, 1)[1])
            if code:
                self.declared_commodities.add(code)
            return True
        if line.startswith("account "):
            self.finish_txn()
            name = line[8:].partition(";")[0].strip()
            if is_valid_account(name):
                self.declared_accounts.add(name)
            else:
                self.add(lineno, 9, "error", "journal-bad-account",
                         "invalid account name in declaration")
            return True
        if line.startswith(_DIRECTIVES) or line in ("end",):
            self.finish_txn()
            if line.startswith("P "):
                parts = line.split()
                try:
                    date.fromisoformat(parts[1])
                except (IndexError, ValueError):
                    self.add(lineno, 3, "error", "journal-bad-date",
                             "price directive has no valid date",
                             "use 'P YYYY-MM-DD COMMODITY PRICE'")
            return True
        return False

    def header(self, lineno: int, m) -> None:
        self.finish_txn()
        try:
            day = date(int(m.group(1)), int(m.group(2)),
                       int(m.group(3)))
        except ValueError:
            self.add(lineno, 1, "error", "journal-bad-date",
                     "invalid calendar date",
                     "use a real YYYY-MM-DD date")
            day = None
        rest = m.group(4).strip()
        if rest.startswith(("* ", "! ")):
            rest = rest[2:].strip()
        if not rest.partition(";")[0].strip():
            self.add(lineno, 1, "warning", "journal-no-description",
                     "transaction has no description")
        if day is not None:
            if day > self.today:
                self.add(lineno, 1, "info", "journal-future-date",
                         "transaction date is in the future")
            # Out-of-order dates: deliberately no diagnostic;
            # lint_fix reorders on save / `lint --fix` (info).
        self.txn = {"line": lineno, "periodic": False,
                    "postings": [], "bad": day is None}


def lint_journal(relpath: str, text: str,
                 today: date | None = None) -> list[dict]:
    scan = _Scan(relpath, today or date.today())
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.rstrip()
        if not line.strip():
            continue
        indented = line[0] in " \t"
        if line.startswith("# NOTE:") or line == "# NOTE":
            if scan.txn is None:
                scan.add(lineno, 1, "warning",
                         "journal-orphan-note",
                         "note line outside a transaction",
                         "put # NOTE: lines directly after a "
                         "transaction header")
            continue
        if line.startswith("#"):
            continue
        if line.lstrip().startswith(";"):
            if indented and scan.txn is not None:
                scan.add(lineno, 1, "warning",
                         "journal-indented-comment",
                         "indented comment is read as a posting",
                         "move the comment to column 1 or put it "
                         "after a posting with ' ;'")
            continue
        if indented:
            if scan.txn is None:
                scan.add(lineno, 1, "error", "journal-orphan-posting",
                         "posting outside a transaction",
                         "postings must follow a dated transaction "
                         "or '~ period' line")
            else:
                lint_posting(scan, lineno, line)
            continue
        if scan.directive(lineno, line):
            continue
        m = _DATE_RE.match(line)
        if m:
            scan.header(lineno, m)
        elif _DATE_ONLY_RE.match(line):
            scan.finish_txn()
            scan.add(lineno, 1, "error", "journal-no-description",
                     "dated line has no description",
                     "use 'YYYY-MM-DD description'")
            scan.txn = {"line": lineno, "periodic": False,
                        "postings": [], "bad": True}
        elif _DATE_LIKE_RE.match(line):
            scan.finish_txn()
            scan.add(lineno, 1, "error", "journal-bad-date",
                     "date is not in YYYY-MM-DD form",
                     "use 'YYYY-MM-DD description'")
            scan.txn = {"line": lineno, "periodic": False,
                        "postings": [], "bad": True}
        else:
            # The orphan-line case: text at column 1 that is no
            # directive/date — e.g. a wrapped CSV description.
            scan.add(lineno, 1, "error", "journal-parse",
                     "cannot parse line",
                     "every line must be a directive, a "
                     "'YYYY-MM-DD description' header, an indented "
                     "posting, or a ';' comment")
    scan.finish_txn()
    if scan.declared_accounts:
        for acct, lineno in scan.used_accounts.items():
            parts = acct.split(":")
            if not any(":".join(parts[:i]) in scan.declared_accounts
                       for i in range(1, len(parts) + 1)):
                scan.add(lineno, 1, "warning",
                         "journal-undeclared-account",
                         "posting account has no 'account' "
                         "declaration",
                         "declare it or fix the account name")
    for code, lineno in scan.used_commodities.items():
        if code != "USD" and code not in scan.declared_commodities:
            scan.add(lineno, 1, "warning",
                     "journal-undeclared-commodity",
                     f"commodity {code} has no 'commodity' "
                     "declaration",
                     f"add a 'commodity' directive for {code}")
    return sorted(scan.items, key=lambda d: (d["line"], d["col"]))
