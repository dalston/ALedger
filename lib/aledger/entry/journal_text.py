"""entry.journal_text — text-level journal block + input validation.

Purpose: locate transaction blocks in raw journal text (header line
plus its indented posting/comment lines — nothing else, so includes,
directives and comments between transactions are never swallowed by
an edit/delete), rewrite header lines (date/description/tags), and
validate user-supplied entry fields.
Invariants:
  - Block bounds align 1:1 with journal.parse_journal transactions.
  - Tags are hledger comment tags on the header line: `; tag:foo`
    (comma-separated alongside any other comment parts).
  - Amounts are Decimal, never float; zero and over-precise amounts
    are rejected with a coded AledgerError. Error messages never
    carry the amount or description the user typed.
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from ..core.errors import AledgerError
from ..core.money import EXPONENTS
from ..journal import Transaction
from ..services.journal_store import validate_account  # noqa: F401  (re-exported)

__all__ = ["block_bounds", "split_header", "render_header",
           "comment_tags", "add_tag_to_comment",
           "remove_tag_from_comment", "replace_tags_in_comment",
           "replace_comment_preserving_tags", "validate_comment",
           "validate_status", "validate_description",
           "validate_tag", "parse_amount", "parse_entry_date",
           "counter_posting_index", "validate_account"]

_DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})\s+(.*)$")
_TAG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
_AMOUNT_RE = re.compile(r"^[+-]?(\d+(\.\d*)?|\.\d+)$")


def block_bounds(text: str) -> list[tuple[int, int]]:
    """(start, end) line bounds of each transaction block: the date
    header plus following indented lines (postings, indented
    comments). Stops at the first blank or non-indented line, unlike
    tui.logic.txn_block_bounds which runs to the next transaction."""
    lines = text.splitlines()
    bounds = []
    i = 0
    while i < len(lines):
        if _DATE_RE.match(lines[i]):
            j = i + 1
            while j < len(lines) and lines[j].strip() and (
                    lines[j][:1] in (" ", "\t")
                    or lines[j].startswith("# NOTE:")
                    or lines[j] == "# NOTE"):
                j += 1
            bounds.append((i, j))
            i = j
        else:
            i += 1
    return bounds


def split_header(line: str) -> tuple[str, str, str, str]:
    """Header line -> (date, status, description, comment)."""
    m = _DATE_RE.match(line)
    if not m:
        raise AledgerError("internal", "transaction header not found")
    rest = m.group(2)
    status = ""
    if rest.startswith(("* ", "! ")):
        status, rest = rest[0], rest[2:]
    comment = ""
    if ";" in rest:
        rest, _, comment = rest.partition(";")
        comment = comment.strip()
    return m.group(1), status, rest.strip(), comment


def render_header(day: str, status: str, description: str,
                  comment: str) -> str:
    head = day + (f" {status}" if status else "") + f" {description}"
    if comment:
        head += f"  ; {comment}"
    return head


def _comment_parts(comment: str) -> list[str]:
    return [p.strip() for p in comment.split(",") if p.strip()]


def comment_tags(comment: str) -> list[str]:
    """Tag names from a header comment (`tag:foo`, `tag:foo:value`)."""
    tags = []
    for part in _comment_parts(comment):
        if part.startswith("tag:"):
            name = part[4:].split(":", 1)[0].strip()
            if name and name not in tags:
                tags.append(name)
    return tags


def add_tag_to_comment(comment: str, tag: str) -> tuple[str, bool]:
    if tag in comment_tags(comment):
        return comment, False
    parts = _comment_parts(comment) + [f"tag:{tag}"]
    return ", ".join(parts), True


def remove_tag_from_comment(comment: str,
                            tag: str) -> tuple[str, bool]:
    parts = _comment_parts(comment)
    kept = [p for p in parts
            if p != f"tag:{tag}" and not p.startswith(f"tag:{tag}:")]
    return ", ".join(kept), kept != parts


def _is_tag_part(part: str) -> bool:
    return part.startswith("tag:")


def replace_tags_in_comment(comment: str, tags) -> str:
    """Comment with its tag: parts replaced by `tags` (validated,
    de-duplicated, order kept); other parts preserved, tags last.
    An empty tag list clears all tags."""
    if isinstance(tags, str) or not isinstance(tags, (list, tuple)):
        raise AledgerError("bad-input",
                           "tags must be a list of strings")
    clean = list(dict.fromkeys(validate_tag(t) for t in tags))
    parts = [p for p in _comment_parts(comment)
             if not _is_tag_part(p)]
    return ", ".join(parts + [f"tag:{t}" for t in clean])


def validate_comment(comment) -> str:
    """Free header comment text: one line, no ';' (it is written
    after the header's ';'), and no `tag:` part (tags are edited
    through the tags field, never smuggled in as comment text).
    Commas are allowed. Returns the stripped text ('' clears)."""
    if not isinstance(comment, str):
        raise AledgerError("bad-input", "comment must be a string")
    text = comment.strip()
    if any(c in text for c in "\n\r;") or any(
            _is_tag_part(p) for p in _comment_parts(text)):
        raise AledgerError(
            "bad-input",
            "comment must be one line without ';' or 'tag:' parts")
    return text


def replace_comment_preserving_tags(comment: str, new_comment) -> str:
    """Comment whose non-tag text is replaced by `new_comment`
    ('' clears it); existing tag: parts survive verbatim, last."""
    text = validate_comment(new_comment)
    tag_parts = [p for p in _comment_parts(comment)
                 if _is_tag_part(p)]
    return ", ".join(([text] if text else []) + tag_parts)


def validate_status(status) -> str:
    """hledger header status: '' (uncleared), '*' or '!'."""
    if status not in ("", "*", "!"):
        raise AledgerError("bad-input",
                           "status must be '', '*' or '!'")
    return status


def validate_description(description) -> str:
    """Single-line, no ';' (would start a comment / inject tags),
    no leading status marker. Returns the stripped description."""
    if not isinstance(description, str) or not description.strip():
        raise AledgerError("bad-input", "description is required")
    desc = description.strip()
    if any(c in desc for c in "\n\r;") or desc.startswith(("* ", "! ")):
        raise AledgerError(
            "bad-input",
            "description must be one line without ';' or a leading "
            "'* '/'! ' status marker")
    return desc


def validate_tag(tag) -> str:
    if not isinstance(tag, str) or not _TAG_RE.match(tag.strip()):
        raise AledgerError(
            "bad-input",
            "invalid tag (hint: letters, digits, '-' and '_', "
            "e.g. reimbursable)")
    return tag.strip()


def parse_amount(value, commodity: str = "USD",
                 allow_zero: bool = False) -> Decimal:
    """Decimal amount from str/int/Decimal. Floats are rejected
    outright (no float money), as are zero (unless allow_zero —
    inline edits may set a $0.00 entry; adds may not), non-finite,
    exponent notation and more decimal places than the commodity
    allows. The message never echoes the value."""
    if isinstance(value, bool) or isinstance(value, float) \
            or value is None:
        raise AledgerError("bad-input",
                           "amount must be a decimal string")
    if isinstance(value, Decimal):
        amount = value
    elif isinstance(value, int):
        amount = Decimal(value)
    elif isinstance(value, str):
        cleaned = value.strip().replace("$", "").replace(",", "")
        if not _AMOUNT_RE.match(cleaned):
            raise AledgerError("bad-input", "amount is not a number")
        try:
            amount = Decimal(cleaned)
        except InvalidOperation:
            raise AledgerError("bad-input",
                               "amount is not a number") from None
    else:
        raise AledgerError("bad-input",
                           "amount must be a decimal string")
    if not amount.is_finite() or (amount == 0 and not allow_zero):
        raise AledgerError("bad-input", "amount must be non-zero")
    places = max(0, -amount.as_tuple().exponent)
    if places > EXPONENTS.get(commodity.upper(), 2):
        raise AledgerError(
            "bad-input",
            f"amount has too many decimal places for {commodity}")
    return amount


def parse_entry_date(value) -> date:
    """date | 'YYYY-MM-DD' | 'today' | 'yesterday' -> date."""
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        text = value.strip().lower()
        if text == "today":
            return date.today()
        if text == "yesterday":
            return date.today() - timedelta(days=1)
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            try:
                return date.fromisoformat(text)
            except ValueError:
                pass
    raise AledgerError("bad-date",
                       "date must be YYYY-MM-DD, today or yesterday")


def counter_posting_index(txn: Transaction) -> int | None:
    """Index of the counter (non-bank) posting when there is exactly
    one; for a 2-posting bank-to-bank / no-bank entry, the second
    posting (the --account side of an added entry). Else None."""
    non_bank = [i for i, p in enumerate(txn.postings)
                if not p.account.startswith("assets:bank:")]
    if len(non_bank) == 1:
        return non_bank[0]
    if len(txn.postings) == 2:
        return 1
    return None
