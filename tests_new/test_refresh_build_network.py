"""refresh.sh build-network escalation (openSUSE default Docker).

David: openSUSE Tumbleweed, `zypper install docker`, residential
wifi, no proxies. Host reaches repos; build-container bridge
DNS/IPv6 does not, so apt-get update hung ~360s then could not
locate packages. refresh.sh must: try extras on bridge, retry
extras with --network=host, then fall back network-free with a
warning (app always runs). --with-hledger forces extras,
--no-extras skips apt, --build-network-host tries host first.
Docker is stubbed: every invocation is logged, build success is
scripted per scenario. No real Docker/network in these tests.
"""
import os
import stat
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

DOCKER_STUB = r"""#!/usr/bin/env bash
echo "docker $*" >> "$STUB_LOG"
case "$1" in
  build)
    extras=0; host=0
    for a in "$@"; do
      [ "$a" = "INSTALL_EXTRAS=1" ] && extras=1
      [ "$a" = "--network=host" ] && host=1
    done
    echo "build extras=$extras host=$host" >> "$STUB_LOG"
    case "$STUB_SCENARIO" in
      bridge-fails) [ "$extras" = 1 ] && [ "$host" = 0 ] && exit 100 ;;
      extras-fail)  [ "$extras" = 1 ] && exit 100 ;;
      host-fails)   [ "$host" = 1 ] && exit 100 ;;
      all-fail)     exit 100 ;;
    esac
    exit 0 ;;
  run)  # diagnose probe
    host=0
    for a in "$@"; do [ "$a" = "--network=host" ] && host=1; done
    echo "probe host=$host" >> "$STUB_LOG"
    [ "$STUB_SCENARIO" = probe-bridge-fails ] && [ "$host" = 0 ] && exit 100
    exit 0 ;;
  compose)
    case "$2" in
      ps) exit 0 ;;            # nothing running
      up) echo "compose-up $*" >> "$STUB_LOG"; exit 0 ;;
      logs) exit 0 ;;
      down|stop|rm) exit 0 ;;
    esac
    exit 0 ;;
  ps) exit 0 ;;
  image|container) exit 1 ;;  # never built / never started
esac
exit 0
"""

CURL_STUB = "#!/usr/bin/env bash\nexit 0\n"


def run_refresh(tmp_path, scenario, *flags):
    stub_bin = tmp_path / "stub-bin"
    stub_bin.mkdir(exist_ok=True)
    for name, body in (("docker", DOCKER_STUB), ("curl", CURL_STUB)):
        f = stub_bin / name
        f.write_text(body)
        f.chmod(f.stat().st_mode | stat.S_IEXEC)
    log = tmp_path / "stub.log"
    log.write_text("")
    env = dict(os.environ,
               PATH=f"{stub_bin}:{os.environ['PATH']}",
               HOME=str(tmp_path),
               ALEDGER_DATA=str(tmp_path / "data"),
               STUB_LOG=str(log), STUB_SCENARIO=scenario)
    env.pop("ALEDGER_INSTALL_EXTRAS", None)
    env.pop("ALEDGER_OLLAMA_HOST", None)  # conftest hermetic override
    env.pop("ALEDGER_BUILD_NETWORK", None)
    proc = subprocess.run(
        ["bash", "bin/refresh.sh", "--fast", "--no-ssh", "--no-pull",
         "-d", *flags],
        capture_output=True, text=True, env=env, cwd=REPO, timeout=120)
    builds = [ln for ln in log.read_text().splitlines()
              if ln.startswith("build ")]
    return proc, builds, log.read_text()


def test_bridge_fail_then_host_success(tmp_path):
    proc, builds, log = run_refresh(tmp_path, "bridge-fails")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert builds == ["build extras=1 host=0", "build extras=1 host=1"]
    assert "extras (hledger + python3-yaml) via host network" in proc.stdout
    assert "compose-up" in log


def test_both_extras_fail_falls_back_network_free_with_warning(tmp_path):
    proc, builds, log = run_refresh(tmp_path, "extras-fail")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert builds == ["build extras=1 host=0", "build extras=1 host=1",
                      "build extras=0 host=0"]
    assert "WARNING: apt extras unavailable on bridge AND" in proc.stderr
    assert "network-free (no hledger" in proc.stdout
    assert "bin/refresh.sh --diagnose" in proc.stderr
    assert "compose-up" in log  # app still runs


def test_no_extras_skips_apt_entirely(tmp_path):
    proc, builds, _ = run_refresh(tmp_path, "extras-fail", "--no-extras")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert builds == ["build extras=0 host=0"]


def test_with_hledger_forces_extras_and_fails(tmp_path):
    proc, builds, log = run_refresh(tmp_path, "extras-fail",
                                    "--with-hledger")
    assert proc.returncode != 0
    assert builds == ["build extras=1 host=0", "build extras=1 host=1"]
    assert "--with-hledger requires" in proc.stderr
    assert "compose-up" not in log


def test_build_network_host_tries_host_first(tmp_path):
    proc, builds, _ = run_refresh(tmp_path, "host-fails",
                                  "--build-network-host")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert builds[0] == "build extras=1 host=1"
    assert builds[1] == "build extras=1 host=0"  # then bridge
    assert "via bridge network" in proc.stdout


def test_extras_flag_conflict_is_usage_error(tmp_path):
    proc, builds, _ = run_refresh(tmp_path, "ok", "--no-extras",
                                  "--with-hledger")
    assert proc.returncode == 2
    assert builds == []


def test_diagnose_probe_bridge_vs_host_verdict(tmp_path):
    stub_bin = tmp_path / "stub-bin"
    stub_bin.mkdir()
    for name, body in (("docker", DOCKER_STUB), ("curl", CURL_STUB)):
        f = stub_bin / name
        f.write_text(body)
        f.chmod(f.stat().st_mode | stat.S_IEXEC)
    log = tmp_path / "stub.log"
    log.write_text("")
    env = dict(os.environ, PATH=f"{stub_bin}:{os.environ['PATH']}",
               HOME=str(tmp_path), ALEDGER_DATA=str(tmp_path / "data"),
               STUB_LOG=str(log), STUB_SCENARIO="probe-bridge-fails")
    env.pop("ALEDGER_OLLAMA_HOST", None)  # conftest hermetic override
    proc = subprocess.run(["bash", "bin/refresh.sh", "--diagnose"],
                          capture_output=True, text=True, env=env,
                          cwd=REPO, timeout=120)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "probe host=0" in log.read_text()
    assert "probe host=1" in log.read_text()
    assert "bridge cannot reach Debian repos but host network can" \
        in proc.stdout
    # David's Dec 22 state: no image, no container, nothing on
    # :8080 — diagnose must say NEVER BUILT plainly.
    assert "verdict: NEVER BUILT" in proc.stdout
    assert "bin/refresh.sh -d" in proc.stdout
    assert "--network=host" in proc.stdout
