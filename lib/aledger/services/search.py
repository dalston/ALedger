"""services.search — one transaction search query language.

Purpose: parse + match the search field identically in Web
  (static/search-core.js mirrors this; parity vectors test both),
  TUI, CLI, and server-side ?search= filtering.
Language:
  walmrt              fuzzy term (approximate substring)
  amzn mktp           unquoted spaces split terms; ALL must match
  "amazon mktp"       quoted = exact phrase ('...' also)
  /wal.*t|target/     /.../ = extended regex; flags i,m,s after
                      the closing slash; i is on by default,
                      c = case-sensitive. Unterminated quote or
                      slash: rest of input is the term (typing).
  PAY -PAYPAL         leading - negates term to next unquoted
                      space: -fuzzy, -"phrase", -/regex/.
                      Only-negative query = all but excluded.
                      Lone - / -- while typing: ignored.
                      --term also negates; \\-term = literal -.
  $5.99 / -$5.99      amount term (numeric columns, Decimal):
                      $ = absolute either sign, -$/+$ exact
                      signed; --$5.99 excludes the amount.
                      ₪/€/£/BTC/USD codes too (search_amount).
Fuzzy rule (stdlib, no fuzzysearch dependency): exact substring
  always matches; else approximate substring within edit distance
  0 (<=4 chars), 1 (5-6), 2 (7+); else in-order subsequence
  spanning <= len+4 chars (amzn -> AMAZON). Case-insensitive.
Regex guards: <=200 chars, no backreferences/lookaround (ERE),
  no nested quantifiers (catastrophic-backtracking guard);
  searched text capped per field. Invalid regex raises
  SearchError; callers keep last valid results / show notice,
  never match-all.
Fields: description, account names, comments, notes, tags,
  amount text, status.
Depends on: journal types only (duck-typed). Depended on by:
  services.filtering, web, tui, cli.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

__all__ = ["SearchError", "Term", "Query", "parse_query",
           "compile_query", "query_matches", "text_matches",
           "txn_search_fields", "txn_amounts",
           "fuzzy_tolerance"]

_MAX_REGEX = 200
_MAX_FIELD = 2000
_NESTED_Q = re.compile(r"\([^()]*[+*][^()]*\)\s*(?:[+*]|\{\d)")
_FORBIDDEN = re.compile(r"\\[1-9]|\(\?<?[=!]|\(\?P")


class SearchError(ValueError):
    """Invalid query (bad regex/flags); message is user-safe."""


@dataclass
class Term:
    kind: str            # fuzzy | phrase | regex | amount
    text: str
    flags: str = ""
    negated: bool = False
    _rx: object = field(default=None, repr=False)
    _amount: object = field(default=None, repr=False)

    def compile(self):
        if self.kind == "amount":
            if self._amount is None:
                from .search_amount import parse_amount
                try:
                    self._amount = parse_amount(self.text)
                except ValueError as exc:
                    raise SearchError(str(exc)) from exc
            return self
        if self.kind != "regex" or self._rx is not None:
            return self
        pat = self.text
        if len(pat) > _MAX_REGEX:
            raise SearchError("regex too long (max 200 chars)")
        if _FORBIDDEN.search(pat):
            raise SearchError(
                "regex: backreferences/lookaround not supported")
        if _NESTED_Q.search(pat):
            raise SearchError(
                "regex: nested quantifiers not allowed")
        bad = set(self.flags) - set("imsc")
        if bad:
            raise SearchError(
                f"regex: unknown flag(s) {''.join(sorted(bad))} "
                "(use i, m, s, c)")
        opts = 0
        if "c" not in self.flags:
            opts |= re.IGNORECASE
        if "m" in self.flags:
            opts |= re.MULTILINE
        if "s" in self.flags:
            opts |= re.DOTALL
        try:
            self._rx = re.compile(pat, opts)
        except re.error as exc:
            raise SearchError(f"invalid regex: {exc.msg}") from exc
        return self


@dataclass
class Query:
    terms: list
    error: str = ""

    @property
    def empty(self):
        return not self.terms


def _parse_one(text, i, negated):
    """Parse one term at i; -> (Term|None, next_i)."""
    n, ch = len(text), text[i]
    if ch in "\"'":
        j, buf = i + 1, []
        while j < n and text[j] != ch:
            if text[j] == "\\" and j + 1 < n and \
                    text[j + 1] in (ch, "\\"):
                j += 1
            buf.append(text[j])
            j += 1
        term = Term("phrase", "".join(buf), negated=negated) \
            if buf else None
        return term, (j + 1 if j < n else n)
    if ch == "/":
        j, buf, in_class = i + 1, [], False
        while j < n:
            c = text[j]
            if c == "\\" and j + 1 < n:
                buf.append(text[j:j + 2])
                j += 2
                continue
            if c == "[":
                in_class = True
            elif c == "]":
                in_class = False
            elif c == "/" and not in_class:
                break
            buf.append(c)
            j += 1
        flags = ""
        if j < n:
            j += 1
            start = j
            while j < n and text[j].isalpha():
                j += 1
            flags = text[start:j]
        term = Term("regex", "".join(buf), flags, negated) \
            if buf else None
        return term, j
    j = i
    while j < n and not text[j].isspace():
        j += 1
    word = text[i:j]
    from .search_amount import is_amount_start, parse_amount
    if is_amount_start(word):
        try:
            if parse_amount(word) is None:
                return None, j  # bare $: still typing
        except ValueError:
            pass  # compile_query reports it
        return Term("amount", word, negated=negated), j
    return Term("fuzzy", word, negated=negated), j


def parse_query(raw: str) -> Query:
    """Tokenise; never raises (regex/amount compiled lazily by
    compile_query so typing states can be reported).
    -term negates; --term negates (incl. --$5.99 exclusion);
    -$5.99 is a signed amount, not negation; \\- literal."""
    from .search_amount import is_amount_start
    text = raw or ""
    terms, i, n = [], 0, len(text)
    while i < n:
        while i < n and text[i].isspace():
            i += 1
        if i >= n:
            break
        negated = False
        if text[i:].split(None, 1)[0] in ("-", "--"):
            i += len(text[i:].split(None, 1)[0])
            continue  # lone dash(es): still typing
        if text.startswith("\\-", i):
            term, i = _parse_one(text, i + 1, False)
            if term:
                terms.append(term)  # text already starts '-'
            continue
        if text.startswith("--", i) and i + 2 < n \
                and not text[i + 2].isspace():
            negated, i = True, i + 2
        elif text[i] == "-" and i + 1 < n \
                and not text[i + 1].isspace():
            # -$5.99 / -BTC0.01: signed amount, not negation.
            j = i
            while j < n and not text[j].isspace():
                j += 1
            if not is_amount_start(text[i:j]):
                negated, i = True, i + 1
        elif text[i] == "-":
            # Lone - / -- (typing): skip to next space.
            while i < n and not text[i].isspace():
                i += 1
            continue
        term, i = _parse_one(text, i, negated)
        if term:
            terms.append(term)
    return Query(terms)


from .search_fuzzy import fuzzy_tolerance  # noqa: E402,F401


def compile_query(raw: str) -> Query:
    """Parse + compile regex terms; SearchError on invalid."""
    q = parse_query(raw)
    for term in q.terms:
        term.compile()
    return q


def text_matches(query: Query, fields, amounts=None) -> bool:
    """ALL terms match (negated: must NOT match); each term may
    match any field. amounts: [(Decimal, commodity|None)] for
    $ terms (numeric columns; no text scan). Cheap terms first
    so negatives/amounts short-circuit fuzzy work."""
    raw = [str(f)[:_MAX_FIELD] for f in fields if f]
    lowered = [f.lower() for f in raw]
    order = {"amount": 0, "phrase": 1, "regex": 2, "fuzzy": 3}
    for term in sorted(query.terms, key=lambda t: order[t.kind]):
        term.compile()
        if term.kind == "amount":
            from .search_amount import amount_matches
            hit = amount_matches(term._amount, amounts)
        elif term.kind == "regex":
            hit = any(term._rx.search(f) for f in raw)
        elif term.kind == "phrase":
            hit = any(term.text.lower() in f for f in lowered)
        else:
            t = term.text.lower()
            from .search_fuzzy import fuzzy_match
            hit = any(fuzzy_match(t, f, set(t)) for f in lowered)
        if hit == term.negated:
            return False
    return True


def txn_search_fields(txn) -> list[str]:
    fields = [txn.description, txn.date.isoformat(),
              getattr(txn, "comment", ""), getattr(txn, "note", ""),
              getattr(txn, "status", "")]
    for p in txn.postings:
        fields.append(p.account)
        fields.append(getattr(p, "comment", ""))
        eff = p.effective() if hasattr(p, "effective") else None
        if eff is not None:
            fields += [str(eff), str(eff.amount)]
    return [f for f in fields if f]


def txn_amounts(txn) -> list:
    """Numeric columns: posting amounts + per-commodity totals
    (positive sum = transaction total, negative sum signed)."""
    out, totals = [], {}
    for p in txn.postings:
        eff = p.effective() if hasattr(p, "effective") else None
        if eff is None:
            continue
        out.append((eff.amount, eff.commodity))
        pos, neg = totals.get(eff.commodity, (0, 0))
        totals[eff.commodity] = (
            pos + max(eff.amount, 0), neg + min(eff.amount, 0))
    for commodity, (pos, neg) in totals.items():
        out += [(pos, commodity), (neg, commodity)]
    return out


def query_matches(query: Query, txn) -> bool:
    if query.empty:
        return True
    amounts = txn_amounts(txn)
    if all(t.kind == "amount" for t in query.terms):
        return text_matches(query, [], amounts)
    return text_matches(query, txn_search_fields(txn), amounts)
