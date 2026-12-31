"""web.parity_routes — parity pages + agent/workflow/report APIs.

Pages: GET / /budget /burndown /transactions /calendar
  /workflows (shell in web.shell, bodies in web.views).
APIs: POST /api/agent (read ACL, aggregate context only,
  proposals never applied), POST /api/workflows/run (write ACL, existing
  allowlisted workflow by name only — steps never come from
  the web), GET /api/report?format=csv (read ACL, download;
  account/search/uncategorized filters compose),
  GET /api/panel/transactions (read ACL: right-panel scope
  list, web.panel_routes), POST /api/transactions/categorize
  (write ACL: inline manual
  account assignment for one transaction's counter-account;
  legacy route name)
  via tui.queue.apply_classification — backup + atomic write
  + re-parse; learn_rule saves a learned rule ONLY when the
  body explicitly sends true; expected_account guards against
  a stale journal index -> 409).
Security: token/cookie + ACL enforced by caller/helpers here;
  viewer cannot mutate; no financial data in logs/errors.
"""
from __future__ import annotations

from .handler_base import can_write

from datetime import date
from urllib.parse import parse_qs

from ..core.paths import journal_file
from ..journal import parse_file
from .parity_data import build_page_data
from .views import VIEWS, render_view

__all__ = ["handle_page", "handle_parity_api", "PAGE_PATHS"]

PAGE_PATHS = {"/": "dashboards", "/index.html": "dashboards",
              "/budget": "budget", "/burndown": "burndown",
              "/transactions": "transactions", "/assign": "assign",
              "/calendar": "calendar", "/workflows": "workflows",
              "/rules": "rules", "/import": "import"}

def handle_page(handler, parsed, user: str,
                organization: str) -> bool:
    """Render a parity page. Caller already did auth + read ACL."""
    view = PAGE_PATHS.get(parsed.path)
    if view is None:
        return False
    raw = parse_qs(parsed.query)
    qs = {k: v[0] for k, v in raw.items()}
    # account= repeats for the multi-select account filter.
    qs["account"] = raw.get("account", [])
    data = build_page_data(organization, qs)
    if view == "assign":
        from .assign_routes import fill_assign_data
        fill_assign_data(data, organization, qs)
    # Organization picker rows: orgs this user may access, with
    # roles, so owner-only CRUD icons render only for owners.
    data["org_rows"] = handler._org_list_for(user, False)
    data["org_can_create"] = handler._can_create(user)
    html = render_view(data, view,
                       can_write(handler, user, organization))
    from .degraded import banner_html, ignore_errors
    if ignore_errors(handler.headers):
        html = html.replace('<div id="app">',
                            '<div id="app">' + banner_html(), 1)
    handler._send(200, html.encode(), "text/html; charset=utf-8",
                  {"X-Content-Type-Options": "nosniff",
                   "Cache-Control": "no-store"})
    return True

_AGENT_FIELDS = {"question", "history", "organization",
                 "household", "ai_operation_id"}
_AGENT_STATUS = {"bad-input": 400, "ollama-unreachable": 503,
                 "ollama-model-missing": 503,
                 "ollama-disabled": 503, "ai-cancelled": 409, "ollama-error": 502}

def _agent(handler, user, organization, data) -> None:
    """AI chat (read ACL). Proposals returned, never applied."""
    try:
        handler._require(user, organization, "read")
    except PermissionError as exc:
        handler._json(403, {"error": str(exc), "code": "forbidden",
                            "applied": False})
        return
    from ..services.ai_chat import ChatError, chat
    if set(data) - _AGENT_FIELDS:
        handler._json(400, {"error": "bad-input", "code": "bad-input",
                            "message": "unknown field(s); send "
                            "{question, history?}",
                            "applied": False})
        return
    path = journal_file(organization)
    txns = parse_file(path) if path.is_file() else []
    from .ai_operations import finish, register
    op_id = data.get("ai_operation_id")
    event = register(op_id, organization, user)
    try:
        result = chat(data.get("question"),
                      history=data.get("history"), txns=txns,
                      org=organization,
                      cancelled=event.is_set if event else None)
    except ChatError as exc:
        finish(op_id)
        handler._json(_AGENT_STATUS.get(exc.code, 502),
                      {"error": exc.code, "code": exc.code,
                       "message": exc.message, "hint": exc.hint,
                       "applied": False})
        return
    except Exception as exc:  # never leak journal/body content
        finish(op_id)
        handler._error_response(exc)
        return
    finish(op_id)
    handler._json(200, {"organization": organization,
                        "answer": result["answer"],
                        "proposals": result["proposals"],
                        "ai_used": result.get("ai_used"),
                        "ai_events": result.get("ai_events") or [],
                        "applied": False})

def _workflow_run(handler, user, organization, data) -> None:
    name = data.get("name")
    if not isinstance(name, str) or not name.strip():
        handler._json(400, {"error": "name is required"})
        return
    try:
        handler._require(user, organization, "write")
    except PermissionError as exc:
        handler._json(403, {"error": str(exc)})
        return
    from ..core.errors import AledgerError
    from ..ops.workflow import run_workflow
    try:
        result = run_workflow(name.strip())
    except AledgerError as exc:
        handler._json(400, {"error": f"{exc.code}: {exc.message}"})
        return
    handler._json(200, {
        "organization": organization, "name": result["name"],
        "status": "ok" if result["exit_code"] == 0 else "failed",
        "exit_code": result["exit_code"],
        "steps_run": len(result["results"])})

