"""bank cli — EXPERIMENTAL `aledger bank ...` front end.

  aledger bank status [--json]
  aledger bank plaid-sync [--dry-run] [--yes] [--json]
      [--account ACCT] [--organization ID]
  aledger bank download --url URL --username U
      [--filename NAME] [--headless] [--organization ID]

EXPERIMENTAL throughout: Plaid sync only maps transactions to
journal entries and prints them for review — it does not write the
journal (no dedupe/import integration yet). Real network is
attempted only with PLAID_CLIENT_ID/PLAID_SECRET set AND --yes;
--dry-run never touches the network. Download prompts for the
password with getpass; there is deliberately no --password flag.
Wiring only; logic lives in bank.interface / bank.download.
"""
from __future__ import annotations

import argparse
import json
import sys

from ..core.errors import AledgerError, guard
from ..journal import render_transaction
from ..org.flags import add_organization_argument, resolve_organization
from .download import (DownloadRequest, download_statement,
                       playwright_available)
from .interface import BankError, PlaidAdapter

__all__ = ["main", "build_parser"]

EXPERIMENTAL = ("EXPERIMENTAL: bank download/sync is unverified "
                "against real banks; review everything it produces.")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="aledger bank",
        description="EXPERIMENTAL bank sync/download (Plaid stub, "
                    "Playwright statement download)")
    common = argparse.ArgumentParser(add_help=False)
    add_organization_argument(common)
    common.add_argument("--json", action="store_true",
                        help="machine-readable output")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("status", parents=[common],
                   help="adapter/configuration status (no secrets)")

    p = sub.add_parser("plaid-sync", parents=[common],
                       help="fetch Plaid transactions, print mapped "
                            "journal entries (does not write)")
    p.add_argument("--dry-run", action="store_true",
                   help="report what would happen; no network")
    p.add_argument("--yes", action="store_true",
                   help="confirm contacting Plaid (required for "
                        "any network call)")
    p.add_argument("--account", default="assets:bank:checking",
                   help="bank account for mapped entries "
                        "(default %(default)s)")

    p = sub.add_parser("download", parents=[common],
                       help="EXPERIMENTAL Playwright statement "
                            "download into import/")
    p.add_argument("--url", required=True,
                   help="https bank login URL")
    p.add_argument("--username", required=True)
    p.add_argument("--filename", default=None,
                   help="bare statement filename, e.g. jan.csv "
                        "(default: browser-suggested name)")
    p.add_argument("--headless", action="store_true",
                   help="headless browser (no MFA/CAPTCHA possible)")
    return parser


def _status(adapter: PlaidAdapter) -> dict:
    return {"experimental": True, "plaid": adapter.status(),
            "playwright": {
                "available": playwright_available(),
                "install_hint": "pip install 'aledger[download]' "
                                "&& playwright install chromium"}}


def _run_status(args) -> int:
    status = _status(PlaidAdapter())
    if args.json:
        print(json.dumps(status, indent=2))
        return 0
    plaid = status["plaid"]
    print(EXPERIMENTAL)
    if plaid["configured"]:
        print(f"plaid: configured (env={plaid['plaid_env']})")
    else:
        print("plaid: not configured (missing "
              + ", ".join(plaid["missing_env"]) + ")")
    print("playwright: " + ("available" if
          status["playwright"]["available"]
          else "missing (hint: "
               + status["playwright"]["install_hint"] + ")"))
    return 0


def _run_plaid_sync(args) -> int:
    adapter = PlaidAdapter(bank_account=args.account)
    if args.dry_run:
        result = {"experimental": True, "dry_run": True,
                  "network_attempted": False,
                  "organization": resolve_organization(args),
                  "plaid": adapter.status(),
                  "would": "POST /transactions/sync and print "
                           "mapped journal entries (not written)"}
        if args.json:
            print(json.dumps(result, indent=2))
        else:
            print(EXPERIMENTAL)
            print("dry-run: no network attempted; plaid "
                  + ("configured" if adapter.configured()
                     else "not configured (missing "
                     + ", ".join(adapter.missing_env()) + ")"))
            print("would: " + result["would"])
        return 0
    # Raises bank-not-configured / bank-not-confirmed before any
    # network call; confirmed mirrors the explicit --yes flag.
    txns = adapter.fetch_transactions(confirmed=args.yes)
    entries = [render_transaction(t) for t in txns]
    if args.json:
        print(json.dumps(
            {"experimental": True, "written": False,
             "organization": resolve_organization(args),
             "count": len(entries), "entries": entries}, indent=2))
    else:
        print(EXPERIMENTAL)
        print(f"{len(entries)} Plaid transaction(s) mapped; "
              "NOT written to the journal — review, then import.")
        for entry in entries:
            print(entry)
            print()
    return 0


def _run_download(args) -> int:
    print(EXPERIMENTAL, file=sys.stderr)
    organization = resolve_organization(args)
    target = download_statement(DownloadRequest(
        url=args.url, username=args.username,
        organization=organization, filename=args.filename,
        headless=args.headless))
    if args.json:
        print(json.dumps({"experimental": True,
                          "organization": organization,
                          "downloaded": str(target)}, indent=2))
    else:
        print(f"downloaded to {target} "
              "(import it with `aledger import`)")
    return 0


def _run(args) -> int:
    if args.command == "status":
        return _run_status(args)
    if args.command == "plaid-sync":
        return _run_plaid_sync(args)
    if args.command == "download":
        return _run_download(args)
    raise AledgerError("usage",  # pragma: no cover - argparse
                       f"unknown bank command {args.command!r}")


@guard
def main(argv: list[str] | None = None) -> int:
    try:
        return _run(build_parser().parse_args(argv))
    except BankError as exc:
        hint = f" (hint: {exc.hint})" if exc.hint else ""
        print(f"aledger: {exc.code}: {exc.message}{hint}",
              file=sys.stderr)
        return exc.exit_code


if __name__ == "__main__":
    sys.exit(main())
