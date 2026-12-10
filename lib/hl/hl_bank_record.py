"""hl_bank_record — guided browser config capture for bank downloads.

Opens a headed Playwright browser, walks the user through phases via
terminal prompts, captures CSS selectors and navigation steps as the
user interacts, and writes a replayable YAML config file compatible
with ``hl download``.

No CSS knowledge required.  The user simply clicks elements in the
browser and confirms each capture in the terminal.

Usage as library:
    from hl.hl_bank_record import record_mode

Usage from CLI:
    hl record --institution prosperity --account checking-0697
    hl record --dry-run
"""
from __future__ import annotations

import argparse
import dataclasses
import logging
import os
import re
import sys
import tempfile
import textwrap
from datetime import date
from pathlib import Path
from typing import Any

try:
    import yaml
    _HAS_YAML = True
except ImportError:          # pragma: no cover
    _HAS_YAML = False

from hl.hl_csv import setup_logging

__all__ = [
    "record_mode",
    "CapturedConfig",
    "extract_selector",
    "generate_config_yaml",
    "PlaywrightError",
    "RecordError",
    "main",
]

logger = logging.getLogger(__name__)

VERSION = "1.0.0"

from hl.hl_output import (  # noqa: E402
    IS_TTY as _IS_TTY, RED as _RED, GREEN as _GREEN, YELLOW as _YELLOW,
    BLUE as _BLUE, BOLD as _BOLD, DIM as _DIM, NC as _NC,
    info as _info, success as _success, warn as _warn, error as _error,
)


def _phase_header(phase: int, total: int, title: str) -> None:
    bar = "\u2550" * 56
    print()
    print(f"  {_BOLD}{bar}{_NC}")
    print(f"  {_BOLD}  Record Mode \u2014 Phase {phase}/{total}: "
          f"{title}{_NC}")
    print(f"  {_BOLD}{bar}{_NC}")
    print()


def _capture_ok(label: str) -> None:
    print(f"     {_GREEN}\u2713{_NC} Captured: {_BOLD}{label}{_NC}")


# ── Exceptions ───────────────────────────────────────────────────────


class RecordError(Exception):
    """Base exception for record mode operations."""


# ── Playwright availability ──────────────────────────────────────────

try:
    from playwright.sync_api import Error as PlaywrightError, sync_playwright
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


# ── Data model ───────────────────────────────────────────────────────


@dataclasses.dataclass
class CapturedConfig:
    """Holds all values captured during a record session."""

    bank_url: str = ""
    bank_date_format: str = "%m/%d/%Y"
    selectors: dict[str, str] = dataclasses.field(default_factory=dict)
    nav_steps: list[str] = dataclasses.field(default_factory=list)
    login_optional: bool = False

    def summary_rows(self) -> list[tuple[str, str]]:
        """Return key-value pairs for display, censoring sensitive data."""
        rows = [
            ("bank_url", self.bank_url),
            ("bank_date_format", self.bank_date_format),
        ]
        sel_order = [
            "username_field", "password_field", "login_button",
            "login_error",
            "mfa_field", "mfa_submit",
            "post_login_element",
            "begin_date", "end_date",
            "search_submit", "download_button",
            "download_format",
        ]
        _optional = ("mfa_field", "mfa_submit", "post_login_element",
                     "search_submit", "download_format")
        for key in sel_order:
            val = self.selectors.get(key)
            if val:
                rows.append((key, val))
            elif key in _optional:
                rows.append((key, "(none \u2014 skipped)"))
        for i, step in enumerate(self.nav_steps, 1):
            label = f"nav_step_{i}" if i > 1 else "nav_steps"
            rows.append((label, step))
        if not self.nav_steps:
            rows.append(("nav_steps", "(none \u2014 direct access)"))
        if self.login_optional:
            rows.append(("login_optional", "true"))
        return rows


# ── Selector extraction ──────────────────────────────────────────────


_BARE_TAG_AMBIGUOUS = frozenset({
    "a", "button", "span", "div", "li", "p", "td", "th", "label",
})

_GENERATED_ID_PATTERNS = [
    re.compile(r"^ember-\d+"),
    re.compile(r"^react-"),
    re.compile(r"^j_id[_:]"),
    re.compile(r"^ext-gen\d+"),
    re.compile(r"^_\d+$"),
    re.compile(r"^[a-f0-9]{8}-[a-f0-9]{4}-"),
]


def _is_generated_id(id_val: str) -> bool:
    """Return True if *id_val* looks auto-generated."""
    if len(id_val) > 40:
        return True
    return any(pat.search(id_val) for pat in _GENERATED_ID_PATTERNS)


