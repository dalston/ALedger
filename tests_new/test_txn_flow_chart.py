"""test_txn_flow_chart — destination/from semantic rule (txn_flow) and
chart aggregation (txn_chart). Synthetic transactions only."""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest

from aledger.core.money import Money
from aledger.journal import Posting, Transaction, parse_journal
from aledger.services.txn_chart import (aggregate, chart_kind,
                                       default_categorize)
from aledger.services.txn_flow import (flow_dict,
                                       flow_from_posting_dicts)


def _txn(*postings, day="2026-01-05", desc="X", comment="",
         status=""):
    return Transaction(
        date.fromisoformat(day), desc,
        [Posting(acct, Money(Decimal(amt), com))
         for acct, amt, com in postings], comment, status)


def _usd(*postings, **kw):
    return _txn(*[(a, amt, "USD") for a, amt in postings], **kw)


# -- txn_flow: the semantic rule -------------------------------------------

@pytest.mark.parametrize("postings,dest,source", [
    # expense: dest expense, from bank
    ([("assets:bank:checking", "-50.00"),
      ("expenses:food:grocery", "50.00")],
     "expenses:food:grocery", "assets:bank:checking"),
    # income: dest bank, from income
    ([("assets:bank:checking", "2000.00"),
      ("income:salary", "-2000.00")],
     "assets:bank:checking", "income:salary"),
    # transfer: dest receiving account
    ([("assets:bank:checking", "-100.00"),
      ("assets:bank:savings", "100.00")],
     "assets:bank:savings", "assets:bank:checking"),
    # refund/pending reversal: labels do NOT flip — dest is
    # still the expense purpose account, amount negative
    ([("assets:bank:checking", "20.00"),
      ("expenses:food:grocery", "-20.00")],
     "expenses:food:grocery", "assets:bank:checking"),
    # card purchase: dest expense, from liability
    ([("liabilities:credit:visa", "-80.00"),
      ("expenses:travel", "80.00")],
     "expenses:travel", "liabilities:credit:visa"),
    # card payment: dest liability, from bank
    ([("assets:bank:checking", "-80.00"),
      ("liabilities:credit:visa", "80.00")],
     "liabilities:credit:visa", "assets:bank:checking"),
    # uncategorized
    ([("assets:bank:checking", "-9.99"),
      ("expenses:uncategorized", "9.99")],
     "expenses:uncategorized", "assets:bank:checking"),
])
def test_flow_sign_rule_shapes(postings, dest, source):
    flow = flow_dict(_usd(*postings))
    assert flow["destination"] == dest
    assert flow["destination_label"] == dest
    assert flow["from_account"] == source
    assert flow["from_label"] == source
    assert flow["split"] is False and flow["simple"] is True
    assert flow["destinations"][0]["account"] == dest
    assert flow["sources"][0]["account"] == source
    # Destination amount is signed (refund negative); source
    # is its negation in these 2-posting shapes.
    assert Decimal(flow["destinations"][0]["amount"]) == \
        -Decimal(flow["sources"][0]["amount"])
    assert flow["from_tip"].startswith(f"From: {source} $")
    assert flow["dest_tip"].startswith(f"To: {dest} $")
    assert flow["amount"] == flow["destinations"][0]["display"]


def test_flow_split_both_sides():
    flow = flow_dict(_usd(
        ("assets:bank:checking", "-60.00"),
        ("liabilities:credit:visa", "-40.00"),
        ("expenses:food:grocery", "70.00"),
        ("expenses:household", "30.00")))
    assert flow["destination"] == "" and flow["from_account"] == ""
    assert flow["destination_label"] == "Split (2)"
    assert flow["from_label"] == "Split (2)"
    assert flow["split"] is True and flow["simple"] is False
    assert flow["amount"] == "$100.00"  # destination total
    assert flow["from_tip"] == (
        "From: assets:bank:checking $60.00, "
        "liabilities:credit:visa $40.00")
    assert flow["dest_tip"] == (
        "To: expenses:food:grocery $70.00, "
        "expenses:household $30.00")


