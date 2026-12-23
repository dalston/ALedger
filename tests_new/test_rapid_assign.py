"""test_rapid_assign — services.rapid_assign + classify t/T.

Synthetic journal in tmp data only. Pins queue modes/search/
period, tmp- tag counts, apply+undo (assign and tag), income
counter-account assignment, split rejection, and the classify
quick-tag / bulk-assign-tag actions with a fake screen.
"""
from __future__ import annotations

import pytest

from aledger.core.errors import AledgerError
from aledger.core.paths import ensure_organization, journal_file
from aledger.entry import logic
from aledger.journal import parse_file, parse_journal
from aledger.services.rapid_assign import (apply_assign, apply_tag,
                                          build_queue, quick_tags,
                                          tag_indexes)
from aledger.tui import classify_actions, common

ORG = "organization-1"
JOURNAL = """\
2026-01-03 WALMART SUPERCENTER  ; tag:tmp-review, tag:household
    assets:bank:checking  $-50.00
    expenses:uncategorized  $50.00

2026-01-04 MYSTERY SHOP  ; tag:tmp-review
    assets:bank:checking  $-25.00
    expenses:uncategorized  $25.00

2026-02-01 PAYROLL
    assets:bank:checking  $2,000.00
    income:uncategorized  $-2,000.00

2026-02-02 NETFLIX.COM  ; tag:household
    assets:bank:checking  $-15.49
    expenses:subscriptions:streaming  $15.49

2026-02-03 SPLIT STORE
    assets:bank:checking  $-30.00
    expenses:food:grocery  $20.00
    expenses:household  $10.00
"""


@pytest.fixture()
def org(tmp_path, monkeypatch):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    ensure_organization(ORG)
    journal_file(ORG).write_text(JOURNAL, encoding="utf-8")
    return tmp_path


@pytest.fixture()
def txns():
    return parse_journal(JOURNAL)


def _accounts(index):
    return [p.account for p in parse_file(journal_file(ORG))
            [index - 1].postings]


# -- queue -----------------------------------------------------------------

def test_queue_uncategorized_default(txns):
    items = build_queue(txns)
    assert [i["index"] for i in items] == [1, 2, 3]  # 1-based
    first = items[0]
    assert first["amount"] == "50.00"
    assert first["commodity"] == "USD"
    assert first["from_account"] == "assets:bank:checking"
    assert first["to_account"] == "expenses:uncategorized"
    assert first["suggestion"] == "expenses:food:grocery"
    assert first["source"] == "keyword"
    assert first["tags"] == ["tmp-review", "household"]
    assert items[2]["from_account"] == "income:uncategorized"


def test_queue_modes_search_period(txns):
    assert len(build_queue(txns, mode="all")) == 5
    tagged = build_queue(txns, mode="tag", tag="tmp-review")
    assert [i["index"] for i in tagged] == [1, 2]
    assert [i["index"] for i in build_queue(
        txns, mode="all", search_query="netflix")] == [4]
    feb = build_queue(txns, mode="all",
                      period=("2026-02-01", "2026-02-28"))
    assert [i["index"] for i in feb] == [3, 4, 5]
    current = build_queue(txns, mode="all")[3]
    assert current["suggestion"] == \
        "expenses:subscriptions:streaming"


def test_queue_bad_mode_and_tag(txns):
    with pytest.raises(AledgerError):
        build_queue(txns, mode="bogus")
    with pytest.raises(AledgerError):
        build_queue(txns, mode="tag")
    with pytest.raises(AledgerError):
        build_queue(txns, mode="all", period=("junk", None))


def test_quick_tags_tmp_first(txns):
    assert quick_tags(txns) == [("tmp-review", 2),
                                ("household", 2)]
    assert tag_indexes(txns, "household") == [1, 4]


# -- apply + undo -------------------------------------------------------------

def test_apply_assign_and_undo(org):
    result = apply_assign(ORG, 2, "expenses:shopping:online")
    assert result["changed"] is True and result["backup"]
    assert "expenses:shopping:online" in _accounts(2)
    logic.undo_last(ORG)
    assert "expenses:uncategorized" in _accounts(2)


