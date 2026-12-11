"""ops.cli — dispatch for git/backup/restore/completions/workflow/
template. Coordinator wiring in lib/aledger/cli.py (passthrough,
command name included, like pipeline/reports):

    from .ops.cli import main as _ops_main
    if head in ("git", "backup", "restore", "completions",
                "workflow", "template"):
        return _ops_main([head] + rest)

Mutations that replace data (restore, template apply) confirm on a
TTY and require --yes when stdin is not a TTY, matching entry.cli.
Wiring only; logic lives in the sibling modules.
"""
from __future__ import annotations

import argparse
import json
import sys

from ..core.errors import AledgerError, guard
from ..org.flags import add_organization_argument, resolve_organization
from . import backup as backup_mod
from . import completions as completions_mod
from . import gitops, templates, workflow

__all__ = ["main", "build_parser", "COMMANDS"]

COMMANDS = ("git", "backup", "restore", "completions",
            "workflow", "template")


def _require_yes(yes: bool, prompt: str) -> None:
    if yes:
        return
    if sys.stdin.isatty():
        try:
            answer = input(f"{prompt} [y/N] ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            answer = ""
        if answer in ("y", "yes"):
            return
    raise AledgerError(
        "usage", "cancelled (confirm on a TTY, or pass --yes "
        "when non-interactive)")


def _emit(args, result, human: str) -> int:
    if getattr(args, "json", False):
        print(json.dumps(result, indent=2, default=str))
    else:
        print(human)
    return 0


def _common(parser, org: bool = False, yes: bool = False):
    if org:
        add_organization_argument(parser)
    if yes:
        parser.add_argument("--yes", action="store_true",
                            help="confirm (required non-TTY)")
    parser.add_argument("--json", action="store_true",
                        help="machine-readable output")
    return parser


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="aledger")
    sub = parser.add_subparsers(dest="command", required=True)

    git = sub.add_parser("git", help="version the data dir with git")
    gsub = git.add_subparsers(dest="git_command", required=True)
    for name in ("init", "status"):
        _common(gsub.add_parser(name), org=True)
    p = _common(gsub.add_parser("commit"), org=True)
    p.add_argument("-m", "--message",
                   help="default: timestamp + file count only")
    p = _common(gsub.add_parser("log"), org=True)
    p.add_argument("--limit", type=int, default=10)

    p = _common(sub.add_parser(
        "backup", help="tar.gz of $ALEDGER_DATA + hash manifest "
        "(.web-token excluded)"))
    p.add_argument("--out", help="output FILE "
                   "(default $ALEDGER_DATA/backups/...)")
    p = _common(sub.add_parser(
        "restore", help="verify + restore a backup archive"),
        yes=True)
    p.add_argument("file")

    p = sub.add_parser("completions",
                       help="print bash/zsh completion script")
    p.add_argument("shell", choices=("bash", "zsh"))

    wf = sub.add_parser("workflow",
                        help="allowlisted command workflows "
                        "(CLI-only, never web-creatable)")
    wsub = wf.add_subparsers(dest="workflow_command", required=True)
    _common(wsub.add_parser("list"))
    _common(wsub.add_parser("run")).add_argument("name")
    p = _common(wsub.add_parser("add"))
    p.add_argument("name")
    p.add_argument("--step", action="append", required=True,
                   metavar="CMD",
                   help="allowlisted aledger command; repeatable")
    p.add_argument("--force", action="store_true")
    p = _common(wsub.add_parser("schedule"))
    p.add_argument("name")
    p.add_argument("--daily", required=True, metavar="HH:MM",
                   help="write systemd timer/cron text; "
                   "enables nothing")

    tpl = sub.add_parser("template",
                         help="reusable transaction templates")
    tsub = tpl.add_subparsers(dest="template_command", required=True)
    _common(tsub.add_parser("list"), org=True)
    p = _common(tsub.add_parser("add"), org=True)
    p.add_argument("name")
    p.add_argument("--description", required=True)
    p.add_argument("--account", required=True)
    p.add_argument("--amount", required=True)
    p.add_argument("--from-account")
    p.add_argument("--tag", action="append", default=[])
    p.add_argument("--force", action="store_true")
    p = _common(tsub.add_parser("apply"), org=True, yes=True)
    p.add_argument("name")
    p.add_argument("--date", help="YYYY-MM-DD (default today)")
    p = _common(tsub.add_parser("delete"), org=True, yes=True)
    p.add_argument("name")
    return parser


