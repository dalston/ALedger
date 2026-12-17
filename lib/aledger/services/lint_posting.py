"""services.lint_posting — one journal posting line, linted.

Purpose: posting-level checks for lint_journal's scanner:
  account syntax, uncategorized warning, amount parsing (the
  one journal amount parser; `@` cost counts at cost), balance
  assertions (unsupported), single-space amount separation,
  zero amounts, amountless budget postings. Records the posting
  on scan.txn for the balance check; messages never embed the
  account name or amount.
The `scan` argument is lint_journal._Scan (duck-typed to avoid
  an import cycle): needs .add(), .txn, .used_accounts,
  .used_commodities.
Depends on: journal (amount parser), core.accounts.
"""
from __future__ import annotations

import re

from ..core.accounts import is_valid_account
from ..journal import _parse_amount  # the one amount parser

__all__ = ["lint_posting"]

_POST_RE = re.compile(r"^(\s+)(\S.*?)(\s{2,})(\S.*)$")
# Single-space-separated amount tail: 'expenses:food $5.00'. The
# tail must look like money (symbol, decimals, or commodity code)
# so amountless accounts with spaces in the name stay quiet.
_AMOUNT_TAIL_RE = re.compile(
    r"\s([($₪€£]-?[\d,]+(\.\d+)?\)?|-?[\d,]+\.\d+\s*[A-Z]{3,}"
    r"|[A-Z]{3,}\s-?[\d,]+(\.\d+)?)$")


def lint_posting(scan, lineno: int, line: str):
    body = line.partition(" ;")[0].rstrip()
    stripped = body.strip()
    if stripped.startswith(("* ", "! ")):
        stripped = stripped[2:].lstrip()
    acct, amt, amt_col = stripped, None, 1
    m = _POST_RE.match(body)
    if m:
        acct, amt = m.group(2).strip(), m.group(4).strip()
        if acct.startswith(("* ", "! ")):
            acct = acct[2:].lstrip()
        amt_col = m.start(4) + 1
    elif " " in stripped and (tail := _AMOUNT_TAIL_RE.search(
            stripped)):
        # The parser reads the whole line as an amountless
        # posting, so this is an error, not a style warning.
        # Still split head/tail so balance checks stay meaningful.
        scan.add(lineno, 1, "error", "journal-amount-spacing",
                 "amount is separated from the account by a "
                 "single space",
                 "use two or more spaces before the amount; "
                 "one space makes it part of the account name")
        acct = stripped[:tail.start()].strip()
        amt = tail.group(0).strip()
        amt_col = body.rfind(amt) + 1
    bare = acct.strip("()[]")
    if not is_valid_account(bare):
        scan.add(lineno, len(line) - len(line.lstrip()) + 1,
                 "error", "journal-bad-account",
                 "invalid account name",
                 "use colon-separated segments, e.g. "
                 "expenses:food:grocery")
        scan.txn["bad"] = True
    else:
        scan.used_accounts.setdefault(bare, lineno)
        if bare == "expenses:uncategorized" or \
                bare.endswith(":uncategorized"):
            scan.add(lineno, 1, "warning",
                     "journal-uncategorized",
                     "posting is uncategorized",
                     "assign a real account (classify queue "
                     "or rules)")
    eff = None
    if amt is not None:
        if " =" in amt or amt.startswith("="):
            scan.add(lineno, amt_col, "error",
                     "journal-unsupported",
                     "balance assertions are not supported",
                     "remove the '= amount' assertion")
            scan.txn["bad"] = True
        else:
            try:
                money, cost = _parse_amount(amt)
                eff = cost if cost is not None else money
                scan.used_commodities.setdefault(
                    money.commodity, lineno)
                if money.amount == 0:
                    scan.add(lineno, amt_col, "info",
                             "journal-zero-amount",
                             "posting amount is zero")
            except Exception:  # parser msg embeds the amount
                scan.add(lineno, amt_col, "error",
                         "journal-bad-amount",
                         "cannot parse amount",
                         "use forms like $12.34, $-12.34, "
                         "0.005 BTC @ $98,000.00")
                scan.txn["bad"] = True
    elif scan.txn["periodic"]:
        scan.add(lineno, 1, "warning", "journal-budget-amount",
                 "budget posting has no amount")
    scan.txn["postings"].append((lineno, bare, eff))

