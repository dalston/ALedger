"""tui.queue — compatibility shim; logic lives in services.classify.

New code imports aledger.services.classify directly.
"""
from __future__ import annotations

from ..services.classify import (QueueItem, apply_classification,  # noqa: F401
                                 classify_queue, save_learned_rule)

__all__ = ["QueueItem", "classify_queue", "apply_classification",
           "save_learned_rule"]
