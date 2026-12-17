"""web.links — account/chart drill-down URL construction.

One rule everywhere: an account (or chart-element) link goes to
Transactions filtered by that account as a repeatable
``account=`` prefix AND the current time range (organization +
period/offset + explicit begin/end/month preserved). Search,
sort, page, and any previous account selection are deliberately
dropped — the link focuses account + range, so a stale search
cannot silently narrow (or empty) the drill-down. Budget and
burn-down links pass their budget month as explicit begin/end,
because those views are month-scoped even when the period bar
shows a different range; monthly-chart bars pass their month.

All output is escaped; no auth/ACL change (links are plain GETs
to the already-gated Transactions page), nothing is logged.
"""
from __future__ import annotations

import calendar as _cal
import html
from urllib.parse import urlencode

__all__ = ["transactions_href", "account_href", "account_link",
           "account_links_row", "month_range", "range_label",
           "category_href", "category_link", "category_links_row"]


def _esc(value) -> str:
    return html.escape("" if value is None else str(value),
                       quote=True)


def month_range(month: str) -> tuple[str, str] | None:
    """('YYYY-MM-01', 'YYYY-MM-last') for a YYYY-MM month."""
    try:
        year, mon = int(month[:4]), int(month[5:7])
        last = _cal.monthrange(year, mon)[1]
    except (ValueError, IndexError, TypeError):
        return None
    return (f"{year:04d}-{mon:02d}-01",
            f"{year:04d}-{mon:02d}-{last:02d}")


def range_label(data: dict, begin: str | None = None,
                end: str | None = None) -> str:
    """Human range for aria-labels/titles."""
    if begin or end:
        return f"{begin or '…'} to {end or '…'}"
    return data.get("period_label") or "current period"


def transactions_href(data: dict, accounts=(), search: str = "",
                      begin: str | None = None,
                      end: str | None = None) -> str:
    """Transactions URL: accounts (repeatable) + range only.

    ``begin``/``end`` override the explicit range (budget month,
    chart month); otherwise the page's explicit begin/end/month
    inputs ride along with period/offset. Search is only present
    when the caller asks for it (Top Payees drill-down)."""
    pairs = [("organization", data.get("organization", "")),
             ("period", data.get("period", "month"))]
    if data.get("offset"):
        pairs.append(("offset", data["offset"]))
    explicit = begin is not None or end is not None
    begin_v = begin if explicit else data.get("begin_input")
    end_v = end if explicit else data.get("end_input")
    if begin_v:
        pairs.append(("begin", begin_v))
    if end_v:
        pairs.append(("end", end_v))
    if not explicit and data.get("month_input"):
        pairs.append(("month", data["month_input"]))
    if search:
        pairs.append(("search", search))
    if isinstance(accounts, str):
        accounts = [accounts] if accounts else []
    pairs += [("account", a) for a in accounts if a]
    return "/transactions?" + urlencode(pairs)


def account_href(data: dict, account: str, **kw) -> str:
    return transactions_href(data, [account], **kw)


def account_link(data: dict, account: str, label: str | None = None,
                  chart: bool = False, begin: str | None = None,
                  end: str | None = None,
                  inner_html: str | None = None,
                  cls: str = "") -> str:
    """Real <a href> for an account name or chart element.

    Middle-click therefore opens a new tab natively. Chart
    elements additionally carry data-account/data-begin/data-end
    for static/chart-links.js accumulate-then-release, and an
    aria-label naming account + range. ``inner_html`` is for
    server-generated markup only (progress bars); the label path
    is always escaped."""
    href = account_href(data, account, begin=begin, end=end)
    label_text = account if label is None else label
    aria = (f"View transactions for {account}, "
            f"{range_label(data, begin, end)}")
    classes = cls or ("chart-link" if chart else "account-link")
    attrs = (f'class="{_esc(classes)}" href="{_esc(href)}" '
             f'title="{_esc(aria)}" aria-label="{_esc(aria)}"')
    if chart:
        attrs += f' data-account="{_esc(account)}"'
        # Accumulation range: explicit, else the computed
        # current range (attrs only; href keeps period/offset).
        for key, value in (("begin", begin or data.get("begin")),
                           ("end", end or data.get("end"))):
            if value:
                attrs += f' data-{key}="{_esc(value)}"'
    inner = inner_html if inner_html is not None else _esc(label_text)
    return f"<a {attrs}>{inner}</a>"


def account_links_row(data: dict, accounts, begin=None,
                       end=None) -> str:
    """Burn-down budget-account link row ("" when none)."""
    cats = "".join(account_link(data, a, begin=begin, end=end)
                   for a in accounts)
    if not cats:
        return ""
    return (f'<p class="burndown-accounts">'
            f'<span class="label">Budget accounts:</span>'
            f'{cats}</p>')

# Legacy names (pre-Account terminology).
category_href = account_href
category_link = account_link
category_links_row = account_links_row
