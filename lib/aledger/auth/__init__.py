"""acl — multi-household access control. Households are isolated.

Purpose: users, roles, per-household permissions.
Model (stored in $ALEDGER_DATA/config/users.yaml, mode 0o600):
  users: {name: {households: {<household-id>: owner|editor|viewer}}}
Roles:
  owner  — read, write, manage users, delete.
  editor — read, write (import, categorise, edit journal).
  viewer — read only.
Invariants:
  - No cross-household reads by default: a user with no entry for a
    household has NO access to it (deny by default).
  - Every web/API/CLI entry point calls require() before touching a
    household path. Tests cover cross-household denial.
  - Household ids are validated by core.paths (slug-safe, no traversal).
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
    """User lacks the requested permission on this household."""


@dataclass
class ACL:
    """In-memory ACL. Load from users.yaml via from_mapping()."""
    grants: dict[str, dict[str, Role]] = field(default_factory=dict)
    # grants[user][household] = role

    @classmethod
    def from_mapping(cls, data: dict | None) -> "ACL":
        grants: dict[str, dict[str, Role]] = {}
        for user, info in (data or {}).get("users", {}).items():
            households = (info or {}).get("households", {})
            grants[user] = {h: r for h, r in households.items()
                            if r in PERMISSIONS}
        return cls(grants)

    def to_mapping(self) -> dict:
        return {"users": {u: {"households": dict(h)}
                          for u, h in self.grants.items()}}

    def role(self, user: str, household: str) -> Role | None:
        return self.grants.get(user, {}).get(household)

    def can(self, user: str, household: str, action: str) -> bool:
        role = self.role(user, household)
        return role is not None and action in PERMISSIONS[role]

    def require(self, user: str, household: str, action: str) -> None:
        """Raise AccessDenied unless allowed. Call before any data access."""
        if not self.can(user, household, action):
            raise AccessDenied(
                f"user {user!r} may not {action} household {household!r}")

    def grant(self, user: str, household: str, role: Role) -> None:
        if role not in PERMISSIONS:
            raise ValueError(f"unknown role {role!r}")
        self.grants.setdefault(user, {})[household] = role

    def revoke(self, user: str, household: str) -> None:
        self.grants.get(user, {}).pop(household, None)
