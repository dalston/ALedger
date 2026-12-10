"""plugins — entry-point style registry. Small, documented contract.

Purpose: let importers, rate providers, categorisers, and reporters
plug in without editing core.
Contract (register a callable, get it back by kind+name):
  - importer: (path) -> list[BankRow]  (see csv_import.BankRow)
  - rates:    (from, to) -> Decimal    (see currency.RateProvider)
  - reporter: (transactions) -> str
  - categoriser: (description) -> Categorization (see categorize)
Register: plugins.register(kind, name, fn) or @plugins.hook(kind, name).
Discover: builtins are registered on import; external plugins register
  themselves from a plugin module (see docs/architecture.md).
Invariants:
  - Unknown kind/name raises KeyError (fail loudly, never silently skip).
  - Core never imports a plugin module directly.
"""
from __future__ import annotations

from typing import Callable

__all__ = ["register", "hook", "get", "list_plugins", "KNOWN_KINDS"]

KNOWN_KINDS = ("importer", "rates", "reporter", "categoriser")

_REGISTRY: dict[str, dict[str, Callable]] = {k: {} for k in KNOWN_KINDS}


def register(kind: str, name: str, fn: Callable) -> None:
    """Register fn under kind+name. Raises ValueError on unknown kind."""
    if kind not in KNOWN_KINDS:
        raise ValueError(f"unknown plugin kind {kind!r}; use {KNOWN_KINDS}")
    _REGISTRY[kind][name] = fn


def hook(kind: str, name: str):
    """Decorator: @hook('importer', 'mybank') def acquire(path): ..."""
    def deco(fn: Callable) -> Callable:
        register(kind, name, fn)
        return fn
    return deco


def get(kind: str, name: str) -> Callable:
    """Return a plugin. Raises KeyError if missing."""
    try:
        return _REGISTRY[kind][name]
    except KeyError as exc:
        raise KeyError(
            f"no plugin {kind}:{name}; available: "
            f"{sorted(_REGISTRY.get(kind, {}))}") from exc


def list_plugins(kind: str | None = None) -> dict[str, list[str]]:
    if kind:
        return {kind: sorted(_REGISTRY[kind])}
    return {k: sorted(v) for k, v in _REGISTRY.items()}
