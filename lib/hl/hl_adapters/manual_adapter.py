"""Manual adapter — find CSV files already in the downloads directory."""
from __future__ import annotations

import glob
import logging
import os
import sys
from typing import Any

from hl.hl_adapters import BaseAdapter

logger = logging.getLogger(__name__)

try:
    from hl.hl_classify import auto_detect_columns as _detect
    _HAS_CLASSIFY = True
except ImportError:  # pragma: no cover
    _HAS_CLASSIFY = False


class ManualAdapter(BaseAdapter):
    """Searches ``output_dir`` for files matching the account's CSV patterns."""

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
        patterns = account.get("csv_patterns", [])
        if not patterns:
            patterns = ["*.csv"]

        matches: list[str] = []
        for pat in patterns:
            matches.extend(glob.glob(os.path.join(output_dir, pat)))

        if not matches:
            if sys.stdin.isatty():
                print(
                    f"No CSV files matching {patterns} found in {output_dir}",
                    file=sys.stderr,
                )
                resp = input("Enter CSV file path (or 'q' to quit): ").strip()
                if resp and resp.lower() != "q" and os.path.isfile(resp):
                    return resp
            raise FileNotFoundError(
                f"No CSV files matching {patterns} found in {output_dir}"
            )

        best = max(matches, key=os.path.getmtime)
        logger.info("Found CSV: %s", best)

        if dry_run:
            print(f"[DRY-RUN] Would import: {best}")
            return None

        return best

    def detect_columns(self, csv_path: str) -> dict[str, str]:
        if _HAS_CLASSIFY:
            import csv as csvmod
            try:
                with open(csv_path, "r", encoding="utf-8") as fh:
                    reader = csvmod.reader(fh)
                    headers = next(reader, [])
                return _detect(headers)
            except OSError:
                return {}
        return {}
