"""org.flags — --organization / deprecated --household CLI plumbing.

The deprecation note prints only in --verbose mode (or with
ALEDGER_VERBOSE=1 set).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from ..core.config import default_organization

__all__ = ["add_organization_argument", "resolve_organization",
           "note_deprecated_household"]

# -- CLI flag plumbing (deprecated --household alias) -----------------

def _verbose(args) -> bool:
    from ..core.errors import is_verbose
    return bool(getattr(args, "verbose", False)) or is_verbose() or bool(
        os.environ.get("ALEDGER_VERBOSE", "").strip())


def note_deprecated_household(args) -> None:
    """One-line deprecation note, --verbose only (never by default)."""
    if getattr(args, "household", None) and _verbose(args):
        print("deprecated: --household is deprecated; "
              "use --organization instead", file=sys.stderr)


def add_organization_argument(parser, required: bool = False) -> None:
    """Add --organization (primary) + --household (deprecated alias)."""
    parser.add_argument("--organization", dest="organization",
                        default=None, required=required,
                        help="organization id (default: configured default)")
    parser.add_argument("--household", dest="household", default=None,
                        help="DEPRECATED alias for --organization")


def resolve_organization(args, root: Path | None = None) -> str:
    """--organization, else deprecated --household, else config default."""
    note_deprecated_household(args)
    org = getattr(args, "organization", None) \
        or getattr(args, "household", None)
    if org:
        return str(org)
    return default_organization(root)
