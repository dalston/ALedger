"""web.util — shared helpers: balances + multipart parsing + token check."""
from __future__ import annotations

import hmac

from ..core.paths import journal_file
from ..journal import parse_file

__all__ = ["balances", "parse_multipart", "token_ok"]


def token_ok(headers, token: str) -> bool:
    """Bearer header OR aledger-token cookie matches, timing-safe.
    Cookie exists so a browser can log in once (POST /login) and
    then navigate normally; API clients keep using Bearer."""
    auth = headers.get("Authorization", "")
    if auth.startswith("Bearer ") and hmac.compare_digest(
            auth[7:], token):
        return True
    for part in headers.get("Cookie", "").split(";"):
        part = part.strip()
        if part.startswith("aledger-token=") and hmac.compare_digest(
                part[len("aledger-token="):], token):
            return True
    return False


def balances(organization: str, account_prefix: str = ""
             ) -> dict[str, dict[str, str]]:
    """Balances per account AND commodity. Never sums across commodities
    (a USD + BTC + ILS account has three separate balances)."""
    path = journal_file(organization)
    if not path.is_file():
        return {}
    from decimal import Decimal
    sums: dict[tuple[str, str], Decimal] = {}
    for txn in parse_file(path):
        for p in txn.postings:
            if p.money is None:
                continue
            if account_prefix and not p.account.startswith(account_prefix):
                continue
            key = (p.account, p.money.commodity)
            sums[key] = sums.get(key, Decimal(0)) + p.money.amount
    out: dict[str, dict[str, str]] = {}
    for (account, commodity), total in sorted(sums.items()):
        out.setdefault(account, {})[commodity] = str(total)
    return out


def parse_multipart(body: bytes, boundary: bytes
                    ) -> tuple[dict[str, str], dict[str, tuple[str, bytes]]]:
    """Minimal multipart/form-data parser (stdlib only).

    Returns (fields, files): fields[name] = text value,
    files[name] = (filename, content bytes)."""
    fields: dict[str, str] = {}
    files: dict[str, tuple[str, bytes]] = {}
    sep = b"--" + boundary
    for part in body.split(sep)[1:]:
        part = part.strip(b"\r\n")
        if not part or part == b"--":
            continue
        head, _, content = part.partition(b"\r\n\r\n")
        headers: dict[str, str] = {}
        for line in head.decode("utf-8", "replace").split("\r\n"):
            if ":" in line:
                k, v = line.split(":", 1)
                headers[k.strip().lower()] = v.strip()
        disp = headers.get("content-disposition", "")
        attrs: dict[str, str] = {}
        for chunk in disp.split(";"):
            chunk = chunk.strip()
            if "=" in chunk:
                k, v = chunk.split("=", 1)
                attrs[k.strip()] = v.strip().strip('"')
        name = attrs.get("name", "")
        if "filename" in attrs:
            files[name] = (attrs["filename"], content)
        elif name:
            fields[name] = content.decode("utf-8", "replace")
    return fields, files
