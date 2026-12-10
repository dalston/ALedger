"""doctor — self-check: is the `aledger` package complete?

Purpose: detect a partial checkout/install (e.g. a subpackage missing
  because .gitignore hid it from git) and report exactly which
  `aledger` copy Python is using, so the fix is obvious.
Inputs: the running interpreter's sys.path / PYTHONPATH, plus a
  read-only `git ls-files` for the tracked hint (never writes).
Outputs: doctor_report() -> dict; main(argv) prints one human-readable
  line per subpackage plus environment lines, returns 0 when every
  subpackage is found, 1 otherwise.
Invariants:
  - Read-only: never writes, installs, or modifies repo/data.
  - No network; no journal/config reads; importlib probing only.
  - A package counts as found only when importlib finds a spec whose
    origin is a real file (shadowing by an empty `aledger` dir shows
    up as MISSING with the shadowing path reported).
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

__all__ = ["SUBPACKAGES", "doctor_report", "main",
           "report_missing_package"]

SUBPACKAGES = ("core", "journal", "csv_import", "rules", "categorize",
               "budget", "forecast", "ai", "auth", "currency",
               "plugins", "systemd", "web", "org")


def _spec_origin(name: str) -> str | None:
    """Resolved file path for `aledger.<name>`, or None if not found."""
    try:
        spec = importlib.util.find_spec(f"aledger.{name}")
    except (ImportError, ValueError, AttributeError):
        return None
    if spec is None or spec.origin is None:
        return None
    return str(Path(spec.origin).resolve())


def _provider_entry(aledger_file: str | None) -> str | None:
    """The sys.path entry that supplied the `aledger` package."""
    if not aledger_file:
        return None
    target = Path(aledger_file).resolve()
    for entry in sys.path:
        if not entry:
            continue
        cand = (Path(entry) / "aledger" / "__init__.py").resolve() \
            if (Path(entry) / "aledger" / "__init__.py").exists() \
            else None
        if cand is not None and cand == target:
            return entry
    return None


def _repo_root(aledger_file: str | None) -> Path | None:
    """Repo root by walking up from the package file to a `.git` dir."""
    start = Path(aledger_file).parent if aledger_file else Path.cwd()
    for parent in [start, *start.parents]:
        if (parent / ".git").exists():
            return parent
    return None


def _tracked(root: Path | None, name: str) -> bool | None:
    """True if lib/aledger/<name>/ has tracked files, False if none,
    None when git/the repo is unavailable (hint only, never fatal)."""
    if root is None:
        return None
    try:
        out = subprocess.run(
            ["git", "ls-files", f"lib/aledger/{name}/"],
            cwd=root, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    return bool(out.stdout.strip())


def doctor_report() -> dict:
    """Self-check report. Keys: python_version, pythonpath,
    aledger_file, sys_path_provider, packages {name: {status, path}},
    tracked {name: bool|None}, ok."""
    try:
        spec = importlib.util.find_spec("aledger")
        aledger_file = str(Path(spec.origin).resolve()) \
            if spec is not None and spec.origin else None
    except (ImportError, ValueError, AttributeError):
        aledger_file = None
    packages: dict[str, dict[str, str | None]] = {}
    tracked: dict[str, bool | None] = {}
    root = _repo_root(aledger_file)
    for name in SUBPACKAGES:
        path = _spec_origin(name)
        packages[name] = {"status": "found" if path else "missing",
                          "path": path}
        tracked[name] = _tracked(root, name)
    ok = all(p["status"] == "found" for p in packages.values())
    return {
        "python_version": sys.version.split()[0],
        "pythonpath": os.environ.get("PYTHONPATH", ""),
        "aledger_file": aledger_file,
        "sys_path_provider": _provider_entry(aledger_file),
        "packages": packages,
        "tracked": tracked,
        "ok": ok,
    }


def main(argv: list[str] | None = None) -> int:
    """Print the self-check; return 0 when every subpackage is found."""
    _ = argv  # human-readable report takes no options (yet)
    rep = doctor_report()
    print(f"python: {rep['python_version']}")
    print(f"aledger: {rep['aledger_file'] or 'not found'}")
    print(f"sys.path entry: {rep['sys_path_provider'] or '(none)'}")
    print(f"PYTHONPATH: {rep['pythonpath'] or '(unset)'}")
    for name in SUBPACKAGES:
        pkg = rep["packages"][name]
        line = f"package {name}: {pkg['status']}" \
            + (f" {pkg['path']}" if pkg["path"] else "")
        if pkg["status"] == "missing":
            line += "  <-- MISSING"
            if rep["tracked"][name] is False:
                line += " (on disk? check `git ls-files " \
                    f"lib/aledger/{name}/` — empty means never committed)"
        print(line)
    if rep["ok"]:
        print("doctor: OK — all aledger subpackages found")
        return 0
    print("doctor: FAIL — a package is missing; most likely cause is a "
          "partial checkout. Fix: `git fetch origin && git checkout "
          "overhaul/vibe-coding-architecture && git pull`, then "
          "`ls lib/aledger/rules/` and `git ls-files lib/aledger/rules/`")
    return 1


if __name__ == "__main__":
    sys.exit(main())


def report_missing_package(exc: Exception) -> None:
    """Actionable error when an `aledger` subpackage cannot be imported.

    Happens on a partial checkout (e.g. lib/aledger/rules/ was never
    committed because .gitignore hid it). Prints where the `aledger`
    package actually came from so the fix is obvious.
    """
    try:
        import aledger as _pkg
        pkg_file = getattr(_pkg, "__file__", None) or "not found"
    except Exception:
        pkg_file = "not found"
    provider = "(none)"
    if pkg_file != "not found":
        target = Path(pkg_file).resolve()
        for entry in sys.path:
            if not entry:
                continue
            cand = Path(entry) / "aledger" / "__init__.py"
            if cand.exists() and cand.resolve() == target:
                provider = entry
                break
    print(f"aledger: cannot import subpackage: {exc}", file=sys.stderr)
    print(f"aledger package: {pkg_file}", file=sys.stderr)
    print(f"PYTHONPATH: {os.environ.get('PYTHONPATH', '(unset)')}",
          file=sys.stderr)
    print(f"sys.path entry that supplied it: {provider}", file=sys.stderr)
    print("hint: this usually means the checkout is missing a package "
          "directory (e.g. lib/aledger/rules/). Fix:", file=sys.stderr)
    print("  git fetch origin && git checkout "
          "overhaul/vibe-coding-architecture && git pull",
          file=sys.stderr)
    print("  ls lib/aledger/rules/", file=sys.stderr)
    print("  git ls-files lib/aledger/rules/", file=sys.stderr)
