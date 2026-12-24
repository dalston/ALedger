"""services.rapid_assign — rapid-assign queue + quick tags.

Purpose: shared back-end for fast categorization screens (web
Assign rapid-assign, classify TUI quick-tag/bulk-assign):
build the queue, count quick tags, apply one assignment, apply
a tag to many. Deterministic suggestions only (rules -> learned
-> keyword via categorize.Categoriser); no AI here.
Indexes are 1-based journal indexes everywhere in this module
(web/entry convention). services.classify uses 0-based; the
conversion lives here, once.
Writes go through services.bulk_edit (backup + atomic write +
re-parse + one undo record; entry.logic.undo_last restores).
apply_assign rewrites the counter-account posting (destination
for expenses, source for income — services.txn_flow decides);
split transactions (no single counter-account) are bad-input,
never partially edited. learn=True additionally saves a learned
rule via services.classify.save_learned_rule (caller confirms
first; skipped when a specific rule already matches).
Tags are header-comment `tag:name`; the quick-tag convention is
`tmp-*` for staging groups to bulk-assign later (tmp-review).
Depends on: categorize, core, entry.journal_text, journal,
rules, services.bulk_edit/classify/filtering/journal_store/
txn_flow. No financial data in errors.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from ..categorize import Categoriser
from ..core.errors import AledgerError
from ..entry.journal_text import comment_tags, validate_tag
from ..rules import DEFAULT_ACCOUNT
from .bulk_edit import bulk_edit
from .filtering import search_matches, txn_is_uncategorized
from .journal_store import counter_account, load_journal, \
    validate_account
from .txn_flow import flow_dict

__all__ = ["build_queue", "quick_tags", "tag_indexes",
           "apply_assign", "apply_tag", "MODES", "DEFAULT_QUICK_TAG"]
MODES = ("uncategorized", "all", "tag")
DEFAULT_QUICK_TAG = "tmp-review"


def _bad(message: str):
    raise AledgerError("bad-input", message)


def _period_bounds(period) -> tuple[date | None, date | None]:
    """(from, to) inclusive from tuple/list or dict period."""
    if period is None:
        return None, None
    if isinstance(period, dict):
        raw = (period.get("from") or period.get("start"),
               period.get("to") or period.get("end"))
    elif isinstance(period, (list, tuple)) and len(period) == 2:
        raw = tuple(period)
    else:
        _bad("period must be (from, to) or {from, to}")
    out = []
    for value in raw:
        if value is None or isinstance(value, date):
            out.append(value)
        elif isinstance(value, str):
            try:
                out.append(date.fromisoformat(value.strip()))
            except ValueError:
                _bad("period dates must be YYYY-MM-DD")
        else:
            _bad("period dates must be YYYY-MM-DD")
    return out[0], out[1]


def _item(index: int, txn, categoriser) -> dict:
    flow = flow_dict(txn)
    dests = flow["destinations"]
    amount, commodity = "", ""
    if len(dests) == 1:
        amount = str(Decimal(dests[0]["amount"]))
        commodity = dests[0]["commodity"]
    elif dests and len({d["commodity"] for d in dests}) == 1:
        amount = str(sum((Decimal(d["amount"]) for d in dests),
                         Decimal(0)))
        commodity = dests[0]["commodity"]
    suggestion = categoriser.categorise(txn.description)
    account, source, confidence = (suggestion.account,
                                   suggestion.source,
                                   suggestion.confidence)
    counter = counter_account(txn)
    if account == DEFAULT_ACCOUNT and counter \
            and counter != DEFAULT_ACCOUNT:
        # Already categorized, no rule says otherwise: the
        # current account is the honest suggestion (mode=all).
        account, source, confidence = counter, "current", 1.0
    return {"index": index, "date": txn.date.isoformat(),
            "description": txn.description, "amount": amount,
            "commodity": commodity,
            "from_account": flow["from_account"],
            "to_account": flow["destination"],
            "suggestion": account, "source": source,
            "confidence": confidence,
            "tags": comment_tags(txn.comment),
            "note": getattr(txn, "note", "") or ""}


def build_queue(txns, rules=None, learned=None,
                mode: str = "uncategorized", tag: str | None = None,
                search_query: str = "", period=None,
                categoriser=None) -> list[dict]:
    """Queue items (1-based index) for mode uncategorized|all|tag.

    Item: {index, date, description, amount (str), commodity,
    from_account, to_account, suggestion, source, confidence,
    tags}. search_query uses services.search syntax; period is
    (from, to) dates/ISO strings or {from, to}, inclusive.
    Suggestion is deterministic (rules/learned/keyword); pass
    rules+learned or a ready Categoriser.
    """
    if mode not in MODES:
        _bad(f"mode must be one of {', '.join(MODES)}")
    if mode == "tag":
        if not tag:
            _bad("mode=tag needs a tag")
        tag = validate_tag(tag)
    start, end = _period_bounds(period)
    cat = categoriser or Categoriser(rules, learned)
    out = []
    for i, txn in enumerate(txns or [], start=1):
        if mode == "uncategorized" and not txn_is_uncategorized(txn):
            continue
        if mode == "tag" and tag not in comment_tags(txn.comment):
            continue
        if start and txn.date < start or end and txn.date > end:
            continue
        if search_query and not search_matches(txn, search_query):
            continue
        out.append(_item(i, txn, cat))
    return out


def quick_tags(txns) -> list[tuple[str, int]]:
    """[(tag, txn count)], tmp-* staging tags first, then count
    descending, then name."""
    counts: dict[str, int] = {}
    for txn in txns or []:
        for tag in comment_tags(txn.comment):
            counts[tag] = counts.get(tag, 0) + 1
    return sorted(counts.items(),
                  key=lambda kv: (not kv[0].startswith("tmp-"),
                                  -kv[1], kv[0]))


def tag_indexes(txns, tag: str) -> list[int]:
    """1-based indexes of transactions carrying `tag`."""
    tag = validate_tag(tag)
    return [i for i, txn in enumerate(txns or [], start=1)
            if tag in comment_tags(txn.comment)]


def apply_assign(organization: str, index: int, account: str,
                 learn: bool = False) -> dict:
    """Assign transaction `index` (1-based) counter-account to
    `account`. Returns {index, account, changed, backup,
    rule_saved}. One bulk_edit write = one undo record."""
    if isinstance(index, bool) or not isinstance(index, int) \
            or index < 1:
        _bad("index must be a positive journal index")
    if not isinstance(account, str) or not account.strip():
        _bad("account is required")
    account = account.strip()
    validate_account(account)
    if account == DEFAULT_ACCOUNT:
        _bad("account must not be expenses:uncategorized")
    _path, _text, txns = load_journal(organization)
    if index > len(txns):
        raise AledgerError("not-found", f"no transaction {index}")
    txn = txns[index - 1]
    counter = counter_account(txn)
    if counter is None:
        _bad(f"transaction {index} has no single counter-account "
             "(split); edit it directly")
    if counter == account:
        return {"index": index, "account": account,
                "changed": False, "backup": "", "rule_saved": False}
    flow = flow_dict(txn)
    field = "to_account" if flow["destination"] == counter \
        else "from_account"
    result = bulk_edit(organization, [index], {field: account})
    if result["skipped"] or index not in result["changed_indexes"]:
        _bad(f"transaction {index} could not be assigned "
             "(split or same From/To)")
    rule_saved = False
    if learn:
        from .classify import save_learned_rule
        rule_saved = save_learned_rule(
            organization, txn.description, account) is not None
    return {"index": index, "account": account, "changed": True,
            "backup": result["backup"], "rule_saved": rule_saved}


def apply_tag(organization: str, indexes, tag: str,
              mode: str = "add") -> dict:
    """Add/remove/replace `tag` on 1-based `indexes` in one
    bulk_edit write (one undo). Returns {tag, mode,
    changed_indexes, unchanged_indexes, backup}."""
    if mode not in ("add", "remove", "replace"):
        _bad("tag mode must be add, remove or replace")
    tag = validate_tag(tag)
    result = bulk_edit(organization, list(indexes or []),
                       {"tags": {"mode": mode, "values": [tag]}})
    return {"tag": tag, "mode": mode,
            "changed_indexes": result["changed_indexes"],
            "unchanged_indexes": result["unchanged_indexes"],
            "backup": result["backup"]}
