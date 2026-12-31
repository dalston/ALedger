"""Ollama bridge proxy: loopback Ollama reachable from container.

David's workstation: Ollama up, ss shows 127.0.0.1:11434, web
said ollama-unreachable with a long OLLAMA_HOST=0.0.0.0 hint.
Now refresh.sh auto-starts bin/aledger-ollama-proxy bound ONLY
to the docker bridge gateway IP :11435 -> 127.0.0.1:11434
(never 0.0.0.0/LAN); wider Ollama binds go direct; proxy
failure falls back to --ollama-host-network guidance. Web
error hint is one line; full detail lives in doctor/diagnose.
"""
import importlib.machinery
import importlib.util
import os
import signal
import socket
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from aledger.services.ollama_health import (ollama_health,
                                            unreachable_hint)

REPO = Path(__file__).resolve().parents[1]
PROXY = REPO / "bin" / "aledger-ollama-proxy"


def _load_proxy():
    loader = importlib.machinery.SourceFileLoader(
        "aledger_ollama_proxy", str(PROXY))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# --- proxy unit: bind safety -------------------------------------

def test_proxy_bind_never_lan():
    proxy = _load_proxy()
    for ok in ("172.17.0.1", "172.18.0.1", "172.31.255.1",
               "127.0.0.1"):
        assert proxy.validate_bind(ok) == ok
    for bad in ("0.0.0.0", "::", "*", "192.168.1.5", "10.0.0.5",
                "172.32.0.1", "8.8.8.8", "not-an-ip"):
        with pytest.raises(ValueError):
            proxy.validate_bind(bad)
    # Fixed configured target may be loopback/tailnet/LAN;
    # the BIND above is what must never be LAN.
    assert proxy.validate_target("192.168.1.5") == "192.168.1.5"
    assert proxy.validate_target("100.79.108.89") == \
        "100.79.108.89"
    assert proxy.validate_target("127.0.0.1") == "127.0.0.1"
    with pytest.raises(ValueError):
        proxy.validate_target("0.0.0.0")


# --- proxy real-socket forwarding --------------------------------

class _FakeOllama(threading.Thread):
    """Reads one HTTP request head, answers 200 + echo body."""

    def __init__(self):
        super().__init__(daemon=True)
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET,
                             socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(8)
        self.port = self.sock.getsockname()[1]
        self.requests = []

    def run(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(conn,),
                             daemon=True).start()

    def _serve(self, conn):
        data = b""
        conn.settimeout(5)
        try:
            while b"\r\n\r\n" not in data:
                chunk = conn.recv(4096)
                if not chunk:
                    break
                data += chunk
        except OSError:
            pass
        self.requests.append(data)
        body = b'{"models":[{"name":"qwen4:latest"}]}'
        try:
            conn.sendall(b"HTTP/1.0 200 OK\r\nContent-Length: "
                         + str(len(body)).encode()
                         + b"\r\n\r\n" + body)
        except OSError:
            pass
        conn.close()


def test_proxy_forwards_bytes_and_half_close(tmp_path):
    fake = _FakeOllama(); fake.start()
    listen = _free_port()
    pidfile = tmp_path / "ollama-proxy.pid"
    state = tmp_path / "ollama-proxy.state"
    proc = subprocess.Popen(
        [sys.executable, str(PROXY), "--bind", "127.0.0.1",
         "--listen-port", str(listen),
         "--target-port", str(fake.port),
         "--pidfile", str(pidfile), "--state-file", str(state)],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True)
    try:
        for _ in range(50):
            if subprocess.run(
                    [sys.executable, str(PROXY), "--probe",
                     f"127.0.0.1:{listen}"]).returncode == 0:
                break
            time.sleep(0.1)
        else:
            raise AssertionError("proxy never listened")
        # End-to-end health passthrough.
        assert subprocess.run(
            [sys.executable, str(PROXY), "--probe-http",
             f"127.0.0.1:{listen}"]).returncode == 0
        # Real request, half-close write side, read full reply.
        with socket.create_connection(("127.0.0.1", listen),
                                      timeout=5) as s:
            s.sendall(b"GET /api/tags HTTP/1.0\r\n"
                      b"Host: localhost\r\n\r\n")
            s.shutdown(socket.SHUT_WR)
            reply = b""
            while True:
                chunk = s.recv(4096)
                if not chunk:
                    break
                reply += chunk
        assert b"200 OK" in reply and b"qwen4:latest" in reply
        assert any(b"GET /api/tags" in r for r in fake.requests)
        # Second connection (threaded accept loop keeps serving).
        with socket.create_connection(("127.0.0.1", listen),
                                      timeout=5) as s:
            s.sendall(b"GET /api/tags HTTP/1.0\r\n\r\n")
            assert b"200 OK" in s.recv(4096)
        assert pidfile.read_text().strip() == str(proc.pid)
        assert f"listen_port={listen}" in state.read_text()
        assert f"target_port={fake.port}" in state.read_text()
    finally:
        proc.send_signal(signal.SIGTERM)
        out, _ = proc.communicate(timeout=10)
        fake.sock.close()
    assert proc.returncode == 0, out
    assert "listening on 127.0.0.1" in out
    assert not pidfile.exists()  # cleaned up on stop
    assert "GET" not in out  # counts only, never payloads


