"""ops.workflow — `aledger workflow list|run|add|schedule`.

A workflow is a named list of steps stored in
$ALEDGER_DATA/config/workflows.json (0600). Each step is ONE
allowlisted aledger subcommand with validated arguments:

  check status doctor organizations categorize backup forecast
  recategorize report chart burndown tax-export

Security invariants (this replaces the legacy shell workflows):
  - CLI-only. There is no web route to create, edit, or run a
    workflow, and none may be added without re-auditing this file.
  - Steps are parsed to argv and validated against the allowlist
    at add time AND again at run time (the store is never trusted:
    a hand-edited workflows.json cannot smuggle a command in).
  - Shell metacharacters (`; & | > < $ \\`` newline, `$(...)`) are
    rejected anywhere in a step; unknown commands/flags and
    unvalidated values are rejected. Execution is in-process
    dispatch (ops.cli for backup, aledger.cli for the rest) —
    no shell, no subprocess, ever.
  - `schedule` only WRITES systemd user unit text + a cron line
    under $ALEDGER_DATA/config/systemd/ and prints install
    instructions. It never runs systemctl/crontab or enables
    anything; the user installs it themselves.
"""
from __future__ import annotations

import json
import re
import shlex
import sys
from pathlib import Path

from ..core.atomic import atomic_write
from ..core.errors import AledgerError
from ..core.paths import data_root, is_valid_organization_id

__all__ = ["ALLOWLIST", "parse_step", "validate_step", "add_workflow",
           "list_workflows", "run_workflow", "schedule_workflow",
           "workflows_path"]

_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_META = re.compile(r"[;&|<>$`\\\n\r\x00]|\$\(|\|\||&&")
_ORG = {"--organization": "org", "--household": "org"}
# cmd -> (value flags {flag: kind}, bool flags, positional kind|None)
ALLOWLIST: dict[str, tuple[dict, set, str | None]] = {
    "check": (dict(_ORG), {"--verbose", "-v"}, None),
    "status": (dict(_ORG), {"--verbose", "-v"}, None),
    "doctor": (dict(_ORG), {"--verbose", "-v"}, None),
    "organizations": (dict(_ORG), {"--verbose", "-v"}, None),
    "categorize": ({}, set(), "word"),
    "backup": ({"--out": "path"}, {"--json"}, None),
    "forecast": ({**_ORG, "--months": "int", "--prefix": "prefix",
                  "--today": "date"},
                 {"--json", "--verbose", "-v"}, None),
    "recategorize": (dict(_ORG),
                     {"--dry-run", "--yes", "--all", "--learn",
                      "--json", "--verbose", "-v"}, None),
    "report": ({**_ORG, "--month": "month", "--year": "year",
                "--format": "format", "--out": "path"}, set(), None),
    "chart": ({**_ORG, "--months": "int", "--format": "format",
               "--commodity": "word", "--out": "path"},
              {"--ascii"}, None),
    "burndown": ({**_ORG, "--month": "month",
                  "--format": "format", "--out": "path"},
                 set(), None),
    "tax-export": ({**_ORG, "--year": "year",
                    "--format": "format", "--out": "path"},
                   set(), None),
}
_KINDS = {
    "org": lambda v: is_valid_organization_id(v),
    "int": lambda v: v.isdigit() and 1 <= int(v) <= 120,
    "month": lambda v: bool(re.fullmatch(
        r"\d{4}-(0[1-9]|1[0-2])", v)),
    "year": lambda v: bool(re.fullmatch(r"(19|20)\d{2}", v)),
    "date": lambda v: bool(re.fullmatch(
        r"\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])", v)),
    "format": lambda v: v in ("table", "csv", "json", "svg",
                              "terminal"),
    "prefix": lambda v: bool(re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9 _-]*(:[A-Za-z0-9][A-Za-z0-9 _-]*)*:?",
        v)),
    "path": lambda v: bool(v) and not v.startswith("-") and bool(
        re.fullmatch(r"[A-Za-z0-9_./~+@%=-]+", v))
        and ".." not in Path(v).parts,
    "word": lambda v: bool(re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9 .,_:/@%+=()#-]*", v)),
}


