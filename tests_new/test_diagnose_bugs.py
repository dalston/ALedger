"""Diagnose-bugs slice (David, Dec 24 2026 diagnose output).

1. Build-network probe: nested shell quotes ate the Python
   string quotes -> SyntaxError -> false "neither network
   reaches Debian repos" verdict. Probe is now a real file
   passed via python3 -c; script errors are not network verdicts.
2. Ollama detect: ss parsing missed binds (process column blank,
   IPv6/wildcard forms, default-port recheck) and there was no
   active fallback. Now: robust ss parse + curl /api/tags probe.
3. Health degraded with journal_error=null for a missing
   journal, and diagnose probed hard-coded ?household=household-1
   (a nonexistent org). Shared journal_health verdict; diagnose
   uses the configured default organization.
4. Diagnose ends with an overall verdict + one next command.
Docker/ss/curl are stubbed; no real Docker/Ollama/network.
"""
import json
import os
import stat
import subprocess
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from aledger.auth import ACL
from aledger.core.paths import ensure_organization, journal_file
from aledger.services.journal_health import journal_health
from aledger.web import make_handler

REPO = Path(__file__).resolve().parents[1]
PROBE = REPO / "bin" / "aledger-build-network-probe.py"

DOCKER_STUB = r"""#!/usr/bin/env bash
echo "docker $*" >> "$STUB_LOG"
case "$1" in
  image) exit "${STUB_IMAGE:-0}" ;;
  container)
    [ "${STUB_CONTAINER:-0}" != 0 ] && exit 1
    for a in "$@"; do
      [ "$a" = "--format" ] && { echo running; exit 0; }
    done
    exit 0 ;;
  compose) exit 0 ;;
  ps|logs) exit 0 ;;
  exec)
    if [ "${STUB_TAGS:-0}" = 1 ] || [ -n "${STUB_SS_FILE:-}" ] \
        && grep -q 11434 "$STUB_SS_FILE"; then
      echo "MODELS:qwen4:latest"
    else
      echo "ERROR:<urlopen error [Errno 111] Connection refused>"
    fi
    exit 0 ;;
  run)
    # Last arg is the probe script text: execute it for real
    # (localhost DNS + scripted apt) to prove no quoting bug.
    script="${@: -1}"
    printf '%s' "$script" > "$STUB_PROBE_SCRIPT"
    exec python3 -c "$script" --dns-host localhost \
      --apt-cmd "${STUB_APT_CMD:-true}" ;;
esac
exit 0
"""

SS_STUB = r"""#!/usr/bin/env bash
case "$*" in
  *8080*) echo "LISTEN 0 4096 127.0.0.1:8080 0.0.0.0:*" ;;
  *) cat "$STUB_SS_FILE" ;;
esac
exit 0
"""

CURL_STUB = r"""#!/usr/bin/env bash
case "$*" in
  *"/api/health"*) cat "$STUB_HEALTH_FILE" ;;
  *"11434/api/tags"*)
    if [ "${STUB_TAGS:-0}" = 1 ]; then echo '{"models":[]}'
    else exit 7; fi ;;
  *) echo "GET / -> HTTP 200" ;;
esac
exit 0
"""

HEALTH_OK = json.dumps({
    "status": "ok", "organization": "organization-1",
    "transactions": 3, "journal_ok": True, "journal_error": None,
    "next_command": None})


def run_diagnose(tmp_path, ss_text="", tags="0", health=HEALTH_OK,
                 apt_cmd="true", image="0", container="0"):
    stub_bin = tmp_path / "stub-bin"
    stub_bin.mkdir(exist_ok=True)
    for name, body in (("docker", DOCKER_STUB), ("ss", SS_STUB),
                       ("curl", CURL_STUB)):
        f = stub_bin / name
        f.write_text(body)
        f.chmod(f.stat().st_mode | stat.S_IEXEC)
    (tmp_path / "ss.txt").write_text(ss_text)
    (tmp_path / "health.json").write_text(health)
    data = tmp_path / "data"
    (data / "config").mkdir(parents=True, exist_ok=True)
    (data / "config" / ".web-token").write_text("tok")
    env = dict(os.environ, PATH=f"{stub_bin}:{os.environ['PATH']}",
               HOME=str(tmp_path), ALEDGER_DATA=str(data),
               STUB_LOG=str(tmp_path / "stub.log"),
               STUB_SS_FILE=str(tmp_path / "ss.txt"),
               STUB_HEALTH_FILE=str(tmp_path / "health.json"),
               STUB_PROBE_SCRIPT=str(tmp_path / "probe.py"),
               STUB_TAGS=tags, STUB_APT_CMD=apt_cmd,
               STUB_IMAGE=image, STUB_CONTAINER=container)
    for k in ("ALEDGER_OLLAMA_HOST", "OLLAMA_HOST",
              "ALEDGER_INSTALL_EXTRAS"):
        env.pop(k, None)
    proc = subprocess.run(["bash", "bin/refresh.sh", "--diagnose"],
                          capture_output=True, text=True, env=env,
                          cwd=REPO, timeout=120)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return proc.stdout + proc.stderr


