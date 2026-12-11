"""ops.gitops — `aledger git init|status|commit|log` over the data dir.

Purpose: version $ALEDGER_DATA (or one organization dir with
--organization) with the system git, so journal history is
recoverable. Inputs: optional organization id, commit message.
Outputs: small dicts (counts/branch/subjects); CLI prints them.
Invariants:
  - argv-list subprocess only, shell=False, hooks disabled
    (core.hooksPath=/dev/null) so a planted hook never runs.
  - `.web-token` is gitignored at init and unstaged before every
    commit even in a pre-existing repo: the token is never tracked.
  - Default commit message is timestamp + changed-file count only;
    never descriptions, amounts, or other financial data. Status
    reports counts, not filenames.
  - Missing git binary -> coded AledgerError, never a traceback.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from ..core.errors import AledgerError
from ..core.paths import data_root, organization_root

__all__ = ["git_init", "git_status", "git_commit", "git_log",
           "target_dir"]

_IGNORE_LINES = (".web-token", "config/.web-token", "**/.web-token",
                 "cache/", "backups/")
_TIMEOUT = 120


def target_dir(organization: str | None = None,
               root: Path | None = None) -> Path:
    """Repo dir: organization dir if given, else $ALEDGER_DATA."""
    if organization:
        try:
            return organization_root(organization, root)
        except ValueError as exc:
            raise AledgerError("bad-organization", str(exc)) from exc
    return root or data_root()


def _git_exe() -> str:
    exe = shutil.which("git")
    if not exe:
        raise AledgerError(
            "io-error", "git executable not found (git-missing)",
            hint="install git, then re-run `aledger git init`")
    return exe


def _run(target: Path, *argv: str,
         check: bool = True) -> subprocess.CompletedProcess:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    proc = subprocess.run(
        [_git_exe(), "-C", str(target),
         "-c", "core.hooksPath=/dev/null",
         "-c", "commit.gpgsign=false", *argv],
        shell=False, capture_output=True, text=True,
        timeout=_TIMEOUT, env=env)
    if check and proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip().splitlines()
        raise AledgerError(
            "io-error",
            f"git {argv[0]} failed: "
            f"{detail[-1] if detail else 'unknown error'}",
            hint="run `aledger git status`; check the data dir is "
                 "a git repo (`aledger git init`)")
    return proc


def _require_repo(target: Path) -> None:
    if not target.is_dir():
        raise AledgerError("not-found", f"no data dir at {target}",
                           hint="run `aledger init` first")
    if _run(target, "rev-parse", "--git-dir",
            check=False).returncode != 0:
        raise AledgerError(
            "io-error", f"{target} is not a git repository",
            hint="run `aledger git init` first")


def _ensure_gitignore(target: Path) -> None:
    path = target / ".gitignore"
    existing = path.read_text(encoding="utf-8") if path.is_file() else ""
    lines = existing.splitlines()
    missing = [ln for ln in _IGNORE_LINES if ln not in lines]
    if missing:
        text = existing
        if text and not text.endswith("\n"):
            text += "\n"
        text += "# aledger: secrets/caches are never tracked\n"
        text += "\n".join(missing) + "\n"
        path.write_text(text, encoding="utf-8")


def _ensure_identity(target: Path) -> None:
    """Local-only fallback identity so commit works on a fresh box.
    Never touches the user's global git config."""
    for key, value in (("user.name", "aledger"),
                       ("user.email", "aledger@localhost")):
        if _run(target, "config", "--get", key,
                check=False).returncode != 0:
            _run(target, "config", "--local", key, value)


def git_init(organization: str | None = None,
             root: Path | None = None) -> dict:
    target = target_dir(organization, root)
    target.mkdir(parents=True, exist_ok=True)
    already = _run(target, "rev-parse", "--git-dir",
                   check=False).returncode == 0
    if not already:
        _run(target, "init", "--quiet")
    _ensure_gitignore(target)
    _ensure_identity(target)
    return {"path": str(target), "initialized": not already,
            "already_repo": already}


def _porcelain(target: Path) -> list[tuple[str, str]]:
    out = _run(target, "status", "--porcelain=v1", "-z").stdout
    entries, parts = [], out.split("\0")
    i = 0
    while i < len(parts):
        entry = parts[i]
        i += 1
        if len(entry) < 4:
            continue
        code, name = entry[:2], entry[3:]
        if code[0] in "RC":  # rename/copy: next NUL field is origin
            i += 1
        entries.append((code, name))
    return entries


def git_status(organization: str | None = None,
               root: Path | None = None) -> dict:
    target = target_dir(organization, root)
    _require_repo(target)
    entries = _porcelain(target)
    branch = _run(target, "branch", "--show-current",
                  check=False).stdout.strip() or "(detached)"
    return {
        "path": str(target), "branch": branch,
        "staged": sum(1 for c, _ in entries
                      if c[0] not in " ?"),
        "modified": sum(1 for c, _ in entries if c[1] == "M"),
        "untracked": sum(1 for c, _ in entries if c == "??"),
        "changed": len(entries),
        "clean": not entries,
    }


def git_commit(message: str | None = None,
               organization: str | None = None,
               root: Path | None = None) -> dict:
    target = target_dir(organization, root)
    _require_repo(target)
    if message is not None:
        message = message.strip()
        if (not message or len(message) > 200
                or any(ord(c) < 32 for c in message)):
            raise AledgerError(
                "usage", "commit message must be one line, "
                "1-200 characters")
    _ensure_gitignore(target)
    _ensure_identity(target)
    _run(target, "add", "-A", "--", ".")
    staged = [n for n in _run(
        target, "diff", "--cached", "--name-only", "-z"
    ).stdout.split("\0") if n]
    # Belt and braces: a pre-existing repo may track the token
    # despite .gitignore. Unstage it; never commit it.
    tokens = [n for n in staged
              if Path(n).name == ".web-token"]
    for name in tokens:
        _run(target, "reset", "--quiet", "HEAD", "--", name,
             check=False)
    staged = [n for n in staged if n not in tokens]
    if not staged:
        return {"path": str(target), "committed": False,
                "files": 0, "message": "",
                "excluded_token": bool(tokens)}
    if message is None:
        stamp = datetime.now(timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ")
        message = (f"aledger data {stamp} "
                   f"({len(staged)} file"
                   f"{'s' if len(staged) != 1 else ''} changed)")
    _run(target, "commit", "--quiet", "-m", message)
    head = _run(target, "rev-parse", "--short", "HEAD").stdout.strip()
    return {"path": str(target), "committed": True,
            "files": len(staged), "message": message,
            "commit": head, "excluded_token": bool(tokens)}


def git_log(limit: int = 10, organization: str | None = None,
            root: Path | None = None) -> dict:
    if isinstance(limit, bool) or not isinstance(limit, int) \
            or not 1 <= limit <= 100:
        raise AledgerError("usage", "--limit must be 1-100")
    target = target_dir(organization, root)
    _require_repo(target)
    if _run(target, "rev-parse", "--verify", "HEAD",
            check=False).returncode != 0:
        return {"path": str(target), "commits": []}
    out = _run(target, "log", f"-{limit}",
               "--format=%h %cI %s").stdout
    return {"path": str(target),
            "commits": [ln for ln in out.splitlines() if ln]}
