"""Tests for hl.hl_embed.

Covers the embeddings tier of the categorizer cascade: optional-dependency
graceful-degradation, encoder injection, mtime-keyed disk cache, and
nearest-neighbour ranking.

The tests run in two modes:

* When ``numpy`` is unavailable, only the degradation paths are exercised.
* When ``numpy`` is installed, a deterministic synthetic encoder is wired in
  via :func:`hl_embed.set_encoder` so the suite never touches the real
  ``sentence-transformers`` model.
"""

from __future__ import annotations

import os
import sys
import textwrap

import pytest

from hl import hl_embed


# ──────────────────────────────────────────────────────────────────────
# Fixtures / helpers
# ──────────────────────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def _isolated_cache(tmp_path, monkeypatch):
    """Redirect the disk cache + reset module-level state for every test."""
    cache = tmp_path / "embed_cache.npz"
    monkeypatch.setenv("HL_EMBED_CACHE", str(cache))
    # Drop any global state left over from a previous test in the run.
    hl_embed._cache = None
    hl_embed._model = None
    hl_embed._encoder_override = None
    hl_embed._warned.clear()
    yield
    hl_embed._cache = None
    hl_embed._encoder_override = None
    hl_embed._warned.clear()


def _embed_journal(tmp_path):
    """Write a small journal and return its absolute path."""
    content = textwrap.dedent("""\
        2026-01-01 Walmart Bentonville
            assets:bank:checking         $-10.00
            expenses:food:grocery         $10.00

        2026-01-02 Kroger Store 7
            assets:bank:checking         $-20.00
            expenses:food:grocery         $20.00

        2026-01-03 Shell Gas Station
            assets:bank:checking         $-30.00
            expenses:transportation:fuel  $30.00

        2026-01-04 Chick-Fil-A 9
            assets:bank:checking         $-12.00
            expenses:food:dining          $12.00

        2026-01-05 Mystery Vendor
            assets:bank:checking         $-1.00
            expenses:uncategorized        $1.00
    """)
    path = tmp_path / "test.journal"
    path.write_text(content)
    return str(path)


def _hash_encoder(dim=8):
    """Deterministic stdlib-only encoder that maps text → unit vector.

    Uses character bigram hashing so semantically similar strings (sharing
    bigrams) land near each other in cosine space.  Returns a numpy array
    so the caller can use it with :func:`hl_embed.set_encoder`.
    """
    import numpy as np  # local import — only reached when numpy is available

    def encode(texts):
        out = np.zeros((len(texts), dim), dtype=np.float32)
        for row, t in enumerate(texts):
            s = (t or "").lower()
            for i in range(max(len(s) - 1, 1)):
                bigram = s[i:i + 2] if len(s) >= 2 else s
                out[row, hash(bigram) % dim] += 1.0
        return out

    return encode


# ──────────────────────────────────────────────────────────────────────
# Behaviour without numpy / sentence-transformers
# ──────────────────────────────────────────────────────────────────────


def test_cache_path_respects_env_override(tmp_path, monkeypatch):
    target = tmp_path / "custom.npz"
    monkeypatch.setenv("HL_EMBED_CACHE", str(target))
    assert hl_embed.cache_path() == str(target)


def test_cache_path_default_under_state_dir(monkeypatch):
    monkeypatch.delenv("HL_EMBED_CACHE", raising=False)
    p = hl_embed.cache_path()
    assert p.endswith(os.path.join("state", "embed_cache.npz"))


def test_invalidate_cache_is_idempotent():
    # Cache file does not exist; should not raise.
    hl_embed.invalidate_cache()
    hl_embed.invalidate_cache()


def test_embed_rejects_non_string():
    with pytest.raises(TypeError):
        hl_embed.embed(123)  # type: ignore[arg-type]


def test_nearest_rejects_non_string():
    with pytest.raises(TypeError):
        hl_embed.nearest(42)  # type: ignore[arg-type]


