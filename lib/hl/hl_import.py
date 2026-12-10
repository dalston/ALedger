"""hl_import -- import bank CSV files into hledger journal.

Automates the bank CSV import workflow: config loading, CSV auto-detection,
preprocessing, hledger import with dry-run preview, and optional archiving.
Python rewrite of the original import-bank.sh bash script.
"""
from __future__ import annotations

import argparse
import fnmatch
import glob
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
from collections import OrderedDict
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Optional

try:
    import yaml
    _HAS_YAML = True
except ImportError:          # pragma: no cover
    _HAS_YAML = False

from hl.hl_csv import csv_date_to_iso, parse_amount, setup_logging, resolve_journal
from hl.hl_pipeline import (
    Confidence, ImportRun, ReviewStatus, TransactionRecord,
)
from hl.hl_import_writer import backup_journal, validate_journal
from hl.hl_preprocess import (
    CsvRow, detect_intra_duplicates, detect_journal_overlaps, parse_csv,
    write_csv,
)

__all__ = [
    "load_config",
    "validate_config",
    "find_csv",
    "get_rules_file",
    "extract_config_prefix",
    "list_banks",
    "preprocess_csv",
    "do_import",
    "main",
]

logger = logging.getLogger(__name__)

VERSION = "2.0.0"

from hl.hl_output import info as _info, success as _success, warn as _warn, error as _error  # noqa: E402


# ── Config loading ────────────────────────────────────────────────────

def _find_project_root() -> str:
    here = os.path.dirname(os.path.abspath(__file__))
    candidate = os.path.normpath(os.path.join(here, "..", ".."))
    if os.path.isfile(os.path.join(candidate, "main.journal")):
        return candidate
    return os.getcwd()


def _load_yaml_config(config_path: str) -> dict[str, str]:
    """Load import config from a YAML file, returning flat KEY=value dict."""
    if not _HAS_YAML:
        _error("PyYAML is required to read YAML config files (pip install pyyaml)")
        raise SystemExit(1)
    with open(config_path, "r", encoding="utf-8") as fh:
        ydata = yaml.safe_load(fh) or {}

    cfg: dict[str, str] = {}
    if ydata.get("downloads_dir"):
        cfg["DOWNLOADS_DIR"] = str(ydata["downloads_dir"])
    if ydata.get("ledger_file"):
        cfg["LEDGER_FILE"] = str(ydata["ledger_file"])

    patterns = ydata.get("csv_patterns", [])
    if isinstance(patterns, list) and patterns:
        cfg["CSV_PATTERNS"] = " ".join(str(p) for p in patterns)
    elif isinstance(patterns, str) and patterns:
        cfg["CSV_PATTERNS"] = patterns

    mappings = ydata.get("bank_mappings", {})
    if isinstance(mappings, dict) and mappings:
        cfg["BANK_MAPPINGS"] = "\n".join(
            f"{k}:{v}" for k, v in mappings.items()
        )
    elif isinstance(mappings, str) and mappings:
        cfg["BANK_MAPPINGS"] = mappings

    if ydata.get("archive_dir"):
        cfg["ARCHIVE_DIR"] = str(ydata["archive_dir"])

    dl = ydata.get("download", {})
    if isinstance(dl, dict):
        if dl.get("bank_url"):
            cfg["BANK_URL"] = str(dl["bank_url"])
        if dl.get("bank_username"):
            cfg["BANK_USERNAME"] = str(dl["bank_username"])
        if dl.get("bank_date_format"):
            cfg["BANK_DATE_FORMAT"] = str(dl["bank_date_format"])
        if dl.get("selectors") and isinstance(dl["selectors"], dict):
            import json
            cfg["BANK_SELECTORS"] = json.dumps(dl["selectors"])
        if dl.get("nav_steps") and isinstance(dl["nav_steps"], list):
            import json
            cfg["BANK_NAV_STEPS"] = json.dumps(dl["nav_steps"])

    logger.debug("Loaded YAML config from %s: %d keys", config_path, len(cfg))
    return cfg



