#!/usr/bin/env python3
"""hl_anomaly -- detect spending anomalies from journal history.

Pure-compute module that reads ``hledger register -O csv`` for a trailing
window (default 90 days) and flags categories whose recent-window spend
(default last 7 days) is unusually high relative to the trailing baseline.

The detector is intentionally simple and robust:

* Per category, compute the trailing 90-day **median** and **MAD** (median
  absolute deviation) of *daily* absolute spend.
* The recent-window total (last 7 days of absolute spend) is converted to
  a comparable daily average and z-scored against the baseline using the
  MAD-based modified z-score
  (``z = 0.6745 * (x - median) / mad``).
* A category is anomalous when its z-score exceeds *z_threshold* (default
  ``3.0``).
* Categories with low regularity (sparse activity over the window) are
  suppressed because their MAD is meaningless on noisy series. The
  regularity is computed as ``active_days / window_days`` and gated by
  ``min_regularity`` (default ``0.4`` — same default as
  :mod:`hl.hl_forecast`).
* ``assets:*`` and ``equity:*`` postings are ignored — only expense and
  income categories are considered.

Usage as library::

    from hl.hl_anomaly import detect_anomalies
    alerts = detect_anomalies("main.journal")
    for a in alerts:
        print(a.category, a.severity, a.z_score)

The module is pure: the only side effect is the ``hledger`` subprocess
call inside :func:`_run_hledger_register`. Callers may inject pre-parsed
rows via the ``rows=`` parameter of :func:`detect_anomalies` to bypass
the subprocess entirely (used by the test suite).
"""
from __future__ import annotations

import csv
import io
import logging
import subprocess
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Iterable

from hl.hl_math import decimal_median

__all__ = [
    "Anomaly",
    "compute_anomalies",
    "detect_anomalies",
    "modified_z_score",
    "regularity_score",
]

logger = logging.getLogger(__name__)

ZERO = Decimal("0")
# Modified z-score scaling constant: z = k * (x - median) / mad,
# where k = 0.6745 makes the score comparable to a standard z under
# normality. See Iglewicz & Hoaglin (1993).
MAD_K = Decimal("0.6745")


# ── Public dataclass ─────────────────────────────────────────────────


@dataclass(frozen=True)
class Anomaly:
    """A detected spending anomaly for one category."""

    category: str
    severity: str            # "info" | "warning" | "critical"
    z_score: Decimal
    last7: Decimal           # total absolute spend in recent window
    median: Decimal          # daily median over baseline window
    mad: Decimal             # daily MAD over baseline window

    def as_dict(self) -> dict[str, object]:
        """Return a JSON-serializable dict (Decimals → strings)."""
        return {
            "category": self.category,
            "severity": self.severity,
            "z_score": str(self.z_score),
            "last7": str(self.last7),
            "median": str(self.median),
            "mad": str(self.mad),
        }


# ── Statistical helpers ──────────────────────────────────────────────


def _mad(values: list[Decimal], median: Decimal) -> Decimal:
    """Median absolute deviation of *values* about *median*."""
    if not values:
        return ZERO
    deviations = [abs(v - median) for v in values]
    return decimal_median(deviations)


def modified_z_score(
    value: Decimal,
    median: Decimal,
    mad: Decimal,
) -> Decimal:
    """Return the MAD-based modified z-score for *value*.

    Uses the Iglewicz & Hoaglin formulation
    ``z = 0.6745 * (value - median) / mad``. When *mad* is zero the
    series has no spread and any deviation from the median is treated as
    infinite — represented here as a very large constant so the caller
    can still threshold without special-casing.
    """
    if mad == ZERO:
        if value == median:
            return ZERO
        # Saturate: callers compare with finite thresholds.
        return Decimal("9999")
    return (MAD_K * (value - median)) / mad


def regularity_score(
    active_days: int,
    window_days: int,
) -> float:
    """Fraction of days in *window_days* with non-zero activity."""
    if window_days <= 0:
        return 0.0
    return active_days / window_days


def _severity(z: Decimal) -> str:
    """Map a (positive) z-score to a categorical severity label."""
    if z >= Decimal("6"):
        return "critical"
    if z >= Decimal("4"):
        return "warning"
    return "info"


# ── Parsing helpers ──────────────────────────────────────────────────


def _parse_amount(s: str) -> Decimal:
    """Parse an hledger amount string like ``$-90.41``."""
    cleaned = (s or "").replace("$", "").replace(",", "").strip()
    if not cleaned:
        return ZERO
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        logger.debug("Unparseable amount: %r", s)
        return ZERO