def extract_selector(element_info: dict[str, Any]) -> str:
    """Generate the best CSS selector for an element.

    Uses a priority-ranked strategy:
    ``#id`` > ``[data-testid]`` > ``input[name]`` >
    ``[aria-label]`` > ``:has-text()`` > ``.class`` > tag fallback.

    Parameters
    ----------
    element_info : dict
        Keys: ``tag``, ``id``, ``name``, ``type``, ``classes``,
        ``text``, ``data_testid``, ``value``, ``aria_label``,
        ``frame``.

    Returns
    -------
    str
        CSS selector string.
    """
    tag = (element_info.get("tag") or "").lower()
    el_id = element_info.get("id") or ""
    name = element_info.get("name") or ""
    el_type = element_info.get("type") or ""
    classes = element_info.get("classes") or []
    text = (element_info.get("text") or "").strip()
    testid = element_info.get("data_testid") or ""
    value = element_info.get("value") or ""

    if el_id and not _is_generated_id(el_id):
        sel = f"#{el_id}"
        if tag in ("input", "select", "textarea"):
            sel = f"{tag}{sel}"
        logger.debug("Selector via id: %s", sel)
        return sel

    if testid:
        sel = f'[data-testid="{testid}"]'
        logger.debug("Selector via data-testid: %s", sel)
        return sel

    if name and tag in ("input", "select", "textarea"):
        sel = f"{tag}[name='{name}']"
        logger.debug("Selector via name attr: %s", sel)
        return sel

    aria_label = (element_info.get("aria_label") or "").strip()
    if aria_label and tag in ("button", "a", "input"):
        sel = f'{tag}[aria-label="{aria_label[:60]}"]'
        logger.debug("Selector via aria-label: %s", sel)
        return sel

    if text and tag in ("a", "button", "label", "span"):
        short = text[:40]
        sel = f'{tag}:has-text("{short}")'
        logger.debug("Selector via text: %s", sel)
        return sel

    if value and tag == "input":
        sel = f"{tag}[value='{value}']"
        if el_type:
            sel = f"{tag}[type='{el_type}'][value='{value}']"
        logger.debug("Selector via value: %s", sel)
        return sel

    stable_classes = [
        c for c in classes
        if not re.match(r"^(ng-|ember-|_|css-|sc-)", c)
        and not re.match(r"^[a-z]{1,3}\d{3,}", c)
    ]
    if stable_classes:
        cls_str = ".".join(stable_classes)
        sel = f"{tag}.{cls_str}" if tag else f".{cls_str}"
        logger.debug("Selector via classes: %s", sel)
        return sel

    if tag:
        parts = [tag]
        if el_type:
            parts.append(f"[type='{el_type}']")
        if name:
            parts.append(f"[name='{name}']")
        sel = "".join(parts)
        if sel == tag and tag in _BARE_TAG_AMBIGUOUS:
            href = element_info.get("href") or ""
            if tag == "a" and href:
                short_href = href[:60]
                sel = f'{tag}[href="{short_href}"]'
                logger.debug("Selector refined with href: %s",
                             sel)
                return sel
            logger.warning(
                "Bare '%s' selector is likely ambiguous "
                "— no text, id, class, or href to refine",
                tag)
        logger.debug("Selector fallback: %s", sel)
        return sel

    logger.warning("Could not determine selector from element info")
    return "*"


# ── JS click-capture snippet ────────────────────────────────────────


_JS_INSTALL_LISTENER = """\
(() => {
    window.__hl_record = null;
    const INTERACTIVE = new Set([
        'a', 'button', 'input', 'select', 'textarea',
    ]);
    const INTERACTIVE_ROLES = new Set([
        'button', 'link', 'menuitem', 'tab', 'option',
    ]);
    function bestTarget(el) {
        const tag = (el.tagName || '').toLowerCase();
        if (INTERACTIVE.has(tag)) return el;
        const role = (el.getAttribute('role') || '').toLowerCase();
        if (INTERACTIVE_ROLES.has(role)) return el;
        let cur = el.parentElement;
        for (let depth = 0; cur && depth < 4; depth++, cur = cur.parentElement) {
            const ptag = (cur.tagName || '').toLowerCase();
            if (INTERACTIVE.has(ptag)) return cur;
            const prole = (cur.getAttribute('role') || '').toLowerCase();
            if (INTERACTIVE_ROLES.has(prole)) return cur;
        }
        return el;
    }
    const handler = (e) => {
        const el = bestTarget(e.target);
        window.__hl_record = {
            tag: el.tagName ? el.tagName.toLowerCase() : '',
            id: el.id || null,
            name: el.getAttribute('name') || null,
            type: el.getAttribute('type') || null,
            classes: el.classList ? [...el.classList] : [],
            text: (el.textContent || '').trim().slice(0, 80),
            data_testid: el.getAttribute('data-testid') || null,
            value: el.getAttribute('value') || null,
            href: el.getAttribute('href') || null,
            aria_label: el.getAttribute('aria-label') || null,
            frame: el.ownerDocument !== document ? true : null,
        };
    };
    if (window.__hl_record_cleanup) {
        try { window.__hl_record_cleanup(); } catch(e) {}
    }
    document.addEventListener('click', handler, { capture: true });
    window.__hl_record_cleanup = () => {
        document.removeEventListener('click', handler, { capture: true });
    };
})();
"""

