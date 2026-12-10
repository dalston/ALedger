#!/usr/bin/env python3
"""hl_embed — sentence-embedding helper with mtime-keyed disk cache.

Provides a thin, optional-dependency-friendly wrapper around
`sentence-transformers <https://www.sbert.net/>`_ for the
"embeddings tier" of the categorizer cascade
(see ``docs/buildme/20-improvements.md`` step 4.x).

Design notes
------------

* **Optional dependency.** ``sentence-transformers`` and ``numpy`` are
  declared under the ``embeddings`` extra in ``pyproject.toml``.  When
  either is missing every public entry point degrades to ``None`` and
  emits a single stderr warning so the rest of the codebase can keep
  running unchanged.
* **Lazy load.** The model is *not* loaded at import time — the first
  successful call to :func:`embed` or :func:`nearest` triggers it.
  Tests bypass the real model entirely by calling :func:`set_encoder`.
* **Disk cache.** Embeddings of every historical
  (description, expense-account) pair reachable from
  ``main.journal`` are written to ``state/embed_cache.npz`` keyed by
  the maximum mtime across all loaded journal files.  When any
  journal file changes the cache is rebuilt on next access.
* **Atomic writes.** The cache is written via :mod:`hl.hl_atomic` so a
  crashed rebuild can never corrupt the existing cache.
* **Pure-stdlib core.** The module itself imports nothing outside the
  stdlib at import time; numpy and sentence-transformers are only
  imported inside the helper functions that need them.

Public API
----------

``embed(text) -> np.ndarray | None``
    Encode a single string into a unit-norm float32 vector.  Returns
    ``None`` when the embeddings extra is not installed.

``nearest(text, k=5, journal_files=None) -> list[tuple] | None``
    Return the ``k`` historical transactions whose description vectors
    are most similar to *text*.  Each tuple is
    ``(description, account, similarity)`` with
    ``similarity`` in ``[-1.0, 1.0]`` (cosine).  Returns ``None`` when
    embeddings are unavailable or no historical data exists.

``set_encoder(fn)``
    Test hook: inject a callable ``fn(list[str]) -> np.ndarray`` that
    replaces the real model.  Pass ``None`` to restore the default.

``cache_path()`` / ``invalidate_cache()``
    Locate / drop the on-disk cache.

Usage::

    from hl.hl_embed import embed, nearest
    vec = embed("Sig Walmart Bentonville AR")
    matches = nearest("Walmart Supercenter", k=5)
"""

from __future__ import annotations

import os
import sys
import threading
from typing import Callable, List, Optional, Sequence, Tuple

__all__ = [
    "embed",
    "nearest",
    "set_encoder",
    "cache_path",
    "invalidate_cache",
    "build_cache",
    "DEFAULT_MODEL",
]

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

DEFAULT_MODEL = os.environ.get(
    "HL_EMBED_MODEL", "sentence-transformers/all-MiniLM-L6-v2"
)
"""Sentence-transformers model identifier; override via $HL_EMBED_MODEL."""

CACHE_FILENAME = "embed_cache.npz"
"""Cache file basename, located under ``{project_root}/state/``."""


# ---------------------------------------------------------------------------
# Internal state
# ---------------------------------------------------------------------------

_lock = threading.Lock()
_warned: set = set()
_model = None  # populated on first real load
_encoder_override: Optional[Callable[[Sequence[str]], "object"]] = None
_cache: Optional[dict] = None  # in-memory mirror: {mtime, descs, accts, embs}


def _warn_once(msg: str) -> None:
    """Print *msg* to stderr at most once per process."""
    if msg in _warned:
        return
    _warned.add(msg)
    sys.stderr.write(f"hl_embed: {msg}\n")


# ---------------------------------------------------------------------------
# Optional-dependency loaders
# ---------------------------------------------------------------------------


def _get_numpy():
    """Return the numpy module or ``None`` if unavailable."""
    try:
        import numpy as np  # type: ignore
        return np
    except ImportError:
        _warn_once(
            "numpy is not installed; embeddings disabled. "
            "Install with: pip install 'hl[embeddings]'"
        )
        return None


