"""bank.download — EXPERIMENTAL Playwright bank-statement download.

Purpose: drive a bank website with Playwright to fetch a statement
file into organizations/<id>/import/, where the normal CSV/OFX
import pipeline can pick it up.
Inputs: HTTPS bank URL, username, organization id, CSS selectors.
Outputs: Path of the downloaded file (confined to import/).
Invariants:
  - EXPERIMENTAL, last-resort path: selectors are generic defaults
    and will need per-bank tuning; MFA/CAPTCHA need the headed
    browser and the user. Never verified against a real bank.
  - Password comes from getpass only, on every run. It is never
    accepted via argv/env/config, never stored, never logged, and
    is dropped (del) as soon as the login form is submitted.
  - Playwright is imported lazily; absent -> BankError code
    "bank-playwright-missing" with the install hint.
  - The download filename is sanitised (sanitise_filename) and the
    target is confined to the organization's import/ directory;
    traversal, separators, and control characters are rejected.
  - URL must be https with a host and no embedded credentials.
"""
from __future__ import annotations

import getpass
import importlib
import importlib.util
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Callable
from urllib.parse import urlparse

from ..core.paths import organization_root
from .interface import BankError

__all__ = ["sanitise_filename", "confined_download_path",
           "playwright_available", "DownloadRequest", "Selectors",
           "download_statement", "STATEMENT_EXTENSIONS"]

STATEMENT_EXTENSIONS = (".csv", ".ofx", ".qfx", ".txt")
_SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_UNSAFE_RUN = re.compile(r"[^A-Za-z0-9._-]+")


def sanitise_filename(name: object,
                      allowed_extensions: tuple[str, ...] =
                      STATEMENT_EXTENSIONS) -> str:
    """Return a safe bare filename or raise BankError.

    Rejects (never silently rewrites) path traversal ("../",
    "..\\"), any path separator, absolute paths, and control
    characters. Other unsafe characters (spaces, parentheses,
    non-ASCII) collapse to "-". The result must match the allowlist
    regex, have a non-empty stem, contain no "..", and end in an
    allowed extension.
    """
    raw = str(name or "")
    if not raw.strip():
        raise BankError("bank-bad-filename", "empty download filename")
    if any(ord(c) < 32 or ord(c) == 127 for c in raw):
        raise BankError("bank-bad-filename",
                        "filename contains control characters")
    if "/" in raw or "\\" in raw or ".." in raw \
            or raw.strip().startswith("."):
        raise BankError(
            "bank-bad-filename",
            "filename must be a bare name, not a path",
            hint="pass e.g. statement.csv, with no directories")
    base = PurePosixPath(raw.strip()).name  # belt-and-braces basename
    cleaned = _UNSAFE_RUN.sub("-", base).strip("-.")
    cleaned = re.sub(r"-+\.", ".", cleaned)
    if ".." in cleaned or not _SAFE_NAME.match(cleaned):
        raise BankError("bank-bad-filename",
                        "filename has no safe form",
                        hint="use letters, digits, '.', '-' or '_'")
    stem, dot, ext = cleaned.rpartition(".")
    if not dot or not stem or f".{ext.lower()}" not in \
            allowed_extensions:
        raise BankError(
            "bank-bad-filename",
            "filename extension is not a statement type",
            hint="allowed: " + " ".join(allowed_extensions))
    return f"{stem}.{ext.lower()}"


def confined_download_path(organization: str, filename: object,
                           root: Path | None = None) -> Path:
    """organizations/<id>/import/<sanitised name>, verified confined.

    Creates import/ if needed. The resolved parent must be exactly
    the resolved import dir, so a symlinked filename cannot escape.
    """
    import_dir = organization_root(organization, root) / "import"
    import_dir.mkdir(parents=True, exist_ok=True)
    target = import_dir / sanitise_filename(filename)
    if target.resolve().parent != import_dir.resolve():
        raise BankError("bank-bad-filename",
                        "download target escapes the import directory")
    return target


def playwright_available() -> bool:
    """True if the playwright package is importable (no import)."""
    try:
        return importlib.util.find_spec("playwright") is not None
    except (ImportError, ValueError):
        return False


def _load_sync_playwright() -> Callable:
    try:
        module = importlib.import_module("playwright.sync_api")
    except ImportError:
        raise BankError(
            "bank-playwright-missing",
            "Playwright is not installed; bank download unavailable",
            hint="pip install 'aledger[download]' && "
                 "playwright install chromium") from None
    return module.sync_playwright


@dataclass(frozen=True)
class Selectors:
    """Generic login/export selectors; override per bank."""
    username: str = "input[type='text'], input[name*='user' i]"
    password: str = "input[type='password']"
    submit: str = "button[type='submit'], input[type='submit']"
    download: str = "a[href*='export' i], button:has-text('Export'), " \
                    "button:has-text('Download')"


@dataclass(frozen=True)
class DownloadRequest:
    url: str
    username: str
    organization: str
    filename: str | None = None  # else the browser's suggested name
    selectors: Selectors = Selectors()
    headless: bool = False  # headed: user handles MFA/CAPTCHA
    timeout_ms: int = 120_000


def _validate_request(request: DownloadRequest) -> None:
    parsed = urlparse(request.url or "")
    if parsed.scheme != "https" or not parsed.hostname \
            or parsed.username or parsed.password \
            or any(ord(c) < 32 for c in request.url):
        raise BankError(
            "bank-bad-url",
            "bank URL must be https://host with no embedded "
            "credentials",
            hint="pass --url https://your-bank.example/login")
    if not str(request.username or "").strip():
        raise BankError("bank-bad-url", "username is required")
    if request.filename is not None:
        sanitise_filename(request.filename)  # fail before prompting


def download_statement(
        request: DownloadRequest, *,
        password_provider: Callable[[str], str] = getpass.getpass,
        playwright_factory: Callable | None = None,
        root: Path | None = None) -> Path:
    """EXPERIMENTAL: log in and download one statement file.

    Order matters: validate, confirm Playwright exists, only then
    prompt for the password (getpass; never argv/stored/logged).
    Returns the confined path under organizations/<id>/import/.
    """
    _validate_request(request)
    factory = playwright_factory or _load_sync_playwright()
    password = password_provider(
        f"Password for {request.username} (never stored): ")
    if not password:
        raise BankError("bank-download-failed",
                        "no password entered; nothing attempted")
    sel = request.selectors
    try:
        with factory() as pw:
            browser = pw.chromium.launch(headless=request.headless)
            try:
                page = browser.new_page(accept_downloads=True)
                page.goto(request.url, timeout=request.timeout_ms)
                page.fill(sel.username, request.username)
                page.fill(sel.password, password)
                password = ""  # drop before any further I/O
                page.click(sel.submit)
                with page.expect_download(
                        timeout=request.timeout_ms) as info:
                    page.click(sel.download)
                download = info.value
                target = confined_download_path(
                    request.organization,
                    request.filename or download.suggested_filename,
                    root)
                download.save_as(str(target))
                return target
            finally:
                browser.close()
    except BankError:
        raise
    except Exception as exc:  # Playwright errors may echo page text
        raise BankError(
            "bank-download-failed",
            f"bank download failed ({type(exc).__name__}); the "
            "generic selectors may not match this bank",
            hint="retry headed and complete MFA, or download the "
                 "statement manually into import/") from None
    finally:
        password = ""