_JS_READ_CAPTURE = "() => window.__hl_record"

_JS_CLEAR_CAPTURE = "() => { window.__hl_record = null; }"


def _install_click_listener(page: Any) -> None:
    """Inject the click-capture JS into the current page."""
    try:
        page.evaluate(_JS_INSTALL_LISTENER)
        logger.debug("Click listener installed on %s",
                      _censor_url(page.url))
    except PlaywrightError as exc:
        logger.warning("Failed to install click listener: %s", exc)


def _read_captured_click(page: Any) -> dict[str, Any] | None:
    """Read the last captured click from the page, or None."""
    try:
        result = page.evaluate(_JS_READ_CAPTURE)
        if result:
            page.evaluate(_JS_CLEAR_CAPTURE)
        return result
    except PlaywrightError as exc:
        logger.debug("Failed to read captured click: %s", exc)
        return None


# ── Censoring helpers ────────────────────────────────────────────────


def _censor_url(url: str) -> str:
    """Remove query params that might contain tokens or session IDs."""
    if "?" in url:
        base, _ = url.split("?", 1)
        return base + "?<redacted>"
    return url


def _censor_value(key: str, value: str) -> str:
    """Censor sensitive config values for logging."""
    sensitive = {"bank_username", "username", "password"}
    if key.lower() in sensitive:
        if len(value) <= 2:
            return "***"
        return value[0] + "*" * (len(value) - 2) + value[-1]
    return value


# ── Interactive helpers ──────────────────────────────────────────────


def _prompt_enter(msg: str) -> str:
    """Print prompt and wait for user to press Enter. Return input."""
    try:
        return input(f"  {msg}").strip()
    except EOFError:
        return ""


def _prompt_choice(msg: str, choices: list[str]) -> str:
    """Prompt until user enters one of *choices* (case-insensitive)."""
    lower = [c.lower() for c in choices]
    while True:
        try:
            val = input(f"  {msg}").strip().lower()
        except EOFError:
            val = ""
        if val in lower:
            return val
        if val:
            valid = ", ".join(choices)
            print(f"  {_DIM}(enter one of: {valid}){_NC}")


def _capture_click_interactive(
    page: Any,
    label: str,
) -> str:
    """Guide user to click an element, return its CSS selector.

    Installs the JS listener, waits for Enter, reads the element info,
    and converts it to a selector.  Validates the selector matches
    exactly one element on the page.
    """
    _install_click_listener(page)
    _prompt_enter(f"Click the {_BOLD}{label}{_NC} field/button, "
                  f"then press Enter...  ")

    info = _read_captured_click(page)
    if not info:
        _warn(f"No click captured for {label}.")
        _prompt_enter("Try clicking again, then press Enter...  ")
        info = _read_captured_click(page)
    if not info:
        _warn(f"Still no click detected for {label}. "
              "Using placeholder selector.")
        logger.warning("No click captured for %s after two attempts",
                       label)
        return f"#{label.replace(' ', '-').lower()}"

    selector = extract_selector(info)
    logger.info("Captured %s: %s", label, selector)

    count = _validate_selector(page, selector)
    if count == 0:
        _warn(f"Selector '{selector}' matched 0 elements "
              "\u2014 may be stale after page change.")
    elif count > 1:
        refined = _refine_ambiguous(page, selector, info)
        if refined and refined != selector:
            new_count = _validate_selector(page, refined)
            if 0 < new_count < count:
                _warn(f"Selector '{selector}' matched "
                      f"{count} elements \u2014 "
                      f"auto-refined to '{refined}' "
                      f"({new_count}).")
                selector = refined
            else:
                _warn(f"Selector '{selector}' matched "
                      f"{count} elements "
                      "\u2014 may be ambiguous.")
        else:
            _warn(f"Selector '{selector}' matched {count} "
                  "elements \u2014 may be ambiguous.")

    _capture_ok(selector)
    return selector


