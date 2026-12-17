"""web.org_routes — /api/organizations* handlers (mixin).

Used by web.handlers.Handler. Methods use the handler's _json,
_require, _can_create, _check_token and _read_json helpers, plus
the `acl` / `single_user` attributes set by make_handler.
Writes need a token + the owner role ("manage"). Delete moves the
org to the server trash dir (see org.delete_organization).
"""
from __future__ import annotations

from ..core.atomic import atomic_write
from ..core.paths import data_root, is_valid_organization_id, journal_file
from ..org import (archive_organization, create_organization,
                   delete_organization, get_organization,
                   list_organizations, organization_exists,
                   rename_organization, restore_organization,
                   save_metadata)

__all__ = ["OrgRoutesMixin"]


class OrgRoutesMixin:
    acl = None  # set by make_handler
    single_user = False  # set by make_handler

    # -- helpers ------------------------------------------------------
    def _org_list_for(self, user: str,
                      include_archived: bool) -> list[dict]:
        """Orgs the user may access, with metadata + role."""
        if self.single_user and user == "local":
            rows = list_organizations(include_archived=include_archived)
            return [{"organization": m["id"], "role": "owner",
                     "name": m.get("name"), "archived": m["archived"]}
                    for m in rows]
        grants = self.acl.grants.get(user, {})
        out = []
        for org_id in sorted(grants):
            if not organization_exists(org_id):
                # Grant exists but no data dir yet: list it with
                # synthesized metadata (reads of it still 404).
                out.append({"organization": org_id,
                            "role": grants[org_id], "name": org_id,
                            "archived": False})
                continue
            try:
                meta = get_organization(org_id)
            except FileNotFoundError:
                continue
            if meta["archived"] and not include_archived:
                continue
            out.append({"organization": org_id, "role": grants[org_id],
                        "name": meta.get("name"),
                        "archived": meta["archived"]})
        return out

    def _persist_acl(self) -> None:
        """Write ACL grants back to users.yaml when it exists."""
        users_file = data_root() / "config" / "users.yaml"
        if not users_file.is_file():
            return
        try:
            import yaml
            from ..core.atomic import atomic_write
            atomic_write(users_file,
                         yaml.safe_dump(self.acl.to_mapping(),
                                        sort_keys=False))
        except OSError:
            pass

    # -- GET ----------------------------------------------------------
    def handle_org_list(self, user: str, qs: dict) -> None:
        include_archived = qs.get("all", ["0"])[0] == "1"
        self._json(200, {"user": user, "organizations":
                         self._org_list_for(user, include_archived)})

    def handle_org_list_legacy(self, user: str, qs: dict) -> None:
        """Deprecated GET /api/households: pre-rename response shape."""
        rows = self._org_list_for(user, qs.get("all", ["0"])[0] == "1")
        self._json(200, {"user": user, "households": [
            {"household": r["organization"], "role": r["role"]}
            for r in rows]})

    def handle_org_get(self, user: str, org_id: str) -> None:
        try:
            self._require(user, org_id, "read")
        except PermissionError as exc:
            self._json(403, {"error": str(exc)})
            return
        try:
            meta = get_organization(org_id)
        except FileNotFoundError as exc:
            self._json(404, {"error": str(exc)})
            return
        meta["organization"] = meta.pop("id")
        self._json(200, meta)

    # -- POST ---------------------------------------------------------
    def handle_org_create(self, user: str) -> None:
        if not self._check_token():
            return
        if not self._can_create(user):
            self._json(403, {"error":
                             f"user {user!r} may not create "
                             "organizations (owner role required)"})
            return
        data, err = self._read_json()
        if err:
            self._json(400, {"error": err})
            return
        org_id = data.get("id")
        org_id = org_id.strip() if isinstance(org_id, str) else ""
        name = data.get("name")
        if not org_id:
            self._json(400, {"error": "JSON body needs an 'id'"})
            return
        if not is_valid_organization_id(org_id):
            self._json(400, {"error": "invalid organization id: "
                             "lowercase letters, digits, '-' and '_' "
                             "only, starting with a letter or digit"})
            return
        if name is not None and (not isinstance(name, str)
                                 or not name.strip()):
            self._json(400, {"error": "name must be non-empty text"})
            return
        try:
            meta = create_organization(
                None, org_id, name=name.strip() if name else None,
                description=data.get("description") or data.get("notes"))
        except FileExistsError:
            self._json(409, {"error": f"organization {org_id!r} "
                             "already exists"})
            return
        except ValueError as exc:
            self._json(400, {"error": str(exc)})
            return
        # Seed an empty journal so the new org opens cleanly in
        # every view (same empty-journal text as `init --empty`).
        jpath = journal_file(org_id)
        if not jpath.is_file():
            from ..initcmd import EMPTY_JOURNAL
            atomic_write(jpath, EMPTY_JOURNAL)
        self.acl.grant(user, org_id, "owner")
        self._persist_acl()
        meta["organization"] = meta.pop("id")
        self._json(201, meta)

    def handle_org_action(self, user: str, org_id: str,
                          action: str) -> None:
        if not self._check_token():
            return
        try:
            self._require(user, org_id, "manage")
        except PermissionError as exc:
            self._json(403, {"error": str(exc)})
            return
        try:
            meta = (archive_organization(None, org_id)
                    if action == "archive"
                    else restore_organization(None, org_id))
        except (ValueError, FileNotFoundError) as exc:
            self._json(400, {"error": str(exc)})
            return
        meta["organization"] = meta.pop("id")
        self._json(200, meta)

    # -- PATCH / DELETE ------------------------------------------------
    def handle_org_patch(self, user: str, org_id: str) -> None:
        if not self._check_token():
            return
        try:
            self._require(user, org_id, "manage")
        except PermissionError as exc:
            self._json(403, {"error": str(exc)})
            return
        data, err = self._read_json()
        if err:
            self._json(400, {"error": err})
            return
        try:
            meta = get_organization(org_id)
        except FileNotFoundError as exc:
            self._json(404, {"error": str(exc)})
            return
        name = data.get("name")
        if name is not None and (not isinstance(name, str)
                                 or not name.strip()):
            self._json(400, {"error": "name must be non-empty text"})
            return
        # Rename: new_id (or id) different from the path id moves
        # the directory + metadata id + ACL grants + config
        # default via org.rename_organization. Collision with an
        # existing or archived org is a 409, nothing moved.
        new_id = data.get("new_id", data.get("id"))
        if new_id is not None and not isinstance(new_id, str):
            self._json(400, {"error": "new_id must be text"})
            return
        new_id = (new_id or "").strip() or org_id
        if new_id != org_id:
            if not is_valid_organization_id(new_id):
                self._json(400, {"error": "invalid organization id: "
                                 "lowercase letters, digits, '-' and "
                                 "'_' only, starting with a letter "
                                 "or digit"})
                return
            try:
                rename_organization(None, org_id, new_id)
            except FileExistsError:
                self._json(409, {"error": f"organization {new_id!r} "
                                 "already exists"})
                return
            except (ValueError, FileNotFoundError, OSError) as exc:
                self._json(400, {"error": f"rename failed: {exc}"})
                return
            self.acl.rename_organization(org_id, new_id)
            self._persist_acl()
            if self.default_org == org_id:
                type(self).default_org = new_id
            org_id = new_id
            meta = get_organization(org_id)
        if name is not None:
            meta["name"] = name.strip()
        notes = data.get("notes", data.get("description"))
        if notes is not None:
            meta["notes"] = notes
        save_metadata(org_id, meta)
        meta = get_organization(org_id)
        meta["organization"] = meta.pop("id")
        self._json(200, meta)

    def handle_org_delete(self, user: str, org_id: str) -> None:
        if not self._check_token():
            return
        try:
            self._require(user, org_id, "manage")
        except PermissionError as exc:
            self._json(403, {"error": str(exc)})
            return
        # Refuse deleting the last organization on disk (archived
        # included): the UI always needs somewhere to land.
        remaining = [m for m in list_organizations(
            include_archived=True) if m["id"] != org_id]
        if not remaining:
            self._json(409, {"error": "cannot delete the last "
                             "organization; add another organization "
                             "first"})
            return
        try:
            result = delete_organization(None, org_id)
        except FileNotFoundError as exc:
            self._json(404, {"error": str(exc)})
            return
        self.acl.remove_organization(org_id)
        self._persist_acl()
        active = [m["id"] for m in remaining if not m["archived"]]
        result["switch_to"] = active[0] if active else remaining[0]["id"]
        if self.default_org == org_id:
            type(self).default_org = result["switch_to"]
        self._json(200, result)
