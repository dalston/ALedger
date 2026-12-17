"""services.search — one transaction search query language.

Purpose: parse + match the search field identically in Web
  (static/search.js mirrors this; parity vectors test both),
  TUI, CLI, and server-side ?search= filtering.
Language:
  walmrt              fuzzy term (approximate substring)
  amzn mktp           unquoted spaces split terms; ALL must match
  "amazon mktp"       quoted = exact phrase ('...' also)
  /wal.*t|target/     /.../ = extended regex; flags i,m,s after
                      the closing slash; i is on by default,
                      c = case-sensitive. Unterminated quote or
                      slash: rest of input is the term (typing).
Fuzzy rule (stdlib, no fuzzysearch dependency): exact substring
  always matches; else approximate substring within edit distance
  0 (<=4 chars), 1 (5-6), 2 (7+); else in-order subsequence
  spanning <= len+4 chars (amzn -> AMAZON). Case-insensitive.
Regex guards: <=200 chars, no backreferences/lookaround (ERE),
  no nested quantifiers (catastrophic-backtracking guard);
  searched text capped per field. Invalid regex raises
  SearchError; callers keep last valid results / show notice,
  never match-all.
Fields: description, account names, comments, tags, ISO date,
  amount text, status.
Depends on: journal types only (duck-typed). Depended on by:
  services.filtering, web, tui, cli.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

__all__ = ["SearchError", "Term", "Query", "parse_query",
           "compile_query", "query_matches", "text_matches",
           "txn_search_fields", "fuzzy_tolerance"]

_MAX_REGEX = 200
_MAX_FIELD = 2000
_NESTED_Q = re.compile(r"\([^()]*[+*][^()]*\)\s*(?:[+*]|\{\d)")
_FORBIDDEN = re.compile(r"\\[1-9]|\(\?<?[=!]|\(\?P")


class SearchError(ValueError):
    """Invalid query (bad regex/flags); message is user-safe."""


@dataclass
class Term:
    kind: str            # fuzzy | phrase | regex
    text: str
    flags: str = ""
    _rx: object = field(default=None, repr=False)

    def compile(self):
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


def parse_query(raw: str) -> Query:
    """Tokenise; never raises (regex compiled lazily by
    compile_query so typing states can be reported)."""
    text = raw or ""
    terms, i, n = [], 0, len(text)
    while i < n:
        while i < n and text[i].isspace():
            i += 1
        if i >= n:
            break
        ch = text[i]
        if ch in "\"'":
            j, buf = i + 1, []
            while j < n and text[j] != ch:
                if text[j] == "\\" and j + 1 < n and \
                        text[j + 1] in (ch, "\\"):
                    j += 1
                buf.append(text[j])
                j += 1
            if buf:
                terms.append(Term("phrase", "".join(buf)))
            i = j + 1 if j < n else n
        elif ch == "/":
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
            if j < n:  # closing slash found; read flag letters
                j += 1
                start = j
                while j < n and text[j].isalpha():
                    j += 1
                flags = text[start:j]
            if buf:
                terms.append(Term("regex", "".join(buf), flags))
            i = j
        else:
            j = i
            while j < n and not text[j].isspace():
                j += 1
            terms.append(Term("fuzzy", text[i:j]))
            i = j
    return Query(terms)


def compile_query(raw: str) -> Query:
    """Parse + compile regex terms; SearchError on invalid."""
    q = parse_query(raw)
    for term in q.terms:
        term.compile()
    return q


def fuzzy_tolerance(length: int) -> int:
    return 0 if length <= 4 else 1 if length <= 6 else 2


def _approx(term: str, text: str, tol: int) -> bool:
    """Approximate substring (Sellers DP), distance <= tol.
    O(len(term) x len(text)); text is field-capped and terms
    are short; exact-substring prefilter runs first."""
    m = len(term)
    prev = list(range(m + 1))
    for j, tc in enumerate(text, 1):
        cur = [0] + [0] * m
        best = cur[0]
        for i in range(1, m + 1):
            cur[i] = min(prev[i] + 1, cur[i - 1] + 1,
                         prev[i - 1] + (term[i - 1] != tc))
            best = min(best, cur[i])
        if cur[m] <= tol:
            return True
        if best > tol + 1 and j > m + tol:
            # Rows only get worse past the window; keep simple
            # correctness over micro-optimisation: continue.
            pass
        prev = cur
    return False


def _subsequence(term: str, text: str) -> bool:
    """In-order chars spanning <= len(term)+4 (amzn->AMAZON)."""
    limit = len(term) + 4
    for start, c in enumerate(text):
        if c != term[0]:
            continue
        if start and text[start - 1].isalnum():
            continue  # anchor at a word boundary (rent !~ center)
        pos, ok = start, True
        for want in term[1:]:
            pos = text.find(want, pos + 1)
            if pos < 0 or pos - start + 1 > limit:
                ok = False
                break
        if ok:
            return True
    return False


def _fuzzy(term: str, text: str, uniq=None) -> bool:
    if term in text:
        return True
    tol = fuzzy_tolerance(len(term))
    uniq = uniq if uniq is not None else set(term)
    # Prefilter: an approximate match shares most term chars.
    shared = sum(1 for c in uniq if c in text)
    if tol and shared >= len(uniq) - tol and \
            _approx(term, text, tol):
        return True
    return (len(term) >= 3 and shared >= len(uniq)
            and _subsequence(term, text))


def text_matches(query: Query, fields) -> bool:
    """ALL terms match; each term may match any field."""
    lowered = [str(f)[:_MAX_FIELD].lower() for f in fields if f]
    raw = [str(f)[:_MAX_FIELD] for f in fields if f]
    for term in query.terms:
        if term.kind == "regex":
            term.compile()
            if not any(term._rx.search(f) for f in raw):
                return False
        elif term.kind == "phrase":
            if not any(term.text.lower() in f for f in lowered):
                return False
        elif not any(_fuzzy(term.text.lower(), f,
                            set(term.text.lower()))
                     for f in lowered):
            return False
    return True


def txn_search_fields(txn) -> list[str]:
    fields = [txn.description, txn.date.isoformat(),
              getattr(txn, "comment", ""), getattr(txn, "status", "")]
    for p in txn.postings:
        fields.append(p.account)
        fields.append(getattr(p, "comment", ""))
        eff = p.effective() if hasattr(p, "effective") else None
        if eff is not None:
            fields += [str(eff), str(eff.amount)]
    return [f for f in fields if f]


def query_matches(query: Query, txn) -> bool:
    return query.empty or text_matches(
        query, txn_search_fields(txn))
