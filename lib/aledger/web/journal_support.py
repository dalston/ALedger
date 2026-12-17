"""web.journal_support — normalization + vim-wasm asset proxy
for web.journal_routes (keeps both modules under the cap)."""
from __future__ import annotations

import hashlib
import os
import sys
from pathlib import Path

from .journal_page import VIM_WASM_CDN, VIM_WASM_FILES

__all__ = ["archived_org", "norm_lint", "counts", "norm_tree",
           "vim_asset", "coded", "COOP_COEP", "log_counts"]

COOP_COEP = {
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Embedder-Policy": "require-corp",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
}
_proxy_cache: dict[str, bytes] = {}


def coded(handler, status, code, message, hint):
    handler._json(status, {"error": code, "code": code,
                           "message": message, "hint": hint})


def archived_org(relpath: str) -> bool:
    parts = relpath.replace("\\", "/").split("/")
    if len(parts) > 2 and parts[0] == "organizations":
        try:
            from ..org import is_archived
            return bool(is_archived(parts[1]))
        except Exception:
            return False
    return False


def norm_lint(items) -> list[dict]:
    out = []
    for it in items or []:
        if not isinstance(it, dict):
            continue
        out.append({
            "file": str(it.get("file") or it.get("relpath")
                        or ""),
            "line": int(it.get("line") or 1),
            "col": int(it.get("col") or it.get("column") or 1),
            "severity": str(it.get("severity") or "error"),
            "code": str(it.get("code") or "lint"),
            "message": str(it.get("message") or ""),
            "hint": str(it.get("hint") or "")})
    return out


def counts(items) -> dict:
    counts: dict[str, int] = {}
    for it in items:
        counts[it["severity"]] = counts.get(
            it["severity"], 0) + 1
    return counts


def log_counts(verb, path, items):
    print(f"aledger-web {verb} {path} lint={len(items)} "
          f"{counts(items)}", file=sys.stderr, flush=True)


def norm_tree(node, prefix=""):
    """Accept list/dict tree shapes; emit one stable shape."""
    if isinstance(node, dict) and "children" not in node \
            and not ({"path", "relpath", "name"} & set(node)):
        node = [{"name": k, "children": v}
                for k, v in node.items()]
    if isinstance(node, dict):
        node = [node]
    out = []
    for entry in node or []:
        if isinstance(entry, str):
            entry = {"name": entry}
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name") or
                    str(entry.get("path") or
                        entry.get("relpath") or "")
                    .rsplit("/", 1)[-1])
        rel = str(entry.get("relpath") or entry.get("path")
                  or (f"{prefix}/{name}" if prefix else name))
        children = entry.get("children")
        kind = str(entry.get("kind") or entry.get("type")
                   or ("dir" if children is not None
                       else "file"))
        item = {"name": name, "relpath": rel, "kind": kind,
                "locked": bool(entry.get("locked")
                               or entry.get("secret")),
                "binary": bool(entry.get("binary")),
                "readonly": bool(entry.get("readonly"))
                or archived_org(rel)}
        if entry.get("size") is not None:
            item["size"] = entry["size"]
        if children is not None:
            item["children"] = norm_tree(children, rel)
        out.append(item)
    return out


def vim_asset(handler, name: str) -> None:
    """Same-origin proxy for pinned vim-wasm CDN assets.

    A vendored copy in web/static/vim-wasm/ wins (offline).
    Optional integrity pins: ALEDGER_VIM_WASM_SHA256_<FILE>
    (hex); when set, a mismatch is a coded 502 and the client
    falls back to the built-in editor."""
    ctype = VIM_WASM_FILES[name]
    local = Path(__file__).parent / "static" / "vim-wasm" / name
    body = _proxy_cache.get(name)
    if body is None and local.is_file():
        body = local.read_bytes()
    if body is None:
        import urllib.request
        try:
            with urllib.request.urlopen(
                    f"{VIM_WASM_CDN}/{name}", timeout=20) as r:
                body = r.read(8 * 1024 * 1024 + 1)
        except Exception:
            coded(handler, 502, "vim-wasm-unavailable",
                   "vim.wasm assets could not be fetched",
                   "use the built-in editor, or vendor the "
                   "assets into web/static/vim-wasm/")
            return
        if len(body) > 8 * 1024 * 1024:
            coded(handler, 502, "vim-wasm-unavailable",
                   "vim.wasm asset larger than expected",
                   "use the built-in editor")
            return
    pin = os.environ.get(
        "ALEDGER_VIM_WASM_SHA256_" +
        name.upper().replace(".", "_").replace("-", "_"), "")
    if pin and hashlib.sha256(body).hexdigest() != pin.lower():
        coded(handler, 502, "vim-wasm-integrity",
               "vim.wasm asset failed its integrity pin",
               "use the built-in editor; check the CDN pin")
        return
    _proxy_cache[name] = body
    handler._send(200, body, ctype, dict(COOP_COEP))


