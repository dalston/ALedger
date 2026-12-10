"""web.org_routes — /api/organizations* handlers (mixin).

Used by web.handlers.Handler. Methods use the handler's _json,
_require, _can_create, _check_token and _read_json helpers, plus
the `acl` / `single_user` attributes set by make_handler.
Writes need a token + the owner role ("manage"). Delete moves the
org to the server trash dir (see org.delete_organization).
"""
from __future__ import annotations

from ..core.paths import data_root
from ..org import (archive_organization, create_organization,
                   delete_organization, get_organization,
                   list_organizations, organization_exists,
                   restore_organization, save_metadata)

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
        org_id = (data.get("id") or "").strip()
        if not org_id:
            self._json(400, {"error": "JSON body needs an 'id'"})
            return
        try:
            meta = create_organization(
                None, org_id, name=data.get("name"),
                description=data.get("description") or data.get("notes"))
        except (ValueError, FileExistsError) as exc:
            self._json(400, {"error": str(exc)})
            return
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
        if data.get("name") is not None:
            meta["name"] = data["name"]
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
        try:
            result = delete_organization(None, org_id)
        except FileNotFoundError as exc:
            self._json(404, {"error": str(exc)})
            return
        self.acl.remove_organization(org_id)
        self._persist_acl()
        self._json(200, result)
