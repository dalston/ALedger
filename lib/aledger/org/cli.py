"""org cli — `aledger org ...` subcommand. Wiring only; logic lives
in aledger.org (this package's __init__).

  aledger org create <id> [--name NAME] [--description TEXT]
  aledger org list [--all]
  aledger org show <id>
  aledger org rename <id> <new-id>
  aledger org archive <id>
  aledger org restore <id>
  aledger org delete <id> [--force]
  aledger org migrate [--yes] [--force]

Delete moves the org to $ALEDGER_DATA/trash/organizations/<id>-<ts>/
(never rm -rf); recovery is moving that dir back to organizations/.
Archive blocks import/web writes until restored. Migrate moves a
legacy households/ layout; it asks on a TTY and needs --yes when
stdin is not a TTY. Delete asks on a TTY and needs --force when
stdin is not a TTY.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from ..core.errors import extract_verbose, guard, is_verbose, set_verbose
from ..core.paths import data_root
from . import (archive_organization, create_organization,
               delete_organization, get_organization, legacy_layout_exists,
               list_organizations, migrate_legacy, rename_organization,
               restore_organization)

__all__ = ["main", "build_parser"]


def _confirm(prompt: str, force: bool) -> bool:
    """TTY confirmation; non-TTY requires --force (returns False)."""
    if force:
        return True
    if not sys.stdin.isatty():
        return False
    try:
        answer = input(f"{prompt} [y/N] ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        return False
    return answer in ("y", "yes")


def _print_org(meta: dict) -> None:
    state = "archived" if meta.get("archived") else "active"
    print(f"{meta['id']}  {meta.get('name') or ''}  [{state}]")
    print(f"  created: {meta.get('created_at') or '(unknown)'}")
    if meta.get("archived_at"):
        print(f"  archived: {meta['archived_at']}")
    if meta.get("notes"):
        print(f"  notes: {meta['notes']}")
    print(f"  path: {meta.get('path')}")


def _cmd_create(args) -> int:
    try:
        meta = create_organization(data_root(), args.id,
                                   name=args.name,
                                   description=args.description)
    except (ValueError, FileExistsError) as exc:
        print(f"org create: {exc}", file=sys.stderr)
        return 1
    print(f"created organization {meta['id']!r} "
          f"({meta.get('name')}) at {meta['path']}")
    print("next: aledger init --organization "
          f"{meta['id']} --example   # seed a journal")
    return 0


def _cmd_list(args) -> int:
    orgs = list_organizations(data_root(), include_archived=args.all)
    if not orgs:
        print("(no organizations yet)" if not args.all
              else "(no organizations yet, including archived)")
        return 0
    for meta in orgs:
        flag = " [archived]" if meta.get("archived") else ""
        name = f"  {meta.get('name')}" if meta.get("name") != meta["id"] \
            else ""
        print(f"{meta['id']}{name}{flag}")
    return 0


def _cmd_show(args) -> int:
    try:
        meta = get_organization(args.id, data_root())
    except FileNotFoundError as exc:
        print(f"org show: {exc}", file=sys.stderr)
        return 1
    _print_org(meta)
    return 0


def _cmd_rename(args) -> int:
    try:
        meta = rename_organization(data_root(), args.id, args.new_id)
    except (ValueError, FileExistsError, FileNotFoundError) as exc:
        print(f"org rename: {exc}", file=sys.stderr)
        return 1
    print(f"renamed organization {args.id!r} -> {meta['id']!r}")
    print(f"  path: {meta['path']}")
    print("  (ACL grants and the config default were updated "
          "when they pointed at the old id)")
    return 0


def _cmd_archive(args) -> int:
    try:
        meta = archive_organization(data_root(), args.id)
    except (ValueError, FileNotFoundError) as exc:
        print(f"org archive: {exc}", file=sys.stderr)
        return 1
    print(f"archived organization {meta['id']!r} "
          f"(archived_at {meta['archived_at']})")
    print("  excluded from default lists and from import/web writes; "
          "journal and data are kept.")
    return 0


def _cmd_restore(args) -> int:
    try:
        meta = restore_organization(data_root(), args.id)
    except (ValueError, FileNotFoundError) as exc:
        print(f"org restore: {exc}", file=sys.stderr)
        return 1
    print(f"restored organization {meta['id']!r}")
    return 0


def _cmd_delete(args) -> int:
    try:
        meta = get_organization(args.id, data_root())
    except FileNotFoundError as exc:
        print(f"org delete: {exc}", file=sys.stderr)
        return 1
    if not _confirm(
            f"Delete organization {args.id!r} "
            f"({meta.get('name')})? It will be moved to the trash, "
            "not erased.", args.force):
        print("org delete: cancelled (needs confirmation on a TTY, "
              "or --force when non-interactive)", file=sys.stderr)
        return 1
    result = delete_organization(data_root(), args.id)
    print(f"deleted organization {args.id!r}")
    print(f"  trashed to: {result['trashed_to']}")
    print(f"  recovery: {result['recovery']}")
    return 0


def _cmd_migrate(args) -> int:
    if not legacy_layout_exists(data_root()):
        print("org migrate: no legacy households/ layout found")
        return 0
    if not args.yes and not _confirm(
            "Move the legacy households/ layout to organizations/?",
            force=False):
        print("org migrate: cancelled (needs confirmation on a TTY, "
              "or --yes when non-interactive)", file=sys.stderr)
        return 1
    result = migrate_legacy(data_root(), yes=True, force=args.force)
    if not result.get("ok"):
        print(f"org migrate: {result['error']}", file=sys.stderr)
        return 1
    moved = result["moved"]
    print(f"migrated {len(moved)} organization(s): "
          f"{', '.join(moved) if moved else '(none)'}")
    if result["skipped"]:
        print(f"skipped (already in organizations/ or invalid id): "
              f"{', '.join(result['skipped'])}")
    print("  each moved org has config/metadata.yaml and a MIGRATED "
          "note; the old households/ dir is gone when empty.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="aledger org")
    p.add_argument("--verbose", action="store_true",
                   help="show deprecation notes for --household")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create", help="create an organization")
    c.add_argument("id")
    c.add_argument("--name")
    c.add_argument("--description")
    c.set_defaults(fn=_cmd_create)
    li = sub.add_parser("list", help="list organizations (active only)")
    li.add_argument("--all", action="store_true",
                    help="include archived organizations")
    li.set_defaults(fn=_cmd_list)
    s = sub.add_parser("show", help="show one organization")
    s.add_argument("id")
    s.set_defaults(fn=_cmd_show)
    r = sub.add_parser("rename", help="rename an organization")
    r.add_argument("id")
    r.add_argument("new_id")
    r.set_defaults(fn=_cmd_rename)
    a = sub.add_parser("archive", help="archive an organization")
    a.add_argument("id")
    a.set_defaults(fn=_cmd_archive)
    rs = sub.add_parser("restore", help="restore an archived organization")
    rs.add_argument("id")
    rs.set_defaults(fn=_cmd_restore)
    d = sub.add_parser("delete", help="delete (move to trash)")
    d.add_argument("id")
    d.add_argument("--force", action="store_true",
                   help="confirm without a TTY prompt")
    d.set_defaults(fn=_cmd_delete)
    m = sub.add_parser("migrate",
                       help="move a legacy households/ layout to "
                            "organizations/")
    m.add_argument("--yes", action="store_true",
                   help="confirm without a TTY prompt")
    m.add_argument("--force", action="store_true",
                   help="move non-colliding ids even when "
                        "organizations/ already has orgs")
    m.set_defaults(fn=_cmd_migrate)
    return p


@guard
def main(argv: list[str] | None = None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    _v, argv = extract_verbose(list(argv))
    if _v:
        set_verbose(True)
    args = build_parser().parse_args(argv)
    if is_verbose():
        args.verbose = True
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