def test_flow_zero_postings_neither_and_all_zero_fallback():
    flow = flow_dict(_usd(("assets:bank:checking", "-10.00"),
                          ("expenses:food", "10.00"),
                          ("expenses:other", "0.00")))
    assert [e["account"] for e in flow["destinations"]] == \
        ["expenses:food"]
    assert [e["account"] for e in flow["sources"]] == \
        ["assets:bank:checking"]
    assert flow["simple"] is False
    zero = flow_dict(_usd(("assets:bank:checking", "0.00"),
                          ("expenses:food", "0.00")))
    assert zero["destination"] == "expenses:food"
    assert zero["from_account"] == "assets:bank:checking"
    assert zero["amount"] == "$0.00" and zero["simple"] is True
    assert zero["from_tip"] == "From: assets:bank:checking $0.00"
    single = flow_dict(_usd(("expenses:food", "0.00")))
    assert single["destination"] == "expenses:food"
    assert single["sources"] == [] and single["from_tip"] == ""
    empty = flow_dict(Transaction(date(2026, 1, 1), "X", []))
    assert empty["destinations"] == [] and empty["amount"] == ""
    assert empty["destination_label"] == ""


def test_flow_inferred_and_costed_postings():
    # Inferred (amount-less) posting: valued as the negation.
    txn = Transaction(date(2026, 1, 1), "X", [
        Posting("assets:bank:checking", Money(Decimal("-42.00"))),
        Posting("expenses:food")])
    flow = flow_dict(txn)
    assert flow["destination"] == "expenses:food"
    assert flow["amount"] == "$42.00"
    # @ cost is the effective value: dest crypto at its $ cost.
    txns = parse_journal(
        "2026-01-01 Buy\n"
        "    assets:crypto  0.005 BTC @ $98,000.00\n"
        "    assets:bank:checking  $-490.00\n")
    flow = flow_dict(txns[0])
    assert flow["destination"] == "assets:crypto"
    assert flow["amount"] == "$490.00"
    assert flow["destinations"][0]["commodity"] == "USD"


def test_flow_multi_commodity_amount_is_first_destination():
    flow = flow_dict(_txn(("assets:bank:checking", "-10.00", "USD"),
                          ("expenses:food", "10.00", "USD"),
                          ("assets:bank:ils", "-36.00", "ILS"),
                          ("expenses:travel", "36.00", "ILS")))
    assert flow["amount"] == "$10.00"  # never summed across
    assert flow["split"] is True


def test_flow_from_posting_dicts_dashboard_shape():
    flow = flow_from_posting_dicts([
        {"account": "assets:bank:checking", "amount": "-50.00",
         "commodity": "USD", "display": "$-50.00"},
        {"account": "expenses:food", "amount": "50.00",
         "commodity": "USD", "display": "$50.00"}])
    assert flow["destination"] == "expenses:food"
    assert flow["from_account"] == "assets:bank:checking"
    assert flow["amount"] == "$50.00" and flow["simple"] is True
    # None amount = inferred balancing posting; commodity defaults.
    flow = flow_from_posting_dicts([
        {"account": "assets:bank:checking", "amount": -5},
        {"account": "expenses:food", "amount": None}])
    assert flow["destination"] == "expenses:food"
    assert flow["amount"] == "$5.00"
    with pytest.raises(ValueError):
        flow_from_posting_dicts(
            [{"account": "expenses:food", "amount": 1.5}])
    with pytest.raises(ValueError):
        flow_from_posting_dicts(
            [{"account": "expenses:food", "amount": "abc"}])


# -- txn_chart: aggregate ----------------------------------------------

def _sample():
    return [
        _usd(("assets:bank:checking", "-50.00"),
             ("expenses:food:grocery", "50.00"),
             desc="WALMART", comment="tag:household, tag:weekly"),
        _usd(("assets:bank:checking", "-30.00"),
             ("expenses:food:grocery", "20.00"),
             ("expenses:household", "10.00"),
             desc="WALMART", comment="tag:household"),
        _usd(("assets:bank:checking", "2000.00"),
             ("income:salary", "-2000.00"), desc="PAYROLL"),
        _usd(("assets:bank:checking", "-12.00"),
             ("expenses:food:dining", "12.00"), desc="CAFE",
             status="*"),
    ]


