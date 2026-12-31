"""Container routes to workstation-reachable AI endpoints.

David Dec 30: zollama reaches Steve Z2 tailnet
100.79.108.89:11435 gpt-oss:20b from the workstation, but
ALedger in its container cannot — bridge NAT source is not
on the tailnet. Refresh now proxies each configured
tailnet/LAN endpoint on a deterministic bridge-only port
and maps it in ai-endpoint-routes.json; public endpoints
stay direct unless the in-container probe fails.
"""
import importlib.machinery
import importlib.util
import json
import os
import signal
import socket
import stat
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from aledger.services import ai_proxy_manager as manager
from aledger.services.ai_routes import (
    allocate_proxy_ports, apply_routes, load_routes,
    mapped_endpoint, needs_bridge_proxy, write_routes)

REPO = Path(__file__).resolve().parents[1]
STEVE = "http://100.79.108.89:11435"


def test_needs_bridge_proxy_classification():
    for url in (STEVE, "http://192.168.1.50:11434",
                "http://10.0.0.5:11434",
                "http://127.0.0.1:11434",
                "http://[::1]:11434",
                "https://z2.tail1234.ts.net:11435",
                "http://nas.local:11434"):
        assert needs_bridge_proxy(url), url
    for url in ("https://ollama.example.com:443",
                "http://8.8.8.8:11434",
                "http://host.docker.internal:11435"):
        assert not needs_bridge_proxy(url), url


def test_allocate_ports_deterministic_reserved_previous():
    eps = [STEVE, "http://192.168.1.50:11434",
           "https://z2.tail1234.ts.net:11435"]
    ports = allocate_proxy_ports(eps)
    assert ports == allocate_proxy_ports(list(reversed(eps)))
    assert len(set(ports.values())) == 3
    assert not set(ports.values()) & {8080, 11434, 11435, 11436}
    assert min(ports.values()) >= 11440
    again = allocate_proxy_ports(
        eps, {STEVE: {"proxy_port": ports[STEVE]}})
    assert again[STEVE] == ports[STEVE]
    clash = allocate_proxy_ports(
        eps, {STEVE: {"proxy_port": 11435}})
    assert clash[STEVE] != 11435  # reserved never reused


def test_mapped_endpoint_scheme_path_https():
    assert mapped_endpoint(STEVE, 11440) == \
        "http://host.docker.internal:11440"
    assert mapped_endpoint(
        "https://z2.ts.net:8443/ollama", 11441) == \
        "https://host.docker.internal:11441/ollama"


def test_routes_apply_only_in_container(tmp_path, monkeypatch):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    write_routes({STEVE: {
        "endpoint": "http://host.docker.internal:11440",
        "proxy_port": 11440, "target_host": "100.79.108.89",
        "target_port": 11435, "via": "bridge proxy"}})
    entry = {"endpoint": STEVE, "model": "gpt-oss:20b"}
    native = apply_routes([dict(entry)], environ={})[0]
    assert native["route_endpoint"] == STEVE
    assert native["via_bridge_proxy"] is False
    boxed = apply_routes(
        [dict(entry)], environ={"ALEDGER_IN_DOCKER": "1"})[0]
    assert boxed["endpoint"] == STEVE  # real endpoint shown
    assert boxed["route_endpoint"] == \
        "http://host.docker.internal:11440"
    assert boxed["via_bridge_proxy"] is True
    assert load_routes(environ={}) == {}


def test_public_endpoints_show_via_proxy(tmp_path, monkeypatch):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    monkeypatch.setenv("ALEDGER_IN_DOCKER", "1")
    write_routes({STEVE: {
        "endpoint": "http://host.docker.internal:11440",
        "proxy_port": 11440, "target_host": "100.79.108.89",
        "target_port": 11435, "via": "bridge proxy"}})
    from aledger.services.ai_endpoints import public_endpoints
    cfg = {"ollama": {"endpoints": [
        {"id": "local-default", "name": "Local",
         "endpoint": "http://127.0.0.1:11434",
         "model": "qwen4:latest", "enabled": True,
         "fallback": False, "timeout": 120},
        {"id": "steve-z2-tailscale", "name": "Steve Z2",
         "endpoint": STEVE, "model": "gpt-oss:20b",
         "enabled": True, "fallback": True, "timeout": 120}]}}
    steve = public_endpoints(cfg)["endpoints"][1]
    assert steve["endpoint"] == STEVE
    assert steve["via_bridge_proxy"] is True
    assert steve["route_endpoint"].endswith(":11440")
    js = (REPO / "lib/aledger/web/static/ai-settings.js"
          ).read_text()
    assert "via bridge proxy" in js


