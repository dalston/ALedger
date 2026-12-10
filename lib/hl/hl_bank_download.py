"""hl_bank_download — automated bank CSV export via Playwright.

Downloads transaction CSV from a bank's online banking portal for a
given date range.  Password is prompted interactively on every run;
it is never stored on disk.

All bank-specific details (URLs, CSS selectors, navigation steps) are
configurable via ``etc/import.yaml``, CLI arguments, or interactive
prompts — so the tool works with any bank website.

Usage as library:
    from hl.hl_bank_download import download_csv

Usage from CLI:
    hl download --begin 2026-03-01
    hl download --begin 2026-03-01 --headless
    hl download --begin 2026-03-01 --dry-run -v
"""
from __future__ import annotations

import argparse
import getpass
import json
import logging
import os
import subprocess
import sys
import textwrap
from datetime import date, datetime
from pathlib import Path
from typing import Any, Optional

try:
    import yaml
    _HAS_YAML = True
except ImportError:          # pragma: no cover
    _HAS_YAML = False

from hl.hl_csv import setup_logging
from hl.hl_import_config import build_download_filename

__all__ = [
    "download_csv",
    "BankDownloadError",
    "LoginError",
    "ExportError",
    "PlaywrightError",
    "load_bank_config",
    "_display_available",
    "_load_institutions",
    "_prompt_select",
    "_prompt_date",
    "_notify_desktop",
    "_await_push_mfa",
    "main",
]

logger = logging.getLogger(__name__)

VERSION = "1.0.0"

from hl.hl_output import info as _info, success as _success, warn as _warn, error as _error  # noqa: E402


def _display_available() -> bool:
    """Return True if a graphical display is likely available."""
    if sys.platform in ('darwin', 'win32'):
        return True
    return bool(
        os.environ.get('DISPLAY')
        or os.environ.get('WAYLAND_DISPLAY')
    )

# ── Exceptions ────────────────────────────────────────────────────────


class BankDownloadError(Exception):
    """Base exception for bank download operations."""


class LoginError(BankDownloadError):
    """Authentication failed — bad credentials or account locked."""


class ExportError(BankDownloadError):
    """CSV export could not be completed."""


# ── Playwright availability ───────────────────────────────────────────

try:
    from playwright.sync_api import (
        Browser,
        BrowserContext,
        Error as PlaywrightError,
        Page,
        Playwright,
        sync_playwright,
    )
    _HAS_PLAYWRIGHT = True
except ImportError:
    _HAS_PLAYWRIGHT = False
    PlaywrightError = Exception  # type: ignore[assignment,misc]


def _require_playwright() -> None:
    if not _HAS_PLAYWRIGHT:
        _error("Playwright is required but not installed.")
        print(file=sys.stderr)
        print("  Install with:", file=sys.stderr)
        print("    pip install playwright", file=sys.stderr)
        print("    playwright install chromium", file=sys.stderr)
        raise SystemExit(1)


# ── Default selectors (placeholders) ─────────────────────────────────

DEFAULT_SELECTORS: dict[str, str] = {
    "username_field": "#username",
    "password_field": "#password",
    "login_button": "#login-submit",
    "mfa_field": "#otp-input",
    "mfa_submit": "#otp-submit",
    "post_login_element": "",
    "push_mfa_element": "",
    "begin_date": "#start-date",
    "end_date": "#end-date",
    "search_submit": "",
    "download_button": "#export-csv",
    "download_format": "",
    "login_error": ".error-message",
}

DEFAULT_NAV_STEPS: list[str] = []


# ── Project root ──────────────────────────────────────────────────────


def _find_project_root() -> str:
    here = os.path.dirname(os.path.abspath(__file__))
    candidate = os.path.normpath(os.path.join(here, "..", ".."))
    if os.path.isfile(os.path.join(candidate, "main.journal")):
        return candidate
    return os.getcwd()


# ── Config loading ────────────────────────────────────────────────────


def _load_bank_config_yaml(config_path: str) -> dict[str, Any]:
    """Load bank download configuration from a YAML import config."""
    if not _HAS_YAML:
        return {}
    try:
        with open(config_path, "r", encoding="utf-8") as fh:
            ydata = yaml.safe_load(fh) or {}
    except (yaml.YAMLError, OSError) as exc:
        logger.debug("Failed to load download config: %s", exc)
        return {}

    dl = ydata.get("download", {})
    if not isinstance(dl, dict):
        dl = {}

    config_ref = dl.get("config")
    if isinstance(config_ref, str) and config_ref:
        ref_path = os.path.join(os.path.dirname(config_path), config_ref)
        if os.path.isfile(ref_path):
            logger.debug("Config delegation: %s -> %s", config_path, ref_path)
            return _load_bank_config_yaml(ref_path)
        logger.warning("Config reference not found: %s", ref_path)

    selectors = dict(DEFAULT_SELECTORS)
    raw_sel = dl.get("selectors", {})
    if isinstance(raw_sel, dict):
        selectors.update(raw_sel)

    raw_nav = dl.get("nav_steps", [])
    nav_steps = list(raw_nav) if isinstance(raw_nav, list) else list(DEFAULT_NAV_STEPS)

    return {
        "bank_url": str(dl.get("bank_url", "")),
        "bank_username": str(dl.get("bank_username", "")),
        "bank_date_format": str(dl.get("bank_date_format", "%m/%d/%Y")),
        "selectors": selectors,
        "nav_steps": nav_steps,
        "output_dir": str(ydata.get("downloads_dir", "import")),
    }


