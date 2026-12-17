"""web.edit_routes — dashboard edit API (split like entry_routes).

Routes (all token/cookie gated; mutations need ACL "write" =
owner/editor, viewer gets 403; archived orgs get 409 on mutation):
  POST /api/recategorize       batch recategorize (dry-run default)
  POST /api/accounts/rename    rename an account everywhere
  POST /api/categories/rename  legacy alias of the above
  GET  /api/calendar?month=YYYY-MM   per-day totals + transactions

Recategorize body: {"dry_run": bool (default true), "confirm": bool,
"all": bool}. Applying requires BOTH "dry_run": false and
"confirm": true — a bare dry_run:false is a 400, never a write.
A dry-run preview is read-only, so a viewer may preview but not
apply. Logic is services.recategorize's (plan_changes + its apply /
correction-history helpers): rules -> learned -> keyword, keyword
only fills expenses:uncategorized, split transactions untouched,
backup -> atomic write -> re-parse. Responses carry counts, dates
and account names only — never descriptions or amounts.

Rename body: {"old": "...", "new": "..."} via services.accounts
.rename_account (journal postings + rules files, prefix-aware, so
renaming expenses:food also moves expenses:food:grocery). The
backup path is not returned (no filesystem paths in responses).

Calendar: month defaults to the current month. Per-day totals are
expense postings only (expenses:*), per commodity, never summed
across commodities — same semantics as tui.calendar.day_totals.
Every day of the month is present (count 0 when empty) so the
dashboard grid renders without date math. Transactions carry their
1-based journal index (the /api/entry address) and tags.

Organization: JSON body "organization", else ?organization= /
X-Organization (deprecated household spellings via org_from).
Unknown body fields are rejected. Errors carry a code + generic
message, never descriptions/amounts/accounts from the journal.
Integration (handlers.py): handle_edit(self, parsed, _org_from)
before the entry/import fallback, in GET/POST/PATCH/DELETE.
"""
from __future__ import annotations

import calendar as _cal
import re
from collections import Counter
from datetime import date, datetime, timezone
from decimal import Decimal
from urllib.parse import parse_qs

from ..categorize import Categoriser
from ..core.atomic import atomic_write
from ..core.errors import AledgerError
from ..core.logging import redact
from ..core.paths import journal_file, organization_root
from ..entry.journal_text import comment_tags
from ..journal import parse_file
from ..org import require_writable
from ..services.accounts import rename_account
from ..services.recategorize import (append_history as _append_history,
                                     apply_changes as _apply,
                                     history_record as _history_record,
                                     plan_changes)
from ..rules import learn_mappings
from ..services.journal_store import (backup_journal, load_journal,
                                     load_rules, validate_account)

__all__ = ["handle_edit"]

_ROUTES = {"/api/recategorize": ("recategorize", "POST"),
           "/api/accounts/rename": ("rename", "POST"),
           "/api/categories/rename": ("rename", "POST"),
           "/api/calendar": ("calendar", "GET")}
_STATUS = {"bad-input": 400, "bad-date": 400, "usage": 400,
           "not-found": 404, "no-journal": 404, "archived": 409}
_FIELDS = {
    "recategorize": {"organization", "household", "dry_run",
                     "confirm", "all"},
    "rename": {"organization", "household", "old", "new"},
}
# Generic messages per code: underlying messages can carry account
# names / paths; the client only needs the code + what to fix.
_MESSAGES = {
    "bad-input": "invalid input",
    "bad-date": "invalid month (use YYYY-MM)",
    "usage": "invalid request",
    "not-found": "not found",
    "no-journal": "no journal for this organization",
    "archived": "organization is archived; restore it first",
}
_MONTH_RE = re.compile(r"^(\d{4})-(\d{2})$")

def _fail(handler, code: str) -> None:
    handler._json(_STATUS.get(code, 500),
                  {"error": code, "code": code,
                   "message": _MESSAGES.get(
                       code, "request could not be completed"),
                   "hint": "check docker logs aledger"})

def _validate(action: str, data: dict) -> str | None:
    """Error message or None. Type/shape checks only."""
    unknown = set(data) - _FIELDS[action]
    if unknown:
        return f"unknown field(s): {', '.join(sorted(unknown))}"
    if action == "recategorize":
        for field in ("dry_run", "confirm", "all"):
            if field in data and not isinstance(data[field], bool):
                return f"{field} must be a boolean"
        if data.get("dry_run") is False \
                and data.get("confirm") is not True:
            return ("applying requires explicit confirm: send "
                    '{"dry_run": false, "confirm": true}')
    if action == "rename":
        for field in ("old", "new"):
            if not isinstance(data.get(field), str) \
                    or not data[field].strip():
                return f"{field} is required (string)"
        if data["old"].strip() == data["new"].strip():
            return "old and new must differ"
    return None