def load_config(config_path: Optional[str] = None) -> dict[str, str]:
    if config_path is None:
        root = _find_project_root()
        config_path = os.path.join(root, "etc", "import.yaml")

    if not os.path.isfile(config_path):
        _error(f"Config file not found: {config_path}")
        print("\nTo get started:")
        print("  1. cp etc/import.yaml.example etc/import.yaml")
        print("  2. Edit config with your settings")
        raise SystemExit(1)

    return _load_yaml_config(config_path)


def validate_config(cfg: dict[str, str]) -> dict[str, str]:
    missing = []
    if not cfg.get("DOWNLOADS_DIR"):
        _error("DOWNLOADS_DIR not set in config")
        missing.append("DOWNLOADS_DIR")
    if not cfg.get("LEDGER_FILE"):
        _error("LEDGER_FILE not set in config")
        missing.append("LEDGER_FILE")
    if missing:
        raise SystemExit(1)

    cfg["DOWNLOADS_DIR"] = os.path.expanduser(cfg["DOWNLOADS_DIR"])
    cfg["LEDGER_FILE"] = os.path.expanduser(cfg["LEDGER_FILE"])

    if not os.path.isdir(cfg["DOWNLOADS_DIR"]):
        _error(f"Downloads directory not found: {cfg['DOWNLOADS_DIR']}")
        raise SystemExit(1)

    return cfg


def check_dependencies() -> None:
    if shutil.which("hledger") is None:
        _error("hledger not found. Please install it first:")
        print()
        print("  macOS:   brew install hledger")
        print("  Ubuntu:  sudo apt install hledger")
        print("  Other:   https://hledger.org/install.html")
        raise SystemExit(1)


# ── CSV & rules discovery ─────────────────────────────────────────────

def find_csv(
    downloads_dir: str,
    csv_patterns: str = "accountactivity*.csv",
) -> Optional[str]:
    patterns = csv_patterns.split()
    matches: list[tuple[float, str]] = []

    for entry in os.scandir(downloads_dir):
        if not entry.is_file():
            continue
        name_lower = entry.name.lower()
        for pattern in patterns:
            if fnmatch.fnmatch(name_lower, pattern.lower()):
                matches.append((entry.stat().st_mtime, entry.path))
                break

    if not matches:
        return None

    matches.sort(key=lambda x: x[0], reverse=True)
    return matches[0][1]


def list_banks(project_root: Optional[str] = None) -> list[str]:
    if project_root is None:
        project_root = _find_project_root()
    rules_dir = os.path.join(project_root, "rules")
    banks: list[str] = []
    if os.path.isdir(rules_dir):
        for f in sorted(os.listdir(rules_dir)):
            if f.endswith(".rules") and not f.endswith(".template"):
                banks.append(f.removesuffix(".rules"))
    return banks


def extract_config_prefix(
    csv_filename: str,
    project_root: Optional[str] = None,
) -> str:
    """Extract the config-name prefix from a downloaded CSV filename.

    If the filename looks like ``{prefix}-{rest}`` and either
    ``rules/{prefix}.rules`` or ``data/{prefix}.journal`` exists,
    return *prefix*.  Otherwise return ``""``.
    """
    if project_root is None:
        project_root = _find_project_root()
    basename = os.path.basename(csv_filename)
    dash = basename.find("-")
    if dash < 1:
        return ""
    prefix = basename[:dash]
    rules_candidate = os.path.join(project_root, "rules", f"{prefix}.rules")
    journal_candidate = os.path.join(project_root, "data", f"{prefix}.journal")
    if os.path.isfile(rules_candidate) or os.path.isfile(journal_candidate):
        return prefix
    return ""


def get_rules_file(
    csv_path: str,
    bank_mappings: str = "",
    project_root: Optional[str] = None,
) -> Optional[str]:
    if project_root is None:
        project_root = _find_project_root()
    basename_lower = os.path.basename(csv_path).lower()

    prefix = extract_config_prefix(csv_path, project_root)
    if prefix:
        rules_path = os.path.join(project_root, "rules", f"{prefix}.rules")
        if os.path.isfile(rules_path):
            return rules_path

    if bank_mappings:
        for line in bank_mappings.strip().splitlines():
            line = line.strip()
            if not line or ":" not in line:
                continue
            pattern, _, bank = line.partition(":")
            pattern = pattern.strip().lower()
            bank = bank.strip()
            if pattern and pattern in basename_lower:
                rules_path = os.path.join(project_root, "rules", f"{bank}.rules")
                if os.path.isfile(rules_path):
                    return rules_path

    rules_dir = os.path.join(project_root, "rules")
    if os.path.isdir(rules_dir):
        for f in sorted(os.listdir(rules_dir)):
            if f.endswith(".rules") and not f.endswith(".template"):
                rules_name = f.removesuffix(".rules")
                if rules_name.lower() in basename_lower:
                    return os.path.join(rules_dir, f)

    return None