def _get_model():
    """Return a loaded sentence-transformers model, or ``None``."""
    global _model
    if _model is not None:
        return _model
    try:
        from sentence_transformers import SentenceTransformer  # type: ignore
    except ImportError:
        _warn_once(
            "sentence-transformers is not installed; embeddings disabled. "
            "Install with: pip install 'hl[embeddings]'"
        )
        return None
    try:
        _model = SentenceTransformer(DEFAULT_MODEL)
    except Exception as exc:  # noqa: BLE001 — propagate detail to operator
        _warn_once(f"failed to load model {DEFAULT_MODEL!r}: {exc}")
        return None
    return _model


def set_encoder(fn: Optional[Callable[[Sequence[str]], "object"]]) -> None:
    """Override the encoder for tests; pass ``None`` to restore default.

    The callable receives a list of strings and must return a 2-D
    numpy float array of shape ``(len(texts), dim)``.
    """
    global _encoder_override, _cache
    _encoder_override = fn
    # Drop any in-memory cache built with a different encoder.
    _cache = None


def _encode(texts: Sequence[str]):
    """Encode *texts* with the current encoder; return numpy array or ``None``."""
    np = _get_numpy()
    if np is None:
        return None
    if not texts:
        return np.zeros((0, 0), dtype=np.float32)
    if _encoder_override is not None:
        out = _encoder_override(list(texts))
        arr = np.asarray(out, dtype=np.float32)
        if arr.ndim != 2 or arr.shape[0] != len(texts):
            raise ValueError(
                f"encoder must return shape (n_texts, dim); "
                f"got {arr.shape!r} for {len(texts)} inputs"
            )
        return _l2_normalize(arr, np)
    model = _get_model()
    if model is None:
        return None
    try:
        arr = model.encode(
            list(texts),
            convert_to_numpy=True,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
    except Exception as exc:  # noqa: BLE001
        _warn_once(f"encoder failed: {exc}")
        return None
    arr = np.asarray(arr, dtype=np.float32)
    return arr


def _l2_normalize(arr, np):
    """Return *arr* with each row scaled to unit L2 norm."""
    if arr.size == 0:
        return arr
    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    norms = np.where(norms == 0, 1.0, norms)
    return (arr / norms).astype(np.float32, copy=False)


# ---------------------------------------------------------------------------
# Cache location helpers
# ---------------------------------------------------------------------------


def _project_root() -> str:
    """Locate the project root (directory containing ``main.journal``).

    Falls back to ``os.getcwd()`` when not inside a project tree.
    """
    here = os.path.dirname(os.path.abspath(__file__))
    candidate = os.path.normpath(os.path.join(here, "..", ".."))
    if os.path.isfile(os.path.join(candidate, "main.journal")):
        return candidate
    return os.getcwd()


def cache_path() -> str:
    """Return the absolute path of the on-disk cache file."""
    override = os.environ.get("HL_EMBED_CACHE")
    if override:
        return os.path.abspath(override)
    return os.path.join(_project_root(), "state", CACHE_FILENAME)


def invalidate_cache() -> None:
    """Remove the on-disk and in-memory cache, if present."""
    global _cache
    _cache = None
    path = cache_path()
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    except OSError as exc:
        _warn_once(f"failed to remove cache {path}: {exc}")


# ---------------------------------------------------------------------------
# Journal scan helpers
# ---------------------------------------------------------------------------


def _resolve_journal_files(
    journal_files: Optional[Sequence[str]],
) -> List[str]:
    """Return absolute paths of the journal files to scan."""
    if journal_files:
        return [os.path.abspath(p) for p in journal_files]
    # Defer the import to avoid pulling in the heavy parser at module load.
    try:
        from hl.hl_journal import (  # type: ignore
            find_all_journal_files,
            resolve_journal,
        )
    except ImportError:
        return []
    try:
        root = resolve_journal()
    except Exception:  # noqa: BLE001
        return []
    return [os.path.abspath(p) for p in find_all_journal_files(root)]


def _max_mtime(files: Sequence[str]) -> float:
    """Return the largest mtime across *files*; ``0.0`` if none readable."""
    best = 0.0
    for f in files:
        try:
            m = os.path.getmtime(f)
        except OSError:
            continue
        if m > best:
            best = m
    return best


def _collect_corpus(
    files: Sequence[str],
) -> Tuple[List[str], List[str]]:
    """Return ``(descriptions, accounts)`` for every categorized expense txn.

    Skips ``expenses:uncategorized`` and any transaction without a
    description so the embedding tier never trains itself on
    uncategorized noise.
    """
    try:
        from hl.hl_journal import parse_journal  # type: ignore
    except ImportError:
        return [], []
    descs: List[str] = []
    accts: List[str] = []
    seen: set = set()
    for f in files:
        for txn in parse_journal(f):
            desc = (txn.description or "").strip()
            if not desc:
                continue
            cat = (txn.category or "").strip()
            if not cat or cat == "expenses:uncategorized":
                continue
            key = (desc, cat)
            if key in seen:
                continue
            seen.add(key)
            descs.append(desc)
            accts.append(cat)
    return descs, accts


# ---------------------------------------------------------------------------
# Cache I/O
# ---------------------------------------------------------------------------


def _load_cache_from_disk(np) -> Optional[dict]:
    """Read the npz cache; return ``None`` on any error."""
    path = cache_path()
    if not os.path.isfile(path):
        return None
    try:
        with np.load(path, allow_pickle=False) as npz:
            mtime = float(npz["mtime"][0])
            descs = [str(x) for x in npz["descriptions"]]
            accts = [str(x) for x in npz["accounts"]]
            embs = np.asarray(npz["embeddings"], dtype=np.float32)
    except (OSError, KeyError, ValueError, EOFError) as exc:
        _warn_once(f"corrupt/unreadable cache at {path}: {exc}")
        return None
    if embs.ndim != 2 or embs.shape[0] != len(descs) or len(descs) != len(accts):
        _warn_once(f"cache shape mismatch at {path}; rebuilding")
        return None
    return {
        "mtime": mtime,
        "descriptions": descs,
        "accounts": accts,
        "embeddings": embs,
    }


def _save_cache_to_disk(np, mtime: float, descs, accts, embs) -> None:
    """Atomically write the cache to ``state/embed_cache.npz``."""
    import io

    path = cache_path()
    parent = os.path.dirname(path) or "."
    os.makedirs(parent, exist_ok=True)
    buf = io.BytesIO()
    try:
        np.savez(
            buf,
            mtime=np.array([mtime], dtype=np.float64),
            descriptions=np.array(descs, dtype=str),
            accounts=np.array(accts, dtype=str),
            embeddings=np.asarray(embs, dtype=np.float32),
        )
    except (TypeError, ValueError) as exc:
        _warn_once(f"failed to serialize cache: {exc}")
        return
    payload = buf.getvalue()
    try:
        from hl.hl_atomic import atomic_write_bytes  # type: ignore

        atomic_write_bytes(path, payload)
    except ImportError:
        # Fallback: write directly (still safer than truncate-in-place
        # because we use a temp + replace pair manually).
        tmp = path + ".part"
        try:
            with open(tmp, "wb") as fh:
                fh.write(payload)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, path)
        except OSError as exc:
            _warn_once(f"failed to write cache {path}: {exc}")
            try:
                os.unlink(tmp)
            except OSError:
                pass