def test_failover_uses_mapped_endpoint():
    from aledger.services.ai_failover import FailoverClient
    seen = []

    class Fake:
        timeout = 5

        def list_models(self):
            return ["gpt-oss:20b"]

    def factory(entry):
        seen.append(entry.get("route_endpoint"))
        return Fake()

    client = FailoverClient(
        [{"id": "steve", "name": "Steve Z2", "endpoint": STEVE,
          "route_endpoint": "http://host.docker.internal:11440",
          "via_bridge_proxy": True, "model": "gpt-oss:20b",
          "timeout": 5}],
        client_factory=factory)
    assert client.list_models() == ["gpt-oss:20b"]
    assert seen == ["http://host.docker.internal:11440"]
    assert client.used["endpoint"] == STEVE
    assert client.used["via_bridge_proxy"] is True


def test_probe_container_route_vs_via_proxy(
        tmp_path, monkeypatch):
    from aledger.ai import OllamaUnreachable
    from aledger.services.ai_probe import (
        clear_probe_cache, probe_endpoint)
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    monkeypatch.setenv("ALEDGER_IN_DOCKER", "1")
    clear_probe_cache()

    class Down:
        def list_models(self):
            raise OllamaUnreachable("refused")

    out = probe_endpoint(
        {"endpoint": STEVE, "model": "gpt-oss:20b"},
        refresh=True, client=Down())
    assert out["code"] == "container-route"
    assert "refresh.sh -d" in out["hint"]
    write_routes({STEVE: {
        "endpoint": "http://host.docker.internal:11440",
        "proxy_port": 11440, "target_host": "100.79.108.89",
        "target_port": 11435, "via": "bridge proxy"}})
    out = probe_endpoint(
        {"endpoint": STEVE, "model": "gpt-oss:20b"},
        refresh=True, client=Down())
    assert out["via_bridge_proxy"] is True
    assert "via bridge proxy" in out["message"]
    clear_probe_cache()