# ── Interactive rules selection ───────────────────────────────────────

def _select_rules_interactive(project_root: str) -> str | None:
    """Present a numbered menu of available rules files for the user to pick.

    Returns the full path to the selected .rules file, or None if the
    user cancels or stdin is not a TTY.
    """
    if not (hasattr(sys.stdin, "isatty") and sys.stdin.isatty()):
        return None

    banks = list_banks(project_root)
    if not banks:
        return None

    print("Available rules files:")
    print()
    for i, bank in enumerate(banks, 1):
        print(f"  {i}) {bank}.rules")
    print()

    try:
        reply = input("Select a rules file [1-{}] (q to cancel): ".format(len(banks)))
    except (EOFError, KeyboardInterrupt):
        print()
        return None

    reply = reply.strip().lower()
    if reply in ("q", "quit", ""):
        return None

    try:
        idx = int(reply)
    except ValueError:
        _warn(f"Invalid selection: {reply}")
        return None

    if idx < 1 or idx > len(banks):
        _warn(f"Selection out of range: {idx}")
        return None

    return os.path.join(project_root, "rules", f"{banks[idx - 1]}.rules")


# ── Pipeline Stage 2 -- Preprocessing ─────────────────────────────────


def preprocess_csv(
    run: ImportRun,
    *,
    journal_path: str = '',
    overlap_threshold: float = 0.85,
) -> list[str]:
    """Parse the CSV attached to *run* and populate ``run.transactions``.

    Calls :func:`parse_csv` to read raw rows, then
    :func:`detect_intra_duplicates` and :func:`detect_journal_overlaps` to
    annotate them.  Each :class:`CsvRow` is converted to a
    :class:`TransactionRecord` with appropriate ``review_status`` and
    ``review_note``.

    Returns a list of human-readable warning strings.
    """
    warnings: list[str] = []

    csv_path = str(run.csv_path)
    try:
        rows = parse_csv(csv_path)
    except SystemExit:
        raise OSError(f"Failed to read CSV: {csv_path}")

    if not rows:
        warnings.append(f"CSV file is empty: {csv_path}")
        run.stages_completed.append('preprocess')
        return warnings

    intra_count = detect_intra_duplicates(rows)
    if intra_count:
        warnings.append(f"Found {intra_count} intra-CSV duplicate(s)")

    overlap_count = 0
    if journal_path and os.path.isfile(journal_path):
        overlap_count = detect_journal_overlaps(
            rows, journal_path, overlap_threshold,
        )
        if overlap_count:
            warnings.append(
                f"Found {overlap_count} row(s) overlapping with journal"
            )

    transactions: list[TransactionRecord] = []
    for row in rows:
        iso_date = csv_date_to_iso(row.date)
        amount = parse_amount(row.clean_amount)

        review_status = ReviewStatus.PENDING
        review_note = ''

        if row.flagged == 'journal-overlap':
            review_status = ReviewStatus.SKIPPED
            review_note = (
                f"journal-overlap (line {row.duplicate_of})"
            )
        elif row.flagged == 'intra-csv-duplicate':
            review_note = (
                f"intra-csv-duplicate of line {row.duplicate_of}"
            )

        txn = TransactionRecord(
            row_number=row.line_number,
            date=iso_date,
            raw_description=row.description,
            description=row.clean_description,
            amount=amount,
            raw=OrderedDict(row.raw),
            source_account=run.ledger_account,
            review_status=review_status,
            review_note=review_note,
        )
        transactions.append(txn)

    run.transactions = transactions
    run.stages_completed.append('preprocess')
    return warnings


# ── Import ────────────────────────────────────────────────────────────

