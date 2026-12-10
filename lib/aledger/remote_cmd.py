"""remote_cmd — `aledger remote ...` subcommands (workstation side).

Purpose: CLI front end for aledger.remote.RemoteClient. The coordinator
  wires this into cli.py as the `remote` subcommand; this module exposes
  main(argv) -> int and one _cmd_* function per subcommand.
Inputs: argv (after `remote`), env ALEDGER_URL / ALEDGER_WEB_TOKEN.
Outputs: human-readable stdout; exit 0 on success, 1 on remote failure,
  2 on usage / not-yet-available.
Invariants:
  - Money printed from Decimal, never float.
  - The full token never appears in output (see mask_token).
  - `remote import` POSTs to the token-gated /api/import endpoint
    (editor/owner role); the server runs the same import_csv
    pipeline as the CLI (atomic write, backup, dedupe, archive).
"""
from __future__ import annotations

import argparse
import sys
from decimal import Decimal

from .remote import RemoteClient, RemoteError, mask_token

__all__ = ["main", "build_parser"]

def _org(args) -> str | None:
    from .org import resolve_organization
    return resolve_organization(args) if (
        getattr(args, "organization", None)
        or getattr(args, "household", None)) else None


def _cmd_import(args) -> int:
    try:
        result = _client(args).import_csv(args.file, _org(args))
    except RemoteError as exc:
        print(f"remote import: FAIL — {exc}", file=sys.stderr)
        return 1
    print(f"remote import: {result.get('imported')} imported "
          f"into {result.get('organization')}")
    print(f"  archived to: {result.get('archived_to')}")
    return 0


def _client(args) -> RemoteClient:
    return RemoteClient(base_url=args.url, token=args.token)


def _cmd_status(args) -> int:
    client = _client(args)
    try:
        health = client.health()
    except RemoteError as exc:
        print(f"remote status: FAIL — {exc}", file=sys.stderr)
        return 1
    print(f"remote: ok — {health.get('status', 'ok')}")
    print(f"  url:        {client.base_url}")
    print(f"  organization:  {health.get('organization')}")
    print(f"  txns:       {health.get('transactions')}")
    print(f"  token:      {mask_token(client.token)}")
    return 0


def _cmd_balance(args) -> int:
    try:
        result = _client(args).balance(_org(args))
    except RemoteError as exc:
        print(f"remote balance: FAIL — {exc}", file=sys.stderr)
        return 1
    print(f"balances ({result.get('organization')}):")
    for account, by_cur in sorted(result.get("balances", {}).items()):
        for commodity, total in sorted(by_cur.items()):
            assert isinstance(total, Decimal)
            print(f"  {account}: {total} {commodity}")
    return 0


def _cmd_transactions(args) -> int:
    try:
        result = _client(args).transactions(args.limit, _org(args))
    except RemoteError as exc:
        print(f"remote transactions: FAIL — {exc}", file=sys.stderr)
        return 1
    print(f"transactions ({result.get('organization')}), newest first:")
    for txn in result.get("transactions", []):
        for posting in txn["postings"]:
            amount = posting["amount"]
            if amount is not None:
                assert isinstance(amount, Decimal)
            print(f"  {txn['date']} {txn['description'][:40]:40} "
                  f"{posting['account']} {amount} "
                  f"{posting['commodity'] or ''}".rstrip())
    return 0


def _cmd_organizations(args) -> int:
    try:
        rows = _client(args).organizations()
    except RemoteError as exc:
        print(f"remote organizations: FAIL — {exc}", file=sys.stderr)
        return 1
    if not rows:
        print("(no organizations accessible with this token)")
        return 0
    for row in rows:
        flag = " [archived]" if row.get("archived") else ""
        print(f"  {row['organization']} ({row['role']}){flag}")
    return 0


def _cmd_organizations_alias(args) -> int:
    # Deprecated alias for `remote organizations` (pre-rename name).
    if getattr(args, "verbose", False):
        print("deprecated: `aledger remote households` is deprecated; "
              "use `aledger remote organizations` instead", file=sys.stderr)
    return _cmd_organizations(args)