def _load_proxy():
    loader = importlib.machinery.SourceFileLoader(
        "aledger_ollama_proxy2",
        str(REPO / "bin" / "aledger-ollama-proxy"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def test_proxy_target_fixed_any_host_bind_still_bridge():
    proxy = _load_proxy()
    assert proxy.validate_target("100.79.108.89") == \
        "100.79.108.89"
    assert proxy.validate_target("z2.example.ts.net") == \
        "z2.example.ts.net"
    assert proxy.validate_target("::1") == "::1"
    for bad in ("0.0.0.0", "::", "*", "a b", "x;rm"):
        with pytest.raises(ValueError):
            proxy.validate_target(bad)
    with pytest.raises(ValueError):
        proxy.validate_bind("100.79.108.89")  # never LAN/tailnet


class _Tags(threading.Thread):
    def __init__(self, host="127.0.0.2"):
        super().__init__(daemon=True)
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET,
                             socket.SO_REUSEADDR, 1)
        self.sock.bind((host, 0))
        self.sock.listen(8)
        self.port = self.sock.getsockname()[1]

    def run(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(conn,),
                             daemon=True).start()

    def _serve(self, conn):
        conn.settimeout(5)
        try:
            conn.recv(4096)
            body = b'{"models":[{"name":"gpt-oss:20b"}]}'
            conn.sendall(b"HTTP/1.0 200 OK\r\nContent-Length: "
                         + str(len(body)).encode()
                         + b"\r\n\r\n" + body)
        except OSError:
            pass
        conn.close()


def _write_config(tmp_path, endpoints):
    cfg = tmp_path / "data" / "config"
    cfg.mkdir(parents=True)
    lines = ["ollama:", "  enabled: true", "  endpoints:"]
    for e in endpoints:
        lines += [f"    - id: {e['id']}",
                  f"      name: {e['name']}",
                  f"      endpoint: {e['endpoint']}",
                  f"      model: {e['model']}",
                  "      enabled: true",
                  f"      fallback: {str(e.get('fallback', False)).lower()}",
                  "      timeout: 120"]
    (cfg / "aledger.yaml").write_text("\n".join(lines) + "\n")


def test_manager_ensure_proxy_route_and_stop(
        tmp_path, monkeypatch):
    tags = _Tags(); tags.start()
    endpoint = f"http://127.0.0.2:{tags.port}"
    _write_config(tmp_path, [
        {"id": "steve-z2-tailscale", "name": "Steve Z2",
         "endpoint": endpoint, "model": "gpt-oss:20b",
         "fallback": True}])
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("ALEDGER_OLLAMA_PROXY_DIR",
                       str(tmp_path / "cache"))
    try:
        rows = manager.plan()
        assert rows[0]["needs_proxy"] is True
        assert rows[0]["workstation"]["reachable"] is True
        routes = manager.ensure(rows, binds=["127.0.0.1"])
        route = routes[endpoint]
        assert route["proxy_port"] >= 11440
        # End-to-end through the proxy: model present.
        from aledger.services.ai_proxy_probe import probe_tags
        via = probe_tags(
            f"http://127.0.0.1:{route['proxy_port']}")
        assert via["models"] == ["gpt-oss:20b"]
        saved = json.loads(
            (tmp_path / "data" / "config"
             / "ai-endpoint-routes.json").read_text())
        assert saved["routes"][endpoint]["target_port"] == \
            tags.port
        # Reuse: same pid.
        pidfile = next((tmp_path / "cache").glob(
            "endpoint-proxy-*.pid"))
        pid = pidfile.read_text()
        manager.ensure(manager.plan(), binds=["127.0.0.1"])
        assert pidfile.read_text() == pid
    finally:
        manager.stop_all()
        tags.sock.close()
    assert not list((tmp_path / "cache").glob(
        "endpoint-proxy-*.pid"))
    assert not (tmp_path / "data" / "config"
                / "ai-endpoint-routes.json").exists()


def test_manager_public_direct_no_proxy_then_after_up(
        tmp_path, monkeypatch):
    endpoint = "https://ollama.example.com:443"
    _write_config(tmp_path, [
        {"id": "pub", "name": "Public", "endpoint": endpoint,
         "model": "gpt-oss:20b"}])
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("ALEDGER_OLLAMA_PROXY_DIR",
                       str(tmp_path / "cache"))
    rows = [{"id": "pub", "name": "Public",
             "endpoint": endpoint, "model": "gpt-oss:20b",
             "enabled": True, "fallback": False,
             "timeout": 120, "needs_proxy": False,
             "workstation": {"reachable": True,
                             "models": ["gpt-oss:20b"]}}]
    try:
        assert manager.ensure(rows, binds=["127.0.0.1"]) == {}
        assert not list((tmp_path / "cache").glob(
            "endpoint-proxy-*.pid"))
        # Container direct fails, workstation works -> proxy.
        from aledger.services import ai_proxy_report
        monkeypatch.setattr(manager, "plan", lambda: rows)
        monkeypatch.setattr(ai_proxy_report, "plan",
                            lambda: rows)
        monkeypatch.setattr(
            ai_proxy_report, "bridge_binds",
            lambda: ["127.0.0.1"])
        monkeypatch.setattr(
            ai_proxy_report, "container_probe",
            lambda ep: {"reachable": "host.docker" in ep,
                        "models": ["gpt-oss:20b"]
                        if "host.docker" in ep else []})
        assert ai_proxy_report.after_up() == 0
        routes = json.loads(
            (tmp_path / "data" / "config"
             / "ai-endpoint-routes.json").read_text())["routes"]
        assert routes[endpoint]["endpoint"].startswith(
            "https://host.docker.internal:")
    finally:
        manager.stop_all()


def test_refresh_steve_endpoint_proxy_and_diagnose(tmp_path):
    # Stub docker/ip/ss/curl like test_ollama_bridge; config
    # has Steve tailnet endpoint with gpt-oss:20b.
    stub = tmp_path / "bin"; stub.mkdir()

    def _stub(name, body):
        path = stub / name
        path.write_text(body)
        path.chmod(path.stat().st_mode | stat.S_IEXEC)

    _stub("ss", "#!/usr/bin/env bash\n"
          "echo 'LISTEN 0 4096 127.0.0.1:11434 0.0.0.0:* "
          "users:((\"ollama\",pid=1,fd=3))'\n")
    _stub("ip", "#!/usr/bin/env bash\n"
          "echo '2: docker0 inet 127.0.0.1/16 scope global "
          "docker0'\n")
    _stub("docker", "#!/usr/bin/env bash\n"
          'case "$*" in\n'
          '  *gethostbyname*) echo 127.0.0.1 ;;\n'
          '  *exec*11440*|*exec*host.docker*)\n'
          '    echo "MODELS:gpt-oss:20b" ;;\n'
          '  *exec*) echo "MODELS:qwen4:latest" ;;\n'
          '  *"State.Status"*) echo running ;;\n'
          '  *) exit 0 ;;\n'
          'esac\n')
    _stub("curl", "#!/usr/bin/env bash\n"
          'case "$*" in\n'
          '  *100.79.108.89*)\n'
          '    echo \'{"models":[{"name":"gpt-oss:20b"}]}\' ;;\n'
          '  *) exit 0 ;;\n'
          'esac\n')
    _write_config(tmp_path, [
        {"id": "local-default", "name": "Local Ollama",
         "endpoint": "http://127.0.0.1:11434",
         "model": "qwen4:latest"},
        {"id": "steve-z2-tailscale", "name": "Steve Z2",
         "endpoint": STEVE, "model": "gpt-oss:20b",
         "fallback": True}])
    env = dict(os.environ,
               PATH=f"{stub}:{os.environ['PATH']}",
               HOME=str(tmp_path),
               ALEDGER_DATA=str(tmp_path / "data"),
               ALEDGER_OLLAMA_PROXY_DIR=str(tmp_path / "cache"),
               ALEDGER_OLLAMA_PROXY_PORT="11435")
    for key in ("ALEDGER_OLLAMA_HOST", "OLLAMA_HOST",
                "ALEDGER_AI_ENDPOINT_ROUTES",
                "ALEDGER_IN_DOCKER"):
        env.pop(key, None)
    try:
        proc = subprocess.run(
            ["bash", "bin/refresh.sh", "--fast", "--no-ssh",
             "--no-pull", "-d", "--no-extras"],
            capture_output=True, text=True, env=env, cwd=REPO,
            timeout=120)
        out = proc.stdout + proc.stderr
        assert proc.returncode == 0, out
        assert "Steve Z2" in out and "gpt-oss:20b" in out
        assert "via bridge proxy" in out
        assert "model present" in out
        routes = json.loads(
            (tmp_path / "data" / "config"
             / "ai-endpoint-routes.json").read_text())["routes"]
        assert routes[STEVE]["proxy_port"] == 11440
        assert routes[STEVE]["endpoint"] == \
            "http://host.docker.internal:11440"
        diag = subprocess.run(
            ["bash", "bin/refresh.sh", "--diagnose"],
            capture_output=True, text=True, env=env, cwd=REPO,
            timeout=120)
        dout = diag.stdout + diag.stderr
        assert "workstation: reachable" in dout
        assert "container via bridge proxy:" in dout
        assert "model present: yes" in dout
    finally:
        for pidfile in (tmp_path / "cache").glob("*.pid"):
            try:
                os.kill(int(pidfile.read_text().strip()),
                        signal.SIGTERM)
            except (ValueError, ProcessLookupError,
                    PermissionError):
                pass