# --- refresh.sh with stubbed ss/ip/docker/curl -------------------

def _stub(path, body):
    path.write_text(body)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


def _run_refresh(tmp_path, ss_line=None, ip_addr="127.0.0.1",
                 args=("--fast", "--no-ssh", "--no-pull", "-d",
                       "--no-extras"),
                 env_extra=None, proxy_port=None,
                 gateway_ip=None, probe_error=False):
    stub = tmp_path / "bin"; stub.mkdir(exist_ok=True)
    ss_body = ("#!/usr/bin/env bash\n"
               + (f"echo '{ss_line}'\n" if ss_line else "exit 0\n"))
    _stub(stub / "ss", ss_body)
    _stub(stub / "ip",
          "#!/usr/bin/env bash\n"
          f"echo '2: docker0    inet {ip_addr}/16 brd "
          "172.17.255.255 scope global docker0'\n")
    gw = gateway_ip or ""
    probe = ("ERROR:<urlopen error [Errno 111] Connection refused>"
             if probe_error else "MODELS:qwen4:latest,qwen2.5:3b")
    _stub(stub / "docker",
          "#!/usr/bin/env bash\n"
          'echo "$@" >> "$DOCKER_LOG"\n'
          'case "$*" in\n'
          '  *gethostbyname*)\n'
          f'    if [ -n "{gw}" ] && [ -f "$DOCKER_UP" ]; then\n'
          f'      echo "{gw}"; exit 0; fi; exit 1 ;;\n'
          '  *"compose up"*) touch "$DOCKER_UP"; exit 0 ;;\n'
          '  *"State.Status"*) echo running; exit 0 ;;\n'
          f'  exec*) echo "{probe}"; exit 0 ;;\n'
          "  *) exit 0 ;;\n"
          "esac\n")
    _stub(stub / "curl", "#!/usr/bin/env bash\nexit 0\n")
    env = dict(os.environ,
               PATH=f"{stub}:{os.environ['PATH']}",
               HOME=str(tmp_path),
               ALEDGER_DATA=str(tmp_path / "data"),
               ALEDGER_OLLAMA_PROXY_DIR=str(tmp_path / "cache"),
               ALEDGER_OLLAMA_PROXY_PORT=str(
                   proxy_port or _free_port()),
               DOCKER_LOG=str(tmp_path / "docker.log"),
               DOCKER_UP=str(tmp_path / "docker-up"))
    for k in ("ALEDGER_OLLAMA_HOST", "OLLAMA_HOST",
              "ALEDGER_INSTALL_EXTRAS", "COMPOSE_FILE",
              "XDG_CACHE_HOME", "ALEDGER_OLLAMA_PROXY"):
        env.pop(k, None)
    env.update(env_extra or {})
    proc = subprocess.run(["bash", "bin/refresh.sh", *args],
                          capture_output=True, text=True, env=env,
                          cwd=REPO, timeout=120)
    return proc, env


def _kill_proxy(tmp_path):
    pidfile = tmp_path / "cache" / "ollama-proxy.pid"
    if pidfile.exists():
        try:
            os.kill(int(pidfile.read_text().strip()),
                    signal.SIGTERM)
        except (ValueError, ProcessLookupError, PermissionError):
            pass


LOOPBACK_SS = ("LISTEN 0 4096 127.0.0.1:11434 0.0.0.0:* "
               'users:(("ollama",pid=1,fd=3))')