def _cmd_org_show(args) -> int:
    try:
        row = _client(args).organization(args.id)
    except RemoteError as exc:
        print(f"remote organization: FAIL — {exc}", file=sys.stderr)
        return 1
    print(f"{row['id']}  {row.get('name') or ''}  "
          f"[{'archived' if row.get('archived') else 'active'}]")
    print(f"  created: {row.get('created_at') or '(unknown)'}")
    if row.get("archived_at"):
        print(f"  archived: {row['archived_at']}")
    if row.get("notes"):
        print(f"  notes: {row['notes']}")
    return 0


def _cmd_org_create(args) -> int:
    try:
        row = _client(args).create_organization(
            args.id, name=args.name, description=args.description)
    except RemoteError as exc:
        print(f"remote organization create: FAIL — {exc}", file=sys.stderr)
        return 1
    print(f"created organization {row['id']!r} ({row.get('name')})")
    return 0


def _cmd_org_archive(args) -> int:
    return _cmd_org_action(args, "archive")


def _cmd_org_restore(args) -> int:
    return _cmd_org_action(args, "restore")


def _cmd_org_action(args, action: str) -> int:
    try:
        row = getattr(_client(args), f"{action}_organization")(args.id)
    except RemoteError as exc:
        print(f"remote organization {action}: FAIL — {exc}", file=sys.stderr)
        return 1
    print(f"{action}d organization {row['id']!r}")
    return 0


def _cmd_org_delete(args) -> int:
    try:
        row = _client(args).delete_organization(args.id)
    except RemoteError as exc:
        print(f"remote organization delete: FAIL — {exc}", file=sys.stderr)
        return 1
    print(f"deleted organization {row['id']!r}")
    print(f"  trashed to: {row.get('trashed_to')}")
    return 0


def _cmd_check(args) -> int:
    try:
        result = _client(args).check()
    except RemoteError as exc:
        print(f"remote check: FAIL — {exc}", file=sys.stderr)
        return 1
    n_accounts = len(result.get("balances", {}))
    print(f"remote check: OK — {result['organization']}: "
          f"{result['transactions']} transactions, "
          f"{n_accounts} accounts with balances")
    return 0


def build_parser() -> argparse.ArgumentParser:
    from .org import add_organization_argument
    p = argparse.ArgumentParser(prog="aledger remote")
    p.add_argument("--verbose", action="store_true",
                   help="show deprecation notes for --household / "
                        "`remote households`")
    p.add_argument("--url", help="server base URL (default: ALEDGER_URL "
                   "or http://127.0.0.1:8080)")
    p.add_argument("--token", help="Bearer token (default: "
                   "ALEDGER_WEB_TOKEN or $ALEDGER_DATA/config/.web-token)")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status").set_defaults(fn=_cmd_status)
    bal = sub.add_parser("balance")
    add_organization_argument(bal)
    bal.set_defaults(fn=_cmd_balance)
    txn = sub.add_parser("transactions")
    txn.add_argument("--limit", type=int, default=20)
    add_organization_argument(txn)
    txn.set_defaults(fn=_cmd_transactions)
    sub.add_parser("organizations").set_defaults(fn=_cmd_organizations)
    sub.add_parser("households").set_defaults(fn=_cmd_organizations_alias)
    org_show = sub.add_parser("organization")
    org_show.add_argument("id")
    org_show.set_defaults(fn=_cmd_org_show)
    org_create = sub.add_parser("org-create")
    org_create.add_argument("id")
    org_create.add_argument("--name")
    org_create.add_argument("--description")
    org_create.set_defaults(fn=_cmd_org_create)
    org_archive = sub.add_parser("org-archive")
    org_archive.add_argument("id")
    org_archive.set_defaults(fn=_cmd_org_archive)
    org_restore = sub.add_parser("org-restore")
    org_restore.add_argument("id")
    org_restore.set_defaults(fn=_cmd_org_restore)
    org_delete = sub.add_parser("org-delete")
    org_delete.add_argument("id")
    org_delete.set_defaults(fn=_cmd_org_delete)
    sub.add_parser("check").set_defaults(fn=_cmd_check)
    imp = sub.add_parser("import")
    imp.add_argument("file")
    add_organization_argument(imp)
    imp.set_defaults(fn=_cmd_import)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
