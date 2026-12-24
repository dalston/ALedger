"""pipeline.ofx_import — OFX/QFX import plan via shared matcher.
Exact duplicates (incl. same FITID + every field) auto-skip;
a FITID/near match with any differing field is a conflict
(1 existing / 2 replace / 3 modify / 4 add), never silently
skipped or merged. Default on_conflict=skip keeps existing
and reports conflicts; ask leaves them unresolved for the
chooser. Counter-account: `account` flag, else categoriser.
Amounts Decimal; FITID stored as a journal comment tag."""
from __future__ import annotations

from ..categorize import Categoriser
from ..core.money import Money
from ..csv_import import DEFAULT_BANK_ACCOUNT
from ..journal import Posting, Transaction
from ..rules import Rules
from ..services.import_apply import resolve_plan
from ..services.import_conflicts import (ConflictMatcher,
                                         normalize_resolutions)
from .compare import Entry, entry_dict
from .ofx import OfxTransaction

__all__ = ["ofx_import_plan", "ofx_import_plan_full"]


def ofx_import_plan_full(ofx_txns: list[OfxTransaction],
                         journal: list[Transaction],
                         rules: Rules,
                         bank_account: str = DEFAULT_BANK_ACCOUNT,
                         account: str | None = None, *,
                         resolutions=None,
                         on_conflict: str | None = "skip") -> dict:
    """{appends, replacements, report, unresolved}."""
    categoriser = Categoriser(rules)
    incoming, preview = {}, []
    for index, txn in enumerate(ofx_txns):
        if account:
            counter, source = account, "flag"
        else:
            result = categoriser.categorise(txn.description)
            counter, source = result.account, result.source
        money = Money(txn.amount, txn.currency)
        comment = f"fitid:{txn.fitid}" if txn.fitid else ""
        incoming[index] = Transaction(
            date=txn.date, description=txn.description,
            postings=[Posting(bank_account, money),
                      Posting(counter, -money)], comment=comment)
        preview.append({
            **entry_dict(Entry(txn.date, txn.description,
                               txn.amount)),
            "index": index, "fitid": txn.fitid,
            "account": counter, "source": source})
    matcher = ConflictMatcher(journal, bank_account)
    classes = [matcher.classify(i, incoming[i],
                                fitid=ofx_txns[i].fitid,
                                check_number=ofx_txns[i].check_number)
               for i in range(len(ofx_txns))]
    for row, cls in zip(preview, classes):
        row["duplicate"] = cls["kind"] == "exact"
        row["conflict"] = cls["conflict"]
    plan = resolve_plan(
        classes, incoming, journal, bank_account,
        resolutions=normalize_resolutions(resolutions),
        on_conflict=on_conflict if on_conflict != "ask" else None)
    summary = plan["summary"]
    uncategorised = sum(
        1 for row, cls in zip(preview, classes)
        if row["source"] == "uncategorized"
        and cls["kind"] != "exact")
    report = {
        "rows": len(ofx_txns), "to_import": summary["imported"],
        "appended": summary["appended"],
        "replaced": summary["replaced"],
        "modified": summary["modified"],
        "kept_existing": summary["kept_existing"],
        "added_not_duplicate": summary["added_not_duplicate"],
        "exact_duplicates": summary["exact_skipped"],
        "conflicts": [c["conflict"] for c in classes
                      if c["conflict"]],
        "conflict_count": summary["conflicts"],
        "unresolved_conflicts": len(plan["unresolved"]),
        "skipped_duplicates": summary["exact_skipped"]
        + summary["kept_existing"],
        "uncategorised": uncategorised, "preview": preview}
    return {"appends": plan["appends"],
            "replacements": plan["replacements"],
            "report": report, "unresolved": plan["unresolved"]}


def ofx_import_plan(ofx_txns, journal, rules,
                    bank_account: str = DEFAULT_BANK_ACCOUNT,
                    account: str | None = None, **kwargs):
    """Legacy shape: (new transactions to append, report).
    Replacements need ofx_import_plan_full + write_plan."""
    full = ofx_import_plan_full(ofx_txns, journal, rules,
                                bank_account, account, **kwargs)
    return full["appends"], full["report"]
