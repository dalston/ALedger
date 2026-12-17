"""services.search_fuzzy — fuzzy term matching for search.

Purpose: approximate-substring matching like Python
  fuzzysearch, stdlib only; mirrored in static/search-core.js.
Rule: exact substring always; else edit distance 0 (<=4
  chars), 1 (5-6), 2 (7+); else word-anchored in-order
  subsequence spanning <= len+4 (amzn -> AMAZON, rent does
  not match SUPERcenter). Case-insensitive (caller lowers).
Depends on: stdlib only. Depended on by: services.search.
"""
from __future__ import annotations

__all__ = ["fuzzy_tolerance", "fuzzy_match"]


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


def fuzzy_match(term: str, text: str, uniq=None) -> bool:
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