def _recategorize(organization: str, data: dict) -> dict:
    """Preview or apply batch recategorization. Caller has already
    done token + ACL (read for preview, write for apply)."""
    dry_run = data.get("dry_run", True)
    path, text, txns = load_journal(organization)
    rules = load_rules(organization)
    learned = {k: v for k, (v, _n) in
               learn_mappings(txns, rules).items()}
    changes = plan_changes(txns, Categoriser(rules, learned),
                           learned, all_=bool(data.get("all")))
    result = {
        "organization": organization, "dry_run": dry_run,
        "applied": False, "all": bool(data.get("all")),
        "scanned": len(txns), "changed": len(changes),
        "by_source": dict(sorted(Counter(
            c["source"] for c in changes).items())),
        # 1-based index, matching /api/entry addressing. No
        # description, no amount (recategorize_cmd invariant).
        "changes": [{"index": c["index"] + 1, "date": c["date"],
                     "old_account": c["old_account"],
                     "new_account": c["new_account"],
                     "source": c["source"],
                     "confidence": c["confidence"]}
                    for c in changes],
    }
    if dry_run or not changes:
        return result
    try:
        require_writable(organization)
    except ValueError as exc:
        raise AledgerError("archived", str(exc)) from exc
    new_text = _apply(text, txns, changes)
    backup = backup_journal(path)
    atomic_write(path, new_text)
    try:
        parse_file(path)  # re-parse: balance check
    except Exception as exc:
        atomic_write(path, backup.read_text(encoding="utf-8"))
        raise AledgerError(
            "bad-journal",
            "rewrite failed balance check; backup restored") from exc
    history = organization_root(organization) / "config" \
        / "corrections.jsonl"
    ts = datetime.now(timezone.utc).isoformat(timespec="seconds")
    try:
        _append_history(history,
                        [_history_record(c, ts) for c in changes])
    except OSError:
        # Journal is correct and backed up; history is advisory.
        result["corrections_warning"] = \
            "could not append correction history"
    result["applied"] = True
    return result

def _rename(organization: str, data: dict) -> dict:
    old, new = data["old"].strip(), data["new"].strip()
    validate_account(old)
    validate_account(new)
    if new.startswith(old + ":"):
        raise AledgerError(
            "bad-input", "new account may not be inside the old one")
    try:
        require_writable(organization)
    except ValueError as exc:
        raise AledgerError("archived", str(exc)) from exc
    result = rename_account(organization, old, new)
    return {"organization": organization, "old": old, "new": new,
            "postings": result["postings"],
            "rules_changed": result["rules_changed"],
            "changed": True}

def _parse_month(text: str | None) -> tuple[int, int]:
    if not text:
        today = date.today()
        return today.year, today.month
    m = _MONTH_RE.match(text.strip())
    if not m or not 1 <= int(m.group(2)) <= 12 \
            or int(m.group(1)) < 1:
        raise AledgerError("bad-date", "bad month")
    return int(m.group(1)), int(m.group(2))

def _calendar(organization: str, month_text: str | None) -> dict:
    year, month = _parse_month(month_text)
    path = journal_file(organization)
    txns = parse_file(path) if path.is_file() else []
    days: dict[str, dict] = {}
    for day in range(1, _cal.monthrange(year, month)[1] + 1):
        iso = date(year, month, day).isoformat()
        days[iso] = {"date": iso, "count": 0, "totals": {},
                     "transactions": []}
    month_totals: dict[str, Decimal] = {}
    for i, txn in enumerate(txns):
        if txn.date.year != year or txn.date.month != month:
            continue
        entry = days[txn.date.isoformat()]
        entry["count"] += 1
        entry["transactions"].append({
            "index": i + 1, "date": txn.date.isoformat(),
            "description": txn.description,
            "tags": comment_tags(txn.comment),
            "postings": [{"account": p.account,
                          "amount": str(p.money.amount)
                          if p.money else None,
                          "commodity": p.money.commodity
                          if p.money else None}
                         for p in txn.postings]})
        for p in txn.postings:
            eff = p.effective()
            if eff is None or not p.account.startswith("expenses:"):
                continue
            totals = entry["totals"]
            totals[eff.commodity] = totals.get(
                eff.commodity, Decimal(0)) + eff.amount
            month_totals[eff.commodity] = month_totals.get(
                eff.commodity, Decimal(0)) + eff.amount
    for entry in days.values():
        entry["totals"] = {k: str(v) for k, v in
                           sorted(entry["totals"].items())}
    return {"organization": organization,
            "month": f"{year:04d}-{month:02d}",
            "days": [days[k] for k in sorted(days)],
            "totals": {k: str(v) for k, v in
                       sorted(month_totals.items())},
            "transaction_count": sum(d["count"]
                                     for d in days.values())}

def handle_edit(handler, parsed, org_from) -> bool:
    """Handle one edit-API request. True when the path matched
    (response sent), False to fall through to other routes.
    `handler` needs _check_token/_require/_read_json/_json/headers/
    command — the web.handlers.Handler surface."""
    route = _ROUTES.get(parsed.path)
    if route is None:
        return False
    action, method = route
    if getattr(handler, "command", "") != method:
        handler._json(405, {"error": "method not allowed"})
        return True
    if not handler._check_token():
        return True
    qs = parse_qs(parsed.query)
    data: dict = {}
    if method == "POST":
        data, err = handler._read_json()
        if err:
            handler._json(400, {"error": err})
            return True
        err = _validate(action, data)
        if err:
            handler._json(400, {"error": err})
            return True
    organization = org_from(qs, handler.headers, data)
    user = handler.headers.get("X-User", "local")
    # Preview (dry-run) and calendar are reads; applying a
    # recategorization and renaming are writes (viewer -> 403).
    mutating = action == "rename" or (
        action == "recategorize" and data.get("dry_run") is False)
    try:
        handler._require(user, organization,
                         "write" if mutating else "read")
    except PermissionError as exc:
        handler._json(403, {"error": redact(str(exc))})
        return True
    try:
        if action == "recategorize":
            payload = _recategorize(organization, data)
        elif action == "rename":
            payload = _rename(organization, data)
        else:
            payload = _calendar(
                organization, qs.get("month", [None])[0])
    except AledgerError as exc:
        _fail(handler, exc.code)
        return True
    except Exception as exc:  # never leak journal/body content
        handler._error_response(exc)
        return True
    handler._json(200, payload)
    return True
