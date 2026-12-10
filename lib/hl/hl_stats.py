"""hl_stats — statistics computation for filtered transaction sets.

Produces a structured stats dict suitable for rendering in a TUI sidebar.
All computations use Decimal arithmetic for monetary precision.

Usage as library:
    from hl.hl_stats import compute_stats
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal

__all__ = ["compute_stats", "format_stats_lines", "SIDEBAR_WIDTH"]

ZERO = Decimal("0")
SIDEBAR_WIDTH = 38


# ── Helpers ─────────────────────────────────────────────────────────────


def _parse_date(d: str) -> date | None:
    """Parse YYYY-MM-DD string to date, or None."""
    try:
        parts = d.split("-")
        return date(int(parts[0]), int(parts[1]), int(parts[2]))
    except (ValueError, IndexError):
        return None


def _quarter(d: date) -> str:
    return f"{d.year}-Q{(d.month - 1) // 3 + 1}"


_CLEAN_RE = re.compile(r"[^a-zA-Z]")


def _normalize_description(desc: str) -> str:
    """Remove all numbers, special characters, and spaces."""
    return _CLEAN_RE.sub("", desc).lower()


# ── Main computation ───────────────────────────────────────────────────


def compute_stats(txns: list, view_scale: str = "day") -> dict:
    """Compute statistics for the given transaction list.

    Parameters
    ----------
    txns : list[Transaction]
        Filtered transaction list (each has .numeric_amount, .amount,
        .category, .date, .description).
    view_scale : str
        One of "day", "month" — controls whether date stats show days or months
        as the primary grouping.

    Returns
    -------
    dict with keys: amounts, categories, dates, descriptions, count.
    """
    n = len(txns)
    if n == 0:
        return {
            "count": 0,
            "amounts": {},
            "categories": {},
            "dates": {},
            "descriptions": {},
        }

    # ── Amount statistics ──────────────────────────────────────────

    amounts = [t.numeric_amount for t in txns]
    amounts_nonzero = [a for a in amounts if a != ZERO]
    total = sum(amounts, ZERO)

    if amounts_nonzero:
        largest = max(amounts_nonzero)
        smallest = min(amounts_nonzero)
        avg = total / len(amounts_nonzero)
    else:
        largest = ZERO
        smallest = ZERO
        avg = ZERO

    # Standard deviation of amounts (population)
    if len(amounts_nonzero) > 1:
        mean = total / len(amounts_nonzero)
        variance = sum((a - mean) ** 2 for a in amounts_nonzero) / len(amounts_nonzero)
        # Integer square root approximation via Newton's method for Decimal
        stddev = _decimal_sqrt(variance)
        if mean != ZERO:
            stddev_pct = (stddev / abs(mean)) * Decimal("100")
        else:
            stddev_pct = ZERO
    else:
        stddev = ZERO
        stddev_pct = ZERO

    amount_stats = {
        "total": total,
        "largest": largest,
        "average": avg,
        "smallest": smallest,
        "stddev": stddev,
        "stddev_pct": stddev_pct,
    }

    # ── Category statistics ────────────────────────────────────────

    cat_totals: dict[str, Decimal] = defaultdict(lambda: ZERO)
    cat_counts: Counter = Counter()
    for t in txns:
        cat = t.category or "(none)"
        cat_totals[cat] += t.numeric_amount
        cat_counts[cat] += 1

    if cat_totals:
        most_expensive_cat = max(cat_totals, key=cat_totals.get)
        least_expensive_cat = min(cat_totals, key=cat_totals.get)
        most_common_cat = cat_counts.most_common(1)[0][0]
        least_common_cat = cat_counts.most_common()[-1][0]
    else:
        most_expensive_cat = ""
        least_expensive_cat = ""
        most_common_cat = ""
        least_common_cat = ""

    top_cats = sorted(cat_totals.items(), key=lambda x: x[1], reverse=True)[:15]

    category_stats = {
        "most_expensive": (most_expensive_cat, cat_totals.get(most_expensive_cat, ZERO)),
        "least_expensive": (least_expensive_cat, cat_totals.get(least_expensive_cat, ZERO)),
        "most_common": (most_common_cat, cat_counts.get(most_common_cat, 0)),
        "least_common": (least_common_cat, cat_counts.get(least_common_cat, 0)),
        "top": top_cats,
        "unique_count": len(cat_totals),
    }

    # ── Date statistics ────────────────────────────────────────────

    day_counts: Counter = Counter()
    month_counts: Counter = Counter()
    quarter_counts: Counter = Counter()

    for t in txns:
        d = _parse_date(t.date)
        if d:
            day_counts[d.isoformat()] += 1
            month_counts[f"{d.year}-{d.month:02d}"] += 1
            quarter_counts[_quarter(d)] += 1

    date_stats: dict = {}

    if day_counts:
        most_day = day_counts.most_common(1)[0]
        least_day = day_counts.most_common()[-1]
        date_stats["most_txns_day"] = most_day  # (date_str, count)
        date_stats["least_txns_day"] = least_day
    if month_counts and len(month_counts) > 1:
        most_month = month_counts.most_common(1)[0]
        least_month = month_counts.most_common()[-1]
        date_stats["most_txns_month"] = most_month
        date_stats["least_txns_month"] = least_month
    if quarter_counts and len(quarter_counts) > 1:
        most_qtr = quarter_counts.most_common(1)[0]
        least_qtr = quarter_counts.most_common()[-1]
        date_stats["most_txns_quarter"] = most_qtr
        date_stats["least_txns_quarter"] = least_qtr

    # ── Description statistics ─────────────────────────────────────

    # Top 10 most common descriptions (after normalizing)
    norm_to_raw: dict[str, str] = {}
    norm_counts: Counter = Counter()
    for t in txns:
        raw = t.description or ""
        norm = _normalize_description(raw)
        if not norm:
            continue
        norm_counts[norm] += 1
        if norm not in norm_to_raw:
            norm_to_raw[norm] = raw

    top_10 = []
    for norm, count in norm_counts.most_common(10):
        top_10.append((norm_to_raw[norm], count))

    desc_stats = {
        "top_10": top_10,
    }

    return {
        "count": n,
        "amounts": amount_stats,
        "categories": category_stats,
        "dates": date_stats,
        "descriptions": desc_stats,
    }


def _decimal_sqrt(val: Decimal) -> Decimal:
    """Newton's method square root for Decimal values."""
    if val <= ZERO:
        return ZERO
    # Initial guess
    x = val
    two = Decimal("2")
    for _ in range(50):
        x_new = (x + val / x) / two
        if abs(x_new - x) < Decimal("0.001"):
            return x_new.quantize(Decimal("0.01"))
        x = x_new
    return x.quantize(Decimal("0.01"))


