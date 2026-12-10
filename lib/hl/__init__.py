"""hl — modular hledger tools library.

This package provides composable modules for building hledger-based
financial tools.  Each ``hl_*.py`` module is independently executable
from the CLI and exposes a public API that other modules can import.

Modules are designed to degrade gracefully: if an optional UI module
is missing (deleted, not installed, etc.) the remaining modules
continue to work without it.
"""

__version__ = "0.1.0"
