"""web — stdlib web/API server, original-POC-parity interface.

Pages: GET / (Dashboards), /budget, /burndown, /transactions,
  /calendar, /workflows — shell in web.shell, bodies in
  web.views, data in web.parity_data, assets in web/static/
  (served whitelist-only by web.static_routes). See
  docs/web-parity.md for the original-vs-new inventory.
API: /api/health, /api/balance, /api/transactions,
  /api/organizations[/<id>], POST /api/import, /api/entry*,
  POST /api/recategorize, POST /api/categories/rename,
  GET /api/calendar, POST /api/agent, POST /api/workflows/run,
  GET /api/report.
Auth: Bearer token or login cookie; ACL viewer=read,
  editor=write, owner=manage; --single-user bypasses for
  testing. Deprecated aliases: /api/households, ?household=.
"""
from __future__ import annotations

from .handlers import make_handler
from .server import run_server

__all__ = ["run_server", "make_handler"]
