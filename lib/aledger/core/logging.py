"""logging — redaction for every log/print path (web/cli/import).

Rules (non-negotiable):
  - NO passwords ever in logs: Authorization headers, Bearer tokens,
    ALEDGER_WEB_TOKEN, passwords in URLs (``user:pass@host``), query
    strings, and the values of any secret-looking env var.
  - NO specific financial data in logs: never transaction
    descriptions, amounts, account names, or journal contents. Log
    counts and ids only (``imported 25 rows, 3 duplicates``).

How it works: ``redact(text)`` scrubs a string before it reaches
stderr/stdout/a log file/a JSON error body. Every error path routes
through it (see core.errors.report_error / report_unexpected), and
every other print that could carry user input must call it.

Limits (documented, not hidden): redaction is pattern-based. It
catches secrets (structured: headers, URLs, ``key=value`` pairs),
currency-marked amounts, and ``assets:...``/``expenses:...`` style
account names. It CANNOT recognise a bare transaction description
(``WALMART``) in free text — so call sites must never pass journal
rows, CSV rows, or journal text to a log function in the first place.
Deliberate user-requested data output (import preview rows, budget
tables, ``/api/transactions`` JSON, ``remote transactions``) is NOT
a log: it shows the user their own data on demand and is out of
scope for redaction. Error messages, server logs, and diagnostics
are in scope and must never embed row/journal content.
"""
from __future__ import annotations

import os
import re
import sys

__all__ = ["redact", "safe_url", "log", "import_summary", "SECRET_KEYS"]

# Query/form/JSON keys whose value is always a secret.
SECRET_KEYS = ("password", "passwd", "pwd", "token", "api_key", "apikey",
               "access_token", "secret", "auth", "web_token")

_SECRET_KEY_ALT = "|".join(SECRET_KEYS)
_SECRET_ENV_RE = re.compile(
    r"(TOKEN|PASSWORD|PASSWD|SECRET|API[-_]?KEY|AUTH|PRIVATE[-_]?KEY|"
    r"CREDENTIAL)", re.IGNORECASE)

# Authorization: Bearer <anything> / Basic <anything> (any case).
_AUTH_HEADER_RE = re.compile(
    r"(Authorization\s*:\s*)(Bearer|Basic)\s+\S+", re.IGNORECASE)
# Bare "Bearer <token>" outside a header line.
_BEARER_RE = re.compile(r"\bBearer\s+[A-Za-z0-9._~+/-]{6,}", re.IGNORECASE)
# URL userinfo: scheme://user:pass@host  ->  scheme://user:***@host
# (and scheme://:pass@host -> scheme://***@host).
_URL_USERINFO_RE = re.compile(
    r"([A-Za-z][A-Za-z0-9+.-]*://)([^/\s:@]+):([^/\s:@]+)@")
_URL_BARE_PASS_RE = re.compile(
    r"([A-Za-z][A-Za-z0-9+.-]*://):([^/\s:@]+)@")
# key=value / key: value / "key": "value" for secret keys.
_SECRET_KV_RE = re.compile(
    r"((?:[\"']?)(" + _SECRET_KEY_ALT + r")(?:[\"']?)\s*[:=]\s*)"
    r"([\"']?)[^\s\"'&,;]+",
    re.IGNORECASE)
# ?password=x&token=y in a URL query string (value runs to & or end).
_SECRET_QS_RE = re.compile(
    r"([?&](" + _SECRET_KEY_ALT + r")=)[^&\s\"']*",
    re.IGNORECASE)
# env assignment form: ALEDGER_WEB_TOKEN=abc... (or export ...).
_SECRET_ENV_ASSIGN_RE = re.compile(
    r"\b(ALEDGER_WEB_TOKEN|ALEDGER_[A-Z_]*"
    r"(?:TOKEN|PASSWORD|SECRET|KEY))\s*=\s*\S+")
# Currency-marked amounts: $1,234.56, $90.41, 100.00 USD, 0.02 BTC.
_MONEY_RE = re.compile(
    r"\$\s?[\d,]+\.\d{2}\b|\b[\d,]+\.\d{2}\s?(?:USD|ILS|EUR|GBP|BTC)\b")
# hledger account names: assets:bank:checking, expenses:food:grocery.
_ACCOUNT_RE = re.compile(
    r"\b(?:assets|expenses|income|liabilities|equity)"
    r"(?::[A-Za-z0-9_-]+)+\b")


def _secret_env_values() -> list[str]:
    """Values of secret-looking env vars (len >= 8, to avoid
    clobbering ordinary words). Read live: env can change per run."""
    out = []
    for name, val in os.environ.items():
        if _SECRET_ENV_RE.search(name) and len(val) >= 8:
            out.append(val)
    return out


def redact(text: str | None) -> str:
    """Scrub secrets and financial data from ``text``.

    Idempotent (re-redacting changes nothing) and total: it returns
    a string that is safe to print to stderr, a log file, or a JSON
    error body. Non-string input is stringified first.
    """
    if text is None:
        return ""
    s = str(text)
    s = _AUTH_HEADER_RE.sub(lambda m: f"{m.group(1)}{m.group(2)} ***", s)
    s = _BEARER_RE.sub("Bearer ***", s)
    s = _URL_USERINFO_RE.sub(r"\1\2:***@", s)
    s = _URL_BARE_PASS_RE.sub(r"\1***@", s)
    s = _SECRET_QS_RE.sub(r"\1***", s)
    s = _SECRET_KV_RE.sub(
        lambda m: f"{m.group(1)}{m.group(3)}***", s)
    s = _SECRET_ENV_ASSIGN_RE.sub(
        lambda m: f"{m.group(1)}=***", s)
    # Any occurrence of a live secret env value (e.g. the web token
    # itself, pasted bare into a message).
    for val in _secret_env_values():
        if val in s:
            s = s.replace(val, "***")
    s = _MONEY_RE.sub("***", s)
    s = _ACCOUNT_RE.sub("<account>", s)
    return s


def safe_url(url: str) -> str:
    """A URL safe to log: no userinfo password, no secret query args."""
    return redact(url)


def log(message: str, *, verbose_only: bool = False) -> None:
    """Print a redacted diagnostic line to stderr.

    ``verbose_only=True`` prints only when verbose mode is on.
    This is the one funnel for diagnostics; never ``print`` a raw
    message that could carry user input, a URL, or a header.
    """
    from .errors import is_verbose  # local import: no import cycle
    if verbose_only and not is_verbose():
        return
    print(redact(message), file=sys.stderr, flush=True)


def import_summary(rows: int, imported: int, duplicates: int,
                   uncategorised: int) -> str:
    """Counts-only import summary. Never includes row content.

    Example: ``imported 25 rows, 3 duplicates skipped, 1
    uncategorised (28 rows read)``.
    """
    return (f"imported {imported} rows, {duplicates} duplicates skipped, "
            f"{uncategorised} uncategorised ({rows} rows read)")
