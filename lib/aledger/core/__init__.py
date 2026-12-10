"""aledger.core — shared primitives. No I/O to journals here except atomic.py.

Modules: paths, config, money, atomic, logging.
Each module: single responsibility, <= 300 lines, Decimal for money.
"""
from __future__ import annotations