def test_nearest_rejects_bad_k():
    with pytest.raises(ValueError):
        hl_embed.nearest("x", k=0)
    with pytest.raises(ValueError):
        hl_embed.nearest("x", k=-1)


def test_degrades_to_none_without_numpy(monkeypatch):
    """When numpy isn't importable, every entry point returns None cleanly."""
    monkeypatch.setattr(hl_embed, "_get_numpy", lambda: None)
    assert hl_embed.embed("hello") is None
    assert hl_embed.nearest("hello") is None
    assert hl_embed.build_cache() is None


def test_warn_once_emits_only_once(capsys):
    hl_embed._warn_once("unique-test-warning-A")
    hl_embed._warn_once("unique-test-warning-A")
    err = capsys.readouterr().err
    assert err.count("unique-test-warning-A") == 1


# ──────────────────────────────────────────────────────────────────────
# numpy-dependent behaviour
# ──────────────────────────────────────────────────────────────────────


try:
    import numpy as np  # type: ignore
    HAS_NUMPY = True
except ImportError:  # pragma: no cover — exercised on CI without extras
    np = None  # type: ignore
    HAS_NUMPY = False

requires_numpy = pytest.mark.skipif(
    not HAS_NUMPY, reason="numpy not installed (embeddings extra)"
)


@requires_numpy
def test_set_encoder_then_embed_returns_unit_vector():
    hl_embed.set_encoder(_hash_encoder(dim=8))
    v = hl_embed.embed("Walmart Bentonville")
    assert v is not None
    assert v.shape == (8,)
    assert v.dtype == np.float32
    # Unit-norm: cosine == dot
    assert abs(float(np.linalg.norm(v)) - 1.0) < 1e-5


@requires_numpy
def test_set_encoder_none_restores_default(monkeypatch):
    hl_embed.set_encoder(_hash_encoder())
    assert hl_embed._encoder_override is not None
    hl_embed.set_encoder(None)
    assert hl_embed._encoder_override is None


@requires_numpy
def test_encoder_bad_shape_raises():
    def bad_encoder(texts):
        # Wrong row count
        return np.zeros((len(texts) + 1, 4), dtype=np.float32)

    hl_embed.set_encoder(bad_encoder)
    with pytest.raises(ValueError):
        hl_embed.embed("anything")


@requires_numpy
def test_build_cache_skips_uncategorized(tmp_path):
    journal = _embed_journal(tmp_path)
    hl_embed.set_encoder(_hash_encoder(dim=8))
    cache = hl_embed.build_cache(journal_files=[journal])
    assert cache is not None
    descs = cache["descriptions"]
    accts = cache["accounts"]
    # The "Mystery Vendor" / expenses:uncategorized row must be filtered.
    assert "Mystery Vendor" not in descs
    assert "expenses:uncategorized" not in accts
    # The remaining categorized rows must all be present.
    assert len(descs) == 4
    assert cache["embeddings"].shape == (4, 8)


@requires_numpy
def test_build_cache_persists_to_disk(tmp_path):
    journal = _embed_journal(tmp_path)
    hl_embed.set_encoder(_hash_encoder(dim=8))
    hl_embed.build_cache(journal_files=[journal])
    assert os.path.isfile(hl_embed.cache_path())


@requires_numpy
def test_build_cache_reuses_when_mtime_unchanged(tmp_path):
    journal = _embed_journal(tmp_path)
    calls = {"n": 0}

    base = _hash_encoder(dim=8)

    def counting(texts):
        calls["n"] += 1
        return base(texts)

    hl_embed.set_encoder(counting)
    hl_embed.build_cache(journal_files=[journal])
    first = calls["n"]
    # Drop in-memory cache to force a disk-cache read path.
    hl_embed._cache = None
    hl_embed.build_cache(journal_files=[journal])
    # No new encoding calls because the disk cache was reused.
    assert calls["n"] == first


