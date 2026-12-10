"""ALedger — plaintext home finance on hledger.

Purpose: CLI/TUI/Web/API for organization budgeting, import, categorise,
forecast, reconcile. Journal (.journal) is the source of truth.
hledger must always be able to read the data.

Layout: lib/aledger/<package>/, one responsibility per module,
target <= 300 lines per module. See docs/vibe-coding.md.
"""
from __future__ import annotations

__version__ = "0.2.0"
__all__ = ["__version__"]
