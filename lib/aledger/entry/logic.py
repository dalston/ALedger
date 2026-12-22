"""entry.logic — manual transaction add/edit/delete/undo + tags.

Purpose: write path behind `aledger entry ...` + web /api/entry.
Entries addressed by 1-based journal index (stable until changed).
Invariants: text-level main.journal rewrites (includes/comments/
formatting survive); every write via entry.store.commit (pre-parse,
backup, atomic_write, re-parse, undo inverse); archived orgs reject
mutations; amount = signed counter-posting amount, from-posting its
negation, Decimal only; errors carry indexes/counts only.
"""
from __future__ import annotations

from ..core.errors import AledgerError
from ..core.money import Money
from .journal_text import (add_tag_to_comment, counter_posting_index,
                           parse_amount, parse_entry_date,
                           remove_tag_from_comment, render_header,
                           replace_comment_preserving_tags,
                           replace_tags_in_comment, split_header,
                           validate_account, validate_description,
                           validate_status, validate_tag)
from .store import (block_hash as _hash, check_index as _check_index,
                    commit as _commit, entry_dict,
                    join_lines as _join, load as _load)
from .undo import drop_undo, peek_undo

__all__ = ["add_transaction", "list_entries", "edit_transaction",
           "delete_transaction", "undo_last", "tag_transaction",
           "untag_transaction", "entry_dict", "DEFAULT_FROM_ACCOUNT"]

DEFAULT_FROM_ACCOUNT = "assets:bank:checking"


def list_entries(organization: str, limit: int = 20) -> list[dict]:
    """Most recent `limit` entries, ascending, with global indexes."""
    if isinstance(limit, bool) or not isinstance(limit, int) \
            or limit < 1:
        raise AledgerError("bad-input", "limit must be a positive int")
    _, _, txns, _ = _load(organization)
    start = max(0, len(txns) - limit)
    return [entry_dict(i + 1, txns[i]) for i in range(start, len(txns))]


def add_transaction(organization: str, *, description, account,
                    amount, date=None,
                    from_account: str = DEFAULT_FROM_ACCOUNT,
                    tags=()) -> dict:
    desc = validate_description(description)
    validate_account(account)
    validate_account(from_account)
    if account == from_account:
        raise AledgerError("bad-input",
                           "account and from-account must differ")
    value = parse_amount(amount)
    day = parse_entry_date(date) if date is not None \
        else parse_entry_date("today")
    clean_tags = [validate_tag(t) for t in tags or ()]
    path, text, txns, _ = _load(organization, write=True)
    comment = ""
    for tag in clean_tags:
        comment, _ = add_tag_to_comment(comment, tag)
    block = "\n".join([
        render_header(day.isoformat(), "", desc, comment),
        f"    {from_account}  {Money(-value)}",
        f"    {account}  {Money(value)}"])
    new_text = text
    if new_text and not new_text.endswith("\n"):
        new_text += "\n"
    if new_text.strip() and not new_text.endswith("\n\n"):
        new_text += "\n"
    new_text += block + "\n"
    undo = {"op": "delete_at", "index": len(txns) + 1,
            "block_hash": _hash(block),
            "orig_len": len(text), "orig_hash": _hash(text)}
    backup = _commit(organization, path, new_text, undo)
    _, _, txns, _ = _load(organization)
    return {"entry": entry_dict(len(txns), txns[-1]),
            "backup": backup, "changed": True}


def _replace_block(organization, index, new_block_lines, op_name):
    """Swap one block's lines; push replace_at inverse. No-op when
    the block is unchanged (changed=False, nothing written)."""
    path, text, txns, bounds = _load(organization, write=True)
    _check_index(index, len(txns))
    lines = text.splitlines()
    start, end = bounds[index - 1]
    old_block = "\n".join(lines[start:end])
    new_block = "\n".join(new_block_lines)
    if new_block == old_block:
        return {"entry": entry_dict(index, txns[index - 1]),
                "backup": "", "changed": False}
    lines[start:end] = new_block_lines
    undo = {"op": "replace_at", "index": index, "text": old_block,
            "new_hash": _hash(new_block), "undone": op_name}
    backup = _commit(organization, path, _join(lines, text), undo)
    _, _, txns, _ = _load(organization)
    return {"entry": entry_dict(index, txns[index - 1]),
            "backup": backup, "changed": True}


