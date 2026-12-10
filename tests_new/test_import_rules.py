from decimal import Decimal

import pytest

from aledger.csv_import import parse_csv
from aledger.rules import parse_rules
from aledger.categorize import Categoriser

CSV = """date,description,check_number,amount,balance,order,category
01/02/2026,WALMART SUPERCENTER,1234,-90.41,5000.00,1,groceries
01/03/2026,SHELL OIL,,-45.00,4955.00,2,fuel
01/15/2026,EMPLOYER PAYROLL,,14583.33,19538.33,3,payroll
"""

RULES = """fields date,description,amount
date-format %m/%d/%Y

if WALMART
account2 expenses:food:grocery

if SHELL
account2 expenses:transportation:fuel
"""


def test_prosperity_csv_parse():
    rows = parse_csv(CSV)
    assert len(rows) == 3
    assert rows[0].description == "WALMART SUPERCENTER"
    assert rows[0].amount.amount == Decimal("-90.41")
    assert rows[0].check_number == "1234"
    assert str(rows[0].date) == "2026-01-02"
    assert rows[2].amount.amount == Decimal("14583.33")


def test_prosperity_csv_missing_column():
    with pytest.raises(ValueError, match="missing CSV columns"):
        parse_csv("date,description\n01/02/2026,X\n")


def test_prosperity_csv_bad_date():
    bad = CSV.replace("01/02/2026", "2026-01-02", 1)
    with pytest.raises(ValueError, match="bad date"):
        parse_csv(bad)


def test_rules_first_match_wins():
    rules = parse_rules(RULES)
    assert rules.match("WALMART SUPERCENTER") == "expenses:food:grocery"
    assert rules.match("SHELL OIL") == "expenses:transportation:fuel"
    assert rules.match("UNKNOWN MERCHANT") == "expenses:uncategorized"


def test_rules_pipe_alternation_and_bare_default():
    rules = parse_rules(
        "if WALMART|COSTCO|KROGER\naccount2 expenses:food:grocery\n"
        "account2 expenses:household\n")
    assert rules.match("COSTCO WHOLESALE") == "expenses:food:grocery"
    assert rules.match("KROGER #123") == "expenses:food:grocery"
    # Unmatched rows fall back to the bare account2 default.
    assert rules.match("SOME RANDOM SHOP") == "expenses:household"


def test_rules_bare_account2_is_default_not_error():
    rules = parse_rules("account2 expenses:household\n")
    assert rules.default_account == "expenses:household"
    assert rules.match("ANYTHING") == "expenses:household"


def test_categorise_rules_beat_keywords():
    cat = Categoriser(parse_rules(RULES))
    c = cat.categorise("WALMART SUPERCENTER")
    assert (c.account, c.source, c.confidence) == (
        "expenses:food:grocery", "rules", 1.0)


def test_categorise_keyword_fallback():
    cat = Categoriser()
    c = cat.categorise("NETFLIX.COM")
    assert c.account == "expenses:subscriptions:streaming"
    assert c.source == "keyword"


def test_categorise_uncategorized():
    cat = Categoriser()
    c = cat.categorise("SOME RANDOM SHOP")
    assert c.account == "expenses:uncategorized"
    assert c.confidence == 0.0


def test_categorise_learn():
    cat = Categoriser()
    cat.learn("My Local Bakery", "expenses:food:dining")
    assert cat.categorise("My Local Bakery").source == "learned"
