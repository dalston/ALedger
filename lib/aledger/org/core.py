"""org.core — organization CRUD + archive lifecycle.

Metadata lives in organizations/<id>/config/metadata.yaml.
Delete moves the org to $ALEDGER_DATA/trash/organizations/<id>-<ts>/,
never rm -rf. See aledger.org for the package overview.
"""
from __future__ import annotations

import shutil
from datetime import datetime, timezone
from pathlib import Path

from ..auth import ACL
from ..core.atomic import atomic_write
from ..core.paths import (data_root, ensure_organization,
                          is_valid_organization_id, organization_root,
                          organizations_root, trash_root)

try:
    import yaml
    _HAS_YAML = True
except ImportError:  # pragma: no cover
    _HAS_YAML = False

__all__ = [
    "metadata_path", "load_metadata", "save_metadata",
    "list_organizations", "get_organization", "organization_exists",
    "is_archived", "require_writable",
    "create_organization", "rename_organization",
    "archive_organization", "restore_organization",
    "delete_organization",
]

def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _utc_from_ts(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat(
        timespec="seconds")


def metadata_path(organization_id: str, root: Path | None = None) -> Path:
    return organization_root(organization_id, root) / "config" / "metadata.yaml"


def _dump_mapping(mapping: dict) -> str:
    if _HAS_YAML:
        return yaml.safe_dump(mapping, sort_keys=False)  # type: ignore[union-attr]
    lines = []
    for key, val in mapping.items():
        if val is None:
            lines.append(f"{key}:")
        else:
            lines.append(f"{key}: {val}")
    return "\n".join(lines) + "\n"


def _load_mapping(path: Path) -> dict:
    if not path.is_file():
        return {}
    text = path.read_text(encoding="utf-8")
    if _HAS_YAML:
        data = yaml.safe_load(text) or {}
        return data if isinstance(data, dict) else {}
    out: dict = {}
    for line in text.splitlines():
        if ":" in line and not line.startswith((" ", "#")):
            key, _, val = line.partition(":")
            val = val.strip().strip('"').strip("'")
            out[key.strip()] = val or None
    return out


def load_metadata(organization_id: str, root: Path | None = None) -> dict:
    """Metadata for an org; missing file -> defaults (id, name=id)."""
    data = _load_mapping(metadata_path(organization_id, root))
    meta = {"id": organization_id, "name": organization_id,
            "created_at": None, "archived_at": None, "notes": ""}
    meta.update({k: v for k, v in data.items() if k in meta})
    meta["id"] = organization_id
    return meta


def save_metadata(organization_id: str, meta: dict,
                  root: Path | None = None) -> Path:
    path = metadata_path(organization_id, root)
    path.parent.mkdir(parents=True, exist_ok=True)
    ordered = {"id": meta.get("id", organization_id),
               "name": meta.get("name") or organization_id,
               "created_at": meta.get("created_at"),
               "archived_at": meta.get("archived_at"),
               "notes": meta.get("notes") or ""}
    atomic_write(path, _dump_mapping(ordered))
    return path


def organization_exists(organization_id: str, root: Path | None = None) -> bool:
    return organization_root(organization_id, root).is_dir()


def list_organizations(root: Path | None = None,
                       include_archived: bool = False) -> list[dict]:
    """All orgs, sorted by id. Archived orgs excluded unless requested."""
    base = organizations_root(root)
    out: list[dict] = []
    if not base.is_dir():
        return out
    for d in sorted(base.iterdir(), key=lambda p: p.name):
        if not d.is_dir():
            continue
        meta = load_metadata(d.name, root)
        meta["archived"] = bool(meta.get("archived_at"))
        meta["path"] = str(d)
        if meta["archived"] and not include_archived:
            continue
        out.append(meta)
    return out


def get_organization(organization_id: str, root: Path | None = None) -> dict:
    if not organization_exists(organization_id, root):
        raise FileNotFoundError(
            f"no such organization: {organization_id!r} "
            f"({organization_root(organization_id, root)})")
    meta = load_metadata(organization_id, root)
    meta["archived"] = bool(meta.get("archived_at"))
    meta["path"] = str(organization_root(organization_id, root))
    return meta


def is_archived(organization_id: str, root: Path | None = None) -> bool:
    if not organization_exists(organization_id, root):
        return False
    return bool(load_metadata(organization_id, root).get("archived_at"))


def require_writable(organization_id: str, root: Path | None = None) -> None:
    """Raise ValueError when an org is archived (writes are blocked)."""
    if is_archived(organization_id, root):
        raise ValueError(
            f"organization {organization_id!r} is archived; "
            "restore it first: aledger org restore "
            f"{organization_id}")


def create_organization(root: Path | None, organization_id: str,
                        name: str | None = None,
                        description: str | None = None) -> dict:
    """Create the org dirs + config/metadata.yaml. No journal is made;
    use `aledger init --organization <id>` for that."""
    base = root or data_root()
    if not is_valid_organization_id(organization_id):
        raise ValueError(f"invalid organization id: {organization_id!r}")
    if organization_exists(organization_id, base):
        raise FileExistsError(
            f"organization already exists: {organization_id!r}")
    ensure_organization(organization_id, base)
    meta = {"id": organization_id, "name": name or organization_id,
            "created_at": _now(), "archived_at": None,
            "notes": description or ""}
    save_metadata(organization_id, meta, base)
    return get_organization(organization_id, base)


def _users_path(root: Path) -> Path:
    return Path(root) / "config" / "users.yaml"


def _update_users(root: Path, fn) -> bool:
    """Apply fn(ACL) to users.yaml when it exists; True if written."""
    path = _users_path(root)
    if not path.is_file():
        return False
    acl = ACL.from_mapping(_load_mapping(path))
    fn(acl)
    atomic_write(path, _dump_mapping(acl.to_mapping()))
    return True


def _set_config_default(root: Path, old: str, new: str | None) -> bool:
    """Point the configured default at `new` when it is `old`.
    Touches only aledger.yaml (never merges in defaults); a legacy
    `households.default` is folded into `organizations.default`."""
    from ..core.paths import config_file

    path = config_file(root)
    if not path.is_file():
        return False
    data = _load_mapping(path)
    legacy = data.pop("households", None)
    if isinstance(legacy, dict) and legacy.get("default"):
        data.setdefault("organizations", {})["default"] = legacy["default"]
    orgs = data.get("organizations")
    if not isinstance(orgs, dict) or orgs.get("default") != old:
        if legacy is None:
            return False
    else:
        orgs["default"] = new
    atomic_write(path, _dump_mapping(data))
    return True


def rename_organization(root: Path | None, old: str, new: str) -> dict:
    """Rename dir + metadata + ACL grants + config default (if default)."""
    base = root or data_root()
    if not organization_exists(old, base):
        raise FileNotFoundError(f"no such organization: {old!r}")
    if not is_valid_organization_id(new):
        raise ValueError(f"invalid organization id: {new!r}")
    if organization_exists(new, base):
        raise FileExistsError(f"organization already exists: {new!r}")
    shutil.move(str(organization_root(old, base)),
                str(organization_root(new, base)))
    meta = load_metadata(new, base)
    meta["id"] = new
    save_metadata(new, meta, base)
    _update_users(base, lambda acl: acl.rename_organization(old, new))
    _set_config_default(base, old, new)
    return get_organization(new, base)


def archive_organization(root: Path | None, organization_id: str) -> dict:
    meta = get_organization(organization_id, root)
    if meta["archived"]:
        raise ValueError(f"organization {organization_id!r} is already archived")
    meta["archived_at"] = _now()
    save_metadata(organization_id, meta, root)
    return get_organization(organization_id, root)


def restore_organization(root: Path | None, organization_id: str) -> dict:
    meta = get_organization(organization_id, root)
    if not meta["archived"]:
        raise ValueError(f"organization {organization_id!r} is not archived")
    meta["archived_at"] = None
    save_metadata(organization_id, meta, root)
    return get_organization(organization_id, root)


def delete_organization(root: Path | None, organization_id: str) -> dict:
    """Move the org to $ALEDGER_DATA/trash/organizations/<id>-<ts>/.
    Never rm -rf. Recovery: move that dir back to organizations/."""
    base = root or data_root()
    meta = get_organization(organization_id, base)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    dest = trash_root(base) / "organizations" / f"{organization_id}-{stamp}"
    n = 1
    while dest.exists():
        dest = trash_root(base) / "organizations" / \
            f"{organization_id}-{stamp}-{n}"
        n += 1
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(organization_root(organization_id, base)), str(dest))
    (dest / "DELETED.txt").write_text(
        f"Deleted organization {organization_id!r} on {_now()}.\n"
        f"Original path: {organization_root(organization_id, base)}\n"
        "Recovery: move this directory back to "
        f"{organization_root(organization_id, base)} "
        "and, if it was the default, set organizations.default in "
        "$ALEDGER_DATA/config/aledger.yaml.\n", encoding="utf-8")
    _update_users(base, lambda acl: acl.remove_organization(organization_id))
    remaining = list_organizations(base, include_archived=True)
    new_default = remaining[0]["id"] if remaining else "organization-1"
    _set_config_default(base, organization_id, new_default)
    return {"id": organization_id, "name": meta.get("name"),
            "trashed_to": str(dest),
            "recovery": f"mv {dest} "
                        f"{organization_root(organization_id, base)}"}


