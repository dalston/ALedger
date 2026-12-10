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

def _cmd_import(args) -> int:
    try:
        result = _client(args).import_csv(args.file, args.household)
    except RemoteError as exc:
        print(f"remote import: FAIL — {exc}", file=sys.stderr)
        return 1
    print(f"remote import: {result.get('imported')} imported "
          f"into {result.get('household')}")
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
    print(f"  household:  {health.get('household')}")
    print(f"  txns:       {health.get('transactions')}")
    print(f"  token:      {mask_token(client.token)}")
    return 0


def _cmd_balance(args) -> int:
    try:
        result = _client(args).balance(args.household)
    except RemoteError as exc:
        print(f"remote balance: FAIL — {exc}", file=sys.stderr)
        return 1
    print(f"balances ({result.get('household')}):")
    for account, by_cur in sorted(result.get("balances", {}).items()):
        for commodity, total in sorted(by_cur.items()):
            assert isinstance(total, Decimal)
            print(f"  {account}: {total} {commodity}")
    return 0


def _cmd_transactions(args) -> int:
    try:
        result = _client(args).transactions(args.limit, args.household)
    except RemoteError as exc:
        print(f"remote transactions: FAIL — {exc}", file=sys.stderr)
        return 1
    print(f"transactions ({result.get('household')}), newest first:")
    for txn in result.get("transactions", []):
        for posting in txn["postings"]:
            amount = posting["amount"]
            if amount is not None:
                assert isinstance(amount, Decimal)
            print(f"  {txn['date']} {txn['description'][:40]:40} "
                  f"{posting['account']} {amount} "
                  f"{posting['commodity'] or ''}".rstrip())
    return 0


def _cmd_households(args) -> int:
    try:
        rows = _client(args).households()
    except RemoteError as exc:
        print(f"remote households: FAIL — {exc}", file=sys.stderr)
        return 1
    if not rows:
        print("(no households accessible with this token)")
        return 0
    for row in rows:
        print(f"  {row['household']} ({row['role']})")
    return 0


def _cmd_check(args) -> int:
    try:
        result = _client(args).check()
    except RemoteError as exc:
        print(f"remote check: FAIL — {exc}", file=sys.stderr)
        return 1
    n_accounts = len(result.get("balances", {}))
    print(f"remote check: OK — {result['household']}: "
          f"{result['transactions']} transactions, "
          f"{n_accounts} accounts with balances")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="aledger remote")
    p.add_argument("--url", help="server base URL (default: ALEDGER_URL "
                   "or http://127.0.0.1:8080)")
    p.add_argument("--token", help="Bearer token (default: "
                   "ALEDGER_WEB_TOKEN or $ALEDGER_DATA/config/.web-token)")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status").set_defaults(fn=_cmd_status)
    bal = sub.add_parser("balance")
    bal.add_argument("--household")
    bal.set_defaults(fn=_cmd_balance)
    txn = sub.add_parser("transactions")
    txn.add_argument("--limit", type=int, default=20)
    txn.add_argument("--household")
    txn.set_defaults(fn=_cmd_transactions)
    sub.add_parser("households").set_defaults(fn=_cmd_households)
    sub.add_parser("check").set_defaults(fn=_cmd_check)
    imp = sub.add_parser("import")
    imp.add_argument("file")
    imp.add_argument("--household")
    imp.set_defaults(fn=_cmd_import)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
