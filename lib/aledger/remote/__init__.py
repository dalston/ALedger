"""remote — workstation HTTP client for the ALedger container API.

Purpose: client (reads plus token-gated import) talking to
  `aledger web` over HTTP with a Bearer token. Stdlib only (urllib).
Inputs: base URL (arg > ALEDGER_URL env > http://127.0.0.1:8080),
  token (arg > ALEDGER_WEB_TOKEN env > $ALEDGER_DATA/config/.web-token).
Outputs: plain dicts/lists; money as Decimal parsed from JSON strings,
  never float.
Invariants:
  - No token is ever printed/logged in full; masked to last 4 chars.
  - Errors are actionable: connection refused names `docker compose up`,
    401 names the token sources, 403 names the cross-household denial.
  - import_csv() POSTs to the token-gated /api/import endpoint; the
    server runs the same import_csv pipeline as the CLI.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from decimal import Decimal
from pathlib import Path

__all__ = ["RemoteClient", "RemoteError", "mask_token",
           "DEFAULT_BASE_URL", "resolve_base_url", "resolve_token"]

DEFAULT_BASE_URL = "http://127.0.0.1:8080"


class RemoteError(Exception):
    """Actionable remote failure. str() is safe to show the user.

    ``code`` is a key of core.errors.ERROR_CODES, so the CLI can
    report it as ``aledger: <code>: <message> (hint: ...)``.
    """

    def __init__(self, message: str, code: str = "remote-error"):
        super().__init__(message)
        self.code = code


def mask_token(token: str | None) -> str:
    """Last 4 chars only, e.g. '…ab12'; '(none)' when unset."""
    if not token:
        return "(none)"
    return f"…{token[-4:]}" if len(token) > 4 else "…****"


def resolve_base_url(explicit: str | None = None) -> str:
    """Explicit arg wins, then ALEDGER_URL, then the localhost default."""
    return (explicit or os.environ.get("ALEDGER_URL", "").strip()
            or DEFAULT_BASE_URL)


def resolve_token(explicit: str | None = None,
                  data_root: Path | None = None) -> str | None:
    """Explicit arg wins, then ALEDGER_WEB_TOKEN, then the per-install
    token file $ALEDGER_DATA/config/.web-token (0600). Never creates
    a token here — that is the server's job (core.config.web_token)."""
    if explicit:
        return explicit
    env = os.environ.get("ALEDGER_WEB_TOKEN", "").strip()
    if env:
        return env
    root = data_root or Path(os.environ.get("ALEDGER_DATA", "").strip()
                             or str(Path.home() / ".aledger"))
    token_file = root / "config" / ".web-token"
    if token_file.is_file():
        return token_file.read_text(encoding="utf-8").strip() or None
    return None


def _money(obj):
    """Convert amount strings in a balance/transactions payload to
    Decimal. Keys named 'amount' or balance values (dict of str->str)
    become Decimal; everything else passes through."""
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k == "amount" and isinstance(v, str):
                out[k] = Decimal(v)
            elif k == "balances" and isinstance(v, dict):
                out[k] = {a: {c: Decimal(s) for c, s in by.items()}
                          for a, by in v.items()}
            else:
                out[k] = _money(v)
        return out
    if isinstance(obj, list):
        return [_money(v) for v in obj]
    return obj


