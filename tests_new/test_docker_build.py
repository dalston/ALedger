"""Docker build must need no network by default (no apt, no pip).

Regressions (Dec 22, 2026): `pip install -e .` failed (PyPI
unreachable from build container), then apt-get update ran ~360s
and could not locate hledger/python3-yaml (apt sources/mirror
unreachable). Default build is now network-free beyond the base
image pull: stdlib-only app (core.yamlmini), PYTHONPATH source
tree. Apt extras are opt-in: --build-arg INSTALL_EXTRAS=1 /
bin/refresh.sh --with-hledger, for environments where apt works.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DOCKERFILE = (REPO / "Dockerfile").read_text()


def test_no_pip_or_editable_install_in_dockerfile():
    instructions = "\n".join(
        ln for ln in DOCKERFILE.splitlines()
        if not ln.strip().startswith("#"))
    assert "pip install" not in instructions
    assert "pip3 install" not in instructions
    assert "-e ." not in instructions


def test_default_build_network_free_extras_opt_in():
    instructions = "\n".join(
        ln for ln in DOCKERFILE.splitlines()
        if not ln.strip().startswith("#"))
    # apt exists ONLY inside the INSTALL_EXTRAS=1 conditional.
    assert "ARG INSTALL_EXTRAS=0" in DOCKERFILE
    assert 'if [ "$INSTALL_EXTRAS" = "1" ]' in instructions
    assert instructions.count("apt-get") == 2  # update + install
    assert "hledger" in instructions
    assert "python3-yaml" in instructions
    # No unconditional apt layer, no yaml import requirement.
    assert "import yaml," not in instructions
    assert "import yaml;" not in instructions
    # Build proves stdlib-only import + yamlmini round-trip.
    assert "import aledger.cli" in instructions
    assert "yamlmini" in instructions
    # Proxy build args declared for apt-behind-proxy environments.
    for arg in ("ARG HTTP_PROXY", "ARG HTTPS_PROXY", "ARG NO_PROXY"):
        assert arg in DOCKERFILE
    # apt fails fast: capped timeouts, 1 retry, ForceIPv4 (the
    # residential-IPv6 stall behind the ~360s hang).
    for opt in ("Acquire::http::Timeout=15",
                "Acquire::https::Timeout=15",
                "Acquire::Retries=1", "Acquire::ForceIPv4=true",
                "DEBIAN_FRONTEND=noninteractive"):
        assert opt in instructions, opt
    # Base decision + network-fix documentation lives in header:
    # Debian kept, openSUSE base rejected with reasons.
    for hint in ("--network=host", "INSTALL_EXTRAS=1",
                 "openSUSE Tumbleweed", "zypper",
                 "bridge", "--no-extras", "--diagnose"):
        assert hint in DOCKERFILE, hint
    assert "FROM python:3.12-slim" in DOCKERFILE


def test_refresh_and_compose_wire_install_extras():
    refresh = (REPO / "bin" / "refresh.sh").read_text()
    for flag in ("--with-hledger", "--no-extras",
                 "--build-network-host", "--network=host",
                 "ALEDGER_INSTALL_EXTRAS", "ALEDGER_BUILD_NETWORK",
                 "build_image", "probe_build_network"):
        assert flag in refresh, flag
    # Auto-escalation order is bridge -> host -> network-free;
    # behaviour itself is stub-tested in
    # test_refresh_build_network.py.
    assert 'local first=bridge second=host' in refresh
    # Compose matches the mode refresh chose; refresh `up` has no
    # --build (image just built; compose rebuild = bridge again).
    assert "docker compose up --build" not in refresh
    compose = (REPO / "docker-compose.yml").read_text()
    assert "INSTALL_EXTRAS: ${ALEDGER_INSTALL_EXTRAS:-0}" in compose
    assert "network: ${ALEDGER_BUILD_NETWORK:-default}" in compose


def test_source_tree_layout_and_console_shim():
    assert "ENV PYTHONPATH=/app/lib" in DOCKERFILE
    assert "COPY lib/aledger/ ./lib/aledger/" in DOCKERFILE
    # Legacy lib/hl is never shipped.
    assert "COPY lib/ " not in DOCKERFILE
    assert "COPY share/ ./share/" in DOCKERFILE
    assert "COPY data-example/ ./data-example/" in DOCKERFILE
    assert "/usr/local/bin/aledger" in DOCKERFILE
    assert 'CMD ["aledger", "web"]' in DOCKERFILE
    assert "HEALTHCHECK" in DOCKERFILE
    assert "ALEDGER_WEB_HOST=0.0.0.0" in DOCKERFILE


def test_run_steps_split_so_failures_name_the_step():
    # compileall, useradd, chmod are separate RUN layers now.
    for step in ("RUN python3 -m compileall",
                 "RUN id aledger",
                 "RUN chmod +x ./entrypoint.sh"):
        assert step in DOCKERFILE


def test_dockerignore_excludes_secrets_git_legacy_not_needed_files():
    lines = [ln.strip() for ln in
             (REPO / ".dockerignore").read_text().splitlines()
             if ln.strip() and not ln.strip().startswith("#")]
    for excluded in (".git", ".env", "lib/hl"):
        assert excluded in lines
    for needed in ("lib/aledger", "share", "docker", "data-example",
                   "pyproject.toml", "README.md"):
        assert needed not in lines
        assert f"{needed}/" not in lines


def test_refresh_build_failure_prints_plain_progress_next_step():
    refresh = (REPO / "bin" / "refresh.sh").read_text()
    assert "docker build --progress=plain -t aledger:latest ." in refresh
    assert "docker build FAILED" in refresh


def test_image_layout_runs_without_install(tmp_path):
    """Simulate the image: copy exactly what the Dockerfile COPYs,
    run via PYTHONPATH only (no pip install), init + status smoke."""
    app = tmp_path / "app"
    shutil.copytree(REPO / "lib" / "aledger", app / "lib" / "aledger",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(REPO / "share", app / "share")
    shutil.copytree(REPO / "data-example", app / "data-example")
    assert not (app / "lib" / "hl").exists()
    env = dict(os.environ, PYTHONPATH=str(app / "lib"),
               ALEDGER_DATA=str(tmp_path / "data"))
    help_run = subprocess.run(
        [sys.executable, "-m", "aledger.cli", "--help"],
        capture_output=True, text=True, env=env, cwd=app, timeout=60)
    assert help_run.returncode == 0, help_run.stderr
    init = subprocess.run(
        [sys.executable, "-m", "aledger.cli", "init", "--example"],
        capture_output=True, text=True, env=env, cwd=app, timeout=60)
    assert init.returncode == 0, init.stderr
    status = subprocess.run(
        [sys.executable, "-m", "aledger.cli", "status"],
        capture_output=True, text=True, env=env, cwd=app, timeout=60)
    assert status.returncode == 0, status.stderr
