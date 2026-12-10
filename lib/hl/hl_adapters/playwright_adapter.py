"""Playwright-based adapter — automated browser download via hl_bank_download."""
from __future__ import annotations

import getpass
import logging
import sys
from datetime import date
from pathlib import Path
from typing import Any

from hl.hl_adapters import BaseAdapter

logger = logging.getLogger(__name__)

try:
    from hl.hl_bank_download import download_csv, BankDownloadError
    _HAS_DOWNLOAD = True
except ImportError:  # pragma: no cover
    _HAS_DOWNLOAD = False

try:
    from hl.hl_classify import auto_detect_columns as _detect
    _HAS_CLASSIFY = True
except ImportError:  # pragma: no cover
    _HAS_CLASSIFY = False


class PlaywrightAdapter(BaseAdapter):
    """Wraps ``hl_bank_download.download_csv()`` as a pipeline adapter."""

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
        if not _HAS_DOWNLOAD:
            raise ImportError(
                "hl_bank_download is required for Playwright downloads. "
                "Install Playwright with: pip install playwright && "
                "playwright install chromium"
            )

        dl = institution.get("download", {})
        if not dl.get("bank_url"):
            raise ValueError(
                f"No bank_url configured for institution. "
                f"Add a download.bank_url to the institution config."
            )

        username = dl.get("bank_username", "")
        if not username:
            if sys.stdin.isatty():
                username = input("Bank username: ").strip()
            else:
                raise ValueError("bank_username is required (non-interactive mode)")

        password = dl.get("bank_password", "")
        if not password:
            if sys.stdin.isatty():
                password = getpass.getpass("Bank password: ")
            else:
                raise ValueError("bank_password is required (non-interactive mode)")

        if begin is None:
            begin = date.today().replace(day=1)
        if end is None:
            end = date.today()

        result = download_csv(
            username=username,
            password=password,
            begin=begin,
            end=end,
            bank_url=dl["bank_url"],
            output_dir=Path(output_dir),
            selectors=dl.get("selectors"),
            nav_steps=dl.get("nav_steps"),
            date_format=dl.get("bank_date_format", "%m/%d/%Y"),
            headed=headed,
            dry_run=dry_run,
        )
        return str(result) if result else None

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