def test_refresh_loopback_starts_reuses_and_down_stops_proxy(
        tmp_path):
    port = _free_port()
    try:
        proc, _ = _run_refresh(tmp_path, LOOPBACK_SS,
                               proxy_port=port)
        out = proc.stdout + proc.stderr
        assert proc.returncode == 0, out
        assert "loopback-only" in out
        assert "ollama proxy: started pid" in out
        assert f"host.docker.internal:{port}" in out
        assert "mode: proxy" in out
        assert "OLLAMA_HOST=0.0.0.0" not in out
        assert ("AI verdict: Ollama reachable from container "
                "via bridge proxy") in out
        pidfile = tmp_path / "cache" / "ollama-proxy.pid"
        pid1 = int(pidfile.read_text().strip())
        state = (tmp_path / "cache"
                 / "ollama-proxy.state").read_text()
        assert "bind=127.0.0.1" in state  # stubbed docker0 addr
        assert "target_port=11434" in state
        with socket.create_connection(("127.0.0.1", port),
                                      timeout=3):
            pass  # proxy really listening
        # Reuse: same pid, no restart.
        proc, _ = _run_refresh(tmp_path, LOOPBACK_SS,
                               proxy_port=port)
        out = proc.stdout + proc.stderr
        assert proc.returncode == 0, out
        assert f"reusing pid {pid1}" in out
        assert int(pidfile.read_text().strip()) == pid1
        # --down stops it; the up that follows re-ensures fresh.
        proc, _ = _run_refresh(
            tmp_path, LOOPBACK_SS, proxy_port=port,
            args=("--fast", "--no-ssh", "--no-pull", "-d",
                  "--no-extras", "--down"))
        out = proc.stdout + proc.stderr
        assert proc.returncode == 0, out
        assert f"stopped pid {pid1} (--down)" in out
        pid2 = int(pidfile.read_text().strip())
        assert pid2 != pid1
        with pytest.raises(ProcessLookupError):
            os.kill(pid1, 0)
    finally:
        _kill_proxy(tmp_path)


def test_refresh_wide_bind_goes_direct_no_proxy(tmp_path):
    for name, bind in (("any", "0.0.0.0"), ("bridge", "172.17.0.1")):
        sub = tmp_path / name; sub.mkdir()
        ss = (f"LISTEN 0 4096 {bind}:11434 0.0.0.0:* "
              'users:(("ollama",pid=1,fd=3))')
        proc, _ = _run_refresh(sub, ss)
        out = proc.stdout + proc.stderr
        assert proc.returncode == 0, out
        assert "host.docker.internal:11434" in out
        assert "mode: direct" in out
        assert "no proxy needed" in out
        assert not (sub / "cache" / "ollama-proxy.pid").exists()


def test_refresh_proxy_failure_fallback_guidance(tmp_path):
    # docker0 outside the docker pool -> proxy refuses the bind.
    proc, _ = _run_refresh(tmp_path, LOOPBACK_SS,
                           ip_addr="192.168.1.1")
    out = proc.stdout + proc.stderr
    assert proc.returncode == 0, out  # AI optional, app runs
    assert "refusing bind 192.168.1.1" in out
    assert "mode: proxy-failed" in out
    assert "bin/refresh.sh -d --ollama-host-network" in out
    assert not (tmp_path / "cache" / "ollama-proxy.pid").exists()


def test_refresh_host_network_fallback_override(tmp_path):
    proc, _ = _run_refresh(
        tmp_path, LOOPBACK_SS,
        args=("--fast", "--no-ssh", "--no-pull", "-d",
              "--no-extras", "--ollama-host-network"))
    out = proc.stdout + proc.stderr
    assert proc.returncode == 0, out
    assert "mode: host-network" in out
    assert "http://127.0.0.1:11434" in out
    override = (tmp_path / "data"
                / "docker-compose.host-network.yml")
    text = override.read_text()
    assert "network_mode: host" in text
    assert "ports: !override []" in text
    assert "ALEDGER_WEB_HOST: 127.0.0.1" in text
    assert "ALEDGER_OLLAMA_HOST: http://127.0.0.1:11434" in text
    assert "COMPOSE_FILE=" in out
    assert not (tmp_path / "cache" / "ollama-proxy.pid").exists()


def test_refresh_diagnose_reports_proxy_without_starting(tmp_path):
    proc, _ = _run_refresh(tmp_path, LOOPBACK_SS,
                           args=("--diagnose",))
    out = proc.stdout + proc.stderr
    assert proc.returncode == 0, out
    assert "diagnose only, not starting" in out
    assert "ollama bridge proxy" in out
    assert "pid: none" in out
    assert not (tmp_path / "cache" / "ollama-proxy.pid").exists()


# --- concise web error, full detail in doctor --------------------

def test_unreachable_hint_concise_detail_full():
    hint = unreachable_hint("http://host.docker.internal:11435")
    assert len(hint) <= 200
    assert "bin/refresh.sh -d" in hint
    assert "0.0.0.0" not in hint and "ss -ltnp" not in hint
    from aledger.ai import OllamaUnreachable

    class Down:
        def list_models(self):
            raise OllamaUnreachable("refused")

    cfg = {"ollama": {"endpoint":
                      "http://host.docker.internal:11435",
                      "model": "qwen4:latest", "enabled": True}}
    down = ollama_health(cfg, client=Down())
    assert down["code"] == "ollama-unreachable"
    assert len(down["hint"]) <= 200
    assert "ss -ltnp" in down["detail"]
    assert "--ollama-host-network" in down["detail"]
    assert "Last resort" in down["detail"]