def _run_git(args) -> int:
    org = getattr(args, "organization", None) \
        or getattr(args, "household", None)
    cmd = args.git_command
    if cmd == "init":
        result = gitops.git_init(org)
        human = (f"{'initialized' if result['initialized'] else 'already a repo'}: "
                 f"{result['path']} (.web-token gitignored)")
    elif cmd == "status":
        result = gitops.git_status(org)
        human = (f"{result['path']} [{result['branch']}] "
                 f"{'clean' if result['clean'] else ''}"
                 f"staged={result['staged']} "
                 f"modified={result['modified']} "
                 f"untracked={result['untracked']}")
    elif cmd == "commit":
        result = gitops.git_commit(args.message, org)
        human = (f"committed {result['commit']}: "
                 f"{result['message']}" if result["committed"]
                 else "nothing to commit")
        if result["excluded_token"]:
            human += " (.web-token excluded)"
    else:  # log
        result = gitops.git_log(args.limit, org)
        human = "\n".join(result["commits"]) or "(no commits yet)"
    return _emit(args, result, human)


def _run_workflow(args) -> int:
    cmd = args.workflow_command
    if cmd == "list":
        rows = workflow.list_workflows()
        human = "\n".join(
            f"{r['name']}: "
            + " ; ".join(" ".join(s) for s in r["steps"])
            + (f"  [daily {r['schedule']['daily']}]"
               if r["schedule"] else "")
            for r in rows) or "(no workflows)"
        return _emit(args, {"workflows": rows}, human)
    if cmd == "add":
        result = workflow.add_workflow(args.name, args.step,
                                       force=args.force)
        return _emit(args, result,
                     f"workflow {args.name}: "
                     f"{len(result['steps'])} step(s) saved")
    if cmd == "schedule":
        result = workflow.schedule_workflow(args.name, args.daily)
        return _emit(args, result,
                     "\n".join(result["instructions"]))
    result = workflow.run_workflow(args.name)  # run
    if getattr(args, "json", False):
        print(json.dumps(result, indent=2))
    return result["exit_code"]


def _run_template(args) -> int:
    org = resolve_organization(args)
    cmd = args.template_command
    if cmd == "list":
        rows = templates.list_templates(org)
        human = "\n".join(
            f"{r['name']}: {r['description']}  {r['account']}  "
            f"{r['amount']}" for r in rows) or "(no templates)"
        return _emit(args, {"organization": org,
                            "templates": rows}, human)
    if cmd == "add":
        result = templates.add_template(
            org, args.name, description=args.description,
            account=args.account, amount=args.amount,
            from_account=args.from_account, tags=args.tag,
            force=args.force)
        return _emit(args, result, f"template {args.name} saved")
    if cmd == "delete":
        _require_yes(args.yes, f"delete template {args.name!r}?")
        result = templates.delete_template(org, args.name)
        return _emit(args, result, f"template {args.name} deleted")
    _require_yes(args.yes,
                 f"apply template {args.name!r} to {org!r}?")
    result = templates.apply_template(org, args.name, date=args.date)
    entry = result["entry"]
    return _emit(args, {"organization": org, **result},
                 f"added {entry['date']} {entry['description']}")


def _run(args) -> int:
    cmd = args.command
    if cmd == "git":
        return _run_git(args)
    if cmd == "backup":
        result = backup_mod.create_backup(args.out)
        return _emit(
            args, result,
            f"backup: {result['path']} ({result['files']} files, "
            f"{result['bytes']} bytes)\n"
            f"warning: {result['note']}")
    if cmd == "restore":
        _require_yes(args.yes,
                     f"restore {args.file} over the data dir?")
        result = backup_mod.restore_backup(args.file)
        human = (f"restored {result['files']} files to "
                 f"{result['restored_to']}")
        if result["pre_restore_backup"]:
            human += (f"\npre-restore backup: "
                      f"{result['pre_restore_backup']}")
        return _emit(args, result, human)
    if cmd == "completions":
        sys.stdout.write(completions_mod.generate(args.shell))
        return 0
    if cmd == "workflow":
        return _run_workflow(args)
    if cmd == "template":
        return _run_template(args)
    raise AledgerError("usage", f"unknown ops command {cmd!r}")


@guard
def main(argv: list[str] | None = None) -> int:
    return _run(build_parser().parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