def _refine_ambiguous(
    page: Any,
    selector: str,
    info: dict[str, Any],
) -> str | None:
    """Try to make an ambiguous selector more specific.

    When the JS-captured ``text`` was empty but the clicked element
    actually has visible text on the page, query the live DOM via
    Playwright and build a ``:has-text()`` refinement.  Also tries
    ``href`` for ``<a>`` tags.

    Returns the refined selector, or *None* if no refinement found.
    """
    tag = (info.get("tag") or "").lower()
    if not tag:
        return None

    try:
        loc = page.locator(selector).first
        live_text = (loc.text_content(timeout=2000) or "").strip()
    except PlaywrightError:
        live_text = ""

    if live_text and tag in ("a", "button", "span", "label"):
        short = live_text[:40]
        refined = f'{tag}:has-text("{short}")'
        logger.debug("Refine via live text: %s", refined)
        return refined

    if tag == "a":
        try:
            href = loc.get_attribute("href", timeout=2000) or ""
        except PlaywrightError:
            href = ""
        if href:
            short_href = href[:60]
            refined = f'{tag}[href="{short_href}"]'
            logger.debug("Refine via href: %s", refined)
            return refined

    return None


def _validate_selector(page: Any, selector: str) -> int:
    """Count how many elements match *selector* on the current page."""
    try:
        return page.locator(selector).count()
    except PlaywrightError as exc:
        logger.debug("Selector validation failed for '%s': %s",
                     selector, exc)
        return -1


# ── Phase functions ──────────────────────────────────────────────────


def _phase_bank_url(page: Any) -> str:
    """Phase 1: capture the bank's login URL."""
    _phase_header(1, 7, "Bank URL")
    print("  A browser window has opened.\n")
    print("  Navigate to your bank's login page,")
    print("  then press Enter here.\n")
    resp = _prompt_enter("(or paste the URL and press Enter): ")
    if resp and resp.startswith("http"):
        logger.info("User provided URL directly: %s",
                     _censor_url(resp))
        try:
            page.goto(resp, timeout=30_000)
            page.wait_for_load_state("networkidle", timeout=30_000)
        except PlaywrightError as exc:
            _warn(f"Navigation failed: {exc}")
            logger.warning("goto failed for user-provided URL: %s",
                           exc)
    url = page.url
    logger.info("Bank URL captured: %s", _censor_url(url))
    if not url.startswith("https"):
        _warn("URL is not HTTPS \u2014 credentials may be insecure.")
    _capture_ok(url)
    return url


def _phase_login_fields(
    page: Any,
) -> tuple[dict[str, str], bool]:
    """Phase 2: capture login form selectors."""
    _phase_header(2, 7, "Login Fields")
    print("  Click on each field IN ORDER. After each click,")
    print("  press Enter here to confirm.\n")

    selectors: dict[str, str] = {}

    print(f"  1. Click the {_BOLD}USERNAME{_NC} field...")
    selectors["username_field"] = _capture_click_interactive(
        page, "USERNAME")

    print(f"\n  2. Click the {_BOLD}PASSWORD{_NC} field...")
    selectors["password_field"] = _capture_click_interactive(
        page, "PASSWORD")

    print(f"\n  3. Click the {_BOLD}LOGIN/SUBMIT{_NC} button...")
    selectors["login_button"] = _capture_click_interactive(
        page, "LOGIN BUTTON")

    print(f"\n  Now log in normally (type credentials and submit).")
    _prompt_enter("Press Enter when you reach the next page...  ")

    login_optional = False
    try:
        loc = page.locator(selectors["username_field"])
        if loc.count() > 0 and loc.first.is_visible(timeout=2000):
            logger.debug("Login form still visible after submit")
        else:
            login_optional = False
            logger.info("Login form no longer visible \u2014 login "
                        "succeeded or was skipped")
    except PlaywrightError:
        pass

    pre_url = selectors.get("_pre_login_url", "")
    post_url = page.url
    if pre_url and pre_url == post_url:
        _warn("Page URL did not change after login \u2014 "
              "check if login succeeded.")
    logger.info("Login phase complete (optional=%s)", login_optional)

    return selectors, login_optional


def _phase_mfa(page: Any) -> dict[str, str]:
    """Phase 3: optionally capture MFA field selectors."""
    _phase_header(3, 7, "MFA Challenge")
    print("  Did the bank present an MFA/2FA challenge?\n")
    choice = _prompt_choice(
        "[y] Yes  [n] No  [?] ", ["y", "n"])

    if choice == "n":
        logger.info("MFA phase skipped by user")
        return {}

    selectors: dict[str, str] = {}
    print(f"\n  Click the {_BOLD}MFA CODE INPUT{_NC} field...")
    selectors["mfa_field"] = _capture_click_interactive(
        page, "MFA CODE INPUT")

    print(f"\n  Click the {_BOLD}MFA SUBMIT{_NC} button...")
    selectors["mfa_submit"] = _capture_click_interactive(
        page, "MFA SUBMIT")

    print("\n  Complete the MFA challenge now.")
    _prompt_enter("Press Enter when done...  ")
    logger.info("MFA phase complete, selectors captured")
    return selectors