SS_HEADER = ("State Recv-Q Send-Q Local Address:Port "
             "Peer Address:Port Process\n")


@pytest.mark.parametrize("line,mode", [
    ('LISTEN 0 4096 127.0.0.1:11434 0.0.0.0:* '
     'users:(("ollama",pid=1,fd=3))', "proxy"),
    ('LISTEN 0 4096 127.0.0.1:11434 0.0.0.0:* '
     'users:(("ollama_llama_server",pid=2,fd=3))', "proxy"),
    ('LISTEN 0 4096 127.0.0.1:11434 0.0.0.0:*', "proxy"),
    ('LISTEN 0 4096 [::1]:11434 [::]:*', "proxy"),
    ('LISTEN 0 4096 0.0.0.0:11434 0.0.0.0:*', "direct"),
    ('LISTEN 0 4096 [::]:11434 [::]:*', "direct"),
    ('LISTEN 0 4096 *:11434 *:*', "direct"),
    # Netid column present (column positions shift):
    ('tcp LISTEN 0 4096 127.0.0.1:11434 0.0.0.0:*', "proxy"),
])
def test_ollama_ss_bind_forms(tmp_path, line, mode):
    out = run_diagnose(tmp_path, SS_HEADER + line + "\n")
    assert f"(mode: {mode})" in out
    assert line in out  # raw ss line printed plainly



def test_ollama_ipv6_only_proxy_targets_loopback6(tmp_path):
    out = run_diagnose(
        tmp_path, SS_HEADER + "LISTEN 0 4096 [::1]:11434 [::]:*\n")
    assert "(mode: proxy)" in out
    assert "-> ::1:11434" in out


def test_ollama_curl_fallback_when_ss_misses(tmp_path):
    out = run_diagnose(tmp_path, SS_HEADER, tags="1")
    assert "curl /api/tags OK but ss missed it" in out
    assert "(mode: proxy)" in out


def test_ollama_truly_stopped_plain_verdict(tmp_path):
    out = run_diagnose(tmp_path, SS_HEADER, tags="0")
    assert "not detected on host" in out
    assert "ollama serve" in out
    assert "AI (Ollama):" in out
    assert "next command:" in out
    assert "ollama serve" in out.split("next command:")[1]


def test_probe_snippet_executes_no_syntax_error(tmp_path):
    out = run_diagnose(tmp_path, SS_HEADER, tags="1")
    assert "SyntaxError" not in out
    assert "probe: bridge network ok" in out
    assert "probe: host network ok" in out
    assert "bridge network reaches Debian repos" in out
    script = (tmp_path / "probe.py").read_text()
    assert "PROBE-DNS-OK" in script
    compile(script, "probe", "exec")  # snippet is valid Python


def test_probe_apt_failure_is_network_verdict(tmp_path):
    out = run_diagnose(tmp_path, SS_HEADER, tags="1",
                       apt_cmd="false")
    assert "probe: bridge network apt-failed" in out
    assert "neither bridge nor host network reaches" in out
    assert "SyntaxError" not in out


def test_probe_script_error_is_not_network_verdict(tmp_path):
    out = run_diagnose(tmp_path, SS_HEADER, tags="1",
                       apt_cmd="'unbalanced")
    assert "script-error" in out
    assert "PROBE SCRIPT ERROR" in out
    assert "neither bridge nor host" not in out