def load_bank_config(config_path: str | None = None) -> dict[str, Any]:
    """Load bank download configuration from import.yaml.

    Returns a dict with:
        bank_url          – login page URL
        bank_username     – online banking username
        bank_date_format  – strftime format for date fields (e.g. %m/%d/%Y)
        selectors         – dict of CSS selectors
        nav_steps         – list of CSS selectors to click after login
        output_dir        – where to save downloaded CSV
    """
    if config_path is None:
        root = _find_project_root()
        config_path = os.path.join(root, "etc", "import.yaml")

    return _load_bank_config_yaml(config_path)


# ── Interactive prompts ───────────────────────────────────────────────


def _prompt_if_missing(value: str, label: str, secret: bool = False) -> str:
    """Return *value* if non-empty; otherwise prompt the user."""
    if value:
        return value
    if not sys.stdin.isatty():
        _error(f"{label} is required but stdin is not a TTY.")
        raise SystemExit(1)
    if secret:
        return getpass.getpass(f"{label}: ")
    return input(f"{label}: ").strip()


def _prompt_select(
    label: str,
    options: list[dict[str, str]],
    key: str = "id",
    display: str | None = None,
) -> str | None:
    """Present a numbered menu and return the selected item's *key* value.

    Each item in *options* is a dict.  *key* is the dict key whose value
    is returned.  *display* is an optional second key shown alongside
    (e.g. ``name``).  Returns ``None`` on cancel / empty input.

    When only one option exists it is auto-selected with an info message.
    """
    if not options:
        return None
    if len(options) == 1:
        choice = options[0][key]
        disp = options[0].get(display or "", "")
        if disp:
            _info(f"Auto-selected {label}: {choice} ({disp})")
        else:
            _info(f"Auto-selected {label}: {choice}")
        return choice
    if not sys.stdin.isatty():
        _error(f"{label} is required but stdin is not a TTY.")
        raise SystemExit(1)
    print(f"\n{label}:", file=sys.stderr)
    print(file=sys.stderr)
    for i, opt in enumerate(options, 1):
        disp = opt.get(display or "", "")
        if disp:
            print(f"  {i}) {opt[key]}  ({disp})", file=sys.stderr)
        else:
            print(f"  {i}) {opt[key]}", file=sys.stderr)
    print(file=sys.stderr)
    try:
        reply = input(
            f"Select [{1}-{len(options)}] (q to cancel): "
        ).strip()
    except (EOFError, KeyboardInterrupt):
        print(file=sys.stderr)
        return None
    if not reply or reply.lower() in ("q", "quit"):
        return None
    if reply.isdigit():
        idx = int(reply)
        if 1 <= idx <= len(options):
            return options[idx - 1][key]
        _error(f"Selection out of range: {idx}")
        return None
    for opt in options:
        if opt[key] == reply:
            return reply
    _error(f"Unknown selection: {reply}")
    return None


def _prompt_date(
    label: str, default: date | None = None,
) -> date | None:
    """Prompt for a date in YYYY-MM-DD format.  Returns None on cancel."""
    if not sys.stdin.isatty():
        _error(f"{label} is required but stdin is not a TTY.")
        raise SystemExit(1)
    if default is not None:
        prompt = f"{label} (YYYY-MM-DD) [{default}]: "
    else:
        prompt = f"{label} (YYYY-MM-DD): "
    try:
        reply = input(prompt).strip()
    except (EOFError, KeyboardInterrupt):
        print(file=sys.stderr)
        return None
    if not reply or reply.lower() in ("q", "quit"):
        if not reply and default is not None:
            return default
        return None
    try:
        return datetime.strptime(reply, "%Y-%m-%d").date()
    except ValueError:
        _error(f"Invalid date '{reply}' — expected YYYY-MM-DD")
        return None


