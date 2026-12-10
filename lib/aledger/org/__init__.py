"""org — organization CRUD + archive lifecycle + legacy migration.

Purpose: manage organizations under $ALEDGER_DATA/organizations/<id>/.
  Each org has config/metadata.yaml: id, name, created_at, archived_at,
  notes. Archived orgs are excluded from default lists and from
  import/web writes; their journal and data are kept.
Layout: organizations/<id>/{journal,rules,import,imported,reports,
  config,logs,cache} (see core.paths.ORGANIZATION_DIRS).
Delete never rm -rf's: the dir is moved to $ALEDGER_DATA/trash/
  organizations/<id>-<timestamp>/; recovery is moving it back.
Legacy: a pre-rename $ALEDGER_DATA/households/ layout is moved by
  migrate_legacy() only with explicit confirmation (--yes on the CLI);
  status/doctor only offer it, never move silently. There is one data
  root (organizations/); households/ is not kept as a second root.
Deprecated spellings: --household / ?household= / X-Household map to
  the organization spelling; a one-line deprecation note is printed
  only in --verbose mode (or ALEDGER_VERBOSE=1).
"""
from __future__ import annotations

from .core import (archive_organization, create_organization,
                   delete_organization, get_organization, is_archived,
                   list_organizations, load_metadata, metadata_path,
                   organization_exists, rename_organization,
                   require_writable, restore_organization, save_metadata)
from .flags import (add_organization_argument, note_deprecated_household,
                    resolve_organization)
from .migrate import legacy_layout_exists, migrate_legacy

__all__ = [
    "metadata_path", "load_metadata", "save_metadata",
    "list_organizations", "get_organization", "organization_exists",
    "is_archived", "require_writable",
    "create_organization", "rename_organization",
    "archive_organization", "restore_organization",
    "delete_organization", "legacy_layout_exists", "migrate_legacy",
    "add_organization_argument", "resolve_organization",
    "note_deprecated_household",
]
