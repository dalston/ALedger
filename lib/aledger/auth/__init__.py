"""acl — multi-organization access control. Organizations are isolated.

Purpose: users, roles, per-organization permissions.
Model (stored in $ALEDGER_DATA/config/users.yaml, mode 0o600):
  users: {name: {organizations: {<organization-id>: owner|editor|viewer}}}
Roles:
  owner  — read, write, manage users, delete.
  editor — read, write (import, categorise, edit journal).
  viewer — read only.
Invariants:
  - No cross-organization reads by default: a user with no entry for a
    organization has NO access to it (deny by default).
  - Every web/API/CLI entry point calls require() before touching a
    organization path. Tests cover cross-organization denial.
  - Organization ids are validated by core.paths (slug-safe, no traversal).
"""
from __future__ import annotations

from dataclasses import dataclass, field

__all__ = ["Role", "AccessDenied", "ACL", "PERMISSIONS"]

PERMISSIONS = {
    "viewer": frozenset({"read"}),
    "editor": frozenset({"read", "write"}),
    "owner": frozenset({"read", "write", "manage"}),
}
Role = str  # 'owner' | 'editor' | 'viewer'


class AccessDenied(PermissionError):
    """User lacks the requested permission on this organization."""


@dataclass
class ACL:
    """In-memory ACL. Load from users.yaml via from_mapping()."""
    grants: dict[str, dict[str, Role]] = field(default_factory=dict)
    # grants[user][organization] = role

    @classmethod
    def from_mapping(cls, data: dict | None) -> "ACL":
        grants: dict[str, dict[str, Role]] = {}
        for user, info in (data or {}).get("users", {}).items():
            info = info or {}
            # Legacy key: pre-rename users.yaml used `households`.
            organizations = dict(info.get("organizations", {}) or {})
            for h, r in (info.get("households", {}) or {}).items():
                organizations.setdefault(h, r)
            grants[user] = {h: r for h, r in organizations.items()
                            if r in PERMISSIONS}
        return cls(grants)

    def to_mapping(self) -> dict:
        return {"users": {u: {"organizations": dict(h)}
                          for u, h in self.grants.items()}}

    def role(self, user: str, organization: str) -> Role | None:
        return self.grants.get(user, {}).get(organization)

    def can(self, user: str, organization: str, action: str) -> bool:
        role = self.role(user, organization)
        return role is not None and action in PERMISSIONS[role]

    def require(self, user: str, organization: str, action: str) -> None:
        """Raise AccessDenied unless allowed. Call before any data access."""
        if not self.can(user, organization, action):
            raise AccessDenied(
                f"user {user!r} may not {action} organization {organization!r}")

    def grant(self, user: str, organization: str, role: Role) -> None:
        if role not in PERMISSIONS:
            raise ValueError(f"unknown role {role!r}")
        self.grants.setdefault(user, {})[organization] = role

    def revoke(self, user: str, organization: str) -> None:
        self.grants.get(user, {}).pop(organization, None)

    def rename_organization(self, old: str, new: str) -> None:
        """Move every grant from `old` to `new` (org rename)."""
        for grants in self.grants.values():
            if old in grants:
                grants[new] = grants.pop(old)

    def remove_organization(self, organization: str) -> None:
        """Drop every grant on `organization` (org delete)."""
        for grants in self.grants.values():
            grants.pop(organization, None)
