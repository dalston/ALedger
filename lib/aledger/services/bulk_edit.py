"""services.bulk_edit — bulk edit selected transactions.

Purpose: one shared write path for editing many transactions at
once (Web bulk panel today; CLI/TUI can call the same service).
Fields: date (fuzzy), from_account, to_account, status, tags
(add/remove/replace), comment (append/replace/clear). Amount and
description are NEVER bulk-editable and are rejected if sent.
Only fields present in `fields` are applied; untouched fields and
all amounts/descriptions/posting order/comments survive verbatim
(text-level block rewrites, like entry.logic).
Invariants:
  - One commit for the whole batch: backup + atomic write +
    re-parse (entry.store.commit); one undo record
    (replace_many) restores every changed block.
  - Splits (>2 postings or flow-split): header fields apply;
    From/To are skipped per-row with a note, never corrupting
    postings. Balance is preserved (amounts never touched).
  - Archived organizations reject writes (entry.store.load).
  - Errors carry counts/indexes only, never journal content.
Depends on: core, entry (store/journal_text), services.txn_flow.
"""
from __future__ import annotations

from ..core.errors import AledgerError
from ..core.fuzzy_dates import parse_fuzzy_date
from ..entry.journal_text import (
    add_tag_to_comment, remove_tag_from_comment, render_header,
    replace_comment_preserving_tags, replace_tags_in_comment,
    split_header, validate_account, validate_comment,
    validate_status, validate_tag)
from ..entry.store import (block_hash, check_index, commit,
                           entry_dict, join_lines, load)
from .txn_flow import flow_dict

__all__ = ["bulk_edit", "FIELDS", "MAX_INDEXES"]

FIELDS = ("date", "from_account", "to_account", "status",
          "tags", "comment")
MAX_INDEXES = 500
_STATUS_WORDS = {"cleared": "*", "pending": "!", "unmarked": "",
                 "*": "*", "!": "!", "": ""}


def _bad(message: str):
    raise AledgerError("bad-input", message)


def _validate_indexes(indexes) -> list[int]:
    if not isinstance(indexes, (list, tuple)) or not indexes:
        _bad("indexes must be a non-empty list")
    if len(indexes) > MAX_INDEXES:
        _bad(f"too many transactions (max {MAX_INDEXES})")
    out = []
    for value in indexes:
        if isinstance(value, bool) or not isinstance(value, int):
            _bad("indexes must be integers")
        if value not in out:
            out.append(value)
    return out


def _validate_fields(fields) -> dict:
    """Normalised field spec; only set fields survive."""
    if not isinstance(fields, dict) or not fields:
        _bad("fields must name at least one field to change")
    for forbidden in ("amount", "description"):
        if forbidden in fields:
            _bad(f"{forbidden} cannot be bulk-edited")
    unknown = set(fields) - set(FIELDS)
    if unknown:
        _bad(f"unknown field(s): {', '.join(sorted(unknown))}")
    spec = {}
    if fields.get("date") is not None:
        raw = fields["date"]
        if not isinstance(raw, str) or not raw.strip():
            _bad("date must be a fuzzy date string")
        try:
            spec["date"] = parse_fuzzy_date(raw.strip())
        except ValueError:
            raise AledgerError(
                "bad-date",
                "date not understood (try 2026-01-05, today, "
                "yesterday)") from None
    for key in ("from_account", "to_account"):
        if fields.get(key) is not None:
            value = fields[key]
            if not isinstance(value, str) or not value.strip():
                _bad(f"{key} must be an account name")
            validate_account(value.strip())
            spec[key] = value.strip()
    if spec.get("from_account") and \
            spec["from_account"] == spec.get("to_account"):
        _bad("from_account and to_account must differ")
    if fields.get("status") is not None:
        word = fields["status"]
        if not isinstance(word, str) or \
                word.strip().lower() not in _STATUS_WORDS:
            _bad("status must be cleared, pending or unmarked")
        spec["status"] = validate_status(
            _STATUS_WORDS[word.strip().lower()])
    if fields.get("tags") is not None:
        tags = fields["tags"]
        if not isinstance(tags, dict) or \
                tags.get("mode") not in ("add", "remove", "replace"):
            _bad("tags needs mode add, remove or replace")
        values = tags.get("values")
        if not isinstance(values, list) or not all(
                isinstance(v, str) for v in values):
            _bad("tags values must be a list of strings")
        clean = list(dict.fromkeys(validate_tag(v) for v in values))
        if tags["mode"] != "replace" and not clean:
            _bad("tags values must not be empty")
        spec["tags"] = {"mode": tags["mode"], "values": clean}
    if fields.get("comment") is not None:
        comment = fields["comment"]
        if not isinstance(comment, dict) or \
                comment.get("mode") not in ("append", "replace",
                                            "clear"):
            _bad("comment needs mode append, replace or clear")
        value = comment.get("value", "")
        if comment["mode"] != "clear":
            value = validate_comment(value)
            if not value:
                _bad("comment value must not be empty")
        spec["comment"] = {"mode": comment["mode"], "value": value}
    if not spec:
        _bad("fields must name at least one field to change")
    return spec