def _parse_date(s: str) -> date | None:
    """Parse ``YYYY-MM-DD`` from an hledger CSV row."""
    if not s or len(s) < 10:
        return None
    try:
        return datetime.strptime(s[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def _is_tracked(account: str) -> bool:
    """Skip balance-sheet movements; only score expense/income flows."""
    if not account:
        return False
    if account.startswith("assets:") or account.startswith("equity:"):
        return False
    return True


def _run_hledger_register(
    journal_path: str,
    *,
    begin: date | None = None,
    end: date | None = None,
) -> list[dict[str, str]]:
    """Run ``hledger register -O csv`` and return parsed rows."""
    cmd = ["hledger", "register", "-f", journal_path, "-O", "csv"]
    if begin is not None:
        cmd += ["--begin", begin.isoformat()]
    if end is not None:
        cmd += ["--end", end.isoformat()]
    logger.debug("Running: %s", " ".join(cmd))
    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True, check=True,
        )
    except FileNotFoundError as exc:
        raise RuntimeError(
            "hledger executable not found on PATH"
        ) from exc
    except subprocess.CalledProcessError as exc:
        raise RuntimeError(
            f"hledger register failed: {exc.stderr.strip()}"
        ) from exc
    reader = csv.DictReader(io.StringIO(result.stdout))
    return list(reader)


# ── Core compute ─────────────────────────────────────────────────────


def compute_anomalies(
    rows: Iterable[dict[str, str]],
    *,
    today: date,
    window_days: int = 90,
    recent_days: int = 7,
    z_threshold: float = 3.0,
    min_regularity: float = 0.4,
) -> list[Anomaly]:
    """Pure function: compute anomalies from already-parsed register rows.

    Splits *rows* into a baseline window (the *window_days* preceding
    *today*) and a recent window (the trailing *recent_days* of that
    range). For each category:

    1. Build a per-day total of **absolute** posting amounts in the
       baseline window.
    2. Compute median and MAD of those daily totals.
    3. Compare the recent window's average daily spend against the
       baseline distribution using a modified z-score.
    4. Emit an :class:`Anomaly` when the score exceeds *z_threshold*
       *and* the category's baseline regularity is at least
       *min_regularity*.

    The recent window is included in the baseline so a single large day
    cannot make itself look normal by inflating its own median.
    """
    if window_days <= 0:
        raise ValueError("window_days must be positive")
    if recent_days <= 0 or recent_days > window_days:
        raise ValueError(
            "recent_days must be in (0, window_days]"
        )
    if z_threshold <= 0:
        raise ValueError("z_threshold must be positive")
    if not (0.0 <= min_regularity <= 1.0):
        raise ValueError("min_regularity must be in [0.0, 1.0]")

    window_start = today - timedelta(days=window_days - 1)
    recent_start = today - timedelta(days=recent_days - 1)
    z_thresh_dec = Decimal(str(z_threshold))

    # category -> {date: total absolute spend that day}
    daily: dict[str, dict[date, Decimal]] = defaultdict(
        lambda: defaultdict(lambda: ZERO)
    )

    for row in rows:
        acct = row.get("account", "")
        if not _is_tracked(acct):
            continue
        d = _parse_date(row.get("date", ""))
        if d is None:
            continue
        if d < window_start or d > today:
            continue
        amt = abs(_parse_amount(row.get("amount", "0")))
        if amt == ZERO:
            continue
        daily[acct][d] = daily[acct][d] + amt

    anomalies: list[Anomaly] = []
    for category, by_day in daily.items():
        # Baseline: every day in the window contributes (zero-fill the
        # gaps so the median reflects a typical day, not a typical
        # spending day).
        baseline_values: list[Decimal] = []
        active_days = 0
        for offset in range(window_days):
            day = window_start + timedelta(days=offset)
            v = by_day.get(day, ZERO)
            baseline_values.append(v)
            if v != ZERO:
                active_days += 1

        regularity = regularity_score(active_days, window_days)
        if regularity < min_regularity:
            continue

        median = decimal_median(baseline_values)
        mad = _mad(baseline_values, median)

        recent_total = ZERO
        for offset in range(recent_days):
            day = recent_start + timedelta(days=offset)
            recent_total += by_day.get(day, ZERO)
        recent_avg = recent_total / Decimal(recent_days)

        z = modified_z_score(recent_avg, median, mad)
        if z < z_thresh_dec:
            continue

        anomalies.append(
            Anomaly(
                category=category,
                severity=_severity(z),
                z_score=z.quantize(Decimal("0.01")),
                last7=recent_total.quantize(Decimal("0.01")),
                median=median.quantize(Decimal("0.01")),
                mad=mad.quantize(Decimal("0.01")),
            )
        )

    # Most severe first; stable secondary sort by category for
    # determinism in tests and CLI output.
    anomalies.sort(key=lambda a: (-a.z_score, a.category))
    return anomalies


def detect_anomalies(
    journal_path: str,
    *,
    today: date | None = None,
    window_days: int = 90,
    recent_days: int = 7,
    z_threshold: float = 3.0,
    min_regularity: float = 0.4,
    rows: Iterable[dict[str, str]] | None = None,
) -> list[Anomaly]:
    """Detect anomalies in *journal_path* over the trailing window.

    The default behavior runs ``hledger register -O csv`` for the
    relevant date range. Callers (notably tests) may pass pre-parsed
    *rows* to bypass the subprocess.
    """
    if today is None:
        today = date.today()
    if rows is None:
        begin = today - timedelta(days=window_days - 1)
        end = today + timedelta(days=1)  # hledger --end is exclusive
        rows = _run_hledger_register(
            journal_path, begin=begin, end=end,
        )
    return compute_anomalies(
        rows,
        today=today,
        window_days=window_days,
        recent_days=recent_days,
        z_threshold=z_threshold,
        min_regularity=min_regularity,
    )
