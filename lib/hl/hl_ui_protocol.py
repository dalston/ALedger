"""Structural typing protocols for UI-layer data objects.

Provides :class:`TransactionLike`, a minimal read-only interface used by
list/tree/calendar views so they can accept both
:class:`~hl.hl_models.Transaction` objects and lightweight surrogates
(e.g. CSV preview rows) without coupling to a concrete class.

Usage::

    from hl.hl_ui_protocol import TransactionLike

    def render_row(txn: TransactionLike) -> str:
        return f"{txn.date}  {txn.description}  {txn.amount}"
"""
from __future__ import annotations

from typing import Protocol, runtime_checkable

__all__ = ['TransactionLike']


# ── Protocols ────────────────────────────────────────────────────────────

@runtime_checkable
class TransactionLike(Protocol):
    """Minimal read-only interface for objects displayed in UI views.

    :class:`~hl.hl_models.Transaction` satisfies this protocol
    through its existing attributes and properties.  Third-party code
    can pass lightweight surrogates as long as they expose the same
    fields.

    Attributes:
        date:        ISO-8601 date string (``YYYY-MM-DD``).
        description: Raw merchant / payee text.
        amount:      Display string (e.g. ``"$42.00"``), provided by a
                     property on Transaction.

    Optional (not enforced by the protocol):
        source:      Provenance tag.  UI code should access this via
                     ``getattr(txn, 'source', '')`` for backward
                     compatibility with objects that lack it.
    """

    @property
    def date(self) -> str: ...

    @property
    def description(self) -> str: ...

    @property
    def amount(self) -> str: ...
