"""web — minimal stdlib web/API server. Localhost + token by default.

Purpose: serve a dashboard + JSON API for one organization at a time.
Routes: GET / (dashboard), /api/health, /api/balance,
  /api/transactions, /api/organizations[/<id>] (GET/POST/PATCH/DELETE,
  POST .../archive|restore), POST /api/import, /api/entry*,
  POST /api/recategorize, POST /api/categories/rename,
  GET /api/calendar (dashboard edit features, web.edit_routes).
Deprecated aliases: GET /api/households, ?household= / X-Household.
Auth: Bearer token; writes need a token + the owner role. Archived
organizations are excluded from import/web writes. See
web/handlers.py and web/org_routes.py for the routes.
"""
from __future__ import annotations

from .handlers import make_handler
from .server import run_server

__all__ = ["run_server", "make_handler"]
