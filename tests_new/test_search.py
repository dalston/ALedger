"""Search query language: parser, fuzzy, regex, JS parity."""
import json
import shutil
import subprocess
import time
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from aledger.core.money import Money
from aledger.journal import Posting, Transaction
from aledger.services.filtering import filter_txns, search_matches
from aledger.services.search import (SearchError, compile_query,
                                    fuzzy_tolerance, parse_query,
                                    text_matches)

STATIC = (Path(__file__).resolve().parents[1] / "lib" / "aledger"
          / "web" / "static")

# Shared parity vectors: (query, fields, expected | "error")
VECTORS = [
    ("walmrt", ["WALMART SUPERCENTER"], True),
    ("walmrt", ["TARGET STORE"], False),
    ("amzn mktp", ["AMAZON MKTP US"], True),
    ("amzn mktp", ["AMAZON PRIME"], False),
    ('"amazon mktp"', ["AMAZON MKTP US"], True),
    ('"mktp amazon"', ["AMAZON MKTP US"], False),
    ("'exact phrase'", ["an Exact Phrase here"], True),
    ('"unterminated phrase', ["unterminated phrase x"], True),
    ("/wal.*t|target/", ["TARGET"], True),
    ("/wal.*t|target/", ["WALMART"], True),
    ("/^AMZN/", ["AMZN MKTP"], True),
    ("/amzn/c", ["AMZN MKTP"], False),
    ("/AMZN/c", ["AMZN MKTP"], True),
    ("/[/", ["x"], "error"),
    ("/(a+)+$/", ["aaaa"], "error"),
    ("/a{2,3}/", ["caaab"], True),
    ("groceries /kroger|publix/", ["KROGER groceries"], True),
    ("groceries /kroger|publix/", ["KROGER fuel"], False),
    ("abc", ["axbyc"], True),          # subsequence, tol 0
    ("ab", ["acb"], False),            # too short for fuzzy
    ("target", ["targt"], True),       # 1 deletion, tol 1
    ("target", ["trgt"], False),
    ("rent", ["WALMART SUPERCENTER"], False),
    ("expenses:food", ["expenses:food:groceries"], True),
    ("2026-01", ["2026-01-15"], True),
    ("", ["anything"], True),
    ("/a[/]b/", ["a/b"], True),        # slash inside class
    ("/x/z", ["x"], "error"),          # unknown flag
]

# (query, fields, amounts[(value, commodity|None)], expected)
AMOUNT_VECTORS = [
    ("PAY -PAYPAL", ["PAYROLL"], [], True),
    ("PAY -PAYPAL", ["PAYPAL"], [], False),
    ("-PAYPAL", ["WALMART"], [], True),
    ("-PAYPAL", ["paypal fee"], [], False),
    ('-"gift card"', ["gift card shop"], [], False),
    ('-"gift card"', ["gift shop"], [], True),
    ("-/pay.*pal/", ["PAYPAL"], [], False),
    ("--PAYPAL", ["PAYPAL"], [], False),
    ("-", ["anything"], [], True),       # lone dash: typing
    ("--", ["anything"], [], True),
    ("$", ["anything"], [], True),       # bare $: typing
    ("-$", ["anything"], [], True),
    ("\\-foo", ["-foo bar"], [], True),  # literal minus
    ("$5.99", ["x"], [("-5.99", "USD")], True),
    ("$5.99", ["x"], [("5.99", "USD")], True),
    ("$5.99", ["x"], [("5.98", "USD")], False),
    ("-$5.99", ["x"], [("-5.99", "USD")], True),
    ("-$5.99", ["x"], [("5.99", "USD")], False),
    ("+$5.99", ["x"], [("5.99", "USD")], True),
    ("--$5.99", ["x"], [("-5.99", "USD")], False),
    ("--$5.99", ["x"], [("1.00", "USD")], True),
    ("$5", ["x"], [("5.00", "USD")], True),
    ("$5.9", ["x"], [("5.90", "USD")], True),
    ("$1,234.56", ["x"], [("1234.56", "USD")], True),
    ("$5.99", ["x"], [("5.99", "ILS")], False),
    ("₪5", ["x"], [("-5", "ILS")], True),
    ("BTC0.01", ["x"], [("0.01000000", "BTC")], True),
    ("$12", ["rule"], [("12", None)], True),   # match count
    ("$abc", ["x"], [], "error"),
    ("-$abc", ["x"], [], "error"),
    ("$5.99.1", ["x"], [], "error"),
    ('walmrt -$5.99 -"gift card"', ["WALMART"],
     [("-5.99", "USD")], True),
    ('walmrt -$5.99 -"gift card"', ["WALMART gift card"],
     [("-5.99", "USD")], False),
]


@pytest.mark.parametrize("query,fields,expected", VECTORS)
def test_python_vectors(query, fields, expected):
    if expected == "error":
        with pytest.raises(SearchError):
            compile_query(query)
    else:
        assert text_matches(compile_query(query), fields) is expected


def test_amount_vectors_python():
    for query, fields, amounts, expected in AMOUNT_VECTORS:
        amts = [(Decimal(v), c) for v, c in amounts]
        if expected == "error":
            with pytest.raises(SearchError):
                compile_query(query)
        else:
            assert text_matches(compile_query(query), fields,
                                amts) is expected, query