def _report(handler, parsed, user, organization) -> None:
    try:
        handler._require(user, organization, "read")
    except PermissionError as exc:
        handler._json(403, {"error": str(exc)})
        return
    from ..reports import build_report
    from ..reports.render import render_report
    from ..services.filtering import (parse_account_filters,
        parse_uncategorized, search_matches, txn_is_uncategorized,
        txn_matches)
    path = journal_file(organization)
    txns = parse_file(path) if path.is_file() else []
    raw = parse_qs(parsed.query)
    filters = parse_account_filters(raw.get("account", []))
    search = (raw.get("search", [""])[0] or "").strip()
    uncat = parse_uncategorized(raw.get("uncategorized", [""])[0])
    if filters or search or uncat:
        txns = [t for t in txns if txn_matches(t, filters)
                and search_matches(t, search)
                and (not uncat or txn_is_uncategorized(t))]
    anchor = max((t.date for t in txns), default=date.today())
    report = build_report(txns, date(anchor.year, 1, 1), anchor,
                          f"{anchor.year}")
    body = render_report(report, "csv").encode()
    handler._send(200, body, "text/csv; charset=utf-8", {
        "Content-Disposition":
            'attachment; filename="aledger-report.csv"',
        "X-Content-Type-Options": "nosniff"})


_CAT_FIELDS = {"organization", "household", "index", "account",
               "learn_rule", "expected_account"}
_CAT_STATUS = {"bad-input": 400, "not-found": 404,
               "no-journal": 404, "archived": 409,
               "conflict": 409}
_CAT_MESSAGES = {
    "bad-input": "invalid account assignment (pick a valid "
                 "account for a single-counter transaction)",
    "not-found": "transaction not found",
    "no-journal": "no journal for this organization",
    "archived": "organization is archived; restore it first",
    "conflict": "transaction changed since the page loaded; "
                "reload and retry"}

def _categorize(handler, user, organization, data) -> None:
    """Inline manual account assignment. Caller did token check;
    write ACL here (viewer 403, can still toggle the filter)."""
    from ..core.errors import AledgerError
    from ..services.filtering import is_uncategorized_account
    unknown = set(data) - _CAT_FIELDS
    index, account = data.get("index"), data.get("account")
    learn = data.get("learn_rule", False)
    expected = data.get("expected_account")
    bad = (unknown or isinstance(index, bool)
           or not isinstance(index, int) or index < 1
           or not isinstance(account, str)
           or not account.strip()
           or not isinstance(learn, bool)
           or (expected is not None
               and not isinstance(expected, str))
           or is_uncategorized_account(account.strip()))
    if bad:
        handler._json(400, {"error": _CAT_MESSAGES["bad-input"],
                            "code": "bad-input"})
        return
    try:
        handler._require(user, organization, "write")
    except PermissionError as exc:
        handler._json(403, {"error": str(exc)})
        return
    try:
        from ..org import is_archived
        from ..services.journal_store import counter_account, load_journal
        from ..services.classify import apply_classification
        if is_archived(organization):
            raise AledgerError("archived", "archived")
        _path, _text, txns = load_journal(organization)
        if index > len(txns):
            raise AledgerError("not-found", "no such transaction")
        old = counter_account(txns[index - 1])
        if old is None:
            raise AledgerError("bad-input", "split transaction")
        if expected is not None and expected != old:
            handler._json(409, {"error": _CAT_MESSAGES["conflict"],
                                "code": "conflict"})
            return
        result = apply_classification(
            organization, index - 1, account.strip(), learn=learn)
    except AledgerError as exc:
        handler._json(_CAT_STATUS.get(exc.code, 500),
                      {"error": exc.code, "code": exc.code,
                       "message": _CAT_MESSAGES.get(
                           exc.code,
                           "request could not be completed"),
                       "hint": "check docker logs aledger"})
        return
    except Exception as exc:  # never leak journal/body content
        handler._error_response(exc)
        return
    handler._json(200, {
        "organization": organization, "index": index,
        "account": account.strip(), "changed": old != account.strip(),
        "rule_saved": bool(result.get("rule_saved"))})

def handle_parity_api(handler, parsed, org_from) -> bool:
    """True when this module owned the request."""
    if parsed.path == "/api/transactions/chart" \
            and handler.command == "GET":
        auth = handler._auth()
        if auth is None:
            handler._json(401, {"error":
                                "unauthorized: Bearer token required"})
            return True
        from .txn_chart_routes import txn_chart
        txn_chart(handler, parsed, auth[0], auth[1])
        return True
    if parsed.path == "/api/panel/transactions" \
            and handler.command == "GET":
        auth = handler._auth()
        if auth is None:
            handler._json(401, {"error":
                                "unauthorized: Bearer token required"})
            return True
        from .panel_routes import panel_transactions
        panel_transactions(handler, parsed, auth[0], auth[1])
        return True
    if parsed.path == "/api/report" and handler.command == "GET":
        auth = handler._auth()
        if auth is None:
            handler._json(401, {"error":
                                "unauthorized: Bearer token required"})
            return True
        _report(handler, parsed, auth[0], auth[1])
        return True
    if parsed.path not in ("/api/agent", "/api/workflows/run",
                           "/api/transactions/categorize"):
        return False
    if handler.command != "POST":
        handler._json(405, {"error": "method not allowed"})
        return True
    if not handler._check_token():
        return True
    data, error = handler._read_json()
    if error:
        handler._json(400, {"error": error})
        return True
    qs = parse_qs(parsed.query)
    organization = org_from(qs, handler.headers, data)
    user = handler.headers.get("X-User", "local")
    if parsed.path == "/api/agent":
        _agent(handler, user, organization, data)
    elif parsed.path == "/api/transactions/categorize":
        _categorize(handler, user, organization, data)
    else:
        _workflow_run(handler, user, organization, data)
    return True