def _last_transaction_date(
    ledger_account: str,
    journal_file: str | None = None,
) -> date | None:
    """Return the date of the last transaction for *ledger_account*.

    Runs ``hledger register`` and parses the last line.  Returns
    ``None`` when hledger is not installed, the account has no
    postings, or any error occurs.
    """
    if journal_file is None:
        root = _find_project_root()
        journal_file = os.path.join(root, "main.journal")
    cmd = [
        "hledger", "register",
        "-f", journal_file,
        f"acct:{ledger_account}",
        "-O", "csv",
    ]
    try:
        result = subprocess.run(
            cmd,
            capture_output=True, text=True, timeout=10,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0 or not result.stdout.strip():
        return None
    last_line = result.stdout.strip().splitlines()[-1]
    try:
        date_str = last_line.split(",")[1].strip('"')
        return datetime.strptime(date_str, "%Y-%m-%d").date()
    except (IndexError, ValueError):
        return None


def _load_institutions(
    config_path: str | None = None,
) -> dict[str, Any]:
    """Load the institutions registry from import.yaml.

    Returns a dict keyed by institution slug, each value containing
    ``name``, ``accounts`` (list of dicts), and any ``download`` block.
    Returns an empty dict when YAML is unavailable or the file is
    missing / unparseable.
    """
    if not _HAS_YAML:
        return {}
    if config_path is None:
        root = _find_project_root()
        config_path = os.path.join(root, "etc", "import.yaml")
    try:
        with open(config_path, "r", encoding="utf-8") as fh:
            ydata = yaml.safe_load(fh) or {}
    except (yaml.YAMLError, OSError) as exc:
        logger.debug("Failed to load institutions: %s", exc)
        return {}
    raw = ydata.get("institutions", {})
    if not isinstance(raw, dict):
        return {}
    return raw


# ── Browser helpers ───────────────────────────────────────────────────


def _launch_browser(
    headed: bool,
    slow_mo: int,
) -> tuple[Any, Any, Any, Any]:
    """Launch Chromium with a fresh ephemeral context."""
    _require_playwright()
    pw = sync_playwright().start()
    browser = pw.chromium.launch(headless=not headed, slow_mo=slow_mo)
    context = browser.new_context(
        accept_downloads=True,
        viewport={"width": 1280, "height": 800},
    )
    page = context.new_page()
    return pw, browser, context, page


def _navigate_to_login(page: Any, url: str, timeout: int) -> None:
    """Navigate to the bank's login page."""
    _info(f"Opening {url}")
    page.goto(url, timeout=timeout * 1000)
    page.wait_for_load_state("networkidle", timeout=timeout * 1000)


_PRE_LOGIN_TIMEOUT = 300


def _notify_desktop(title: str, body: str) -> None:
    """Send a desktop notification to alert the user.

    Uses ``notify-send`` on Linux, ``osascript`` on macOS.
    Failures are silently logged — notifications are best-effort.
    """
    try:
        if sys.platform == "darwin":
            subprocess.Popen(
                ["osascript", "-e",
                 f'display notification "{body}" '
                 f'with title "{title}"'],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        elif sys.platform.startswith("linux"):
            subprocess.Popen(
                ["notify-send", "--urgency=critical",
                 "--icon=dialog-password", title, body],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        logger.debug("Desktop notification sent: %s", title)
    except FileNotFoundError:
        logger.debug("Desktop notification tool not found")
    except OSError as exc:
        logger.debug("Desktop notification failed: %s", exc)


def _await_push_mfa(
    page: Any,
    selectors: dict[str, str],
    headed: bool,
    timeout: int,
) -> None:
    """Wait for a push-notification MFA approval.

    Some banks send a push notification to the user's phone and
    show a "we sent you a notification" page.  The user approves
    on their device and the page auto-advances.

    Uses the ``push_mfa_element`` selector to detect this page,
    and ``post_login_element`` to confirm it resolved.
    """
    push_sel = selectors.get("push_mfa_element", "")
    if not push_sel:
        return

    try:
        if not page.is_visible(push_sel, timeout=5000):
            logger.debug("No push-MFA page detected.")
            return
    except (OSError, PlaywrightError):
        logger.debug("No push-MFA page detected.")
        return

    logger.info("Push-MFA challenge detected (selector: %s)",
                push_sel)

    if not headed:
        raise LoginError(
            "Bank is waiting for push-notification approval "
            "but the browser is headless.  Re-run without "
            "--headless so the page can advance after approval."
        )

    _warn("Bank sent a push notification to your device.")
    print("  Approve the login on your phone or tablet.",
          file=sys.stderr)
    print(f"  Waiting up to {_HUMAN_PAUSE_TIMEOUT // 60} minutes "
          "for approval...", file=sys.stderr)

    _notify_desktop(
        "Bank Login — Push MFA",
        "Approve the login request on your phone.",
    )

    landing_sel = selectors.get("post_login_element", "")
    wait_sel = landing_sel if landing_sel else push_sel

    try:
        if landing_sel:
            page.wait_for_selector(
                landing_sel, state="visible",
                timeout=_HUMAN_PAUSE_TIMEOUT * 1000)
        else:
            page.wait_for_selector(
                push_sel, state="hidden",
                timeout=_HUMAN_PAUSE_TIMEOUT * 1000)
    except PlaywrightError as exc:
        logger.error("Push-MFA never resolved after %ds: %s",
                     _HUMAN_PAUSE_TIMEOUT, exc)
        raise LoginError(
            f"Timed out waiting for push-MFA approval "
            f"({_HUMAN_PAUSE_TIMEOUT}s)."
        ) from exc

    _success("Push-MFA approved — continuing.")
    logger.info("Push-MFA challenge resolved.")


def _await_pre_login_challenge(
    page: Any,
    selectors: dict[str, str],
    headed: bool,
    timeout: int,
) -> None:
    """Wait for the user to clear a pre-login challenge if present.

    Some banks show a "verify you are human" checkbox, CAPTCHA, or
    bot-detection interstitial *before* the login form appears.
    If the login form is already visible, this is a no-op.
    Otherwise, in headed mode, the user is prompted to resolve
    the challenge manually.
    """
    user_sel = selectors.get("username_field", "")
    if not user_sel:
        return

    try:
        page.wait_for_selector(
            user_sel, state="visible", timeout=8000)
        logger.debug("Login form visible immediately — "
                     "no pre-login challenge.")
        return
    except PlaywrightError:
        logger.debug("Login form not visible immediately", exc_info=True)

    if not headed:
        raise LoginError(
            "Login form not visible — the bank may be showing "
            "a CAPTCHA or bot-detection page.  "
            "Re-run without --headless to complete it manually."
        )

    print(file=sys.stderr)
    _warn("Login form not yet visible — the bank may be "
          "showing a CAPTCHA or bot check.")
    print("  Complete the challenge in the browser window.",
          file=sys.stderr)
    print(f"  Waiting up to {_PRE_LOGIN_TIMEOUT // 60} minutes "
          "for you to finish...", file=sys.stderr)
    logger.info("Waiting for pre-login challenge to clear "
                "(looking for: %s, timeout: %ds)",
                user_sel, _PRE_LOGIN_TIMEOUT)

    _notify_desktop(
        "Bank Login — Challenge Detected",
        "Complete the CAPTCHA or bot check in the browser.",
    )

    try:
        page.wait_for_selector(
            user_sel, state="visible",
            timeout=_PRE_LOGIN_TIMEOUT * 1000)
    except PlaywrightError as exc:
        logger.error("Login form never appeared after %ds: %s",
                     _PRE_LOGIN_TIMEOUT, exc)
        raise LoginError(
            f"Timed out waiting for pre-login challenge "
            f"({_PRE_LOGIN_TIMEOUT}s).  The login form was "
            f"never detected."
        ) from exc

    _success("Pre-login challenge cleared — continuing.")
    logger.info("Pre-login challenge resolved, login form "
                "now visible.")


def _login(
    page: Any,
    username: str,
    password: str,
    selectors: dict[str, str],
    timeout: int,
) -> None:
    """Fill credentials and submit the login form.

    If the bank redirected past the login page (e.g. auto-auth or
    saved session), the username field won't be present.  In that case
    we skip login entirely and let the caller continue.
    """
    user_sel = selectors["username_field"]
    try:
        login_wait_ms = max(timeout * 1000, 10000)
        page.wait_for_selector(
            user_sel, state="visible", timeout=login_wait_ms)
        visible = True
    except PlaywrightError:
        visible = False

    if not visible:
        _info("Login form not found — already authenticated, skipping login.")
        return

    _info("Logging in...")
    page.fill(user_sel, username)
    page.fill(selectors["password_field"], password)
    page.click(selectors["login_button"])
    page.wait_for_load_state("networkidle", timeout=timeout * 1000)

    error_sel = selectors.get("login_error", "")
    if error_sel:
        try:
            if page.is_visible(error_sel, timeout=2000):
                raise LoginError(
                    "Login failed — check username and password."
                )
        except LoginError:
            raise
        except OSError as exc:
            logger.debug("Error checking login status: %s", exc)

    _success("Login successful.")


def _handle_mfa(page: Any, selectors: dict[str, str], timeout: int) -> None:
    """If the bank presents an MFA challenge, prompt for the code."""
    mfa_sel = selectors.get("mfa_field", "")
    if not mfa_sel:
        return
    try:
        if not page.is_visible(mfa_sel, timeout=3000):
            logger.debug("No MFA challenge detected.")
            return
    except OSError:
        logger.debug("No MFA challenge detected.")
        return

    print(file=sys.stderr)
    _warn("Bank is requesting a verification code.")
    print("  Check your phone or email for the one-time code.", file=sys.stderr)

    _notify_desktop(
        "Bank Login — Verification Code",
        "Enter the one-time code from your phone or email.",
    )

    code = input("  Enter verification code: ").strip()

    if not code:
        raise LoginError("MFA code is required but was not provided.")

    page.fill(mfa_sel, code)
    mfa_submit = selectors.get("mfa_submit", "")
    if mfa_submit:
        page.click(mfa_submit)
    page.wait_for_load_state("networkidle", timeout=timeout * 1000)
    _success("MFA code accepted.")


_HUMAN_PAUSE_TIMEOUT = 300


def _await_human_challenge(
    page: Any,
    selectors: dict[str, str],
    headed: bool,
    timeout: int,
) -> None:
    """Wait for the user to complete any CAPTCHA or extra verification.

    Some banks intermittently present picture-puzzle CAPTCHAs or
    SMS one-time-password challenges after login.  When a
    ``post_login_element`` selector is configured, this function
    checks whether that element is already visible (no challenge
    active) or waits for the human to resolve the challenge in
    the headed browser.

    The function also validates that the configured selector
    actually exists on the page before assuming a challenge is
    present.  If the login form is gone and a nav step or other
    dashboard element is reachable, login succeeded normally.

    Parameters
    ----------
    page : playwright Page
        The current browser page.
    selectors : dict
        CSS selector map — uses ``post_login_element``.
    headed : bool
        Whether the browser is running visibly.
    timeout : int
        General page timeout in seconds (used for the initial
        quick check; the human wait uses a fixed 5-minute window).
    """
    landing_sel = selectors.get("post_login_element", "")
    if not landing_sel:
        logger.debug("No post_login_element configured, skipping "
                     "human-challenge check.")
        return

    try:
        page.wait_for_selector(
            landing_sel, state="visible", timeout=8000)
        logger.debug("Post-login element visible immediately — "
                     "no challenge detected.")
        return
    except PlaywrightError:
        logger.debug("Post-login element not visible immediately", exc_info=True)

    login_sel = selectors.get("username_field", "")
    login_still_visible = False
    if login_sel:
        try:
            login_still_visible = page.is_visible(login_sel)
        except PlaywrightError:
            logger.debug("Failed to check login form visibility", exc_info=True)

    if login_still_visible:
        logger.debug("Login form still visible — page may not "
                     "have advanced yet; not a challenge.")
        return

    if _page_looks_like_dashboard(page, selectors):
        logger.debug("Dashboard content detected — login "
                     "succeeded, no challenge present.")
        return

    if not headed:
        raise LoginError(
            "Bank appears to require human verification "
            "(CAPTCHA / OTP) but the browser is headless.  "
            "Re-run without --headless so you can complete "
            "the challenge manually."
        )

    print(file=sys.stderr)
    _warn("Bank is requesting additional verification.")
    print("  Complete the CAPTCHA or enter the SMS code "
          "in the browser window.", file=sys.stderr)
    print(f"  Waiting up to {_HUMAN_PAUSE_TIMEOUT // 60} minutes "
          "for you to finish...", file=sys.stderr)
    logger.info("Waiting for human to resolve challenge "
                "(selector: %s, timeout: %ds)",
                landing_sel, _HUMAN_PAUSE_TIMEOUT)
    _notify_desktop(
        "Bank Login \u2014 Verification Required",
        "Complete the CAPTCHA or SMS challenge in the browser.",
    )

    try:
        page.wait_for_selector(
            landing_sel, state="visible",
            timeout=_HUMAN_PAUSE_TIMEOUT * 1000)
    except PlaywrightError as exc:
        logger.error("Post-login element never appeared after "
                     "%ds: %s", _HUMAN_PAUSE_TIMEOUT, exc)
        raise LoginError(
            f"Timed out waiting for human verification "
            f"({_HUMAN_PAUSE_TIMEOUT}s).  The expected landing "
            f"page element was never detected."
        ) from exc

    _success("Verification complete — continuing.")
    logger.info("Human challenge resolved, post-login element "
                "now visible.")


def _page_looks_like_dashboard(
    page: Any,
    selectors: dict[str, str],
) -> bool:
    """Heuristic: check if the page has moved past login.

    Returns True if the URL changed away from the login page or
    if a nav-step element is visible — evidence that login
    succeeded without a challenge.
    """
    url = page.url.lower()
    login_keywords = ("signin", "sign-in", "login", "log-in", "auth")
    if not any(kw in url for kw in login_keywords):
        return True
    return False


def _navigate_to_export(
    page: Any,
    nav_steps: list[str],
    timeout: int,
) -> None:
    """Click through navigation steps from dashboard to export page."""
    if not nav_steps:
        logger.debug("No navigation steps defined — assuming already on export page.")
        return

    for i, selector in enumerate(nav_steps, 1):
        logger.debug("Nav step %d: clicking %s", i, selector)
        page.wait_for_selector(
            selector, state="visible", timeout=timeout * 1000,
        )
        page.click(selector)
        try:
            page.wait_for_load_state(
                "networkidle", timeout=5000,
            )
        except PlaywrightError:
            logger.debug(
                "Nav step %d: networkidle wait skipped "
                "(likely a dropdown or client-side toggle).", i,
            )

    _info(f"Navigated to export page ({len(nav_steps)} steps).")


def _set_dates_and_download(
    page: Any,
    begin: date,
    end: date,
    date_format: str,
    selectors: dict[str, str],
    output_dir: Path,
    timeout: int,
    dry_run: bool,
    filename_prefix: str = "",
    institution_name: str = "",
    account_name: str = "",
) -> Path | None:
    """Fill in the date range, trigger CSV export, and save the file."""
    begin_str = begin.strftime(date_format)
    end_str = end.strftime(date_format)

    _info(f"Date range: {begin_str} — {end_str}")

    page.fill(selectors["begin_date"], begin_str)
    page.fill(selectors["end_date"], end_str)

    search_sel = selectors.get("search_submit", "")
    if search_sel:
        _info("Clicking search/submit button...")
        page.click(search_sel)
        page.wait_for_load_state(
            "networkidle", timeout=timeout * 1000,
        )
        _info("Search results loaded.")

    if dry_run:
        _info("Dry run — stopping before download.")
        return None

    _info("Starting download...")
    fmt_sel = selectors.get("download_format", "")
    dl_btn_sel = selectors["download_button"]
    if fmt_sel:
        _info("Clicking download button...")
        page.wait_for_selector(
            dl_btn_sel, state="visible", timeout=timeout * 1000,
        )
        page.click(dl_btn_sel)
        _info("Clicking format option...")
        page.wait_for_selector(
            fmt_sel, state="visible", timeout=timeout * 1000,
        )
        fmt_loc = page.locator(fmt_sel)
        fmt_count = fmt_loc.count()
        if fmt_count > 1:
            logger.warning(
                "download_format selector '%s' matched %d "
                "elements — using first visible match. "
                "Re-run 'hl record' to capture a more "
                "specific selector.",
                fmt_sel, fmt_count)
        with page.expect_download(
            timeout=timeout * 1000,
        ) as download_info:
            fmt_loc.first.click(no_wait_after=True)
    else:
        _info("Clicking download button...")
        page.wait_for_selector(
            dl_btn_sel, state="visible", timeout=timeout * 1000,
        )
        with page.expect_download(
            timeout=timeout * 1000,
        ) as download_info:
            page.click(dl_btn_sel, no_wait_after=True)
    download = download_info.value

    output_dir.mkdir(parents=True, exist_ok=True)
    suggested = download.suggested_filename
    if institution_name and account_name:
        dest_name = build_download_filename(
            institution_name, account_name,
            begin.strftime('%Y-%m-%d'), end.strftime('%Y-%m-%d'),
            suggested,
        )
        dest = output_dir / dest_name
    elif filename_prefix:
        dest = output_dir / f"{filename_prefix}-{suggested}"
    else:
        dest = output_dir / suggested
    download.save_as(str(dest))

    size = dest.stat().st_size
    _success(f"Downloaded: {dest} ({size:,} bytes)")
    return dest


def _cleanup(pw: Any, browser: Any, context: Any) -> None:
    """Close browser and discard session."""
    try:
        context.close()
    except (OSError, RuntimeError, ValueError):
        logger.debug("Error closing browser context", exc_info=True)
    try:
        browser.close()
    except (OSError, RuntimeError, ValueError):
        logger.debug("Error closing browser", exc_info=True)
    try:
        pw.stop()
    except (OSError, RuntimeError, ValueError):
        logger.debug("Error stopping playwright", exc_info=True)


# ── Public API ────────────────────────────────────────────────────────


def download_csv(
    username: str,
    password: str,
    begin: date,
    end: date,
    bank_url: str,
    output_dir: Path,
    selectors: dict[str, str] | None = None,
    nav_steps: list[str] | None = None,
    date_format: str = "%m/%d/%Y",
    headed: bool = False,
    slow_mo: int = 0,
    timeout: int = 30,
    dry_run: bool = False,
    filename_prefix: str = "",
    institution_name: str = "",
    account_name: str = "",
) -> Path | None:
    """Log into bank, export CSV for date range, return path to file.

    Parameters
    ----------
    username : str
        Online banking username.
    password : str
        Online banking password (never stored).
    begin, end : date
        Date range for the CSV export.
    bank_url : str
        Login page URL.
    output_dir : Path
        Directory to save the downloaded CSV.
    selectors : dict, optional
        CSS selectors for page elements.  Missing keys fall back to
        ``DEFAULT_SELECTORS``.
    nav_steps : list of str, optional
        CSS selectors to click (in order) to navigate from the
        dashboard to the export page.
    date_format : str
        ``strftime`` format for date input fields (default ``%m/%d/%Y``).
    headed : bool
        Run browser visibly (useful for MFA or debugging).
    slow_mo : int
        Milliseconds of delay between Playwright actions.
    timeout : int
        Seconds to wait for page navigations.
    dry_run : bool
        Navigate to the export page but don't download.
    filename_prefix : str
        Prefix to prepend to the downloaded filename (e.g. config
        file stem).  Empty string means no prefix.

    Returns
    -------
    Path or None
        Path to the downloaded CSV, or ``None`` if *dry_run* is True.

    Raises
    ------
    LoginError
        If authentication fails.
    ExportError
        If the CSV download cannot be completed.
    """
    _require_playwright()

    sels = dict(DEFAULT_SELECTORS)
    if selectors:
        sels.update(selectors)

    steps = nav_steps if nav_steps is not None else list(DEFAULT_NAV_STEPS)

    pw = browser = context = None
    try:
        pw, browser, context, page = _launch_browser(headed, slow_mo)
        _navigate_to_login(page, bank_url, timeout)
        _await_pre_login_challenge(page, sels, headed, timeout)
        _login(page, username, password, sels, timeout)
        _handle_mfa(page, sels, timeout)
        _await_push_mfa(page, sels, headed, timeout)
        _await_human_challenge(page, sels, headed, timeout)
        _navigate_to_export(page, steps, timeout)
        result = _set_dates_and_download(
            page, begin, end, date_format, sels, output_dir, timeout, dry_run,
            filename_prefix=filename_prefix,
            institution_name=institution_name,
            account_name=account_name,
        )
        return result
    except BankDownloadError:
        raise
    except KeyboardInterrupt:
        raise
    except (PlaywrightError, OSError, TimeoutError) as exc:
        raise ExportError(
            f"Unexpected error during bank download: {exc}\n"
            f"Ensure a display is available or remove --headless."
        ) from exc
    finally:
        if context is not None:
            _cleanup(pw, browser, context)


# ── CLI ───────────────────────────────────────────────────────────────


def _parse_date(s: str) -> date:
    """Parse YYYY-MM-DD."""
    try:
        return datetime.strptime(s, "%Y-%m-%d").date()
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"Invalid date '{s}' — expected YYYY-MM-DD"
        )


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="hl download",
        description="Download a CSV transaction export from online banking.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            examples:
              hl download --begin 2026-03-01
              hl download --begin 2026-02-01 --end 2026-02-28
              hl download --begin 2026-03-01 --headless
              hl download --begin 2026-03-01 --dry-run -v
              hl download --record
              hl download --record --institution prosperity --account checking

            Bank-specific settings (URL, selectors, navigation) are read
            from etc/import.yaml.  Any missing required value is prompted
            interactively.

            The password is NEVER stored — it is prompted on every run.

            configuration (etc/import.yaml under download:):
              bank_url           login page URL
              bank_username      online banking username
              bank_date_format   strftime format for date inputs (%m/%d/%Y)
              selectors          dict of CSS selectors (see docs)
              nav_steps          list of CSS selectors to click
                                 after login to reach the export page
        """),
    )
    p.add_argument(
        "--begin", type=_parse_date, default=None,
        help="Start date (YYYY-MM-DD, required unless --record)",
    )
    p.add_argument(
        "--record", action="store_true",
        help="Launch guided record mode to capture bank selectors",
    )
    p.add_argument(
        "--institution", default=None,
        help="Institution name for record mode config file",
    )
    p.add_argument(
        "--account", default=None,
        help="Account name for record mode config file",
    )
    p.add_argument(
        "--end", type=_parse_date, default=None,
        help="End date (YYYY-MM-DD, default: today)",
    )
    p.add_argument(
        "--output", metavar="DIR", default=None,
        help="Download directory (default: import/)",
    )
    p.add_argument(
        "--url", default=None,
        help="Bank login URL (overrides config)",
    )
    p.add_argument(
        "--username", default=None,
        help="Bank username (overrides config)",
    )
    p.add_argument(
        "--date-format", default=None,
        help="Date format for bank fields (overrides config, e.g. %%m/%%d/%%Y)",
    )
    p.add_argument(
        "--selectors", default=None,
        help="JSON string of CSS selectors (overrides config)",
    )
    p.add_argument(
        "--nav-steps", default=None,
        help="JSON array of nav-step selectors (overrides config)",
    )
    p.add_argument(
        "--headless", action="store_true",
        help="Run browser without visible window",
    )
    p.add_argument(
        "--slow-mo", type=int, default=0, metavar="MS",
        help="Delay between browser actions in milliseconds",
    )
    p.add_argument(
        "--timeout", type=int, default=30, metavar="SEC",
        help="Page navigation timeout in seconds (default: 30)",
    )
    p.add_argument(
        "--dry-run", action="store_true",
        help="Log in and navigate but don't download",
    )
    p.add_argument(
        "--config", metavar="PATH", default=None,
        help="Path to import.yaml config file",
    )
    p.add_argument(
        "-v", "--verbose", action="store_true",
        help="Enable debug-level logging",
    )
    p.add_argument(
        "--version", action="version", version=f"hl download v{VERSION}",
    )
    return p


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    setup_logging(__name__, verbose=args.verbose)
    headed = not args.headless and _display_available()

    if args.record:
        try:
            from hl.hl_bank_record import record_mode
        except ImportError:
            _error("Record mode requires hl_bank_record module.")
            return 1
        return record_mode(
            institution=args.institution,
            account=args.account,
            timeout=args.timeout,
            slow_mo=args.slow_mo,
            dry_run=args.dry_run,
        )

    # ── Interactive institution / account selection ───────────────
    institutions = _load_institutions(args.config)

    if not args.institution and institutions:
        inst_options = [
            {"id": slug, "name": info.get("name", slug)}
            for slug, info in institutions.items()
            if not slug.startswith("#")
        ]
        selected = _prompt_select(
            "Institution", inst_options, key="id", display="name",
        )
        if selected is None:
            _error("No institution selected.")
            return 1
        args.institution = selected

    inst_data = institutions.get(args.institution or "", {})
    inst_accounts = inst_data.get("accounts", [])

    if not args.account and inst_accounts:
        selected = _prompt_select(
            "Account", inst_accounts, key="id", display="name",
        )
        if selected is None:
            _error("No account selected.")
            return 1
        args.account = selected

    acct_info = next(
        (a for a in inst_accounts if a.get("id") == args.account),
        None,
    )

    # ── Interactive begin-date prompt ─────────────────────────────
    if args.begin is None:
        default_begin: date | None = None
        ledger_acct = (acct_info or {}).get("ledger_account", "")
        acct_journal = (acct_info or {}).get("journal_file", "")
        if acct_journal:
            acct_journal = os.path.join(_find_project_root(), acct_journal)
        if ledger_acct:
            default_begin = _last_transaction_date(
                ledger_acct,
                journal_file=acct_journal or None,
            )
            if default_begin is not None:
                logger.debug(
                    "Last transaction for %s: %s",
                    ledger_acct, default_begin,
                )
        prompted = _prompt_date("Begin date", default=default_begin)
        if prompted is None:
            _error("--begin is required (unless using --record)")
            return 1
        args.begin = prompted

    _require_playwright()

    # ── Config resolution (per-institution YAML → default) ────────
    config_path = args.config
    if config_path is None and args.institution and args.account:
        root = _find_project_root()
        config_filename = (
            (acct_info or {}).get("config_file")
            or f"{args.account}.yaml"
        )
        candidate = os.path.join(
            root, "etc", args.institution, config_filename)
        if os.path.isfile(candidate):
            config_path = candidate
            logger.debug("Using institution config: %s", candidate)
        else:
            logger.debug(
                "Institution config not found: %s", candidate)

    cfg = load_bank_config(config_path)
    config_stem = Path(config_path).stem if config_path else ""

    dl_block = inst_data.get("download", {})
    if not isinstance(dl_block, dict):
        dl_block = {}

    bank_url = (
        args.url
        or os.environ.get("BANK_URL", "")
        or dl_block.get("bank_url", "")
        or cfg["bank_url"]
    )
    bank_url = _prompt_if_missing(bank_url, "Bank login URL")

    username = (
        args.username
        or os.environ.get("BANK_USERNAME", "")
        or dl_block.get("bank_username", "")
        or cfg["bank_username"]
    )
    username = _prompt_if_missing(username, "Bank username")

    if not sys.stdin.isatty():
        _error("Password must be entered interactively (stdin is not a TTY).")
        return 1
    password = getpass.getpass("Bank password: ")
    if not password:
        _error("Password is required.")
        return 1

    date_format = (
        args.date_format
        or dl_block.get("bank_date_format", "")
        or cfg["bank_date_format"]
    )

    selectors = dict(cfg["selectors"])
    raw_dl_sel = dl_block.get("selectors", {})
    if isinstance(raw_dl_sel, dict) and raw_dl_sel:
        selectors.update(raw_dl_sel)
    if args.selectors:
        try:
            selectors.update(json.loads(args.selectors))
        except json.JSONDecodeError:
            _error("--selectors is not valid JSON.")
            return 1

    nav_steps = list(cfg["nav_steps"])
    raw_dl_nav = dl_block.get("nav_steps")
    if isinstance(raw_dl_nav, list) and raw_dl_nav:
        nav_steps = list(raw_dl_nav)
    if args.nav_steps:
        try:
            nav_steps = json.loads(args.nav_steps)
        except json.JSONDecodeError:
            _error("--nav-steps is not valid JSON.")
            return 1

    end = args.end or date.today()
    if args.begin > end:
        _error(f"--begin ({args.begin}) is after --end ({end}).")
        return 1

    output_dir = Path(args.output or cfg["output_dir"])

    try:
        result = download_csv(
            username=username,
            password=password,
            begin=args.begin,
            end=end,
            bank_url=bank_url,
            output_dir=output_dir,
            selectors=selectors,
            nav_steps=nav_steps,
            date_format=date_format,
            headed=headed,
            slow_mo=args.slow_mo,
            timeout=args.timeout,
            dry_run=args.dry_run,
            filename_prefix=config_stem,
            institution_name=(
                (inst_data or {}).get('name', args.institution or '')
            ),
            account_name=(
                (acct_info or {}).get('name', args.account or '')
            ),
        )
    except LoginError as exc:
        _error(str(exc))
        return 1
    except ExportError as exc:
        _error(str(exc))
        return 1
    except KeyboardInterrupt:
        print("\nAborted.", file=sys.stderr)
        return 130
    finally:
        password = ""  # noqa: F841

    if result:
        print()
        _success(f"CSV ready for import: {result}")
        print()
        print("  Next steps:")
        print(f"    hl import -f {result}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