def edit_transaction(organization: str, index: int, *,
                     description=None, account=None, amount=None,
                     date=None, from_account=None, status=None,
                     tags=None, comment=None) -> dict:
    """Edit header fields and/or the two postings of a simple entry.

    account/amount/from_account need a simple 2-posting entry (same
    commodity, no @ cost): `account` is the counter posting,
    `from_account` the other posting, `amount` the counter
    posting's new signed amount (the from posting is its negation;
    $0.00 is allowed here, unlike add). This is the established
    add/edit pair, NOT always flow destination/source: for income
    and refunds the counter is the source and from_account the
    destination (entry_dict's "flow" names both sides). Posting
    order and posting comments are preserved. Header fields
    (description, date, status, tags, comment) edit any entry,
    splits included:
    status is ''/'*'/'!'; `tags` (list) replaces the tag: parts
    preserving other comment text; `comment` replaces the non-tag
    comment preserving tags. None means "leave unchanged" for every
    field, so status=""/tags=[]/comment="" clear theirs."""
    if all(v is None for v in (description, account, amount, date,
                               from_account, status, tags, comment)):
        raise AledgerError("bad-input", "nothing to edit")
    _, text, txns, bounds = _load(organization, write=True)
    _check_index(index, len(txns))
    txn = txns[index - 1]
    lines = text.splitlines()
    start, end = bounds[index - 1]
    block = lines[start:end]
    day, old_status, desc, old_comment = split_header(block[0])
    if date is not None:
        day = parse_entry_date(date).isoformat()
    if description is not None:
        desc = validate_description(description)
    if status is not None:
        old_status = validate_status(status)
    if comment is not None:
        old_comment = replace_comment_preserving_tags(
            old_comment, comment)
    if tags is not None:
        old_comment = replace_tags_in_comment(old_comment, tags)
    block[0] = render_header(day, old_status, desc, old_comment)
    if account is not None or amount is not None \
            or from_account is not None:
        if len(txn.postings) != 2 or any(
                p.money is None or p.cost is not None
                for p in txn.postings) or len(
                {p.money.commodity for p in txn.postings}) != 1:
            raise AledgerError(
                "bad-input",
                f"entry {index} is not a simple 2-posting entry; "
                "account/amount edits are not supported for it")
        counter = counter_posting_index(txn)
        other = 1 - counter
        commodity = txn.postings[counter].money.commodity
        accounts = [txn.postings[0].account, txn.postings[1].account]
        if account is not None:
            validate_account(account)
            accounts[counter] = account
        if from_account is not None:
            validate_account(from_account)
            accounts[other] = from_account
        if accounts[0] == accounts[1]:
            raise AledgerError(
                "bad-input",
                "account and from-account must differ")
        value = parse_amount(amount, commodity, allow_zero=True) \
            if amount is not None \
            else txn.postings[counter].money.amount
        # Posting lines are block[1:]; a 2-posting block may also
        # carry indented comments — rewrite only the posting lines,
        # in order, keeping each line's inline '; comment'.
        posting_lines = [i for i in range(1, len(block))
                         if not block[i].lstrip().startswith(";")]
        if len(posting_lines) != 2:
            raise AledgerError("internal",
                               "posting lines not found in block")
        values = [None, None]
        values[counter], values[other] = value, -value
        for pos, line_no in enumerate(posting_lines):
            _, sep, inline = block[line_no].partition(";")
            block[line_no] = (f"    {accounts[pos]}  "
                              f"{Money(values[pos], commodity)}")
            if sep and inline.strip():
                block[line_no] += f"  ; {inline.strip()}"
    return _replace_block(organization, index, block, "edit")


def delete_transaction(organization: str, index: int) -> dict:
    path, text, txns, bounds = _load(organization, write=True)
    _check_index(index, len(txns))
    lines = text.splitlines()
    start, end = bounds[index - 1]
    block = "\n".join(lines[start:end])
    blank_after = end < len(lines) and not lines[end].strip()
    del lines[start:end + (1 if blank_after else 0)]
    undo = {"op": "insert_at", "index": index, "text": block,
            "blank_after": blank_after, "undone": "delete"}
    backup = _commit(organization, path, _join(lines, text), undo)
    return {"index": index, "backup": backup, "changed": True}


