"""services.ai_proxy_report — after-up verdicts + diagnose.

Per-endpoint lines: workstation reachable? container direct?
via bridge proxy? model present? one next command.
"""
from __future__ import annotations

import sys

from .ai_proxy_probe import bridge_binds, container_probe
from .ai_proxy_manager import _previous_routes, ensure, plan


def after_up() -> int:
    """Rebind to the container gateway; probe direct public
    endpoints from inside; proxy any that fail there while
    the workstation reaches them; verdict per endpoint."""
    rows = plan()
    binds = bridge_binds()
    force = set()
    for row in rows:
        if row["needs_proxy"]:
            continue
        direct = container_probe(row["endpoint"])
        row["container_direct"] = direct
        if not direct["reachable"] \
                and row["workstation"]["reachable"]:
            print(f"refresh.sh: ai endpoint {row['name']}: "
                  f"workstation reaches {row['endpoint']} "
                  f"but container direct does not; adding "
                  f"bridge proxy")
            force.add(row["endpoint"])
    routes = ensure(rows, binds, force=force)
    for row in rows:
        route = routes.get(row["endpoint"])
        target = route["endpoint"] if route else row["endpoint"]
        probe = container_probe(target)
        model = row.get("model") or ""
        present = model in probe["models"] if model else False
        print(f"refresh.sh: AI endpoint verdict: "
              f"{row['name']} {row['endpoint']} "
              f"model {model or '(none)'}: workstation "
              f"{'reachable' if row['workstation']['reachable'] else 'UNREACHABLE'}, "
              f"container "
              f"{'via bridge proxy' if route else 'direct'} "
              f"{'reachable' if probe['reachable'] else 'UNREACHABLE'}"
              f"{', model present' if present else ''}")
        if not probe["reachable"]:
            nxt = ("bin/refresh.sh --diagnose"
                   if row["workstation"]["reachable"]
                   else "start/check that Ollama, then "
                        "bin/refresh.sh -d")
            print(f"  next: {nxt}", file=sys.stderr)
    return 0


def diagnose() -> int:
    rows = plan()
    routes = _previous_routes()
    print("--- ai endpoints (workstation / container) ---")
    if not rows:
        print("  no non-local AI endpoints configured")
    for row in rows:
        route = routes.get(row["endpoint"])
        direct = container_probe(row["endpoint"])
        via = container_probe(route["endpoint"]) if route \
            else {"reachable": False, "models": []}
        model = row.get("model") or ""
        models = via["models"] or direct["models"] \
            or row["workstation"]["models"]
        print(f"  {row['name']} {row['endpoint']} "
              f"model {model or '(none)'}")
        print(f"    workstation: "
              f"{'reachable' if row['workstation']['reachable'] else 'UNREACHABLE'}")
        print(f"    container direct: "
              f"{'reachable' if direct['reachable'] else 'UNREACHABLE'}")
        print(f"    container via bridge proxy: "
              + (f"{route['endpoint']} "
                 f"{'reachable' if via['reachable'] else 'UNREACHABLE'}"
                 if route else "no route (run bin/refresh.sh -d)"))
        print(f"    model present: "
              f"{'yes' if model and model in models else 'no/unknown'}")
        if not (direct["reachable"] or via["reachable"]):
            print("    next: bin/refresh.sh -d  # starts/"
                  "rebinds endpoint bridge proxies")
    return 0