# ── Sidebar rendering helpers ──────────────────────────────────────────


def format_stats_lines(stats: dict, width: int = SIDEBAR_WIDTH) -> list[tuple[str, str]]:
    """Format stats into (label, value) pairs for sidebar rendering.

    Returns a list of (text, style) tuples where style is one of:
    'header', 'label', 'value', 'blank', 'item'.
    """
    if stats["count"] == 0:
        return [("No transactions", "label")]

    lines: list[tuple[str, str]] = []
    inner = width - 4  # padding

    # ── Amounts ────────────────────────────────────────────────────
    lines.append(("Amounts", "header"))
    a = stats["amounts"]
    lines.append((f" Largest    {_fmt(a['largest']):>{inner - 12}}", "label"))
    lines.append((f" Average    {_fmt(a['average']):>{inner - 12}}", "label"))
    lines.append((f" Smallest   {_fmt(a['smallest']):>{inner - 12}}", "label"))
    lines.append((f" Std Dev    {a['stddev_pct']:.0f}% of avg", "label"))
    lines.append(("", "blank"))

    # ── Categories ─────────────────────────────────────────────────
    lines.append(("Categories", "header"))
    c = stats["categories"]
    cat_name, cat_val = c["most_expensive"]
    lines.append((" Most expensive", "label"))
    lines.append((f"  {_trunc(cat_name, inner - 2)}", "value"))
    lines.append((f"  {_fmt(cat_val):>{inner - 2}}", "value"))
    cat_name, cat_val = c["least_expensive"]
    lines.append((" Least expensive", "label"))
    lines.append((f"  {_trunc(cat_name, inner - 2)}", "value"))
    lines.append((f"  {_fmt(cat_val):>{inner - 2}}", "value"))
    cat_name, cat_count = c["most_common"]
    lines.append((f" Most common", "label"))
    lines.append((f"  {_trunc(cat_name, inner - 8)} ({cat_count})", "value"))
    cat_name, cat_count = c["least_common"]
    lines.append((f" Least common", "label"))
    lines.append((f"  {_trunc(cat_name, inner - 8)} ({cat_count})", "value"))
    lines.append(("", "blank"))

    # ── Dates ──────────────────────────────────────────────────────
    d = stats["dates"]
    if d:
        lines.append(("Dates", "header"))
        if "most_txns_day" in d:
            day_str, cnt = d["most_txns_day"]
            lines.append((f" Busiest day    {day_str} ({cnt})", "label"))
        if "least_txns_day" in d:
            day_str, cnt = d["least_txns_day"]
            lines.append((f" Quietest day   {day_str} ({cnt})", "label"))
        if "most_txns_month" in d:
            m_str, cnt = d["most_txns_month"]
            lines.append((f" Busiest mo     {m_str} ({cnt})", "label"))
        if "least_txns_month" in d:
            m_str, cnt = d["least_txns_month"]
            lines.append((f" Quietest mo    {m_str} ({cnt})", "label"))
        if "most_txns_quarter" in d:
            q_str, cnt = d["most_txns_quarter"]
            lines.append((f" Busiest qtr    {q_str} ({cnt})", "label"))
        if "least_txns_quarter" in d:
            q_str, cnt = d["least_txns_quarter"]
            lines.append((f" Quietest qtr   {q_str} ({cnt})", "label"))
        lines.append(("", "blank"))

    # ── Descriptions ───────────────────────────────────────────────
    desc = stats["descriptions"]
    top_10 = desc.get("top_10", [])
    if top_10:
        lines.append(("Top Descriptions", "header"))
        for i, (raw, count) in enumerate(top_10):
            num = f"{i + 1:>2}."
            cnt = f"({count})"
            max_desc = inner - len(num) - len(cnt) - 2
            lines.append((f" {num} {_trunc(raw, max_desc)} {cnt}", "item"))

    return lines


def _fmt(val: Decimal) -> str:
    """Format a Decimal as $X,XXX.XX."""
    return f"${val:,.2f}"


def _trunc(s: str, max_len: int) -> str:
    """Truncate string with ellipsis if needed."""
    if len(s) <= max_len:
        return s
    if max_len <= 3:
        return s[:max_len]
    return s[: max_len - 1] + "…"
