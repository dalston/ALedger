"""web.parity_routes — parity pages + agent/workflow/report APIs.

Pages: GET / /budget /burndown /transactions /calendar
  /workflows (shell in web.shell, bodies in web.views).
APIs: POST /api/agent (read ACL, aggregate context, local
  Ollama), POST /api/workflows/run (write ACL, existing
  allowlisted workflow by name only — steps never come from
  the web), GET /api/report?format=csv (read ACL, download).
Security: token/cookie + ACL enforced by caller/helpers here;
  viewer cannot mutate; no financial data in logs/errors.
"""
from __future__ import annotations

from datetime import date
from urllib.parse import parse_qs

from ..core.paths import journal_file
from ..journal import parse_file
from .parity_data import build_page_data
from .views import VIEWS, render_view

__all__ = ["handle_page", "handle_parity_api", "PAGE_PATHS"]

PAGE_PATHS = {"/": "dashboards", "/index.html": "dashboards",
              "/budget": "budget", "/burndown": "burndown",
              "/transactions": "transactions",
              "/calendar": "calendar", "/workflows": "workflows",
              "/rules": "rules", "/import": "import"}


def _can_write(handler, user: str, organization: str) -> bool:
    try:
        handler._require(user, organization, "write")
        return True
    except PermissionError:
        return False


def handle_page(handler, parsed, user: str,
                organization: str) -> bool:
    """Render a parity page. Caller already did auth + read ACL."""
    view = PAGE_PATHS.get(parsed.path)
    if view is None:
        return False
    raw = parse_qs(parsed.query)
    qs = {k: v[0] for k, v in raw.items()}
    # account= repeats for the multi-select category filter.
    qs["account"] = raw.get("account", [])
    data = build_page_data(organization, qs)
    html = render_view(data, view,
                       _can_write(handler, user, organization))
    handler._send(200, html.encode(), "text/html; charset=utf-8",
                  {"X-Content-Type-Options": "nosniff",
                   "Cache-Control": "no-store"})
    return True


def _agent(handler, user, organization, data) -> None:
    question = data.get("question")
    if not isinstance(question, str) or not question.strip() \
            or len(question) > 2000:
        handler._json(400, {"error": "question is required"})
        return
    try:
        handler._require(user, organization, "read")
    except PermissionError as exc:
        handler._json(403, {"error": str(exc)})
        return
    from ..ai import OllamaError
    from ..ai_surface.chat import ask, build_context, make_client
    path = journal_file(organization)
    txns = parse_file(path) if path.is_file() else []
    try:
        answer = ask(question.strip(), make_client(),
                     build_context(txns))
    except OllamaError:
        handler._json(503, {"error": "ollama: not reachable or "
                            "model missing (hint: `ollama serve`, "
                            "`ollama pull qwen3:8b`)"})
        return
    except Exception:
        handler._json(503, {"error": "ollama: AI unavailable"})
        return
    handler._json(200, {"organization": organization,
                        "answer": answer})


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
    from .account_filter import (parse_account_filters,
                                 search_matches, txn_matches)
    path = journal_file(organization)
    txns = parse_file(path) if path.is_file() else []
    raw = parse_qs(parsed.query)
    filters = parse_account_filters(raw.get("account", []))
    search = (raw.get("search", [""])[0] or "").strip().lower()
    if filters or search:
        txns = [t for t in txns if txn_matches(t, filters)
                and search_matches(t, search)]
    anchor = max((t.date for t in txns), default=date.today())
    report = build_report(txns, date(anchor.year, 1, 1), anchor,
                          f"{anchor.year}")
    body = render_report(report, "csv").encode()
    handler._send(200, body, "text/csv; charset=utf-8", {
        "Content-Disposition":
            'attachment; filename="aledger-report.csv"',
        "X-Content-Type-Options": "nosniff"})


def handle_parity_api(handler, parsed, org_from) -> bool:
    """True when this module owned the request."""
    if parsed.path == "/api/report" and handler.command == "GET":
        auth = handler._auth()
        if auth is None:
            handler._json(401, {"error":
                                "unauthorized: Bearer token required"})
            return True
        _report(handler, parsed, auth[0], auth[1])
        return True
    if parsed.path not in ("/api/agent", "/api/workflows/run"):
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
    else:
        _workflow_run(handler, user, organization, data)
    return True
