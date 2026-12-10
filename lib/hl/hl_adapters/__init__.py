"""hl_adapters — pluggable CSV acquisition adapters for the import pipeline.

Each adapter knows how to obtain a CSV file from a particular source
(automated browser download, manual file, API, etc.).

Usage::

    from hl.hl_adapters import get_adapter

    adapter = get_adapter("playwright")
    csv_path = adapter.acquire(institution_cfg, account_cfg, output_dir)
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

__all__ = [
    "BaseAdapter",
    "get_adapter",
    "register_adapter",
    "available_adapters",
]


class BaseAdapter(ABC):
    """Base class for CSV acquisition adapters."""

    @abstractmethod
    def acquire(
        self,
        institution: dict[str, Any],
        account: dict[str, Any],
        output_dir: str,
        *,
        begin: Any | None = None,
        end: Any | None = None,
        dry_run: bool = False,
        headed: bool = False,
    ) -> str | None:
        """Acquire CSV data.  Return path to the CSV file, or None for dry-run."""

    @abstractmethod
    def detect_columns(self, csv_path: str) -> dict[str, str]:
        """Auto-detect column mappings for this institution's CSV format."""


_ADAPTERS: dict[str, type[BaseAdapter]] = {}


def register_adapter(name: str, cls: type[BaseAdapter]) -> None:
    """Register an adapter class under *name*."""
    _ADAPTERS[name] = cls


def get_adapter(method: str) -> BaseAdapter:
    """Instantiate and return the adapter for *method*.

    Raises ValueError if the method is not registered.
    """
    if method not in _ADAPTERS:
        raise ValueError(
            f"Unknown export method: {method!r}. "
            f"Available: {', '.join(sorted(_ADAPTERS))}"
        )
    return _ADAPTERS[method]()


def available_adapters() -> list[str]:
    """Return sorted list of registered adapter names."""
    return sorted(_ADAPTERS)


# ── Register built-in adapters ────────────────────────────────────────

from hl.hl_adapters.playwright_adapter import PlaywrightAdapter  # noqa: E402
from hl.hl_adapters.manual_adapter import ManualAdapter  # noqa: E402
from hl.hl_adapters.api_adapter import ApiAdapter  # noqa: E402

register_adapter("playwright", PlaywrightAdapter)
register_adapter("manual", ManualAdapter)
register_adapter("api", ApiAdapter)
