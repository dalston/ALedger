"""web.assign_routes — rapid-assign APIs (Accounts view).

POST /api/assign     {index, account, learn_rule?}
POST /api/assign/tag {indexes, tag, mode: add|remove}
Write ACL (viewer 403), archived org 409, unknown fields 400.
Logic: services.rapid_assign (backup + atomic + re-parse, one
undo record). Responses: counts/indexes only, no descriptions
or amounts. Indexes are 1-based journal indexes.
"""
from __future__ import annotations

from urllib.parse import parse_qs

from ..core.errors import AledgerError
from ..core.logging import redact

__all__ = ["handle_assign"]

_PATHS = {"/api/assign": {"organization", "household", "index",
                          "account", "learn_rule"},
          "/api/assign/tag": {"organization", "household",
                              "indexes", "tag", "mode"}}
_STATUS = {"bad-input": 400, "bad-date": 400, "usage": 400,
           "not-found": 404, "no-journal": 404, "archived": 409}


def handle_assign(handler, parsed, org_from) -> bool:
    if parsed.path not in _PATHS:
        return False
    if getattr(handler, "command", "") != "POST":
        handler._json(405, {"error": "method not allowed"})
        return True
    if not handler._check_token():
        return True
    data, err = handler._read_json()
    if err:
        handler._json(400, {"error": err})
        return True
    if set(data) - _PATHS[parsed.path]:
        handler._json(400, {"error": "bad-input",
                            "code": "bad-input",
                            "message": "unknown field(s)"})
        return True
    qs = parse_qs(parsed.query)
    organization = org_from(qs, handler.headers, data)
    user = handler.headers.get("X-User", "local")
    try:
        handler._require(user, organization, "write")
        from ..org import is_archived
        if is_archived(organization):
            raise AledgerError("archived",
                               "organization is archived; "
                               "restore it first")
        from ..services.rapid_assign import apply_assign, apply_tag
        if parsed.path == "/api/assign":
            index, account = data.get("index"), data.get("account")
            if not isinstance(index, int) or isinstance(index, bool) \
                    or not isinstance(account, str) \
                    or not account.strip():
                raise AledgerError(
                    "bad-input", "index (int) and account required")
            result = apply_assign(
                organization, index, account.strip(),
                learn=bool(data.get("learn_rule")))
            result.pop("backup", None)
        else:
            indexes, tag = data.get("indexes"), data.get("tag")
            mode = data.get("mode", "add")
            if not isinstance(indexes, list) or not indexes \
                    or any(not isinstance(i, int)
                           or isinstance(i, bool) for i in indexes) \
                    or not isinstance(tag, str) or not tag.strip() \
                    or mode not in ("add", "remove"):
                raise AledgerError(
                    "bad-input",
                    "indexes (list), tag, mode add|remove required")
            result = apply_tag(organization, indexes,
                               tag.strip(), mode)
            result.pop("backup", None)
    except PermissionError as exc:
        handler._json(403, {"error": redact(str(exc))})
        return True
    except AledgerError as exc:
        handler._json(_STATUS.get(exc.code, 400),
                      {"error": exc.code, "code": exc.code,
                       "message": redact(exc.message)})
        return True
    except Exception as exc:
        handler._error_response(exc)
        return True
    handler._json(200, {"organization": organization, "ok": True,
                        **result})
    return True


def fill_assign_data(data, organization, qs) -> None:
    """Accounts rapid-assign queue (services.rapid_assign).
    Default uncategorized; ?filter=all|<tag> or ?tag= selects;
    ?search= unified language and period range compose."""
    from ..core.paths import journal_file
    from ..journal import parse_file
    from ..services.journal_store import load_rules
    from ..services.rapid_assign import build_queue, quick_tags
    from ..rules import learn_mappings
    path = journal_file(organization)
    txns = parse_file(path) if path.is_file() else []
    filt = (qs.get("filter") or "").strip()
    tag = (qs.get("tag") or "").strip()
    if tag:
        mode = "tag"
    elif filt == "all":
        mode = "all"
    elif filt and filt != "uncategorized":
        mode, tag = "tag", filt
    else:
        mode = "uncategorized"
    period = None
    if data.get("begin") or data.get("end"):
        from datetime import date as _date
        def _d(v):
            return _date.fromisoformat(v) if v else None
        period = (_d(data.get("begin")), _d(data.get("end")))
    rules = load_rules(organization)
    learned = {k: v for k, (v, _n) in
               learn_mappings(txns, rules).items()}
    queue = build_queue(txns, rules=rules, learned=learned,
                        mode=mode, tag=tag or None,
                        search_query=qs.get("search", ""),
                        period=period)
    filters = data.get("account_filters") or []
    if filters:
        queue = [q for q in queue if any(
            q["from_account"].startswith(f)
            or q["to_account"].startswith(f) for f in filters)]
    data["assign_queue"] = queue
    data["assign_total"] = len(queue)
    data["assign_mode"] = mode
    data["assign_tag"] = tag
    data["assign_filter"] = tag if mode == "tag" else mode
    data["quick_tags"] = quick_tags(txns)
    data["assign_tag_counts"] = data["quick_tags"]


