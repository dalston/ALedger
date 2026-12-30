"""core.yamlmini: the app must run with NO yaml package installed.

Regression (Dec 22, 2026): Docker build failed twice on David's
workstation — pip/PyPI unreachable, then apt sources unreachable
(apt-get update ~360s, 'Unable to locate package hledger /
python3-yaml'). Image build is now network-free by default;
PyYAML dependency eliminated via internal yamlmini subset.
"""
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

from aledger.core import yamlmini
from aledger.services.lint_formats import lint_yaml

REPO = Path(__file__).resolve().parents[1]

CONFIG = {
    "web": {"host": "127.0.0.1", "port": 8080,
            "token_required": True},
    "ollama": {"endpoint": "http://127.0.0.1:11434",
               "model": "qwen4:latest", "fallback_model": "qwen2.5:3b",
               "enabled": True, "timeout": 120},
    "currency": {"default": "USD", "rates_source": "static"},
    "organizations": {"default": "organization-1"},
}
METADATA = {"id": "org-1", "name": "My Org: Test #1",
            "created_at": "2026-12-22T20:00:00+00:00",
            "archived_at": None, "notes": "line1\nline2"}
USERS = {"users": {
    "david": {"organizations": {"organization-1": "owner",
                                "org-2": "editor"}},
    "ashley": {"organizations": {}},
    "viewer": {"organizations": {"organization-1": "viewer"}},
}}


@pytest.mark.parametrize("shape", [CONFIG, METADATA, USERS,
                                   {"a": [1, 2.5, "yes", "true", "",
                                          None, True, "2026-01-01"],
                                    "b": [], "c": {},
                                    "d": [{"x": 1}, {"y": [2]}]}])
def test_round_trip_all_config_shapes(shape):
    assert yamlmini.load(yamlmini.dump(shape)) == shape


def test_dump_loadable_by_real_pyyaml_and_vice_versa():
    yaml = pytest.importorskip("yaml")
    for shape in (CONFIG, METADATA, USERS):
        assert yaml.safe_load(yamlmini.dump(shape)) == shape
        assert yamlmini.load(
            yaml.safe_dump(shape, sort_keys=False)) == shape


def test_load_handwritten_yaml():
    text = ("# comment\n"
            "web:\n"
            "  port: 8080 # trailing comment\n"
            "  host: '127.0.0.1'\n"
            "  token_required: yes\n"
            "list:\n"
            "- a\n"
            "- b: 1\n"
            "  c: 2\n"
            "flow: {a: [1, 2], b: {}, c: 'x: y'}\n"
            "empty:\n"
            "nothing: ~\n"
            "ratio: 1.5\n"
            "notes: |\n"
            "  hello\n"
            "  world\n")
    data = yamlmini.load(text)
    assert data["web"] == {"port": 8080, "host": "127.0.0.1",
                           "token_required": True}
    assert data["list"] == ["a", {"b": 1, "c": 2}]
    assert data["flow"] == {"a": [1, 2], "b": {}, "c": "x: y"}
    assert data["empty"] is None and data["nothing"] is None
    assert data["ratio"] == 1.5
    assert data["notes"] == "hello\nworld\n"
    assert yamlmini.load("") is None
    assert yamlmini.load("users: {}\n") == {"users": {}}


def test_load_errors_name_the_line():
    with pytest.raises(yamlmini.YamlMiniError) as exc:
        yamlmini.load("web:\n  port: [8080\n")
    assert exc.value.line == 2
    with pytest.raises(yamlmini.YamlMiniError):
        yamlmini.load("a:\n\tb: 1\n")


def test_lint_yaml_without_pyyaml():
    bad = lint_yaml("config/aledger.yaml", "web:\n  port: [8080\n",
                    _force_mini=True)
    assert bad[0]["code"] == "yaml-parse" and bad[0]["line"] == 2
    dup = lint_yaml("config/aledger.yaml",
                    "web:\n  port: 1\n  port: 2\n", _force_mini=True)
    assert [(d["line"], d["code"]) for d in dup] == [
        (3, "yaml-duplicate-key")]
    unknown = lint_yaml("config/aledger.yaml",
                        "web:\n  prot: 8080\nbogus: true\n",
                        _force_mini=True)
    assert [(d["line"], d["code"]) for d in unknown] == [
        (2, "yaml-unknown-key"), (3, "yaml-unknown-key")]
    assert lint_yaml("notes.yaml", "a: 1\n",
                     _force_mini=True) == []


def test_hledger_absent_degrades_coded(tmp_path):
    from aledger.mcp.hledger import HledgerError, run_hledger
    journal = tmp_path / "main.journal"
    journal.write_text("2026-01-01 x\n"
                       "    expenses:food  $1.00\n"
                       "    assets:bank\n")
    with pytest.raises(HledgerError) as exc:
        run_hledger(journal, tmp_path, "bal", [], [], binary="")
    assert exc.value.code == "hledger_not_found"
    assert "optional" in str(exc.value)


def test_image_layout_runs_with_yaml_blocked(tmp_path):
    """Simulate the image: copy exactly what Dockerfile COPYs,
    block the yaml package entirely, init + org create + status
    + web health must all work (stdlib only)."""
    app = tmp_path / "app"
    shutil.copytree(REPO / "lib" / "aledger", app / "lib" / "aledger",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(REPO / "share", app / "share")
    shutil.copytree(REPO / "data-example", app / "data-example")
    blocker = tmp_path / "blocker"
    blocker.mkdir()
    (blocker / "yaml.py").write_text(
        "raise ImportError('yaml blocked for test')\n")
    env = dict(os.environ,
               PYTHONPATH=f"{blocker}:{app / 'lib'}",
               ALEDGER_DATA=str(tmp_path / "data"))

    def run(*args):
        proc = subprocess.run(
            [sys.executable, "-m", "aledger.cli", *args],
            capture_output=True, text=True, env=env, cwd=app,
            timeout=60)
        assert proc.returncode == 0, (args, proc.stderr)
        return proc

    run("--help")
    run("init", "--example")
    run("org", "create", "org-2", "--name", "Second Org")
    run("status")
    run("check")
    # Config + metadata written by yamlmini, readable back.
    meta = (tmp_path / "data" / "organizations" / "org-2"
            / "config" / "metadata.yaml").read_text()
    assert yamlmini.load(meta)["name"] == "Second Org"

    server = subprocess.Popen(
        [sys.executable, "-m", "aledger.cli", "web",
         "--single-user", "--no-token", "--port", "18099"],
        env=env, cwd=app, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, text=True)
    try:
        deadline = time.time() + 20
        while True:
            try:
                with urllib.request.urlopen(
                        "http://127.0.0.1:18099/api/health"
                        "?organization=organization-1",
                        timeout=2) as resp:
                    assert resp.status == 200
                break
            except Exception:
                if time.time() > deadline or server.poll() is not None:
                    raise AssertionError(
                        "web health never came up: "
                        + (server.stdout.read()
                           if server.poll() is not None else ""))
                time.sleep(0.25)
    finally:
        server.terminate()
        server.wait(timeout=10)