def do_import(
    csv_file: str,
    cfg: dict[str, str],
    *,
    rules_file: str | None = None,
    dry_run: bool = False,
    verbose: bool = False,
) -> int:
    project_root = _find_project_root()
    _info(f"Importing from: {csv_file}")
    print()

    if not rules_file:
        rules_file = get_rules_file(
            csv_file,
            bank_mappings=cfg.get("BANK_MAPPINGS", ""),
            project_root=project_root,
        )

    if not rules_file:
        _warn(f"No matching rules file found for: {os.path.basename(csv_file)}")
        print()
        rules_file = _select_rules_interactive(project_root)

    if not rules_file:
        _error("No rules file selected.")
        print()
        print("Available rules files:")
        for bank in list_banks(project_root):
            print(f"  {bank}")
        print()
        print("Use --rules to specify a rules file, or add a mapping in config.")
        return 1

    _info(f"Using rules: {os.path.basename(rules_file)}")
    print()

    active_csv = csv_file
    cleaned_tmp: Optional[str] = None

    _info("Preprocessing CSV...")
    try:
        rows = parse_csv(csv_file)
        detect_intra_duplicates(rows)
        ledger_file = cfg.get("LEDGER_FILE")
        if ledger_file and os.path.isfile(ledger_file):
            detect_journal_overlaps(rows, ledger_file)

        flagged_count = sum(1 for r in rows if r.flagged)
        if flagged_count:
            fd, cleaned_tmp = tempfile.mkstemp(prefix="import-bank-", suffix=".csv")
            os.close(fd)
            with open(cleaned_tmp, "w", newline="") as out:
                write_csv(rows, out, include_flagged=False)
            _warn(f"Preprocessor removed {flagged_count} flagged rows")
            active_csv = cleaned_tmp
        _success("CSV preprocessed")
    except (OSError, SystemExit) as e:
        _warn(f"Preprocessor error: {e}")
        if cleaned_tmp and os.path.exists(cleaned_tmp):
            os.unlink(cleaned_tmp)
            cleaned_tmp = None
    print()

    try:
        hledger_args = ["hledger"]
        ledger_file = cfg.get("LEDGER_FILE")
        prefix = extract_config_prefix(csv_file, project_root)
        if prefix:
            journal_candidate = os.path.join(
                project_root, "data", f"{prefix}.journal")
            if os.path.isfile(journal_candidate):
                ledger_file = journal_candidate
        if ledger_file:
            hledger_args.extend(["--file", ledger_file])
        hledger_args.extend(["import", active_csv, "--rules-file", rules_file])

        _info("Preview of transactions to import:")
        print("─" * 57)

        preview_result = subprocess.run(
            hledger_args + ["--dry-run"],
            capture_output=False,
        )
        print("─" * 57)
        print()

        if preview_result.returncode != 0:
            logger.error("Dry-run failed for %s", csv_file)
            _error("Dry-run failed. Check your CSV file and rules.")
            return 1

        if dry_run:
            _info("Dry-run complete. No changes made.")
            return 0

        try:
            reply = input("Import these transactions? (y/n) ")
        except (EOFError, KeyboardInterrupt):
            print()
            _warn("Import cancelled.")
            return 0

        if reply.strip().lower() not in ("y", "yes"):
            _warn("Import cancelled.")
            return 0

        ledger_path = cfg.get("LEDGER_FILE", "")
        backup_path = None
        if ledger_path and os.path.isfile(ledger_path):
            backup_path = backup_journal(Path(ledger_path))
            _info(f"Backup created: {backup_path}")

        import_result = subprocess.run(hledger_args, capture_output=False)
        if import_result.returncode != 0:
            logger.error("Import failed for %s", csv_file)
            _error("Import failed!")
            return 1

        ledger_path = cfg.get("LEDGER_FILE", "")
        if ledger_path:
            valid, err = validate_journal(ledger_path)
            if not valid:
                logger.error("Post-import validation failed: %s", err)
                _error("Journal validation failed after import!")
                _error(err)
                if backup_path and backup_path.exists():
                    shutil.copy2(backup_path, ledger_path)
                    _warn(f"Restored journal from backup: {backup_path}")
                return 1

        _success("Transactions imported successfully!")
        logger.info("Imported transactions from %s", csv_file)

        archive_dir = cfg.get("ARCHIVE_DIR", "")
        if archive_dir:
            archive_dir = os.path.expanduser(archive_dir)
            if os.path.isdir(archive_dir):
                archive_name = f"{datetime.now().strftime('%Y%m%d')}_{os.path.basename(csv_file)}"
                archive_path = os.path.join(archive_dir, archive_name)
                shutil.move(csv_file, archive_path)
                _info(f"Archived to: {archive_path}")

        return 0

    finally:
        if cleaned_tmp and os.path.exists(cleaned_tmp):
            os.unlink(cleaned_tmp)


