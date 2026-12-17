"""web.dashboard — compatibility wrapper over the parity pages.

The dashboard is now the original-POC-parity Dashboards page
(web.shell + web.views, static assets in web/static/). This
module keeps the frozen render_dashboard(...) signature for
existing callers/tests and SHARED_CSS/login_css names.
"""
from __future__ import annotations

from pathlib import Path

from .views import render_view

__all__ = ["SHARED_CSS", "login_css", "render_dashboard"]

_STATIC = Path(__file__).parent / "static"


def _static_css() -> str:
    return "\n".join(
        (_STATIC / name).read_text(encoding="utf-8")
        for name in ("themes.css", "layout.css", "components.css",
                     "responsive.css"))


SHARED_CSS = _static_css()


def login_css() -> str:
    """Shared stylesheet text (login now links the static files)."""
    return SHARED_CSS


def render_dashboard(org: str, balances: dict[str, dict[str, str]],
                     summary: dict[str, str], monthly: list[dict],
                     budget: list[dict], transactions: list[dict],
                     journal_ok: bool, organizations: list[str]) -> str:
    """Render the Dashboards page for one organization.

    Signature frozen (tests). balances: {account: {commodity:
    "123.45"}}; summary/monthly/budget/transactions as before.
    """
    account_rows = []
    for account in sorted(balances):
        parts = account.split(":")
        for depth in range(len(parts)):
            name = ":".join(parts[:depth + 1])
            if any(r["name"] == name for r in account_rows):
                continue
            account_rows.append({
                "name": name, "depth": depth, "label": parts[depth],
                "balances": " · ".join(
                    f"{v} {c}" for c, v in
                    sorted(balances.get(name, {}).items())),
                "amounts": ",".join(
                    f"{v}:{c}" for c, v in
                    sorted(balances.get(name, {}).items())),
                "has_children": depth < len(parts) - 1, "count": 0})
    txns = []
    for t in transactions:
        postings = [{"account": p.get("account", ""),
                     "amount": p.get("amount"),
                     "commodity": p.get("commodity"),
                     "display": (f"{p.get('amount')} "
                                 f"{p.get('commodity') or ''}").strip()
                     if p.get("amount") is not None else ""}
                    for p in t.get("postings", [])]
        counter = next((p for p in postings
                        if not p["account"].startswith(
                            ("assets:", "liabilities:"))), None)
        txns.append({**t, "postings": postings,
                     "tags": t.get("tags", []),
                     "account": counter["account"] if counter else "",
                     "amount": counter["display"] if counter else ""})
    data = {
        "organization": organizations[0] if organizations else org,
        "org_display": org, "organizations": organizations,
        "balances": balances, "summary": summary,
        "monthly": monthly, "journal_ok": journal_ok,
        "txn_count": len(transactions), "period": "month",
        "offset": 0, "begin": "", "end": "",
        "period_label": "All Time", "account_rows": account_rows,
        "accounts": sorted(balances), "account_filter": "",
        "search": "", "search_error": "", "sort": "date", "page": 1, "pages": 1,
        "txn_total": len(txns), "page_transactions": txns,
        "all_transactions": txns, "month": "",
        "calendar": {"month": "2026-01", "days": [], "totals": {}},
        "budget_lines": [{"account": b.get("account", ""),
                          "period": "monthly",
                          "budgeted": b.get("budgeted", ""),
                          "actual": b.get("actual", ""),
                          "diff": "", "pct": b.get("pct", 0.0)}
                         for b in budget],
        "burndown": [], "workflows": [],
        "top_accounts": [], "top_payees": [], "stats": [],
    }
    return render_view(data, "dashboards", can_write=True)