def test_aggregate_account_sorted_with_shares():
    result = aggregate(_sample()[:2] + _sample()[3:])
    assert result["categorize"] == "account"
    assert result["commodity"] == "USD"
    assert result["commodities"] == ["USD"]
    assert result["total"] == "92.00" and result["count"] == 3
    assert result["bucket"] is None
    rows = result["rows"]
    assert [(r["label"], r["value"], r["count"]) for r in rows] == [
        ("expenses:food:grocery", "70.00", 2),
        ("expenses:food:dining", "12.00", 1),
        ("expenses:household", "10.00", 1)]
    assert rows[0]["account"] == "expenses:food:grocery"
    assert rows[0]["display"] == "$70.00"
    assert rows[0]["share"] == pytest.approx(70 / 92)
    assert rows[0]["pct"] == pytest.approx(70 / 92 * 100)


def test_aggregate_description_tag_status():
    txns = _sample()[:2] + _sample()[3:]
    rows = aggregate(txns, "description")["rows"]
    assert [(r["label"], r["value"], r["count"], r["account"])
            for r in rows] == [("WALMART", "80.00", 2, ""),
                               ("CAFE", "12.00", 1, "")]
    result = aggregate(txns, "tag")
    rows = {r["label"]: r for r in result["rows"]}
    # Multi-tag txn counts in full under each tag; untagged bucket.
    assert rows["household"]["value"] == "80.00"
    assert rows["household"]["count"] == 2
    assert rows["weekly"]["value"] == "50.00"
    assert rows["untagged"]["value"] == "12.00"
    assert result["total"] == "92.00"  # not the tag-row sum
    rows = aggregate(txns, "status")["rows"]
    assert [(r["label"], r["value"]) for r in rows] == [
        ("uncleared", "80.00"), ("cleared", "12.00")]
    pending = aggregate([_usd(("assets:bank:checking", "-1.00"),
                               ("expenses:food", "1.00"),
                               status="!")], "status")["rows"]
    assert pending[0]["label"] == "pending"


def test_aggregate_amount_buckets_boundaries():
    amounts = ["0.00", "9.99", "10.00", "24.99", "25.00",
               "999.99", "1000.00", "5000.00"]
    txns = [_usd(("assets:bank:checking", f"-{a}"),
                 ("expenses:food", a)) for a in amounts]
    rows = {r["label"]: r
            for r in aggregate(txns, "amount")["rows"]}
    assert rows["0"]["count"] == 1
    assert rows["<10"]["value"] == "9.99"
    assert rows["10-25"]["value"] == "34.99"
    assert rows["10-25"]["count"] == 2
    assert rows["25-50"]["value"] == "25.00"
    assert rows["500-1000"]["value"] == "999.99"
    assert rows[">=1000"]["value"] == "6000.00"
    assert rows[">=1000"]["count"] == 2


def _dated(days, amount="10.00"):
    base = date(2026, 1, 5)  # a Monday
    return [_usd(("assets:bank:checking", f"-{amount}"),
                 ("expenses:food", amount),
                 day=(base + timedelta(days=d)).isoformat())
            for d in days]


@pytest.mark.parametrize("span,bucket", [
    (0, "day"), (31, "day"), (32, "week"), (120, "week"),
    (121, "month")])
def test_aggregate_date_granularity_by_span(span, bucket):
    result = aggregate(_dated([0, span]), "date")
    assert result["bucket"] == bucket


def test_aggregate_date_rows_chronological():
    result = aggregate(_dated([9, 0, 1, 1]), "date")
    assert result["bucket"] == "day"
    assert [(r["label"], r["value"], r["count"])
            for r in result["rows"]] == [
        ("2026-01-05", "10.00", 1), ("2026-01-06", "20.00", 2),
        ("2026-01-14", "10.00", 1)]
    # Week buckets are Monday-start; month buckets are YYYY-MM.
    weeks = aggregate(_dated([0, 2, 40]), "date")
    assert weeks["bucket"] == "week"
    assert [r["label"] for r in weeks["rows"]] == [
        "2026-01-05", "2026-02-09"]
    assert weeks["rows"][0]["value"] == "20.00"
    months = aggregate(_dated([0, 200]), "date")
    assert months["bucket"] == "month"
    assert [r["label"] for r in months["rows"]] == [
        "2026-01", "2026-07"]


