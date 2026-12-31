"""web.server — run_server(): build the ACL and serve forever."""
from __future__ import annotations

import sys
from http.server import ThreadingHTTPServer

from ..auth import ACL
from ..core import yamlmini
from ..core.config import load_config, web_token
from ..core.paths import data_root
from .handlers import make_handler

__all__ = ["run_server"]


def run_server(host: str = "127.0.0.1", port: int = 8080,
               token_required: bool = True, user: str = "local",
               verbose: bool = False,
               single_user: bool | None = None) -> None:
    """single_user=True (testing only, --single-user): bypass user
    management + token auth — 'local' owns every org on disk,
    regardless of users.yaml. Never use with a non-localhost bind."""
    cfg = load_config()
    try:  # Demo org always provided; never block startup.
        from ..services.demo import ensure_demo
        ensure_demo(data_root())
    except Exception as exc:  # noqa: BLE001
        print(f"warning: Demo organization not provisioned: "
              f"{exc}", file=sys.stderr, flush=True)
    if single_user is None:
        single_user = not (data_root() / "config" / "users.yaml").is_file()
    token = web_token() if token_required else ""
    users_file = data_root() / "config" / "users.yaml"
    if single_user:
        # Single-user workstation: local owns every org on disk
        # (checked dynamically per request in the handler).
        acl = ACL.from_mapping({"users": {user: {"organizations": {}}}})
        acl.grant(user, cfg["organizations"]["default"], "owner")
    else:
        acl = ACL.from_mapping(
            yamlmini.load(users_file.read_text()) or {})
    handler = make_handler(acl, token, token_required,
                           verbose=verbose, single_user=single_user)
    server = ThreadingHTTPServer((host, port), handler)
    bound_host, bound_port = server.server_address[:2]
    if single_user and token_required is False:
        print("WARNING: --single-user: user management + token auth "
              "bypassed for testing. Do not expose this server.",
              file=sys.stderr, flush=True)
    print(f"ALedger web on http://{bound_host}:{bound_port} "
          f"(token_required={token_required})", flush=True)
    if bound_host == "0.0.0.0":
        print("container mode: bound 0.0.0.0 inside the container; "
              "host exposure is limited by the -p mapping "
              "(127.0.0.1:8080:8080 in docker-compose.yml)")
    print("Token: $ALEDGER_WEB_TOKEN or "
          "$ALEDGER_DATA/config/.web-token", flush=True)
    server.serve_forever()