@requires_numpy
def test_build_cache_rebuilds_on_mtime_bump(tmp_path):
    journal = _embed_journal(tmp_path)
    calls = {"n": 0}
    base = _hash_encoder(dim=8)

    def counting(texts):
        calls["n"] += 1
        return base(texts)

    hl_embed.set_encoder(counting)
    hl_embed.build_cache(journal_files=[journal])
    encodes_first = calls["n"]
    # Touch the journal to bump its mtime past the cache's recorded mtime.
    new_mtime = os.path.getmtime(journal) + 5.0
    os.utime(journal, (new_mtime, new_mtime))
    hl_embed._cache = None  # drop in-memory copy
    hl_embed.build_cache(journal_files=[journal])
    assert calls["n"] > encodes_first


@requires_numpy
def test_build_cache_force_rebuild(tmp_path):
    journal = _embed_journal(tmp_path)
    calls = {"n": 0}
    base = _hash_encoder(dim=8)

    def counting(texts):
        calls["n"] += 1
        return base(texts)

    hl_embed.set_encoder(counting)
    hl_embed.build_cache(journal_files=[journal])
    encodes_first = calls["n"]
    hl_embed.build_cache(journal_files=[journal], force=True)
    assert calls["n"] > encodes_first


@requires_numpy
def test_build_cache_empty_corpus(tmp_path):
    empty = tmp_path / "empty.journal"
    empty.write_text("")
    hl_embed.set_encoder(_hash_encoder(dim=8))
    cache = hl_embed.build_cache(journal_files=[str(empty)])
    assert cache is not None
    assert cache["descriptions"] == []
    assert cache["accounts"] == []
    assert cache["embeddings"].shape[0] == 0


@requires_numpy
def test_invalidate_cache_removes_file(tmp_path):
    journal = _embed_journal(tmp_path)
    hl_embed.set_encoder(_hash_encoder(dim=8))
    hl_embed.build_cache(journal_files=[journal])
    assert os.path.isfile(hl_embed.cache_path())
    hl_embed.invalidate_cache()
    assert not os.path.isfile(hl_embed.cache_path())
    assert hl_embed._cache is None


@requires_numpy
def test_nearest_returns_sorted_neighbours(tmp_path):
    journal = _embed_journal(tmp_path)
    hl_embed.set_encoder(_hash_encoder(dim=8))
    hits = hl_embed.nearest(
        "Walmart Supercenter", k=3, journal_files=[journal]
    )
    assert hits is not None
    assert len(hits) == 3
    # Similarity scores must be sorted descending.
    sims = [h[2] for h in hits]
    assert sims == sorted(sims, reverse=True)
    # Each hit is (description, account, similarity).
    for desc, acct, sim in hits:
        assert isinstance(desc, str) and desc
        assert acct.startswith("expenses:")
        assert -1.0 - 1e-6 <= sim <= 1.0 + 1e-6
    # The closest neighbour for "Walmart..." should be the Walmart row.
    assert hits[0][0] == "Walmart Bentonville"
    assert hits[0][1] == "expenses:food:grocery"


@requires_numpy
def test_nearest_k_larger_than_corpus(tmp_path):
    journal = _embed_journal(tmp_path)
    hl_embed.set_encoder(_hash_encoder(dim=8))
    hits = hl_embed.nearest(
        "anything", k=999, journal_files=[journal]
    )
    assert hits is not None
    # Corpus has 4 categorized rows.
    assert len(hits) == 4


@requires_numpy
def test_nearest_empty_corpus_returns_empty_list(tmp_path):
    empty = tmp_path / "empty.journal"
    empty.write_text("")
    hl_embed.set_encoder(_hash_encoder(dim=8))
    hits = hl_embed.nearest("anything", journal_files=[str(empty)])
    assert hits == []


