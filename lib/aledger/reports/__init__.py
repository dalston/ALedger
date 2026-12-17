"""reports — report / chart / tax-export / burndown.

Purpose: read-only reporting over an organization's journal:
  monthly income/expense by account + balances (CSV/TSV/JSON/table,
  spreadsheet-friendly), terminal + standalone-SVG charts,
  yearly tax totals by account group, daily budget burn-down.
Layout: compute.py (pure aggregation) · render.py (CSV/TSV/JSON/
  table/terminal/SVG) · tax.py (yearly totals) · cli.py (main(argv)
  with report|chart|tax-export|burndown subcommands; the top-level
  cli.py dispatch is the coordinator's wiring).
Invariants:
  - Money is Decimal; rendered amounts are Decimal strings.
  - Per-commodity always: amounts are never summed across
    commodities (a USD + ILS + BTC journal reports three series).
  - Read-only: the journal is never edited; --out writes via
    core.atomic.atomic_write (0600).
"""
from __future__ import annotations

from .compute import (build_report, budget_monthly_totals, burndown,
                      monthly_summaries, parse_month)
from .tax import tax_totals

__all__ = ["build_report", "budget_monthly_totals", "burndown",
           "monthly_summaries", "parse_month", "tax_totals"]
