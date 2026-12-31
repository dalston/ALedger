"""services.demo — always-provided Demo organization.

Auto-provisioned on init/web startup when missing (id `demo`,
name "Demo", synthetic Dallas family-of-5 dataset from
services.demo_data, rolling 6 months). Reset trashes the prior
Demo state (recoverable under trash/organizations/) and
recreates it deterministically; ONLY the Demo org is
resettable this way — real organizations are never touched.
Owner access: every user in users.yaml (when present) is
granted owner of Demo; single-user mode owns it already.
"""
from __future__ import annotations

import shutil
from datetime import date, datetime, timezone
from pathlib import Path

from ..core.atomic import atomic_write
from ..core.paths import (data_root, ensure_layout,
                          ensure_organization, organization_root)
from .demo_data import demo_files

__all__ = ["DEMO_ID", "DEMO_NAME", "ensure_demo", "reset_demo",
           "is_demo"]

DEMO_ID = "demo"
DEMO_NAME = "Demo"
DEMO_NOTES = ("Synthetic demo data: family of 5, 3 young kids, "
              "van + car, mortgage, Dallas, TX area. Reset with "
              "`aledger demo reset --yes`.")


def is_demo(organization: str) -> bool:
    return organization == DEMO_ID


def _grant_owners(root: Path) -> None:
    users = root / "config" / "users.yaml"
    if not users.is_file():
        return
    from ..org.core import _update_users

    def grant(acl):
        for user in list(acl.grants) or ["local"]:
            acl.grant(user, DEMO_ID, "owner")
        acl.grant("local", DEMO_ID, "owner")

    _update_users(root, grant)


def _provision(root: Path, end: date | None = None) -> dict:
    from ..org import save_metadata
    ensure_layout(root)
    org_root = ensure_organization(DEMO_ID, root)
    files = demo_files(end)
    for rel, text in sorted(files.items()):
        atomic_write(org_root / rel, text)
    save_metadata(DEMO_ID, {
        "id": DEMO_ID, "name": DEMO_NAME,
        "created_at": datetime.now(timezone.utc).isoformat(
            timespec="seconds"),
        "archived_at": None, "notes": DEMO_NOTES}, root)
    _grant_owners(root)
    from ..journal import parse_file
    txns = parse_file(org_root / "journal" / "main.journal")
    return {"organization": DEMO_ID, "name": DEMO_NAME,
            "root": str(root), "files": sorted(files),
            "transactions": len(txns)}


def ensure_demo(root: Path | None = None,
                end: date | None = None) -> dict:
    """Provision Demo if missing; never overwrite existing."""
    base = Path(root) if root else data_root()
    journal = (organization_root(DEMO_ID, base)
               / "journal" / "main.journal")
    if journal.is_file():
        _grant_owners(base)
        return {"organization": DEMO_ID, "name": DEMO_NAME,
                "created": False}
    result = _provision(base, end)
    result["created"] = True
    return result


def reset_demo(root: Path | None = None,
               end: date | None = None) -> dict:
    """Trash prior Demo state, recreate the example dataset.
    Idempotent within a month (deterministic dataset)."""
    base = Path(root) if root else data_root()
    org_root = organization_root(DEMO_ID, base)
    trashed = None
    if org_root.exists():
        stamp = datetime.now(timezone.utc).strftime(
            "%Y%m%d-%H%M%S-%f")
        dest = (base / "trash" / "organizations"
                / f"{DEMO_ID}-{stamp}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(org_root), str(dest))
        (dest / "DELETED.txt").write_text(
            f"Demo organization reset on "
            f"{datetime.now(timezone.utc).isoformat()}.\n"
            f"Recovery: move this directory back to {org_root}.\n",
            encoding="utf-8")
        trashed = str(dest)
    result = _provision(base, end)
    result.update(created=True, reset=True, trashed_to=trashed)
    return result