def test_apply_assign_income_counter(org):
    # Income counter is the From side; assign must rewrite it,
    # not the bank destination.
    apply_assign(ORG, 3, "income:salary")
    assert _accounts(3) == ["assets:bank:checking", "income:salary"]


def test_apply_assign_noop_and_rejects(org):
    noop = apply_assign(ORG, 4, "expenses:subscriptions:streaming")
    assert noop["changed"] is False
    with pytest.raises(AledgerError):
        apply_assign(ORG, 5, "expenses:food")  # split
    with pytest.raises(AledgerError):
        apply_assign(ORG, 1, "expenses:uncategorized")
    with pytest.raises(AledgerError):
        apply_assign(ORG, 99, "expenses:food")


def test_apply_assign_learn(org):
    result = apply_assign(ORG, 2, "expenses:shopping:online",
                          learn=True)
    assert result["rule_saved"] is True


def test_apply_tag_and_undo(org):
    result = apply_tag(ORG, [2, 4], "tmp-later", "add")
    assert result["changed_indexes"] == [2, 4]
    txns = parse_file(journal_file(ORG))
    assert tag_indexes(txns, "tmp-later") == [2, 4]
    logic.undo_last(ORG)  # one undo restores the batch
    txns = parse_file(journal_file(ORG))
    assert tag_indexes(txns, "tmp-later") == []
    removed = apply_tag(ORG, [1, 2], "tmp-review", "remove")
    assert removed["changed_indexes"] == [1, 2]
    with pytest.raises(AledgerError):
        apply_tag(ORG, [1], "bad tag!", "add")
    with pytest.raises(AledgerError):
        apply_tag(ORG, [1], "tmp-x", "bogus")


# -- classify t / T actions -----------------------------------------------------

class _Item:
    def __init__(self, index):
        self.index = index


def test_classify_quick_tag_marked(org, monkeypatch):
    monkeypatch.setattr(common, "prompt",
                        lambda scr, text, initial="": "tmp-later")
    message, clear = classify_actions.quick_tag(
        None, ORG, _Item(1), {1}, [])
    assert clear is True and "tagged 1 as tmp-later" in message
    # Already tagged: no change, still reported.
    monkeypatch.setattr(common, "prompt",
                        lambda scr, text, initial="": "tmp-review")
    message, _ = classify_actions.quick_tag(
        None, ORG, _Item(0), set(), [])
    assert "already tagged" in message


def test_classify_bulk_assign_tag(org, monkeypatch):
    answers = iter(["tmp-review", "expenses:food:grocery"])
    monkeypatch.setattr(common, "prompt",
                        lambda scr, text, initial="": next(answers))
    confirms = iter([True, True])  # assign, then remove tag
    monkeypatch.setattr(common, "confirm",
                        lambda scr, text: next(confirms))
    message = classify_actions.bulk_assign_tag(None, ORG)
    assert "assigned 2 tagged tmp-review" in message
    assert "tag tmp-review removed" in message
    assert "expenses:food:grocery" in _accounts(1)
    assert "expenses:food:grocery" in _accounts(2)
    txns = parse_file(journal_file(ORG))
    assert tag_indexes(txns, "tmp-review") == []


def test_classify_bulk_assign_cancel_and_missing(org, monkeypatch):
    monkeypatch.setattr(common, "prompt",
                        lambda scr, text, initial="": "tmp-nope")
    message = classify_actions.bulk_assign_tag(None, ORG)
    assert "no transactions tagged tmp-nope" in message
    assert "tmp-review (2)" in message  # known tags hinted
    answers = iter(["tmp-review", "expenses:food:grocery"])
    monkeypatch.setattr(common, "prompt",
                        lambda scr, text, initial="": next(answers))
    monkeypatch.setattr(common, "confirm",
                        lambda scr, text: False)
    before = journal_file(ORG).read_bytes()
    message = classify_actions.bulk_assign_tag(None, ORG)
    assert message == "cancelled — nothing assigned"
    assert journal_file(ORG).read_bytes() == before


def test_classify_help_and_legend_name_tag_keys():
    from aledger.tui.classify import HELP
    assert "t tag" in HELP and "T assign-tag" in HELP
    assert "quick-tag (t" in classify_actions.ACTION_LEGEND
    assert "bulk-assign tag (T)" in classify_actions.ACTION_LEGEND
