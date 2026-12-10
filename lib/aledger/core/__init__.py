"""aledger.core — shared primitives. No I/O to journals here except atomic.py.

Modules: paths, config, money, atomic, logging, errors.
Each module: single responsibility, <= 300 lines, Decimal for money.
errors: coded one-line failures + verbose flag + central guard.
logging: redactor — no secrets, no financial data in any log line.
"""
from __future__ import annotations