def test_js_parity_vectors():
    node = shutil.which("node")
    if not node:
        pytest.skip("node unavailable")
    script = """
const s = require(process.argv[1]);
const vectors = JSON.parse(process.argv[2]);
const out = vectors.map(([q, fields, amounts]) => {
  try { return s.textMatches(s.compileQuery(q), fields, amounts); }
  catch (e) { return "error"; }
});
console.log(JSON.stringify(out));
"""
    allv = ([[q, f, []] for q, f, _ in VECTORS] +
            [[q, f, a] for q, f, a, _ in AMOUNT_VECTORS])
    expected = ([e for _, _, e in VECTORS] +
                [e for _, _, _, e in AMOUNT_VECTORS])
    got = subprocess.run(
        [node, "-e", script, str(STATIC / "search-core.js"),
         json.dumps(allv)],
        capture_output=True, text=True, timeout=30)
    assert got.returncode == 0, got.stderr
    assert json.loads(got.stdout) == expected


def test_parser_terms():
    terms = parse_query('a "b c" /d+/i \'e f\'').terms
    assert [(t.kind, t.text) for t in terms] == [
        ("fuzzy", "a"), ("phrase", "b c"), ("regex", "d+"),
        ("phrase", "e f")]
    assert terms[2].flags == "i"
    assert fuzzy_tolerance(4) == 0
    assert fuzzy_tolerance(6) == 1
    assert fuzzy_tolerance(7) == 2


def _txn(desc, account="expenses:food", amount="12.34"):
    return Transaction(
        date(2026, 1, 15), desc,
        [Posting(account, Money(Decimal(amount), "USD")),
         Posting("assets:bank:checking",
                 Money(Decimal("-" + amount), "USD"))],
        comment="weekly ; tag:groceries")


def test_txn_fields_and_invalid_never_match_all():
    txn = _txn("WALMART SUPERCENTER")
    for q in ("walmrt", "expenses:food", "groceries",
              "2026-01-15", "12.34", "/super.*ter/"):
        assert search_matches(txn, q), q
    assert not search_matches(txn, "/[/")
    assert filter_txns([txn], search="/[/") == []
    assert filter_txns([txn], search="walmrt") == [txn]


def test_tui_filter_items():
    from aledger.tui.classify_search import filter_items

    class Item:
        def __init__(self, txn):
            self.txn = txn
    items = [Item(_txn("WALMART")), Item(_txn("TARGET"))]
    assert len(filter_items(items, "walmrt")) == 1
    with pytest.raises(SearchError):
        filter_items(items, "/[/")


def test_dynamic_search_wiring_contract():
    js = (STATIC / "search.js").read_text()
    assert "150" in js and "replaceState" in js
    assert "aria-invalid" in js and "Escape" in js
    assert 'delete("page")' in js
    shell = (STATIC.parent / "shell.py").read_text()
    assert "/static/search.js" in shell
    assert "/static/search-core.js" in shell
    assert shell.index("search-core.js") < shell.index(
        'search.js?v=')
    views = (STATIC.parent / "views.py").read_text()
    assert 'id="search-error"' in views


def test_performance_10k():
    txns = [_txn(f"MERCHANT {i} STORE", amount="9.99")
            for i in range(10000)]
    txns.append(_txn("WALMART SUPERCENTER"))
    start = time.perf_counter()
    got = filter_txns(txns, search="walmrt")
    elapsed = time.perf_counter() - start
    assert len(got) == 1
    assert elapsed < 2.0, f"10k fuzzy filter took {elapsed:.2f}s"


def test_txn_amount_and_negative_semantics():
    txn = _txn("PAYPAL PAYMENT", amount="5.99")
    assert search_matches(txn, "$5.99")
    assert search_matches(txn, "-$5.99")   # bank posting -5.99
    assert search_matches(txn, "+$5.99")   # expense posting +5.99
    assert not search_matches(txn, "--$5.99")
    assert not search_matches(txn, "PAY -PAYPAL")
    assert search_matches(_txn("PAYROLL"), "PAY -PAYPAL")
    assert not search_matches(txn, "$abc")  # invalid: match none


def test_every_search_field_wired():
    rules = (STATIC / "rules.js").read_text()
    assert "hlSearch.textMatches" in rules
    assert "matchInfo(r.pattern).count" in rules  # $ = matches
    accounts = (STATIC / "accounts.js").read_text()
    assert "hlSearch.compileQuery" in accounts
    assert "data-amounts" in accounts             # $ = balance
    for name in ("import.js", "uncategorized.js"):
        assert "isSpecialQuery" in (STATIC / name).read_text(), name
    help_html = (STATIC.parent / "shell_panels.py").read_text()
    assert "PAY -PAYPAL" in help_html and "$5.99" in help_html


def test_performance_negative_and_amount_10k():
    txns = [_txn(f"PAYMENT {i}", amount="9.99")
            for i in range(10000)]
    txns.append(_txn("PAYROLL", amount="5.99"))
    for query in ("PAY -PAYPAL", "$5.99"):
        start = time.perf_counter()
        got = filter_txns(txns, search=query)
        elapsed = time.perf_counter() - start
        assert elapsed < 2.0, f"{query}: {elapsed:.2f}s"
        if query == "$5.99":
            assert len(got) == 1
