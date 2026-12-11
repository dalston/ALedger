"""bank — EXPERIMENTAL bank sync/download (last-resort paths).

Plaid adapter stub (bank.interface) + Playwright statement
download (bank.download) + CLI (bank.cli, `aledger bank ...`).
Unverified against real banks/credentials; the normal path stays
CSV/OFX import. Credentials/passwords are never stored or logged.
"""
from .download import (DownloadRequest, confined_download_path,
                       download_statement, playwright_available,
                       sanitise_filename)
from .interface import (BankAdapter, BankError, PlaidAdapter,
                        plaid_transactions_to_journal)

__all__ = ["BankAdapter", "BankError", "PlaidAdapter",
           "plaid_transactions_to_journal", "DownloadRequest",
           "confined_download_path", "download_statement",
           "playwright_available", "sanitise_filename"]