def test_diagnose_overall_verdict_healthy(tmp_path):
    out = run_diagnose(
        tmp_path,
        SS_HEADER + "LISTEN 0 4096 127.0.0.1:11434 0.0.0.0:*\n")
    assert "diagnose: overall verdict" in out
    assert "container:     running" in out
    assert "journal:       ok (organization organization-1)" in out
    assert "AI (Ollama):   reachable from container" in out
    assert "build network: bridge reaches Debian repos" in out
    assert "next command:  none" in out
    assert "household-1" not in out.split("overall verdict")[1]


def test_diagnose_journal_degraded_next_command(tmp_path):
    health = json.dumps({
        "status": "degraded", "organization": "organization-1",
        "transactions": 0, "journal_ok": False,
        "journal_error": {"error": "legacy-layout",
                          "message": "legacy households/ layout",
                          "hint": "aledger org migrate --yes"},
        "next_command": "aledger org migrate --yes"})
    out = run_diagnose(tmp_path, SS_HEADER, tags="1",
                       health=health)
    assert "journal:       degraded [legacy-layout]" in out
    assert "next command:  bin/aledger org migrate --yes" in out


def test_probe_file_exit_codes():
    ok = subprocess.run(
        ["python3", str(PROBE), "--dns-host", "localhost",
         "--apt-cmd", "true"], capture_output=True, text=True)
    assert ok.returncode == 0 and "PROBE-APT-OK" in ok.stdout
    apt = subprocess.run(
        ["python3", str(PROBE), "--dns-host", "localhost",
         "--apt-cmd", "false"], capture_output=True, text=True)
    assert apt.returncode == 4 and "PROBE-APT-FAIL" in apt.stdout
    bad = subprocess.run(
        ["python3", str(PROBE), "--dns-host", "localhost",
         "--apt-cmd", "'unbalanced"],
        capture_output=True, text=True)
    assert bad.returncode == 5
    assert "PROBE-SCRIPT-ERROR" in bad.stdout


# --- journal health verdicts -------------------------------------

def test_health_missing_journal_populated_error(tmp_path):
    v = journal_health("organization-1", tmp_path)
    assert v["status"] == "degraded" and v["journal_ok"] is False
    assert v["journal_error"]["error"] == "no-journal"
    assert v["journal_error"]["message"]
    assert "init --example" in v["next_command"]


def test_health_empty_journal_is_ok(tmp_path, monkeypatch):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    ensure_organization("organization-1")
    journal_file("organization-1").write_text("; empty\n")
    v = journal_health("organization-1", tmp_path)
    assert v["journal_ok"] is True and v["transactions"] == 0
    assert v["journal_error"] is None


def test_health_legacy_layout_next_is_migrate(tmp_path):
    legacy = tmp_path / "households" / "household-1" / "journal"
    legacy.mkdir(parents=True)
    (legacy / "main.journal").write_text("; legacy\n")
    v = journal_health("household-1", tmp_path)
    assert v["journal_error"]["error"] == "legacy-layout"
    assert v["next_command"] == "aledger org migrate --yes"


def test_health_parse_error_files_editor(tmp_path, monkeypatch):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    ensure_organization("organization-1")
    journal_file("organization-1").write_text("not a journal\n")
    v = journal_health("organization-1", tmp_path)
    assert v["journal_error"]["error"] == "bad-journal"
    assert "Files editor" in v["journal_error"]["hint"]
    assert "not a journal" not in json.dumps(v)


def _serve_health(tmp_path, monkeypatch):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    acl = ACL()
    acl.grant("local", "organization-1", "owner")
    srv = ThreadingHTTPServer(
        ("127.0.0.1", 0), make_handler(acl, "tok", True))
    threading.Thread(target=srv.serve_forever,
                     daemon=True).start()
    return srv


def test_health_endpoint_default_org_and_alias(tmp_path,
                                                monkeypatch):
    # No journal anywhere: default org, degraded WITH detail;
    # deprecated ?household= alias still resolves the same way.
    srv = _serve_health(tmp_path, monkeypatch)
    try:
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        for path in ("/api/health",
                     "/api/health?household=household-1"):
            with urllib.request.urlopen(base + path,
                                        timeout=5) as r:
                body = json.loads(r.read())
            assert body["status"] == "degraded"
            assert body["journal_ok"] is False
            assert body["journal_error"] is not None
            assert body["journal_error"]["error"] == "no-journal"
            assert body["next_command"]
        with urllib.request.urlopen(base + "/api/health",
                                    timeout=5) as r:
            assert json.loads(r.read())["organization"] == \
                "organization-1"
    finally:
        srv.shutdown()