def _tag_op(organization, index, tag, add: bool) -> dict:
    tag = validate_tag(tag)
    _, text, txns, bounds = _load(organization, write=True)
    _check_index(index, len(txns))
    lines = text.splitlines()
    start, end = bounds[index - 1]
    block = lines[start:end]
    day, status, desc, comment = split_header(block[0])
    comment, _ = (add_tag_to_comment(comment, tag) if add
                  else remove_tag_from_comment(comment, tag))
    block[0] = render_header(day, status, desc, comment)
    return _replace_block(organization, index, block,
                          "tag" if add else "untag")


def tag_transaction(organization: str, index: int, tag: str) -> dict:
    return _tag_op(organization, index, tag, add=True)


def untag_transaction(organization: str, index: int, tag: str) -> dict:
    return _tag_op(organization, index, tag, add=False)


def _find_block(lines, bounds, index, block_hash) -> int:
    """Block position (0-based) matching block_hash: prefer the
    recorded index, else a unique match anywhere. Raises when the
    journal changed too much to undo safely."""
    def digest(pos):
        s, e = bounds[pos]
        return _hash("\n".join(lines[s:e]))
    if isinstance(index, int) and 1 <= index <= len(bounds) \
            and digest(index - 1) == block_hash:
        return index - 1
    matches = [i for i in range(len(bounds)) if digest(i) == block_hash]
    if len(matches) == 1:
        return matches[0]
    raise AledgerError(
        "bad-input",
        "journal changed since that entry operation; "
        "undo is no longer safe (nothing changed)")


def undo_last(organization: str) -> dict:
    """Apply the most recent inverse record. Not itself undoable."""
    path, text, txns, bounds = _load(organization, write=True)
    record = peek_undo(organization)
    if record is None:
        raise AledgerError("not-found",
                           "nothing to undo for this organization")
    lines = text.splitlines()
    op, index = record["op"], record.get("index")
    if op == "delete_at" and isinstance(record.get("orig_len"), int) \
            and len(text) >= record["orig_len"] \
            and _hash(text[:record["orig_len"]]) == \
            record.get("orig_hash"):
        new_text = text[:record["orig_len"]]  # exact inverse of add
    elif op == "delete_at":
        pos = _find_block(lines, bounds, index, record["block_hash"])
        start, end = bounds[pos]
        if end < len(lines) and not lines[end].strip():
            end += 1
        del lines[start:end]
        new_text = _join(lines, text)
    elif op == "insert_at":
        block_lines = record["text"].splitlines()
        if isinstance(index, int) and 1 <= index <= len(bounds):
            at = bounds[index - 1][0]
            lines[at:at] = block_lines + \
                ([""] if record.get("blank_after") else [])
        else:  # was the last entry (or journal now shorter): append
            if lines and lines[-1].strip():
                lines.append("")
            lines += block_lines
        new_text = _join(lines, text)
    elif op == "replace_at":
        pos = _find_block(lines, bounds, index, record["new_hash"])
        start, end = bounds[pos]
        lines[start:end] = record["text"].splitlines()
        new_text = _join(lines, text)
    elif op == "replace_many":  # one bulk edit, one undo
        items = record.get("items") or []
        # Verify every block before touching any (refuse whole).
        resolved = [(_find_block(lines, bounds, i.get("index"),
                                  i.get("new_hash")),
                     i["text"].splitlines()) for i in items]
        for pos, block_lines in resolved:
            start, end = bounds[pos]
            lines[start:end] = block_lines
        index = items[0]["index"] if items else None
        new_text = _join(lines, text)
    else:  # pragma: no cover - _load validates ops
        raise AledgerError("internal", "unknown undo record")
    backup = _commit(organization, path, new_text, None)
    drop_undo(organization)
    return {"undone": record.get("undone", "add"), "index": index,
            "backup": backup, "changed": True}
