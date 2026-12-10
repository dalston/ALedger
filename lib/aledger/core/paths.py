"""paths — $ALEDGER_DATA layout. Single source of truth for paths.

Purpose: resolve the data root and per-household directories.
Inputs: env ALEDGER_DATA, else $HOME/.aledger
Outputs: pathlib.Path objects. Creates nothing on import; call
  ensure_layout() to create directories.
Invariants:
  - Household data never lives in the repo.
  - Household ids are slug-safe: [a-z0-9_-]+, no path traversal.
  - No cross-household path can be constructed (see auth/acl.py).
"""
from __future__ import annotations

import os
import re
from pathlib import Path

__all__ = ["data_root", "household_root", "is_valid_household_id",
           "ensure_layout", "HOUSEHOLD_DIRS"]

_SLUG = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")

# Subdirs created under $ALEDGER_DATA
HOUSEHOLD_DIRS = ("journal", "rules", "import", "imported",
                  "reports", "config", "logs", "cache")


def data_root() -> Path:
    """Return $ALEDGER_DATA, default $HOME/.aledger."""
    raw = os.environ.get("ALEDGER_DATA", "").strip()
    if raw:
        return Path(os.path.expanduser(raw)).resolve()
    return Path.home() / ".aledger"


def is_valid_household_id(household_id: str) -> bool:
    """True iff id is a safe slug (blocks '..', '/', absolute paths)."""
    return bool(_SLUG.match(household_id or ""))


def household_root(household_id: str, root: Path | None = None) -> Path:
    """Path to one household's data root. Raises ValueError on bad id."""
    if not is_valid_household_id(household_id):
        raise ValueError(f"invalid household id: {household_id!r}")
    base = root or data_root()
    return base / "households" / household_id


def ensure_layout(root: Path | None = None) -> Path:
    """Create $ALEDGER_DATA/{config,logs,metrics,cache,households}.

    Returns the root. Idempotent. Does not create any household.
    """
    base = root or data_root()
    for sub in ("config", "logs", "metrics", "cache", "households"):
        (base / sub).mkdir(parents=True, exist_ok=True)
    return base


def ensure_household(household_id: str, root: Path | None = None) -> Path:
    """Create a household's directories. Returns its root."""
    hroot = household_root(household_id, root)
    for sub in HOUSEHOLD_DIRS:
        (hroot / sub).mkdir(parents=True, exist_ok=True)
    return hroot


def journal_file(household_id: str, root: Path | None = None) -> Path:
    """Main journal for a household: <household>/journal/main.journal"""
    return household_root(household_id, root) / "journal" / "main.journal"


def config_file(root: Path | None = None) -> Path:
    """Global config: $ALEDGER_DATA/config/aledger.yaml"""
    return (root or data_root()) / "config" / "aledger.yaml"