def _phase_post_login(page: Any) -> dict[str, str]:
    """Phase 4: optionally capture a post-login verification element."""
    _phase_header(4, 7, "Post-Login Verification")
    print("  Does this bank sometimes show CAPTCHA picture")
    print("  puzzles or SMS/OTP challenges after login?\n")
    choice = _prompt_choice(
        "[y] Yes  [n] No  [?] ", ["y", "n"])

    if choice == "n":
        logger.info("Post-login verification skipped by user")
        return {}

    print(f"\n  Click an element that is {_BOLD}ONLY visible on the")
    print(f"  accounts/dashboard page{_NC} (e.g. an account link")
    print("  or dashboard heading). This confirms login succeeded.")
    sel = _capture_click_interactive(
        page, "POST-LOGIN ELEMENT")
    logger.info("Post-login element captured")
    return {"post_login_element": sel}


def _phase_navigation(page: Any) -> list[str]:
    """Phase 5: capture navigation steps to the export page."""
    _phase_header(5, 7, "Navigate to Export Page")
    print("  You're now logged in. Navigate to the page where you")
    print("  can export/download transactions as CSV.\n")
    print("  Click each link or button to get there. After EACH")
    print("  click, press Enter here so the recorder captures it.\n")
    print(f"  {_DIM}(type 'd' and Enter when you're on the "
          f"export page){_NC}\n")

    steps: list[str] = []
    step_num = 0

    while True:
        step_num += 1
        _install_click_listener(page)
        resp = _prompt_enter(
            f"Click step {step_num} (or 'd' if done): ")

        if resp.lower() == "d":
            break

        info = _read_captured_click(page)
        if not info:
            _warn("No click captured. Try again or type 'd' to finish.")
            step_num -= 1
            continue

        selector = extract_selector(info)
        logger.info("Nav step %d: %s", step_num, selector)

        count = _validate_selector(page, selector)
        if count == 0:
            _warn(f"Selector '{selector}' matched 0 elements "
                  "\u2014 page may have already navigated.")
        elif count > 1:
            _warn(f"Selector '{selector}' matched {count} elements.")

        steps.append(selector)
        _capture_ok(f"Step {step_num}: {selector}")

    logger.info("Navigation phase complete (%d steps)", len(steps))
    if steps:
        print(f"\n     {_GREEN}\u2713{_NC} Navigation complete "
              f"({len(steps)} step{'s' if len(steps) != 1 else ''} "
              f"captured)")
    else:
        print(f"\n     {_GREEN}\u2713{_NC} No navigation steps "
              f"needed (direct access)")
    return steps


_DATE_FORMATS = {
    "1": ("%m/%d/%Y", "MM/DD/YYYY"),
    "2": ("%d/%m/%Y", "DD/MM/YYYY"),
    "3": ("%Y-%m-%d", "YYYY-MM-DD"),
}


def _phase_export_fields(page: Any) -> tuple[dict[str, str], str]:
    """Phase 6: capture date inputs, download button, date format."""
    _phase_header(6, 7, "Export Page Fields")
    print("  You should now be on the export/download page.\n")

    selectors: dict[str, str] = {}

    print(f"  1. Click the {_BOLD}START DATE{_NC} field...")
    selectors["begin_date"] = _capture_click_interactive(
        page, "START DATE")

    print(f"\n  2. Click the {_BOLD}END DATE{_NC} field...")
    selectors["end_date"] = _capture_click_interactive(
        page, "END DATE")

    print("\n  3. What date format does this bank use?\n")
    for key, (_, label) in _DATE_FORMATS.items():
        default = " (default)" if key == "1" else ""
        print(f"     [{key}] {label}{default}")
    print("     [4] Custom (you type the strftime pattern)")
    print()

    fmt_choice = _prompt_choice("[?] ", ["1", "2", "3", "4", ""])
    if not fmt_choice or fmt_choice == "1":
        date_format = "%m/%d/%Y"
    elif fmt_choice in _DATE_FORMATS:
        date_format = _DATE_FORMATS[fmt_choice][0]
    else:
        custom = _prompt_enter("strftime pattern (e.g. %m-%d-%Y): ")
        if custom:
            try:
                date.today().strftime(custom)
                date_format = custom
            except ValueError:
                _warn(f"Invalid strftime pattern '{custom}', "
                      "using default %m/%d/%Y")
                date_format = "%m/%d/%Y"
        else:
            date_format = "%m/%d/%Y"
    logger.info("Date format: %s", date_format)

    print(f"\n  4. Does this bank require clicking a "
          f"{_BOLD}SEARCH / SUBMIT{_NC} button")
    print("     after filling in dates, before the download "
          "link appears?")
    print("     (Some banks filter results first, then show "
          "a download link.)\n")
    search_choice = _prompt_choice(
        "[y] Yes  [n] No (default)  [?] ",
        ["y", "n", ""])
    if search_choice == "y":
        print(f"\n     Click the {_BOLD}SEARCH/SUBMIT{_NC} "
              "button...")
        selectors["search_submit"] = _capture_click_interactive(
            page, "SEARCH/SUBMIT BUTTON")
    else:
        selectors["search_submit"] = ""
        logger.debug("No search_submit step needed")

    print(f"\n  5. Click the {_BOLD}DOWNLOAD/EXPORT{_NC} button...")
    selectors["download_button"] = _capture_click_interactive(
        page, "DOWNLOAD/EXPORT BUTTON")

    print(f"\n  6. Does clicking Download open a "
          f"{_BOLD}DROPDOWN{_NC} where you must pick a format")
    print("     (e.g. Spreadsheet, CSV)?\n")
    fmt_choice = _prompt_choice(
        "[y] Yes  [n] No (default)  [?] ",
        ["y", "n", ""])
    if fmt_choice == "y":
        print(f"\n     Click the {_BOLD}DOWNLOAD FORMAT{_NC} "
              "option (e.g. Spreadsheet)...")
        selectors["download_format"] = _capture_click_interactive(
            page, "DOWNLOAD FORMAT")
    else:
        selectors["download_format"] = ""
        logger.debug("No download_format step needed")

    print(f"\n  7. Is there a visible {_BOLD}login error{_NC} "
          f"message element?")
    print("     (used to detect failed logins on replay)\n")
    choice = _prompt_choice(
        "[y] Yes, I can click it  [n] No / Skip  [?] ",
        ["y", "n"])
    if choice == "y":
        selectors["login_error"] = _capture_click_interactive(
            page, "LOGIN ERROR")
    else:
        selectors["login_error"] = ".error-message"
        logger.debug("Using default login_error selector")

    return selectors, date_format