def _apply_header(block, spec):
    day, status, desc, comment = split_header(block[0])
    if "date" in spec:
        day = spec["date"].isoformat()
    if "status" in spec:
        status = spec["status"]
    if "comment" in spec:
        mode, value = spec["comment"]["mode"], spec["comment"]["value"]
        if mode == "clear":
            comment = replace_comment_preserving_tags(comment, "")
        elif mode == "replace":
            comment = replace_comment_preserving_tags(comment, value)
        else:  # append to the non-tag text, tags preserved
            existing = ", ".join(
                p.strip() for p in comment.split(",")
                if p.strip() and not p.strip().startswith("tag:"))
            joined = f"{existing}, {value}" if existing else value
            comment = replace_comment_preserving_tags(
                comment, joined)
    if "tags" in spec:
        mode, values = spec["tags"]["mode"], spec["tags"]["values"]
        if mode == "replace":
            comment = replace_tags_in_comment(comment, values)
        elif mode == "add":
            for tag in values:
                comment, _ = add_tag_to_comment(comment, tag)
        else:
            for tag in values:
                comment, _ = remove_tag_from_comment(comment, tag)
    block[0] = render_header(day, status, desc, comment)


def _apply_accounts(block, txn, spec, index, skipped):
    """Rewrite From/To posting account tokens only (amount text,
    order and inline comments untouched). Splits are skipped."""
    if "from_account" not in spec and "to_account" not in spec:
        return
    flow = flow_dict(txn)
    if len(txn.postings) != 2 or flow["split"]:
        skipped.append({
            "index": index, "field": "accounts",
            "reason": "split transaction: From/To skipped"})
        return
    dest = flow["destination"]
    dest_pos = next(
        (i for i, p in enumerate(txn.postings)
         if p.account == dest), 1)
    src_pos = 1 - dest_pos
    accounts = [txn.postings[0].account, txn.postings[1].account]
    if "to_account" in spec:
        accounts[dest_pos] = spec["to_account"]
    if "from_account" in spec:
        accounts[src_pos] = spec["from_account"]
    if accounts[0] == accounts[1]:
        skipped.append({
            "index": index, "field": "accounts",
            "reason": "From and To would be the same account"})
        return
    posting_lines = [i for i in range(1, len(block))
                     if not block[i].lstrip().startswith(";")]
    if len(posting_lines) != 2:
        _bad("posting lines not found in block")
    for pos, line_no in enumerate(posting_lines):
        line = block[line_no]
        indent = line[:len(line) - len(line.lstrip())]
        rest = line.lstrip()
        old = txn.postings[pos].account
        if rest == old or rest.startswith(old + " ") or \
                rest.startswith(old + "\t"):
            block[line_no] = indent + accounts[pos] + rest[len(old):]


def bulk_edit(organization: str, indexes, fields,
              account_map=None, undo_label=None,
              undone="bulk-edit") -> dict:
    """Apply `fields` to every transaction in `indexes` (1-based
    journal indexes). `account_map` {index: account} assigns a
    per-transaction counter-account (AI auto-assign batch; one
    undo record for all). Returns updated entries + summary."""
    wanted = _validate_indexes(indexes)
    spec = _validate_fields(fields) if fields else {}
    amap = {}
    for idx, acct in (account_map or {}).items():
        if idx not in wanted or not isinstance(acct, str):
            _bad("account_map keys must be selected indexes")
        validate_account(acct.strip())
        amap[idx] = acct.strip()
    if not spec and not amap:
        _bad("fields must name at least one field to change")
    path, text, txns, bounds = load(organization, write=True)
    for index in wanted:
        check_index(index, len(txns))
    lines = text.splitlines()
    changed, skipped, undo_items = [], [], []
    for index in wanted:
        start, end = bounds[index - 1]
        block = list(lines[start:end])
        old_block = "\n".join(block)
        _apply_header(block, spec)
        ispec = spec
        if index in amap:
            # Counter-account side: destination for expenses,
            # source for income (txn_flow decides, as assign).
            from .journal_store import counter_account
            flow = flow_dict(txns[index - 1])
            side = ("to_account" if flow["destination"] ==
                    counter_account(txns[index - 1])
                    else "from_account")
            ispec = {**spec, side: amap[index]}
        _apply_accounts(block, txns[index - 1], ispec, index,
                        skipped)
        new_block = "\n".join(block)
        if new_block != old_block:
            lines[start:end] = block
            changed.append(index)
            undo_items.append({"index": index, "text": old_block,
                               "new_hash": block_hash(new_block)})
    backup = ""
    if changed:
        undo = {"op": "replace_many", "items": undo_items,
                "undone": undone}
        if undo_label:
            undo["label"] = undo_label
        backup = commit(organization, path,
                        join_lines(lines, text), undo)
        _, _, txns, _ = load(organization)
    return {
        "updated": [entry_dict(i, txns[i - 1]) for i in changed],
        "changed_indexes": changed,
        "unchanged_indexes": [i for i in wanted
                              if i not in changed],
        "skipped": skipped,
        "fields_changed": [f for f in FIELDS if f in spec]
            + (["to_account"] if amap and "to_account" not in spec else []),
        "resolved_date": (spec["date"].isoformat()
                          if "date" in spec else None),
        "backup": backup,
        "changed": bool(changed),
    }