# ---------------------------------------------------------------------------
# Cache build / fetch
# ---------------------------------------------------------------------------


def build_cache(
    journal_files: Optional[Sequence[str]] = None,
    *,
    force: bool = False,
) -> Optional[dict]:
    """Ensure the cache is fresh and return it.

    Args:
        journal_files: Override the set of journal files scanned for the
            corpus.  Defaults to every file reachable from
            ``resolve_journal()``.
        force: If ``True``, ignore existing mtime and rebuild from
            scratch.

    Returns:
        Dict with keys ``mtime``, ``descriptions``, ``accounts``,
        ``embeddings`` — or ``None`` when embeddings are unavailable.
    """
    np = _get_numpy()
    if np is None:
        return None

    with _lock:
        global _cache

        files = _resolve_journal_files(journal_files)
        cur_mtime = _max_mtime(files)

        # Reuse in-memory cache when still fresh.
        if (
            not force
            and _cache is not None
            and abs(_cache.get("mtime", -1.0) - cur_mtime) < 1e-9
        ):
            return _cache

        # Try the on-disk cache.
        if not force:
            disk = _load_cache_from_disk(np)
            if disk is not None and abs(disk["mtime"] - cur_mtime) < 1e-9:
                _cache = disk
                return _cache

        # Rebuild from journal.
        descs, accts = _collect_corpus(files)
        if not descs:
            _cache = {
                "mtime": cur_mtime,
                "descriptions": [],
                "accounts": [],
                "embeddings": np.zeros((0, 0), dtype=np.float32),
            }
            _save_cache_to_disk(
                np, cur_mtime, descs, accts, _cache["embeddings"]
            )
            return _cache

        embs = _encode(descs)
        if embs is None:
            return None

        _cache = {
            "mtime": cur_mtime,
            "descriptions": descs,
            "accounts": accts,
            "embeddings": embs,
        }
        _save_cache_to_disk(np, cur_mtime, descs, accts, embs)
        return _cache


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def embed(text: str):
    """Encode a single string; return a 1-D float32 numpy vector or ``None``.

    The returned vector is L2-normalized so cosine similarity reduces to
    a dot product.
    """
    if not isinstance(text, str):
        raise TypeError(f"embed expects str, got {type(text).__name__}")
    np = _get_numpy()
    if np is None:
        return None
    arr = _encode([text])
    if arr is None or arr.size == 0:
        return None
    return arr[0]