def _phase_review(
    config: CapturedConfig,
    output_path: Path,
    dry_run: bool,
    institution: str,
    account: str,
) -> Path | None:
    """Phase 7: display summary and write config file."""
    _phase_header(7, 7, "Review & Save")

    rows = config.summary_rows()
    max_key = max(len(r[0]) for r in rows)
    print("  Captured configuration:\n")
    for key, val in rows:
        display_val = _censor_value(key, val)
        print(f"    {_BOLD}{key:<{max_key}}{_NC}  {display_val}")
    print()
    print(f"  Output file: {_BOLD}{output_path}{_NC}")
    print()

    if dry_run:
        _info("Dry run \u2014 printing YAML to stdout:\n")
        yaml_content = generate_config_yaml(
            config, institution, account)
        print(yaml_content)
        logger.info("Dry run complete, no file written")
        return None

    choice = _prompt_choice(
        "[w] Write config file  [q] Quit without saving  [?] ",
        ["w", "q"])

    if choice == "q":
        _info("Exiting without saving.")
        logger.info("User chose not to save config")
        return None

    yaml_content = generate_config_yaml(config, institution, account)
    written = _write_config_atomic(output_path, yaml_content)
    if written:
        _success(f"Config written to {written}")
        print()
        cfg_rel = written.relative_to(Path.cwd()) \
            if written.is_relative_to(Path.cwd()) else written
        print("  To download transactions:")
        print(f"    hl download --begin {date.today():%Y-%m-%d} "
              f"--config {cfg_rel}")
        logger.info("Config written to %s", written)
    return written


# ── Config generation ────────────────────────────────────────────────


def _yaml_quote(val: str) -> str:
    """Quote a value for safe embedding in hand-formatted YAML.

    If the value contains double quotes (e.g. Playwright ``:has-text()``
    selectors), use single quotes.  Otherwise use double quotes.
    Values containing both quote types get double quotes with inner
    doubles escaped as ``\"``.
    """
    if '"' not in val:
        return f'"{val}"'
    if "'" not in val:
        return f"'{val}'"
    return '"' + val.replace('"', '\\"') + '"'


def generate_config_yaml(
    config: CapturedConfig,
    institution: str,
    account: str,
) -> str:
    """Render CapturedConfig as a YAML string.

    Produces the same schema consumed by
    ``hl_bank_download._load_bank_config_yaml()``.  Uses string
    formatting (not ``yaml.dump()``) for clean, human-readable output
    with comments matching the project style.

    Parameters
    ----------
    config : CapturedConfig
        The captured configuration data.
    institution : str
        Institution short name (for header comment).
    account : str
        Account short name (for header comment).

    Returns
    -------
    str
        Complete YAML file content.
    """
    lines = [
        f"# Bank download config for {institution} \u2014 {account}",
        f"# Generated by: hl record",
        f"# Date: {date.today():%Y-%m-%d}",
        "#",
        "# Usage:",
        "#   hl download --begin YYYY-MM-DD "
        "--config <this-file>",
        "# ---",
        "",
        "download:",
        f'  bank_url: {_yaml_quote(config.bank_url)}',
        f"  bank_username: \"\"",
        f'  bank_date_format: {_yaml_quote(config.bank_date_format)}',
    ]

    if config.login_optional:
        lines.append("  login_optional: true")

    lines.append("")
    lines.append("  selectors:")

    sel_order = [
        "username_field", "password_field", "login_button",
        "login_error",
        "mfa_field", "mfa_submit",
        "post_login_element",
        "begin_date", "end_date",
        "search_submit", "download_button",
        "download_format",
    ]

    for key in sel_order:
        val = config.selectors.get(key)
        if val:
            lines.append(f'    {key}: {_yaml_quote(val)}')

    lines.append("")
    lines.append("  nav_steps:")
    if config.nav_steps:
        for step in config.nav_steps:
            lines.append(f'    - {_yaml_quote(step)}')
    else:
        lines.append("    []")

    lines.append("")
    return "\n".join(lines)