def test_aggregate_never_sums_commodities():
    txns = [
        _txn(("assets:bank:checking", "-50.00", "USD"),
             ("expenses:food", "50.00", "USD")),
        _txn(("assets:bank:ils", "-360.00", "ILS"),
             ("expenses:travel", "360.00", "ILS")),
    ]
    result = aggregate(txns)  # ILS dominant by absolute total
    assert result["commodity"] == "ILS"
    assert result["commodities"] == ["ILS", "USD"]
    assert result["total"] == "360.00" and result["count"] == 1
    assert [r["label"] for r in result["rows"]] == ["expenses:travel"]
    usd = aggregate(txns, commodity="usd")
    assert usd["commodity"] == "USD" and usd["total"] == "50.00"
    assert usd["commodities"] == ["ILS", "USD"]
    absent = aggregate(txns, commodity="EUR")
    assert absent["rows"] == [] and absent["total"] == "0.00"
    assert absent["count"] == 0
    # USD wins an absolute-total tie.
    tie = aggregate([
        _txn(("assets:bank:checking", "-50.00", "USD"),
             ("expenses:food", "50.00", "USD")),
        _txn(("assets:bank:ils", "-50.00", "ILS"),
             ("expenses:travel", "50.00", "ILS"))])
    assert tie["commodity"] == "USD"
    assert tie["commodities"] == ["USD", "ILS"]


def test_aggregate_empty_and_no_destination_and_dict_txns():
    empty = aggregate([])
    assert empty["rows"] == [] and empty["total"] == "0.00"
    assert empty["commodity"] == "USD" and empty["count"] == 0
    source_only = aggregate([_usd(("assets:bank:checking",
                                    "-10.00"))])
    assert source_only["rows"] == [] and source_only["count"] == 0
    dicts = [{"date": "2026-01-05", "description": "CAFE",
              "status": "*", "tags": ["work"],
              "postings": [
                  {"account": "assets:bank:checking",
                   "amount": "-12.00", "commodity": "USD"},
                  {"account": "expenses:food:dining",
                   "amount": "12.00", "commodity": "USD"}]}]
    assert aggregate(dicts)["rows"][0]["label"] == \
        "expenses:food:dining"
    assert aggregate(dicts, "tag")["rows"][0]["label"] == "work"
    with pytest.raises(ValueError):
        aggregate([], "payee")
    with pytest.raises(ValueError):
        aggregate([], commodity=12)


def test_default_categorize_heuristic():
    # Few txns -> account, however wide the span.
    assert default_categorize(_dated([0, 30])) == "account"
    # >=8 txns, >=14d span, <=3 destinations -> date.
    assert default_categorize(_dated(range(0, 16, 2))) == "date"
    # Short span -> account.
    assert default_categorize(_dated(range(8))) == "account"
    # Many destinations -> account.
    many = [_usd(("assets:bank:checking", "-10.00"),
                 (f"expenses:cat{i}", "10.00"),
                 day=(date(2026, 1, 1)
                      + timedelta(days=2 * i)).isoformat())
            for i in range(8)]
    assert default_categorize(many) == "account"
    assert default_categorize([]) == "account"


def test_chart_kind_rules():
    rows = [{"label": str(i)} for i in range(3)]
    assert chart_kind(rows, "account") == "pie"
    assert chart_kind(rows, "account", width=560) == "pie"
    assert chart_kind(rows, "account", width=559) == "bar"
    assert chart_kind(rows, "date") == "bar"
    assert chart_kind(rows[:1], "account") == "bar"
    assert chart_kind(rows * 3, "account") == "bar"  # 9 rows
    assert chart_kind([], "account") == "bar"
    assert chart_kind({"rows": rows}, "tag") == "pie"
    with pytest.raises(ValueError):
        chart_kind(rows, "account", width="wide")


def test_flow_pending_negative_expense_labels_stable():
    # Screenshot case: pending GOOGLE charge imported as a
    # reversal (bank +, expense -) must read From bank /
    # To expenses:household like neighbouring purchases,
    # with a truthful negative destination amount.
    flow = flow_dict(_usd(
        ("assets:bank:checking", "12.34"),
        ("expenses:household", "-12.34")))
    assert flow["destination"] == "expenses:household"
    assert flow["from_account"] == "assets:bank:checking"
    assert flow["amount"] == "$-12.34"
    assert flow["from_tip"].startswith(
        "From: assets:bank:checking $")
    # Borrowing: sign decides between balance accounts.
    loan = flow_dict(_usd(
        ("assets:bank:checking", "500.00"),
        ("liabilities:loan", "-500.00")))
    assert loan["destination"] == "assets:bank:checking"
    assert loan["from_account"] == "liabilities:loan"