def _bad(message: str) -> AledgerError:
    return AledgerError(
        "usage", message,
        hint="steps are allowlisted aledger commands only: "
             + " ".join(sorted(ALLOWLIST)))


def validate_step(argv: list[str]) -> list[str]:
    """Validate one step argv against the allowlist. Returns argv."""
    if not argv or not all(isinstance(a, str) for a in argv):
        raise _bad("empty workflow step")
    for token in argv:
        if _META.search(token):
            raise _bad(f"shell metacharacters are not allowed "
                       f"in workflow steps: {token!r}")
    cmd, args = argv[0], argv[1:]
    if cmd not in ALLOWLIST:
        raise _bad(f"command {cmd!r} is not allowlisted for "
                   "workflows")
    value_flags, bool_flags, positional = ALLOWLIST[cmd]
    i = 0
    while i < len(args):
        token = args[i]
        if token in bool_flags:
            i += 1
        elif token in value_flags:
            if i + 1 >= len(args):
                raise _bad(f"{token} needs a value")
            kind = value_flags[token]
            if not _KINDS[kind](args[i + 1]):
                raise _bad(f"invalid {kind} value for {token}: "
                           f"{args[i + 1]!r}")
            i += 2
        elif token.startswith("-"):
            raise _bad(f"flag {token!r} is not allowed for "
                       f"`{cmd}` in workflows")
        elif positional and _KINDS[positional](token):
            i += 1
        else:
            raise _bad(f"unexpected argument {token!r} for "
                       f"`{cmd}` in workflows")
    if positional and not args:
        raise _bad(f"`{cmd}` needs at least one argument")
    return list(argv)


def parse_step(text: str) -> list[str]:
    """Parse one --step string to validated argv. Quoting is for
    grouping only; metacharacters are rejected even when quoted."""
    if not isinstance(text, str) or _META.search(text):
        raise _bad(f"shell metacharacters are not allowed in "
                   f"workflow steps: {text!r}")
    try:
        argv = shlex.split(text)
    except ValueError as exc:
        raise _bad(f"cannot parse step {text!r}: {exc}")
    return validate_step(argv)


def workflows_path(root: Path | None = None) -> Path:
    return (root or data_root()) / "config" / "workflows.json"


def _load(root: Path | None) -> dict:
    path = workflows_path(root)
    if not path.is_file():
        return {"workflows": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data.get("workflows"), dict):
            raise ValueError("missing 'workflows' object")
    except (ValueError, AttributeError) as exc:
        raise AledgerError("bad-config",
                           f"corrupt {path}: {exc}",
                           hint="fix or remove the file; it is "
                                "never overwritten automatically")
    return data


def _save(root: Path | None, data: dict) -> None:
    atomic_write(workflows_path(root),
                 json.dumps(data, indent=2, sort_keys=True) + "\n")


def _check_name(name: str) -> str:
    if not _NAME.match(name or ""):
        raise _bad(f"invalid workflow name {name!r} "
                   "(slug: letters, digits, '-', '_')")
    return name


def add_workflow(name: str, steps: list[str],
                 root: Path | None = None,
                 force: bool = False) -> dict:
    _check_name(name)
    if not steps:
        raise _bad("workflow needs at least one --step")
    parsed = [parse_step(step) for step in steps]
    data = _load(root)
    if name in data["workflows"] and not force:
        raise AledgerError(
            "bad-input", f"workflow {name!r} already exists",
            hint="re-run with --force to replace it")
    data["workflows"][name] = {"steps": parsed}
    _save(root, data)
    return {"name": name, "steps": parsed}


def list_workflows(root: Path | None = None) -> list[dict]:
    data = _load(root)
    return [{"name": name,
             "steps": wf.get("steps", []),
             "schedule": wf.get("schedule")}
            for name, wf in sorted(data["workflows"].items())]