# ── File writing ─────────────────────────────────────────────────────


def _write_config_atomic(path: Path, content: str) -> Path | None:
    """Write *content* to *path* atomically (tempfile + rename).

    Creates parent directories as needed.  If *path* already exists,
    backs it up with a ``.bak`` suffix before overwriting.
    """
    path = path.resolve()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        _error(f"Cannot create directory {path.parent}: {exc}")
        logger.error("mkdir failed for %s: %s", path.parent, exc)
        return None

    if path.exists():
        bak = path.with_suffix(path.suffix + ".bak")
        try:
            path.rename(bak)
            _info(f"Existing config backed up to {bak.name}")
            logger.info("Backed up %s to %s", path, bak)
        except OSError as exc:
            _warn(f"Could not back up existing file: {exc}")
            logger.warning("Backup failed: %s", exc)

    try:
        fd, tmp_path = tempfile.mkstemp(
            dir=str(path.parent),
            prefix=".hl_record_",
            suffix=".yaml.tmp",
        )
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
        os.rename(tmp_path, str(path))
        logger.info("Atomic write complete: %s", path)
        return path
    except OSError as exc:
        _error(f"Failed to write config to {path}: {exc}")
        logger.error("Write failed for %s: %s", path, exc)
        try:
            os.unlink(tmp_path)
        except OSError:
            logger.debug("Failed to remove temp file %s", tmp_path, exc_info=True)
        return None


# ── Project root ─────────────────────────────────────────────────────


def _find_project_root() -> Path:
    """Walk up from module location to find the project root."""
    here = Path(__file__).resolve().parent
    candidate = here.parent.parent
    if (candidate / "main.journal").is_file():
        return candidate
    return Path.cwd()


# ── Name validation ──────────────────────────────────────────────────


_SAFE_NAME = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]*$")


def _validate_name(value: str, label: str) -> str:
    """Validate institution/account name for filesystem safety."""
    value = value.strip()
    if not value:
        raise ValueError(f"{label} cannot be empty")
    if not _SAFE_NAME.match(value):
        raise ValueError(
            f"{label} '{value}' contains invalid characters. "
            "Use only letters, numbers, dots, hyphens, and "
            "underscores."
        )
    if ".." in value or "/" in value or "\\" in value:
        raise ValueError(
            f"{label} '{value}' contains path separators"
        )
    return value


# ── Main orchestrator ────────────────────────────────────────────────