# ── CLI ───────────────────────────────────────────────────────────────

def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="hl import",
        description="Import bank CSV files into hledger journal.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            examples:
              hl import                          # auto-detect CSV, legacy import
              hl import --auto                   # full automated pipeline
              hl import --auto --dry-run         # preview pipeline without writing
              hl import --no-tui                 # legacy text-based preview (no TUI)
              hl import --resume state.csv       # continue from saved review
              hl import --auto --no-llm          # pipeline without LLM
              hl import --auto --threshold 0.9   # stricter confidence cutoff
              hl import -f statement.csv --auto  # specific file through pipeline
              hl import --account assets:bank:checking  # override source account (raw ledger)
              hl import --account checking-1234  # dispatch by registered account id
              hl import --list                   # list available bank profiles
        """),
    )
    p.add_argument("-f", "--file", metavar="CSV", help="Specify CSV file directly (skip auto-detect)")
    p.add_argument("--format", choices=["csv", "ofx", "qfx", "qif"], default=None,
                   help="Input file format (default: auto-detect from extension)")
    p.add_argument("-r", "--rules", metavar="RULES_FILE", help="Specify hledger CSV rules file (skip auto-detect)")
    p.add_argument("-d", "--dry-run", action="store_true", help="Preview only, don't prompt to import")
    p.add_argument("-l", "--list", action="store_true", dest="list_banks", help="List available bank profiles")
    p.add_argument("--config", metavar="PATH", help="Path to import.yaml config file")
    p.add_argument("-v", "--verbose", action="store_true", help="Enable verbose logging")
    p.add_argument("--version", action="version", version=f"hl import v{VERSION}")

    pipe = p.add_argument_group("pipeline", "Staged import pipeline flags")
    pipe.add_argument("--auto", action="store_true", help="Run full automated pipeline")
    pipe.add_argument("--no-tui", action="store_true", help="Skip TUI; use legacy text-based preview")
    pipe.add_argument("--resume", metavar="STATE_CSV", help="Resume from saved review state")
    pipe.add_argument("--bank", metavar="NAME", help="Institution name (skip auto-detect)")
    pipe.add_argument("--account", metavar="ACCOUNT",
                       help="Registered account name (preferred), or raw ledger account override")
    pipe.add_argument("--threshold", type=float, default=0.85, help="Confidence threshold (default: 0.85)")
    pipe.add_argument("--no-llm", action="store_true", help="Disable LLM classification")
    pipe.add_argument("--no-learn", action="store_true", help="Don't generate rules from corrections")
    pipe.add_argument("--save-state", metavar="PATH", help="Save review state to CSV")
    pipe.add_argument("--yes", action="store_true", help="Non-interactive: auto-approve everything")
    return p


def _uses_pipeline(args: argparse.Namespace) -> bool:
    """Return True unless --no-tui explicitly opts out."""
    return not getattr(args, 'no_tui', False)


def _run_pipeline_cli(args: argparse.Namespace) -> int:
    """Build PipelineConfig from CLI args and dispatch to orchestrator."""
    from hl.hl_import_pipeline import PipelineConfig, resume_pipeline, run_pipeline

    if args.resume:
        pcfg = PipelineConfig(
            rules_path=args.rules or "",
            threshold=args.threshold,
            use_llm=not args.no_llm,
            learn_rules=not args.no_learn,
            save_state=args.save_state or "",
            review_only=False,
            auto_approve=args.yes,
            dry_run=args.dry_run,
            verbose=args.verbose,
        )
        return resume_pipeline(args.resume, pcfg)

    try:
        from hl.hl_import_config import (
            ImportConfigError, load_import_config, resolve_institution,
            parse_download_filename, build_journal_filename,
        )
        icfg = load_import_config(args.config)
    except (ImportError, OSError, ValueError) as exc:
        _error(f"Cannot load import config: {exc}")
        return 1

    csv_path = args.file or ""
    if not csv_path:
        dl_dir = icfg.get("downloads_dir", "import")
        csv_patterns_str = " ".join(
            pat
            for inst in icfg.get("institutions", {}).values()
            for acct in inst.get("accounts", [])
            for pat in acct.get("csv_patterns", [])
        )
        if not csv_patterns_str:
            csv_patterns_str = "*.csv"
        csv_path = find_csv(dl_dir, csv_patterns_str) or ""
        if not csv_path:
            _error(f"No bank CSV found in: {dl_dir}")
            return 1

    # Convert OFX/QFX/QIF to CSV if needed
    file_format = getattr(args, "format", None)
    if not file_format and csv_path:
        from hl.hl_ofx import detect_format
        file_format = detect_format(csv_path)
    if file_format in ("ofx", "qfx", "qif"):
        from hl.hl_ofx import convert_statement_to_csv
        try:
            csv_path = convert_statement_to_csv(csv_path)
            logger.info("Converted %s to CSV: %s", file_format.upper(), csv_path)
        except ValueError as exc:
            _error(str(exc))
            return 1

    # Per-account dispatch via registered Account list (Step 7.3).
    # Distinguish registry name (no ':') from raw ledger account override.
    from hl.hl_accounts import dispatch_csv, find_by_name, load_accounts
    try:
        accounts = load_accounts(config=icfg)
    except ImportConfigError as exc:
        _error(str(exc))
        return 1

    account_arg = (getattr(args, "account", "") or "").strip()
    name_match = find_by_name(accounts, account_arg) if account_arg else None
    is_ledger_override = bool(account_arg) and name_match is None and ":" in account_arg

    bank_for_resolve = args.bank
    if accounts and not is_ledger_override:
        try:
            acct_obj = dispatch_csv(
                accounts, csv_path,
                account_name=account_arg if name_match is not None else None,
            )
        except ImportConfigError as exc:
            _error(str(exc))
            return 1
        # Override bank_name so resolve_institution returns the matching pair.
        bank_for_resolve = acct_obj.institution_key

    try:
        inst_key, acct = resolve_institution(icfg, csv_path=csv_path, bank_name=bank_for_resolve)
    except ImportConfigError as exc:
        _error(str(exc))
        return 1

    inst = icfg.get("institutions", {}).get(inst_key, {})
    rules_name = acct.get("rules_file", "") or inst.get("rules_file", inst_key)
    root = icfg.get("_project_root", "")

    prefix = extract_config_prefix(csv_path, root) if root else ""
    if not args.rules and prefix:
        prefix_rules = os.path.join(root, "rules", f"{prefix}.rules")
        if os.path.isfile(prefix_rules):
            rules_path = prefix_rules
        else:
            rules_path = os.path.join(root, "rules", f"{rules_name}.rules")
    else:
        rules_path = args.rules or os.path.join(root, "rules", f"{rules_name}.rules")

    acct_journal = acct.get("journal_file", "")
    parsed_csv = parse_download_filename(csv_path) if csv_path else None
    if parsed_csv:
        csv_year = parsed_csv.begin[:4]
        jname = build_journal_filename(csv_year, parsed_csv.institution, parsed_csv.account)
        candidate_j = os.path.join(root, "data", jname)
        if os.path.isfile(candidate_j):
            journal_path = candidate_j
        elif acct_journal:
            journal_path = os.path.join(root, acct_journal)
        else:
            journal_path = candidate_j
    elif acct_journal:
        journal_path = os.path.join(root, acct_journal)
    else:
        # No standardized filename and no journal_file in config — derive the
        # target journal from the institution/account names and the current year
        # rather than falling back to the top-level ledger file.
        import datetime as _dt
        inst_name = inst.get("name", inst_key)
        acct_name = acct.get("name", acct.get("id", ""))
        cur_year = str(_dt.date.today().year)
        jname = build_journal_filename(cur_year, inst_name, acct_name)
        candidate_j = os.path.join(root, "data", jname)
        if os.path.isfile(candidate_j):
            journal_path = candidate_j
        elif prefix:
            prefix_journal = os.path.join(root, "data", f"{prefix}.journal")
            if os.path.isfile(prefix_journal):
                journal_path = prefix_journal
            else:
                journal_path = candidate_j
        else:
            journal_path = candidate_j
    archive_dir = icfg.get("archive_dir", "imported")

    pipe_cfg = icfg.get("pipeline", {})

    config_path = getattr(args, 'config', '') or ''
    aliases_path = os.path.join(root, 'etc', 'category-aliases.yaml')
    if not os.path.isfile(aliases_path):
        aliases_path = ''

    pcfg = PipelineConfig(
        csv_path=csv_path,
        rules_path=rules_path,
        journal_path=journal_path,
        ledger_account=acct.get("ledger_account", ""),
        institution=inst_key,
        account_id=acct.get("id", ""),
        archive_dir=archive_dir,
        threshold=args.threshold if args.threshold != 0.85 else pipe_cfg.get(
            "auto_approve_threshold", 0.85,
        ),
        use_llm=not args.no_llm and pipe_cfg.get("llm_enabled", True),
        learn_rules=not args.no_learn and pipe_cfg.get("auto_learn", True),
        save_state=args.save_state or "",
        review_only=False,
        auto_approve=args.yes or args.auto,
        dry_run=args.dry_run,
        verbose=args.verbose,
        account_override=(account_arg if is_ledger_override else ''),
        import_config_path=config_path,
        interactive=not (args.yes or args.auto),
        category_aliases_path=aliases_path,
        currency=icfg.get("currency", "$"),
    )

    if args.rules and os.path.isfile(args.rules):
        from hl.hl_import_rules import validate_rules_file
        validation = validate_rules_file(args.rules, csv_path)
        if validation.errors:
            from hl.hl_import_rules import format_rules_error
            msg = format_rules_error(validation)
            _error(f"Rules file issues:\n{msg}")
            if not validation.can_auto_complete:
                return 1
            logger.info(
                "Auto-completing rules settings: %s",
                list(validation.auto_completed_settings.keys()),
            )

    return run_pipeline(pcfg)


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    setup_logging(__name__, verbose=args.verbose)

    if args.list_banks:
        try:
            from hl.hl_import_config import (
                ImportConfigError, format_institution_list, load_import_config,
            )
            icfg = load_import_config(args.config)
            print(format_institution_list(icfg))
        except (ImportError, OSError, ValueError):
            banks = list_banks()
            if banks:
                print("Available bank profiles:")
                print()
                for bank in banks:
                    print(f"  {bank}")
                print()
                print("To add a new bank, create a rules file in the rules/ directory.")
            else:
                print("No bank profiles found in rules/ directory.")
        return 0

    if _uses_pipeline(args):
        return _run_pipeline_cli(args)

    cfg = load_config(args.config)
    cfg = validate_config(cfg)
    check_dependencies()

    if args.file:
        csv_file = args.file
        if not os.path.isfile(csv_file):
            _error(f"File not found: {csv_file}")
            return 1
    else:
        csv_patterns = cfg.get("CSV_PATTERNS", "accountactivity*.csv")
        csv_file = find_csv(cfg["DOWNLOADS_DIR"], csv_patterns)
        if not csv_file:
            _error(f"No bank CSV found in: {cfg['DOWNLOADS_DIR']}")
            print()
            print(f"Looking for patterns: {cfg.get('CSV_PATTERNS', 'accountactivity*.csv')}")
            print()
            print("Download a CSV from your bank, or use --file to specify one.")
            return 1

    # Convert OFX/QFX/QIF to CSV if needed
    file_format = getattr(args, "format", None)
    if not file_format and csv_file:
        from hl.hl_ofx import detect_format
        file_format = detect_format(csv_file)
    if file_format in ("ofx", "qfx", "qif"):
        from hl.hl_ofx import convert_statement_to_csv
        try:
            csv_file = convert_statement_to_csv(csv_file)
            logger.info("Converted %s to CSV: %s", file_format.upper(), csv_file)
        except ValueError as exc:
            _error(str(exc))
            return 1

    rules_file = None
    if args.rules:
        rules_file = args.rules
        if not os.path.isfile(rules_file):
            _error(f"Rules file not found: {rules_file}")
            return 1

    return do_import(csv_file, cfg, rules_file=rules_file, dry_run=args.dry_run, verbose=args.verbose)


if __name__ == "__main__":
    sys.exit(main())
