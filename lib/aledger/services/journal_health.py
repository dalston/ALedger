"""services.journal_health — one journal verdict for every surface.

Web /api/health, CLI status/doctor, and refresh --diagnose all
need the same answer: is this organization's journal usable, and
if not, exactly why and what is the one next command? Keeping
that logic here stops the surfaces drifting (the bug that prompted
this module: health said journal_ok=false with journal_error=null
for a simply-missing journal, and diagnose probed a hard-coded
legacy org id that did not exist).

Verdict shape:
  {status: ok|degraded, organization, transactions, journal_ok,
   journal_error: None | {error, message, hint}, journal: path,
   next_command: str | None}
Invariant: journal_ok is False IFF journal_error is populated.
An existing-but-empty journal (0 transactions) is healthy: it
parses. A missing journal, a legacy households/ layout awaiting
migration, an unknown organization, and a parse failure are the
degraded cases, each with its exact fix. Nothing is migrated or
created here — reporting only, never silent repair.
"""
from __future__ import annotations

from pathlib import Path

from ..core.logging import redact
from ..core.paths import (data_root, is_valid_organization_id,
                          journal_file, organization_root)
from ..journal import JournalError, parse_file

__all__ = ["journal_health"]


def _degraded(org: str, path: Path, code: str, message: str,
              hint: str, next_command: str | None) -> dict:
    return {"status": "degraded", "organization": org,
            "transactions": 0, "journal_ok": False,
            "journal_error": {"error": code, "message": message,
                              "hint": hint},
            "journal": str(path), "next_command": next_command}


def journal_health(organization: str,
                   root: Path | None = None) -> dict:
    """Journal verdict for one organization. Never raises."""
    base = root or data_root()
    org = organization or ""
    if not is_valid_organization_id(org):
        return _degraded(
            org, base / "organizations" / "journal" / "main.journal",
            "bad-organization",
            f"invalid organization id {org!r}",
            "pick an existing organization: aledger org list",
            "aledger org list")
    path = journal_file(org, base)
    if path.is_file():
        try:
            n = len(parse_file(path))
        except JournalError as exc:
            return _degraded(
                org, path, "bad-journal", redact(str(exc)),
                "open the Files editor (it jumps to the first "
                "error), fix the reported line, or restore the "
                "newest .bak beside the journal, then reload",
                "open http://127.0.0.1:8080/files")
        except OSError as exc:
            return _degraded(
                org, path, "io-error",
                f"journal unreadable ({type(exc).__name__})",
                "check $ALEDGER_DATA ownership/permissions; "
                "see docker logs aledger",
                "bin/refresh.sh --diagnose")
        except Exception as exc:  # health must never raise
            return _degraded(
                org, path, "bad-journal",
                f"journal does not parse ({type(exc).__name__})",
                "open the Files editor, fix the first error, "
                "then reload",
                "open http://127.0.0.1:8080/files")
        return {"status": "ok", "organization": org,
                "transactions": n, "journal_ok": True,
                "journal_error": None, "journal": str(path),
                "next_command": None}
    # Missing journal: say which kind of missing, with the fix.
    legacy_journal = (base / "households" / org / "journal"
                      / "main.journal")
    from ..org.migrate import legacy_layout_exists
    if legacy_journal.is_file() or legacy_layout_exists(base):
        return _degraded(
            org, path, "legacy-layout",
            "journal is in the legacy households/ layout, "
            "not yet migrated to organizations/",
            "migrate it (nothing moves without your --yes): "
            "aledger org migrate --yes",
            "aledger org migrate --yes")
    if organization_root(org, base).is_dir():
        return _degraded(
            org, path, "no-journal",
            f"No journal found for organization {org!r} yet",
            "create an empty journal (aledger init --empty "
            f"--organization {org}) or import a bank CSV "
            f"(aledger quickstart FILE.csv --organization {org})",
            f"aledger init --empty --organization {org}")
    return _degraded(
        org, path, "no-journal",
        f"No journal found (organization {org!r} does not exist)",
        "create it with example or empty data (aledger init "
        f"--example --organization {org}), import a bank CSV "
        f"(aledger quickstart FILE.csv --organization {org}), "
        "or pick an existing organization (aledger org list)",
        f"aledger init --example --organization {org}")
