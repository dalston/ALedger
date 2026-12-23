"""Docker build must not depend on PyPI.

Regression (Dec 22, 2026): `RUN pip install --no-cache-dir -e .`
failed on David's workstation. Editable install with build isolation
fetches setuptools + the PyYAML wheel from PyPI, so the build breaks
wherever PyPI is unreachable from the build container. The app runs
from its source tree via PYTHONPATH (like bin/aledger); PyYAML comes
from Debian apt alongside hledger. No pip in the image build, ever.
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


def test_runtime_dep_from_apt_and_import_proven_at_build():
    assert "python3-yaml" in DOCKERFILE
    assert "hledger" in DOCKERFILE
    # Build fails at this named step if yaml/aledger cannot import.
    assert "import yaml, aledger.cli" in DOCKERFILE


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
