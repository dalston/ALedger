"""paths — $ALEDGER_DATA layout. Single source of truth for paths.

Purpose: resolve the data root and per-organization directories.
Inputs: env ALEDGER_DATA, else $HOME/.aledger
Outputs: pathlib.Path objects. Creates nothing on import; call
  ensure_layout() to create directories.
Invariants:
  - Organization data never lives in the repo.
  - Organization ids are slug-safe: [a-z0-9_-]+, no path traversal.
  - No cross-organization path can be constructed (see auth/acl.py).
"""
from __future__ import annotations

import os
import re
from pathlib import Path

__all__ = ["data_root", "organization_root", "is_valid_organization_id",
           "ensure_layout", "ORGANIZATION_DIRS",
           # Deprecated aliases (household -> organization rename).
           "household_root", "is_valid_household_id",
           "ensure_household", "HOUSEHOLD_DIRS", "organizations_root",
           "trash_root"]

_SLUG = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")

# Subdirs created under $ALEDGER_DATA
ORGANIZATION_DIRS = ("journal", "rules", "import", "imported",
                  "reports", "config", "logs", "cache")


def data_root() -> Path:
    """Return $ALEDGER_DATA, default $HOME/.aledger."""
    raw = os.environ.get("ALEDGER_DATA", "").strip()
    if raw:
        return Path(os.path.expanduser(raw)).resolve()
    return Path.home() / ".aledger"


def is_valid_organization_id(organization_id: str) -> bool:
    """True iff id is a safe slug (blocks '..', '/', absolute paths)."""
    return bool(_SLUG.match(organization_id or ""))


def organization_root(organization_id: str, root: Path | None = None) -> Path:
    """Path to one organization's data root. Raises ValueError on bad id."""
    if not is_valid_organization_id(organization_id):
        raise ValueError(f"invalid organization id: {organization_id!r}")
    base = root or data_root()
    return base / "organizations" / organization_id


def organizations_root(root: Path | None = None) -> Path:
    """$ALEDGER_DATA/organizations (all organizations live under it)."""
    return (root or data_root()) / "organizations"


def trash_root(root: Path | None = None) -> Path:
    """$ALEDGER_DATA/trash — deleted organizations are moved here,
    never rm -rf'd. Recovery: move the dir back to organizations/."""
    return (root or data_root()) / "trash"


# -- Deprecated aliases: "household" was renamed to "organization". --
# Kept so existing scripts/imports keep working; new code must use
# the organization_* names. The data root is organizations/ only —
# there is no second (households/) data root.
def household_root(organization_id: str, root: Path | None = None) -> Path:
    """Deprecated alias for organization_root()."""
    return organization_root(organization_id, root)


def is_valid_household_id(organization_id: str) -> bool:
    """Deprecated alias for is_valid_organization_id()."""
    return is_valid_organization_id(organization_id)


HOUSEHOLD_DIRS = ORGANIZATION_DIRS


def ensure_layout(root: Path | None = None) -> Path:
    """Create $ALEDGER_DATA/{config,logs,metrics,cache,organizations}.

    Returns the root. Idempotent. Does not create any organization.
    """
    base = root or data_root()
    for sub in ("config", "logs", "metrics", "cache", "organizations"):
        (base / sub).mkdir(parents=True, exist_ok=True)
    return base


def ensure_organization(organization_id: str, root: Path | None = None) -> Path:
    """Create an organization's directories. Returns its root."""
    hroot = organization_root(organization_id, root)
    for sub in ORGANIZATION_DIRS:
        (hroot / sub).mkdir(parents=True, exist_ok=True)
    return hroot


def ensure_household(organization_id: str, root: Path | None = None) -> Path:
    """Deprecated alias for ensure_organization()."""
    return ensure_organization(organization_id, root)


def journal_file(organization_id: str, root: Path | None = None) -> Path:
    """Main journal for an organization: <organization>/journal/main.journal"""
    return organization_root(organization_id, root) / "journal" / "main.journal"


def config_file(root: Path | None = None) -> Path:
    """Global config: $ALEDGER_DATA/config/aledger.yaml"""
    return (root or data_root()) / "config" / "aledger.yaml"