def _dispatch(argv: list[str]) -> int:
    """In-process dispatch. Lazy imports avoid a cli<->ops cycle."""
    if argv[0] == "backup":
        from .cli import main as ops_main
        return ops_main(argv)
    from ..cli import main as cli_main
    return cli_main(argv)


def run_workflow(name: str, root: Path | None = None,
                 dispatch=None) -> dict:
    _check_name(name)
    data = _load(root)
    workflow = data["workflows"].get(name)
    if workflow is None:
        raise AledgerError("not-found", f"no workflow {name!r}",
                           hint="see `aledger workflow list`")
    # Re-validate every step: the store is never trusted.
    steps = [validate_step(step)
             for step in workflow.get("steps", [])]
    if not steps:
        raise _bad(f"workflow {name!r} has no steps")
    run = dispatch or _dispatch
    results = []
    for argv in steps:
        print(f"workflow {name}: {' '.join(argv)}")
        try:
            rc = run(list(argv))
        except SystemExit as exc:  # argparse usage error in a step
            rc = exc.code if isinstance(exc.code, int) else 1
        results.append({"step": argv, "exit_code": rc})
        if rc != 0:
            break
    return {"name": name, "results": results,
            "exit_code": results[-1]["exit_code"] if results else 1}


def schedule_workflow(name: str, daily: str,
                      root: Path | None = None) -> dict:
    """Write systemd user unit text + cron line; enable NOTHING."""
    _check_name(name)
    match = re.fullmatch(r"([01]\d|2[0-3]):([0-5]\d)", daily or "")
    if not match:
        raise _bad(f"invalid --daily time {daily!r}; use HH:MM")
    hour, minute = match.groups()
    data = _load(root)
    if name not in data["workflows"]:
        raise AledgerError("not-found", f"no workflow {name!r}",
                           hint="add it first: `aledger workflow "
                                "add NAME --step ...`")
    base = root or data_root()
    if any(c in str(base) for c in '\n"'):
        raise _bad("data root path cannot be quoted in a unit file")
    exe = sys.executable
    service = (
        "[Unit]\n"
        f"Description=ALedger workflow {name}\n\n"
        "[Service]\nType=oneshot\n"
        f"Environment=ALEDGER_DATA={base}\n"
        f"ExecStart={exe} -m aledger.cli workflow run {name}\n")
    timer = (
        "[Unit]\n"
        f"Description=Run ALedger workflow {name} daily\n\n"
        "[Timer]\n"
        f"OnCalendar=*-*-* {hour}:{minute}:00\n"
        "Persistent=true\n\n"
        "[Install]\nWantedBy=timers.target\n")
    unit_dir = base / "config" / "systemd"
    stem = f"aledger-workflow-{name}"
    atomic_write(unit_dir / f"{stem}.service", service, mode=0o644)
    atomic_write(unit_dir / f"{stem}.timer", timer, mode=0o644)
    cron = (f"{int(minute)} {int(hour)} * * * "
            f"ALEDGER_DATA={shlex.quote(str(base))} "
            f"{shlex.quote(exe)} -m aledger.cli workflow run {name}")
    data["workflows"][name]["schedule"] = {"daily": daily}
    _save(root, data)
    instructions = [
        "Nothing was enabled. To install the systemd user timer:",
        f"  cp {unit_dir}/{stem}.service "
        f"{unit_dir}/{stem}.timer ~/.config/systemd/user/",
        "  systemctl --user daemon-reload",
        f"  systemctl --user enable --now {stem}.timer",
        "Or add this cron line yourself (crontab -e):",
        f"  {cron}",
    ]
    return {"name": name, "daily": daily,
            "service": str(unit_dir / f"{stem}.service"),
            "timer": str(unit_dir / f"{stem}.timer"),
            "cron": cron, "instructions": instructions}