class RemoteClient:
    """Thin client for the ALedger web API. One instance per base URL."""

    def __init__(self, base_url: str | None = None,
                 token: str | None = None,
                 timeout: int = 10):
        self.base_url = resolve_base_url(base_url).rstrip("/")
        self.token = resolve_token(token)
        self.timeout = timeout

    # -- low level -----------------------------------------------------
    def _request(self, method: str, path: str,
                 body: bytes | None = None,
                 content_type: str | None = None) -> dict | list:
        url = f"{self.base_url}{path}"
        req = urllib.request.Request(url, data=body, method=method)
        if self.token:
            req.add_header("Authorization", f"Bearer {self.token}")
        if content_type:
            req.add_header("Content-Type", content_type)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = json.loads(exc.read()).get("error", "")
            except Exception:  # noqa: BLE001 — best-effort detail
                pass
            if exc.code == 401:
                raise RemoteError(
                    "unauthorized (401): token missing or wrong — check "
                    "ALEDGER_WEB_TOKEN or $ALEDGER_DATA/config/.web-token "
                    f"(token in use ends {mask_token(self.token)})"
                    + (f": {detail}" if detail else ""),
                    code="remote-auth") from exc
            if exc.code == 403:
                raise RemoteError(
                    "forbidden (403): the token user may not access that "
                    "household — cross-household access is denied by the "
                    "server ACL"
                    + (f": {detail}" if detail else ""),
                    code="remote-forbidden") from exc
            if exc.code == 404:
                raise RemoteError(
                    f"not found (404): {method} {path} — the server has no "
                    "such endpoint"
                    + (f": {detail}" if detail else "")) from exc
            if exc.code == 501:
                raise RemoteError(
                    f"not implemented (501): {method} {path} — the server "
                    "has no such endpoint"
                    + (f": {detail}" if detail else "")) from exc
            raise RemoteError(
                f"server error ({exc.code}) on {method} {path}"
                + (f": {detail}" if detail else "")) from exc
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", exc)
            if "refused" in str(reason).lower():
                raise RemoteError(
                    f"connection refused to {self.base_url} — is the "
                    "container running? Run: docker compose up",
                    code="remote-unreachable") from exc
            raise RemoteError(
                f"could not reach {self.base_url}: {reason}") from exc

    def _get(self, path: str) -> dict:
        result = self._request("GET", path)
        assert isinstance(result, dict)
        return result

    # -- API -----------------------------------------------------------
    def health(self) -> dict:
        """GET /api/health (public on the server, no token needed)."""
        return self._get("/api/health")

    def balance(self, household: str | None = None) -> dict:
        """GET /api/balance. Balances are Decimal, per account+commodity."""
        path = "/api/balance"
        if household:
            path += f"?household={urllib.request.quote(household)}"
        return _money(self._get(path))

    def transactions(self, limit: int = 20,
                     household: str | None = None) -> dict:
        """GET /api/transactions, newest first. Amounts are Decimal."""
        qs = f"?limit={limit}"
        if household:
            qs += f"&household={urllib.request.quote(household)}"
        return _money(self._get(f"/api/transactions{qs}"))

    def households(self) -> list[dict]:
        """GET /api/households — households this token may access."""
        return self._get("/api/households")["households"]

    def check(self) -> dict:
        """Health + balance sanity in one call. Raises RemoteError if
        the server is unreachable, the token is wrong, or the household
        is denied."""
        health = self.health()
        bal = self.balance(health.get("household"))
        return {"status": health.get("status", "ok"),
                "household": health.get("household"),
                "transactions": health.get("transactions"),
                "balances": bal.get("balances", {})}

    def import_csv(self, csv_path: str | Path,
                   household: str | None = None) -> dict:
        """POST a CSV file (multipart) to the token-gated /api/import
        endpoint (editor/owner role). The server runs the same
        import_csv pipeline as the CLI and returns its counts."""
        path = Path(csv_path)
        if not path.is_file():
            raise RemoteError(f"no such file: {path}")
        boundary = "----aledger-remote-boundary"
        fields = []
        if household:
            fields.append((b'--' + boundary.encode(),
                           b'Content-Disposition: form-data; '
                           b'name="household"\r\n\r\n'
                           + household.encode()))
        fields.append((b'--' + boundary.encode(),
                       b'Content-Disposition: form-data; name="file"; '
                       b'filename="' + path.name.encode() + b'"\r\n'
                       b'Content-Type: text/csv\r\n\r\n'
                       + path.read_bytes()))
        body = b"\r\n".join(b"\r\n".join(part) for part in fields)
        body += b"\r\n--" + boundary.encode() + b"--\r\n"
        result = self._request(
            "POST", "/api/import", body=body,
            content_type=f"multipart/form-data; boundary={boundary}")
        assert isinstance(result, dict)
        return result
