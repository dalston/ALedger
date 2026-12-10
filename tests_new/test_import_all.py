"""test_import_all — every aledger subpackage imports; bug simulation.

The rules/ package was once invisible to git (a bare `rules/` line in
.gitignore matched lib/aledger/rules/), so a fresh clone lacked it and
`aledger` failed with a bare ModuleNotFoundError. These tests pin the
import surface and the actionable error message. Hermetic: no network,
all scratch copies under tmp_path.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import aledger
import aledger.ai
import aledger.auth
import aledger.budget
import aledger.categorize
import aledger.cli
import aledger.core
import aledger.csv_import
import aledger.currency
import aledger.forecast
import aledger.journal
import aledger.plugins
import aledger.rules
import aledger.systemd
import aledger.web
from aledger.core import doctor

SUBPACKAGES = ("core", "journal", "csv_import", "rules", "categorize",
               "budget", "forecast", "ai", "auth", "currency",
               "plugins", "systemd", "web")


def _repo_lib() -> Path:
    return Path(aledger.__file__).resolve().parent.parent


def test_every_subpackage_imports_under_lib_aledger():
    lib = _repo_lib()
    assert lib.name == "lib"
    for name in SUBPACKAGES:
        mod = sys.modules.get(f"aledger.{name}")
        assert mod is not None, f"aledger.{name} not imported"
        assert mod.__file__ is not None
        assert Path(mod.__file__).resolve().is_relative_to(
            lib / "aledger"), f"{name} loaded from {mod.__file__}"
    assert Path(aledger.cli.__file__).resolve().is_relative_to(
        lib / "aledger")


def test_doctor_reports_all_found():
    rep = doctor.doctor_report()
    assert rep["ok"] is True
    assert rep["aledger_file"] is not None
    assert all(p["status"] == "found" for p in rep["packages"].values())
    assert rep["packages"]["rules"]["path"] is not None


def _scratch_lib(tmp_path: Path, *, delete_rules: bool = False) -> Path:
    scratch = tmp_path / "lib"
    shutil.copytree(_repo_lib(), scratch,
                    ignore=shutil.ignore_patterns("__pycache__"))
    if delete_rules:
        (scratch / "aledger" / "rules" / "__init__.py").unlink()
    return scratch


def _run(argv: list[str], pythonpath: str, tmp_path: Path):
    env = dict(os.environ)
    env["PYTHONPATH"] = pythonpath
    env["ALEDGER_DATA"] = str(tmp_path / "data")
    return subprocess.run([sys.executable, *argv], env=env, cwd=tmp_path,
                          capture_output=True, text=True, timeout=60)


def test_missing_rules_gives_actionable_error(tmp_path):
    """Simulate the fresh-clone bug: rules/__init__.py absent."""
    scratch = _scratch_lib(tmp_path, delete_rules=True)
    proc = _run(["-m", "aledger.cli", "--version"], str(scratch), tmp_path)
    assert proc.returncode == 1
    assert "rules" in proc.stderr
    assert "git pull" in proc.stderr
    assert "aledger package:" in proc.stderr
    assert "PYTHONPATH:" in proc.stderr


def test_doctor_reports_shadowing_package(tmp_path):
    """An empty `aledger` package earlier on sys.path shadows the real one."""
    shadow = tmp_path / "shadow" / "aledger"
    shadow.mkdir(parents=True)
    (shadow / "__init__.py").write_text('"""Empty shadow package."""\n')
    doctor_py = _repo_lib() / "aledger" / "core" / "doctor.py"
    pythonpath = os.pathsep.join(
        [str(tmp_path / "shadow"), str(_repo_lib())])
    proc = _run([str(doctor_py)], pythonpath, tmp_path)
    assert proc.returncode == 1
    assert str(shadow / "__init__.py") in proc.stdout
    assert "package rules: missing" in proc.stdout