def nearest(
    text: str,
    k: int = 5,
    journal_files: Optional[Sequence[str]] = None,
) -> Optional[List[Tuple[str, str, float]]]:
    """Return the *k* historical txns most similar to *text*.

    Args:
        text: Query description.
        k: Maximum number of neighbours to return.  Trimmed to the
            corpus size when smaller.
        journal_files: See :func:`build_cache`.

    Returns:
        ``[(description, account, cosine_similarity), ...]`` sorted by
        similarity descending, or ``None`` when embeddings are
        unavailable.  Returns an empty list when the corpus is empty.
    """
    if not isinstance(text, str):
        raise TypeError(f"nearest expects str, got {type(text).__name__}")
    if not isinstance(k, int) or k <= 0:
        raise ValueError(f"k must be a positive int, got {k!r}")

    np = _get_numpy()
    if np is None:
        return None

    cache = build_cache(journal_files=journal_files)
    if cache is None:
        return None

    descs = cache["descriptions"]
    accts = cache["accounts"]
    embs = cache["embeddings"]
    if not descs or embs.size == 0:
        return []

    qv = embed(text)
    if qv is None:
        return None

    if qv.shape[0] != embs.shape[1]:
        _warn_once(
            f"query dim {qv.shape[0]} != cache dim {embs.shape[1]}; "
            "cache likely built with a different encoder — invalidating"
        )
        invalidate_cache()
        return None

    sims = embs @ qv  # both rows are unit-norm → dot product == cosine
    n = min(k, sims.shape[0])
    # argpartition is O(n); slice and sort the top-k for deterministic order.
    idx = np.argpartition(-sims, n - 1)[:n]
    idx = idx[np.argsort(-sims[idx])]
    return [(descs[i], accts[i], float(sims[i])) for i in idx]


# ---------------------------------------------------------------------------
# CLI smoke test (``python -m hl.hl_embed "query"``)
# ---------------------------------------------------------------------------


def _main(argv: Optional[List[str]] = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        prog="hl_embed",
        description="Embedding cache smoke test.",
    )
    parser.add_argument("query", nargs="?", help="text to look up")
    parser.add_argument(
        "-k", type=int, default=5, help="number of neighbours (default 5)"
    )
    parser.add_argument(
        "--rebuild",
        action="store_true",
        help="force rebuild of the on-disk cache",
    )
    parser.add_argument(
        "--invalidate",
        action="store_true",
        help="delete the on-disk cache and exit",
    )
    args = parser.parse_args(argv)

    if args.invalidate:
        invalidate_cache()
        print(f"removed {cache_path()}")
        return 0

    if args.rebuild:
        cache = build_cache(force=True)
        if cache is None:
            print("embeddings disabled (missing optional deps)", file=sys.stderr)
            return 1
        print(
            f"cached {len(cache['descriptions'])} descriptions "
            f"({cache['embeddings'].shape}) at {cache_path()}"
        )

    if args.query:
        hits = nearest(args.query, k=args.k)
        if hits is None:
            print("embeddings disabled (missing optional deps)", file=sys.stderr)
            return 1
        for desc, acct, sim in hits:
            print(f"{sim:6.3f}  {acct:40s}  {desc}")
    return 0


if __name__ == "__main__":
    sys.exit(_main())