def record_mode(
    institution: str = "",
    account: str = "",
    output_config: Path | None = None,
    timeout: int = 60,
    slow_mo: int = 100,
    dry_run: bool = False,
) -> Path | None:
    """Run guided browser config capture.

    Opens a headed browser, walks the user through 7 phases via
    terminal prompts, captures selectors and navigation steps, and
    writes a YAML config file.

    Parameters
    ----------
    institution : str
        Short name for the bank (e.g. "prosperity").
    account : str
        Short name for the account (e.g. "checking-0697").
    output_config : Path, optional
        Override the default output path.
    timeout : int
        Seconds to wait for page navigations (default 60).
    slow_mo : int
        Milliseconds of delay between browser actions (default 100).
    dry_run : bool
        Preview generated YAML without writing to disk.

    Returns
    -------
    Path or None
        Path to the written config file, or None if dry_run or user
        cancelled.

    Raises
    ------
    RecordError
        If the browser cannot be launched or a critical failure occurs.
    """
    _require_playwright()

    if not sys.stdin.isatty():
        _error("Record mode requires an interactive terminal.")
        raise SystemExit(1)

    if not institution:
        raw = _prompt_enter("Institution short name "
                            "(e.g. prosperity): ")
        institution = raw

    if not account:
        raw = _prompt_enter("Account short name "
                            "(e.g. checking-0697): ")
        account = raw

    try:
        institution = _validate_name(institution, "Institution")
        account = _validate_name(account, "Account")
    except ValueError as exc:
        _error(str(exc))
        return None

    logger.info("Record mode starting for %s/%s",
                _censor_value("institution", institution),
                _censor_value("account", account))

    if output_config:
        out_path = Path(output_config).resolve()
    else:
        root = _find_project_root()
        out_path = root / "etc" / institution / f"{account}.yaml"

    pw = browser = context = page = None
    config = CapturedConfig()

    try:
        _info("Launching browser...")
        logger.debug("Launching Playwright (slow_mo=%d, timeout=%d)",
                     slow_mo, timeout)
        pw = sync_playwright().start()
        browser = pw.chromium.launch(headless=False, slow_mo=slow_mo)
        context = browser.new_context(
            viewport={"width": 1280, "height": 900},
        )
        page = context.new_page()
        page.set_default_timeout(timeout * 1000)
        _success("Browser ready.")

        config.bank_url = _phase_bank_url(page)

        login_sels, login_optional = _phase_login_fields(page)
        config.selectors.update(login_sels)
        config.login_optional = login_optional

        mfa_sels = _phase_mfa(page)
        config.selectors.update(mfa_sels)

        post_login_sels = _phase_post_login(page)
        config.selectors.update(post_login_sels)

        config.nav_steps = _phase_navigation(page)

        export_sels, date_fmt = _phase_export_fields(page)
        config.selectors.update(export_sels)
        config.bank_date_format = date_fmt

        result = _phase_review(
            config, out_path, dry_run, institution, account)
        return result

    except KeyboardInterrupt:
        print("\n")
        _warn("Recording interrupted.")
        logger.info("Record mode interrupted by user (Ctrl-C)")

        if config.bank_url or config.selectors:
            print()
            choice = _prompt_choice(
                "Save partial config? [y/n] ", ["y", "n"])
            if choice == "y":
                yaml_content = generate_config_yaml(
                    config, institution, account)
                written = _write_config_atomic(out_path, yaml_content)
                if written:
                    _success(f"Partial config saved to {written}")
                return written
        return None

    except RecordError as exc:
        _error(str(exc))
        logger.error("Record mode failed: %s", exc)
        return None

    except (PlaywrightError, OSError, TimeoutError) as exc:
        _error(f"Unexpected error: {exc}")
        logger.error("Unexpected error in record mode", exc_info=True)
        return None

    finally:
        logger.debug("Cleaning up browser resources")
        if context:
            try:
                context.close()
            except (OSError, RuntimeError, ValueError):
                logger.debug("Error closing context", exc_info=True)
        if browser:
            try:
                browser.close()
            except (OSError, RuntimeError, ValueError):
                logger.debug("Error closing browser", exc_info=True)
        if pw:
            try:
                pw.stop()
            except (OSError, RuntimeError, ValueError):
                logger.debug("Error stopping playwright",
                             exc_info=True)


# ── CLI ──────────────────────────────────────────────────────────────


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="hl record",
        description=(
            "Guided browser session that captures selectors and "
            "navigation steps for a bank, then writes a replayable "
            "config file for hl download."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            examples:
              hl record --institution prosperity --account checking-0697
              hl record --dry-run
              hl record --output-config etc/mybank.yaml

            The generated config file works directly with hl download:
              hl download --begin 2026-03-01 --config etc/prosperity/checking-0697.yaml
        """),
    )
    p.add_argument(
        "--institution", default="",
        help="Institution short name (e.g. prosperity)",
    )
    p.add_argument(
        "--account", default="",
        help="Account short name (e.g. checking-0697)",
    )
    p.add_argument(
        "--output-config", metavar="PATH", default=None,
        help="Override default config output path",
    )
    p.add_argument(
        "--timeout", type=int, default=60, metavar="SEC",
        help="Page navigation timeout in seconds (default: 60)",
    )
    p.add_argument(
        "--slow-mo", type=int, default=100, metavar="MS",
        help="Delay between browser actions in ms (default: 100)",
    )
    p.add_argument(
        "--dry-run", action="store_true",
        help="Run capture but print YAML instead of writing file",
    )
    p.add_argument(
        "-v", "--verbose", action="store_true",
        help="Enable debug-level logging",
    )
    p.add_argument(
        "--version", action="version",
        version=f"hl record v{VERSION}",
    )
    return p


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    setup_logging(__name__, verbose=args.verbose)

    logger.info("hl record v%s starting", VERSION)

    out_cfg = Path(args.output_config) if args.output_config else None

    try:
        result = record_mode(
            institution=args.institution,
            account=args.account,
            output_config=out_cfg,
            timeout=args.timeout,
            slow_mo=args.slow_mo,
            dry_run=args.dry_run,
        )
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 1
    except KeyboardInterrupt:
        print("\nAborted.", file=sys.stderr)
        return 130

    return 0 if result is not None or args.dry_run else 1


if __name__ == "__main__":
    sys.exit(main())