@requires_numpy
def test_nearest_dim_mismatch_invalidates_cache(tmp_path):
    journal = _embed_journal(tmp_path)
    hl_embed.set_encoder(_hash_encoder(dim=8))
    hl_embed.build_cache(journal_files=[journal])
    assert os.path.isfile(hl_embed.cache_path())
    # Switch to a different-dimension encoder; query dim will mismatch
    # the on-disk cache, triggering invalidation.
    hl_embed.set_encoder(_hash_encoder(dim=16))
    # set_encoder() drops the in-memory cache but leaves the disk cache;
    # build_cache will rebuild because mtime matches but in-memory is None
    # and disk cache has dim=8.  Force the mismatch path by pre-loading
    # the disk cache into memory then querying with a fresh dim:
    hl_embed._cache = None
    # Re-prime in-memory cache from disk (dim=8).
    cache = hl_embed._load_cache_from_disk(np)
    assert cache is not None and cache["embeddings"].shape[1] == 8
    hl_embed._cache = cache
    # Now query with a 16-dim encoder → mismatch → invalidate.
    result = hl_embed.nearest("query", journal_files=[journal])
    assert result is None
    assert not os.path.isfile(hl_embed.cache_path())


@requires_numpy
def test_corrupt_cache_is_rebuilt(tmp_path):
    journal = _embed_journal(tmp_path)
    hl_embed.set_encoder(_hash_encoder(dim=8))
    # Plant a bogus file at the cache path.
    os.makedirs(os.path.dirname(hl_embed.cache_path()), exist_ok=True)
    with open(hl_embed.cache_path(), "wb") as fh:
        fh.write(b"not a valid npz file")
    hl_embed._cache = None
    cache = hl_embed.build_cache(journal_files=[journal])
    assert cache is not None
    assert cache["embeddings"].shape[0] == 4
    # The cache file should now be a valid npz that can be re-read.
    reloaded = hl_embed._load_cache_from_disk(np)
    assert reloaded is not None
    assert reloaded["embeddings"].shape == (4, 8)


@requires_numpy
def test_embed_normalizes_unit_norm():
    def unnormalized(texts):
        # Return arbitrary non-unit vectors.
        return np.array(
            [[3.0, 4.0, 0.0, 0.0]] * len(texts), dtype=np.float32
        )

    hl_embed.set_encoder(unnormalized)
    v = hl_embed.embed("anything")
    assert v is not None
    assert abs(float(np.linalg.norm(v)) - 1.0) < 1e-5


@requires_numpy
def test_build_cache_dedupes_repeated_pairs(tmp_path):
    """Duplicate (description, account) pairs collapse to a single row."""
    content = textwrap.dedent("""\
        2026-01-01 Walmart Bentonville
            assets:bank:checking         $-10.00
            expenses:food:grocery         $10.00

        2026-01-02 Walmart Bentonville
            assets:bank:checking         $-15.00
            expenses:food:grocery         $15.00
    """)
    journal = tmp_path / "dup.journal"
    journal.write_text(content)
    hl_embed.set_encoder(_hash_encoder(dim=8))
    cache = hl_embed.build_cache(journal_files=[str(journal)])
    assert cache is not None
    assert len(cache["descriptions"]) == 1
    assert cache["descriptions"][0] == "Walmart Bentonville"


# ──────────────────────────────────────────────────────────────────────
# CLI smoke
# ──────────────────────────────────────────────────────────────────────


def test_cli_invalidate(tmp_path, capsys):
    # Pre-create a cache file so invalidate has something to remove.
    os.makedirs(os.path.dirname(hl_embed.cache_path()), exist_ok=True)
    with open(hl_embed.cache_path(), "wb") as fh:
        fh.write(b"x")
    rc = hl_embed._main(["--invalidate"])
    assert rc == 0
    assert not os.path.isfile(hl_embed.cache_path())
    out = capsys.readouterr().out
    assert "removed" in out


@requires_numpy
def test_cli_rebuild_then_query(tmp_path, capsys):
    journal = _embed_journal(tmp_path)
    hl_embed.set_encoder(_hash_encoder(dim=8))
    # Patch journal resolution so the CLI sees only our temp journal.
    import hl.hl_embed as mod
    mod._resolve_journal_files = lambda files=None: [journal]
    rc = mod._main(["--rebuild", "Walmart"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "cached" in out
    assert "Walmart" in out
