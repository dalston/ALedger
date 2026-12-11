"""embeddings — OPTIONAL similarity suggestions. OFF by default.

Purpose: suggest a category for a new description from similar past
  descriptions (`aledger ai similar "NETFLIX.COM" --embeddings`).
What this is / is not:
  - It is a local TF-IDF cosine index over description tokens —
    "embedding-like" sparse vectors, stdlib only, no downloads.
  - It is NOT a neural embedding model. The pyproject `embeddings`
    extra (sentence-transformers + numpy) stays unused here; a
    future backend can implement the same SimilarityIndex shape.
Enablement (both off unless the operator opts in):
  - per run:  --embeddings flag, or
  - config:   ai: {embeddings: true} in $ALEDGER_DATA/config/aledger.yaml
  Without either, `similar` refuses with a coded usage error and
  nothing in ai_surface imports or builds an index.
Invariants:
  - Rules/heuristics (categorize/) remain the core; this only
    suggests, with scores, and never writes to the journal.
  - Scores are floats (similarity, not money). Amounts never enter
    the index. Descriptions stay on this machine.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import Counter, defaultdict
from typing import Protocol

from ..core.errors import AledgerError, guard, set_verbose
from ..journal import Transaction
from .data import add_journal_arguments, load_transactions, spend_entries

__all__ = ["SimilarityIndex", "TfidfIndex", "tokenize",
           "embeddings_enabled", "suggest_categories", "main"]

_TOKEN_RE = re.compile(r"[a-z][a-z0-9]{1,}")
_STOPWORDS = frozenset({
    "the", "and", "inc", "llc", "com", "www", "pos", "debit",
    "purchase", "payment", "ach", "visa", "mastercard",
})


def tokenize(text: str) -> list[str]:
    """Lowercase word tokens; pure numbers and stopwords dropped."""
    return [t for t in _TOKEN_RE.findall((text or "").lower())
            if t not in _STOPWORDS]


class SimilarityIndex(Protocol):
    """Backend shape: fit documents once, query by text."""

    def fit(self, documents: list[str]) -> None: ...
    def query(self, text: str, k: int = 5) -> list[tuple[int, float]]:
        """[(document index, cosine score 0..1)], best first."""
        ...


class TfidfIndex:
    """Sparse TF-IDF vectors + cosine similarity, stdlib only."""

    def __init__(self) -> None:
        self._vectors: list[dict[str, float]] = []
        self._idf: dict[str, float] = {}

    def fit(self, documents: list[str]) -> None:
        tokenized = [tokenize(d) for d in documents]
        doc_freq: Counter[str] = Counter()
        for tokens in tokenized:
            doc_freq.update(set(tokens))
        n = len(documents)
        self._idf = {t: math.log((1 + n) / (1 + df)) + 1.0
                     for t, df in doc_freq.items()}
        self._vectors = [self._vectorize(t) for t in tokenized]

    def _vectorize(self, tokens: list[str]) -> dict[str, float]:
        counts = Counter(tokens)
        vec = {t: (1.0 + math.log(c)) * self._idf.get(t, 1.0)
               for t, c in counts.items()}
        norm = math.sqrt(sum(v * v for v in vec.values()))
        return {t: v / norm for t, v in vec.items()} if norm else {}

    def query(self, text: str, k: int = 5) -> list[tuple[int, float]]:
        qvec = self._vectorize(tokenize(text))
        if not qvec:
            return []
        scored = []
        for idx, vec in enumerate(self._vectors):
            score = sum(w * vec.get(t, 0.0) for t, w in qvec.items())
            if score > 0:
                scored.append((idx, round(score, 4)))
        scored.sort(key=lambda pair: (-pair[1], pair[0]))
        return scored[:k]


def embeddings_enabled(flag: bool = False,
                       config: dict | None = None) -> bool:
    """True only on explicit opt-in: --embeddings or ai.embeddings."""
    if flag:
        return True
    if config is None:
        from ..core.config import load_config
        config = load_config()
    return bool((config.get("ai") or {}).get("embeddings"))


def suggest_categories(description: str, txns: list[Transaction],
                       k: int = 5,
                       index: SimilarityIndex | None = None) -> list[dict]:
    """Rank expense accounts by similarity of past descriptions.

    Returns [{account, score, examples}] best first; score is the
    summed cosine of the top-k matching past charges per account.
    """
    entries = spend_entries(txns)
    if not entries:
        return []
    idx = index or TfidfIndex()
    idx.fit([e.description for e in entries])
    scores: dict[str, float] = defaultdict(float)
    examples: dict[str, list[str]] = defaultdict(list)
    for doc_idx, score in idx.query(description, k=k):
        entry = entries[doc_idx]
        scores[entry.account] += score
        if entry.description not in examples[entry.account]:
            examples[entry.account].append(entry.description)
    ranked = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
    return [{"account": account, "score": round(score, 4),
             "examples": examples[account][:3]}
            for account, score in ranked]


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="aledger ai similar",
        description="Suggest a category from similar past charges. "
                    "Optional TF-IDF similarity, OFF by default: "
                    "pass --embeddings or set ai.embeddings: true "
                    "in aledger.yaml.")
    p.add_argument("description", nargs="+",
                   help="description to categorize, e.g. NETFLIX.COM")
    p.add_argument("--embeddings", action="store_true",
                   help="enable similarity for this run (opt-in)")
    p.add_argument("--limit", type=int, default=5,
                   help="past charges to compare (default 5)")
    p.add_argument("--json", action="store_true")
    p.add_argument("--verbose", action="store_true")
    add_journal_arguments(p)
    return p


@guard
def main(argv: list[str] | None = None) -> int:
    """Entry point for `aledger ai similar ...`."""
    from ..core.errors import extract_verbose
    if argv is None:
        argv = sys.argv[1:]
    verbose, argv = extract_verbose(list(argv))
    if verbose:
        set_verbose(True)
    args = _build_parser().parse_args(argv)
    if not embeddings_enabled(args.embeddings):
        raise AledgerError(
            "usage", "embeddings are off by default",
            hint="pass --embeddings, or set ai.embeddings: true in "
                 "$ALEDGER_DATA/config/aledger.yaml; rules/heuristics "
                 "need neither (`aledger categorize DESC`)")
    if args.limit < 1:
        raise AledgerError("usage", "--limit must be >= 1")
    txns, organization, _path = load_transactions(args)
    description = " ".join(args.description)
    suggestions = suggest_categories(description, txns, k=args.limit)
    if args.json:
        print(json.dumps({"organization": organization,
                          "description": description,
                          "suggestions": suggestions}, indent=2))
    elif not suggestions:
        print("No similar past charges found.")
    else:
        for s in suggestions:
            print(f"{s['score']:.3f}  {s['account']}  "
                  f"(e.g. {'; '.join(s['examples'])})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