def test_compose_and_refresh_contract():
    compose = (REPO / "docker-compose.yml").read_text()
    assert "host.docker.internal:host-gateway" in compose
    assert "host.docker.internal:11434" in compose  # direct default
    assert "host.docker.internal:11435" in compose  # proxy export
    refresh = (REPO / "bin" / "refresh.sh").read_text()
    assert "aledger-ollama-proxy" in refresh
    assert "--ollama-host-network" in refresh
    assert "11435" in refresh
    assert os.access(PROXY, os.X_OK)


def test_proxy_multi_bind_two_loopbacks_and_lan_refused(tmp_path):
    fake = _FakeOllama(); fake.start()
    listen = _free_port()
    state = tmp_path / "ollama-proxy.state"
    proc = subprocess.Popen(
        [sys.executable, str(PROXY),
         "--bind", "127.0.0.1", "--bind", "127.0.0.2",
         "--listen-port", str(listen),
         "--target-port", str(fake.port),
         "--state-file", str(state)],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True)
    try:
        for addr in ("127.0.0.1", "127.0.0.2"):
            for _ in range(50):
                if subprocess.run(
                        [sys.executable, str(PROXY), "--probe-http",
                         f"{addr}:{listen}"]).returncode == 0:
                    break
                time.sleep(0.1)
            else:
                raise AssertionError(f"proxy never listened {addr}")
        assert "binds=127.0.0.1,127.0.0.2" in state.read_text()
    finally:
        proc.send_signal(signal.SIGTERM)
        out, _ = proc.communicate(timeout=10)
        fake.sock.close()
    assert proc.returncode == 0, out
    assert "127.0.0.1,127.0.0.2" in out
    # One LAN bind in the list refuses the whole start.
    bad = subprocess.run(
        [sys.executable, str(PROXY), "--bind", "127.0.0.1",
         "--bind", "192.168.1.5", "--listen-port", str(listen),
         "--target-port", str(fake.port)],
        capture_output=True, text=True, timeout=10)
    assert bad.returncode == 1
    assert "refusing to bind 192.168.1.5" in bad.stderr


def test_refresh_compose_gateway_mismatch_rebinds(tmp_path):
    # David Dec 25: proxy healthy on docker0 (stubbed 127.0.0.1),
    # container host.docker.internal = compose gateway
    # (stubbed 127.0.0.2, != docker0) -> refused. Refresh must
    # learn it after compose up, rebind including it, probe OK.
    port = _free_port()
    try:
        proc, _ = _run_refresh(tmp_path, LOOPBACK_SS,
                               proxy_port=port,
                               gateway_ip="127.0.0.2")
        out = proc.stdout + proc.stderr
        assert proc.returncode == 0, out
        assert ("container host.docker.internal -> 127.0.0.2"
                in out)
        assert "gateway mismatch" in out
        state = (tmp_path / "cache"
                 / "ollama-proxy.state").read_text()
        assert "binds=127.0.0.1,127.0.0.2" in state
        with socket.create_connection(("127.0.0.2", port),
                                      timeout=3):
            pass  # really listening on compose gateway too
        assert ("AI verdict: Ollama reachable from container "
                "via bridge proxy") in out
    finally:
        _kill_proxy(tmp_path)


def test_refresh_diagnose_gateway_mismatch_verdict(tmp_path):
    # Proxy already engaged on docker0 only; container dials a
    # different gateway and is refused. Diagnose must name the
    # mismatch and next command must be the rebind refresh, not
    # "engages the proxy".
    cache = tmp_path / "cache"; cache.mkdir()
    (cache / "ollama-proxy.state").write_text(
        "bind=127.0.0.1\nbinds=127.0.0.1\n"
        "listen_port=11435\ntarget_host=127.0.0.1\n"
        "target_port=11434\npid=999999\n")
    (tmp_path / "docker-up").touch()  # container running
    proc, _ = _run_refresh(tmp_path, LOOPBACK_SS,
                           args=("--diagnose",),
                           gateway_ip="127.0.0.2",
                           probe_error=True)
    out = proc.stdout + proc.stderr
    assert proc.returncode == 0, out
    assert "container host.docker.internal -> 127.0.0.2" in out
    assert "proxy binds: 127.0.0.1" in out
    assert "gateway: MISMATCH" in out
    assert "UNREACHABLE" in out
    assert "rebinds the Ollama proxy to the container gateway" in out
    assert "engages the Ollama bridge proxy" not in out
