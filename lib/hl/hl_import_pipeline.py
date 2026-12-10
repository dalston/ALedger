"""hl_import_pipeline -- staged pipeline orchestrator for bank CSV imports.

Ties together all pipeline stages: preprocessing, classification, review
routing, journal writing, rule learning, and archiving.  Designed to be
called from ``hl_import.main()`` when the new pipeline flags are used.
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
import textwrap
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

from hl.hl_pipeline import (
    Confidence,
    ImportRun,
    ReviewStatus,
    TransactionRecord,
)

__all__ = ["run_pipeline", "resume_pipeline", "run_parallel_pipelines", "PipelineConfig"]

logger = logging.getLogger(__name__)

try:
    import curses as _curses_mod
    _curses_error: type = _curses_mod.error
except ImportError:
    _curses_error = type(None)  # type: ignore[assignment,misc]


# ── Configuration ─────────────────────────────────────────────────────


@dataclass
class PipelineConfig:
    """Resolved configuration for a pipeline run."""

    csv_path: str = ""
    rules_path: str = ""
    journal_path: str = ""
    ledger_account: str = ""
    institution: str = ""
    account_id: str = ""
    archive_dir: str = "imported"
    threshold: float = 0.85
    use_llm: bool = True
    learn_rules: bool = True
    save_state: str = ""
    review_only: bool = False
    auto_approve: bool = False
    dry_run: bool = False
    verbose: bool = False
    account_override: str = ""
    import_config_path: str = ""
    interactive: bool = True
    category_aliases_path: str = ""
    llm_api_url: str = 'http://localhost:11434'
    llm_model: str = ''
    llm_batch_size: int = 15
    llm_timeout: int = 120
    llm_api_type: str = 'ollama'
    llm_api_key: str = ''
    currency: str = "$"
    export_method: str = ""


# ── Pipeline ──────────────────────────────────────────────────────────


def run_pipeline(config: PipelineConfig) -> int:
    """Execute the full staged import pipeline.

    Returns 0 on success, non-zero on failure.
    """
    # Stage -1: Download CSV via adapter if export_method is set
    if config.export_method and not config.csv_path:
        csv = _stage_download(config)
        if csv is None:
            return 1
        config.csv_path = csv

    run = ImportRun(
        run_id=datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"),
        institution=config.institution,
        account_id=config.account_id,
        csv_path=config.csv_path,
        rules_path=config.rules_path,
        journal_path=config.journal_path,
        ledger_account=config.ledger_account,
    )

    if not os.path.isfile(config.csv_path):
        logger.error("CSV file not found: %s", config.csv_path)
        return 1

    # Stage 0a: Column auto-detection
    detected_cols = None
    try:
        detected_cols = _stage_detect_columns(config)
    except (OSError, ValueError) as exc:
        logger.warning("Column auto-detection failed: %s", exc)

    # Stage 0b: Account resolution
    if not config.ledger_account:
        resolved = _stage_resolve_account(config)
        if resolved:
            config.ledger_account = resolved
            run.ledger_account = resolved

    # Stage 0c: Rules validation (when rules file exists)
    if config.rules_path and os.path.isfile(config.rules_path):
        try:
            _stage_validate_rules(config, detected_cols)
        except (OSError, ValueError) as exc:
            logger.warning("Rules validation: %s", exc)

    # Stage 0: Bootstrap rules file if missing
    if not os.path.isfile(config.rules_path):
        if config.csv_path and config.institution and config.ledger_account:
            logger.info(
                "No rules file at %s — auto-generating", config.rules_path,
            )
            try:
                _stage_bootstrap_rules(config)
            except (OSError, ValueError) as exc:
                logger.error("Rules bootstrap failed: %s", exc)
                return 1
        else:
            logger.error("Rules file not found: %s", config.rules_path)
            return 1

    # Stage 2: Preprocessing
    try:
        _stage_preprocess(run, detected_cols=detected_cols)
    except (OSError, ValueError) as exc:
        logger.error("Preprocessing failed: %s", exc)
        return 1

    # Stage 3: Classification
    try:
        _stage_classify(
            run, llm_enabled=config.use_llm,
            llm_api_url=config.llm_api_url,
            llm_model=config.llm_model,
            llm_batch_size=config.llm_batch_size,
            llm_timeout=config.llm_timeout,
            llm_api_type=config.llm_api_type,
            llm_api_key=config.llm_api_key,
            category_aliases_path=config.category_aliases_path,
        )
    except (OSError, ValueError) as exc:
        logger.error("Classification failed: %s", exc)
        return 1

    # Stage 4: Review
    declined = _stage_review(run, config)

    if config.save_state:
        run.to_state_csv(config.save_state)
        logger.info("State saved to %s", config.save_state)

    if declined:
        logger.info("Import declined by user — CSV left in place")
        print("[WARN] Import cancelled. CSV file not moved.")
        return 0

    if config.review_only:
        logger.info("Review-only mode — stopping after review")
        return 0

    # Stage 5: Write to journal
    if config.dry_run:
        _print_dry_run(run)
        return 0

    count = _stage_write(run)
    if count < 0:
        return 1

    if count == 0:
        logger.info("No transactions written — CSV left in place")
        print("[WARN] No transactions imported. CSV file not moved.")
        return 0

    # Stage 6: Learn from corrections
    rules_learned: list[str] = []
    if config.learn_rules:
        rules_learned = _stage_learn(run)

    # Stage 7: Archive
    archive_path = ""
    try:
        archive_path = _stage_archive(run, config)
    except (OSError, FileNotFoundError) as exc:
        logger.warning("Archive failed: %s", exc)

    # Stage 8: Manifest
    manifest_path = _stage_manifest(run)

    # Summary
    from hl.hl_import_archive import archive_summary

    summary = archive_summary(
        run, archive_path, rules_learned=len(rules_learned),
    )
    print(summary)

    return 0


def resume_pipeline(state_csv: str, config: PipelineConfig) -> int:
    """Resume a pipeline from a saved state CSV.

    Loads the ImportRun from disk and continues from review onward.
    """
    if not os.path.isfile(state_csv):
        logger.error("State CSV not found: %s", state_csv)
        return 1

    run = ImportRun.from_state_csv(state_csv)
    run.rules_path = config.rules_path or run.rules_path
    run.journal_path = config.journal_path or run.journal_path

    # Review (may already be done)
    declined = False
    if run.needs_review and not config.auto_approve:
        declined = _stage_review(run, config)

    if config.save_state:
        run.to_state_csv(config.save_state)

    if declined:
        logger.info("Import declined by user — CSV left in place")
        print("[WARN] Import cancelled. CSV file not moved.")
        return 0

    if config.review_only:
        return 0

    if config.dry_run:
        _print_dry_run(run)
        return 0

    count = _stage_write(run)
    if count < 0:
        return 1

    if count == 0:
        logger.info("No transactions written — CSV left in place")
        print("[WARN] No transactions imported. CSV file not moved.")
        return 0

    rules_learned: list[str] = []
    if config.learn_rules and config.rules_path:
        rules_learned = _stage_learn(run)

    archive_path = ""
    if run.csv_path and os.path.isfile(run.csv_path):
        try:
            archive_path = _stage_archive(run, config)
        except (OSError, FileNotFoundError) as exc:
            logger.warning("Archive failed: %s", exc)

    manifest_path = _stage_manifest(run)

    from hl.hl_import_archive import archive_summary

    summary = archive_summary(
        run, archive_path, rules_learned=len(rules_learned),
    )
    print(summary)
    return 0


def run_parallel_pipelines(
    configs: list[PipelineConfig],
    max_workers: int | None = None,
) -> dict[str, int]:
    """Run multiple import pipelines concurrently.

    Each *PipelineConfig* is executed in its own thread via
    :func:`run_pipeline`.  Returns a mapping of
    ``institution (csv_path)`` → exit code for each pipeline.

    Parameters
    ----------
    configs:
        Pipeline configurations to run (one per bank/file).
    max_workers:
        Maximum concurrent pipelines.  Defaults to ``min(len(configs), 4)``.
    """
    from concurrent.futures import ThreadPoolExecutor, as_completed

    if not configs:
        return {}

    if max_workers is None:
        max_workers = min(len(configs), 4)

    def _label(cfg: PipelineConfig) -> str:
        name = cfg.institution or os.path.basename(cfg.csv_path or "unknown")
        if cfg.csv_path:
            return f"{name} ({os.path.basename(cfg.csv_path)})"
        return name

    results: dict[str, int] = {}

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        future_to_label = {
            pool.submit(run_pipeline, cfg): _label(cfg) for cfg in configs
        }
        for future in as_completed(future_to_label):
            label = future_to_label[future]
            try:
                results[label] = future.result()
            except Exception as exc:  # noqa: BLE001
                logger.error("Pipeline %s failed: %s", label, exc)
                results[label] = 1

    return results


# ── Stage Implementations ────────────────────────────────────────────


def _stage_download(config: PipelineConfig) -> str | None:
    """Stage -1: Download CSV via adapter framework.

    Uses :func:`get_adapter` to acquire a CSV file for the configured
    *export_method*.  Returns the path to the downloaded CSV, or
    ``None`` on failure.
    """
    from hl.hl_adapters import get_adapter

    try:
        adapter = get_adapter(config.export_method)
    except ValueError as exc:
        logger.error("Adapter error: %s", exc)
        return None

    inst_cfg: dict = {"key": config.institution, "name": config.institution}
    acct_cfg: dict = {"id": config.account_id, "rules_file": ""}
    if config.rules_path:
        acct_cfg["rules_file"] = os.path.splitext(
            os.path.basename(config.rules_path)
        )[0]

    output_dir = config.archive_dir or "import"
    os.makedirs(output_dir, exist_ok=True)

    try:
        csv_path = adapter.acquire(
            inst_cfg, acct_cfg, output_dir, dry_run=config.dry_run,
        )
    except Exception as exc:
        logger.error("Download failed via %s: %s", config.export_method, exc)
        return None

    if csv_path and os.path.isfile(csv_path):
        logger.info("Downloaded CSV: %s", csv_path)
        return csv_path

    if config.dry_run:
        logger.info("Dry run: adapter would download to %s", output_dir)
        return None

    logger.error("Adapter %s returned no CSV", config.export_method)
    return None


def _stage_detect_columns(config: PipelineConfig):
    """Stage 0a: Auto-detect CSV column layout."""
    from hl.hl_import_detect import detect_columns_from_csv

    detected = detect_columns_from_csv(config.csv_path)
    logger.info("Detected columns: %s", detected.summary())
    return detected


def _stage_resolve_account(config: PipelineConfig) -> str:
    """Stage 0b: Resolve the ledger account via cascade."""
    from hl.hl_import_account import resolve_account

    resolution = resolve_account(
        cli_account=config.account_override,
        rules_path=config.rules_path,
        csv_path=config.csv_path,
        import_config_path=config.import_config_path,
        interactive=config.interactive,
    )
    if resolution.resolved:
        logger.info(
            "Account resolved: %s (via %s)",
            resolution.account,
            resolution.source,
        )
        return resolution.account
    logger.warning("Could not resolve ledger account")
    return ""


def _stage_validate_rules(config: PipelineConfig, detected_cols=None) -> None:
    """Stage 0c: Validate rules file completeness."""
    from hl.hl_import_rules import validate_rules_file, format_rules_error

    validation = validate_rules_file(config.rules_path, config.csv_path)
    if validation.errors:
        logger.warning(
            "Rules file issues:\n%s", format_rules_error(validation)
        )
    if validation.auto_completed_settings:
        logger.info(
            "Auto-completed rules settings: %s",
            list(validation.auto_completed_settings.keys()),
        )


def _stage_bootstrap_rules(config: PipelineConfig) -> None:
    """Stage 0: Auto-generate a rules file from CSV structure."""
    from hl.hl_rules_gen import generate_rules_file

    os.makedirs(os.path.dirname(config.rules_path) or ".", exist_ok=True)
    generate_rules_file(
        config.csv_path,
        config.institution,
        config.rules_path,
        config.ledger_account,
        currency=config.currency,
    )
    logger.info("Bootstrapped rules file: %s", config.rules_path)


def _stage_preprocess(run: ImportRun, *, detected_cols=None) -> None:
    """Stage 2: Parse and preprocess the CSV."""
    from hl.hl_preprocess import (
        detect_intra_duplicates,
        detect_journal_overlaps,
        parse_csv,
    )

    rows = parse_csv(run.csv_path)
    detect_intra_duplicates(rows)
    if run.journal_path and os.path.isfile(run.journal_path):
        detect_journal_overlaps(rows, run.journal_path)

    from hl.hl_csv import csv_date_to_iso, parse_amount

    category_col = None
    if detected_cols and detected_cols.category_col:
        category_col = detected_cols.category_col

    for i, row in enumerate(rows):
        if row.flagged:
            continue
        txn = TransactionRecord(
            row_number=i + 1,
            date=csv_date_to_iso(row.date) if row.date else "",
            raw_description=row.description,
            description=row.description,
            amount=parse_amount(row.amount) if row.amount else Decimal("0"),
            raw=row.raw,
            source_account=run.ledger_account,
        )
        if category_col and row.raw.get(category_col):
            cat_val = row.raw[category_col].strip()
            if cat_val:
                txn.account = cat_val
                txn.category_source = 'csv'
        run.transactions.append(txn)

    if "preprocess" not in run.stages_completed:
        run.stages_completed.append("preprocess")
    logger.info("Preprocessed %d transactions", len(run.transactions))


def _stage_classify(
    run: ImportRun, *, llm_enabled: bool = True,
    llm_api_url: str = '', llm_model: str = '',
    llm_batch_size: int = 15, llm_timeout: int = 120,
    llm_api_type: str = 'ollama', llm_api_key: str = '',
    category_aliases_path: str = '',
) -> None:
    """Stage 3: Classify transactions using rules and optionally LLM.

    When *category_aliases_path* is set, CSV category values are resolved
    to hledger account paths before rule matching begins.
    """
    from hl.hl_classify import classify_transactions
    from hl.hl_rules_parser import parse_rules_file

    if category_aliases_path and os.path.isfile(category_aliases_path):
        from hl.hl_import_categorize import load_category_aliases
        aliases = load_category_aliases(category_aliases_path)
        for txn in run.transactions:
            if txn.category_source == 'csv' and txn.account:
                resolved = aliases.get(txn.account.lower(), '')
                if resolved:
                    txn.account = resolved

    rules = parse_rules_file(run.rules_path)
    classify_transactions(
        run, rules, llm_enabled=llm_enabled,
        llm_api_url=llm_api_url, llm_model=llm_model,
        llm_batch_size=llm_batch_size, llm_timeout=llm_timeout,
        llm_api_type=llm_api_type, llm_api_key=llm_api_key,
    )
    logger.info(
        "Classified %d transactions (%d unmatched)",
        len(run.transactions),
        sum(1 for t in run.transactions if t.confidence == Confidence.UNMATCHED),
    )


def _stage_review(run: ImportRun, config: PipelineConfig) -> bool:
    """Stage 4: Auto-route and optionally interactive review.

    Returns True if the user declined (quit without importing).
    """
    from hl.hl_import_review import auto_route, review_summary

    auto_route(run, threshold=config.threshold)
    logger.info(review_summary(run))

    if config.auto_approve:
        for txn in run.needs_review:
            txn.review_status = ReviewStatus.APPROVED
        return False

    if run.needs_review:
        try:
            from hl.hl_rules_parser import parse_rules_file

            rules = parse_rules_file(run.rules_path)
            accounts = sorted({r.account for r in rules.rules if r.account})
            from hl.hl_journal import hledger_accounts
            ledger_accts = hledger_accounts() or hledger_accounts(
                run.journal_path,
            )
            if ledger_accts:
                accounts = sorted(set(accounts) | set(ledger_accts))
            try:
                from hl.hl_import_tui import launch_classify_tui
                declined = launch_classify_tui(run, config, accounts, rules.rules)
                if declined:
                    return True
            except (ImportError, OSError) as exc:
                logger.warning(
                    "Classify TUI unavailable: %s — falling back", exc,
                )
                from hl.hl_import_review import interactive_review
                interactive_review(run, accounts)
            except _curses_error as exc:
                logger.warning(
                    "Classify TUI failed: %s — falling back", exc,
                )
                from hl.hl_import_review import interactive_review
                interactive_review(run, accounts)
        except (ImportError, OSError) as exc:
            logger.warning("Interactive review unavailable: %s", exc)
    return False


def _stage_write(run: ImportRun) -> int:
    """Stage 5: Write approved transactions to journal. Returns count or -1."""
    from hl.hl_import_writer import write_to_journal

    try:
        count = write_to_journal(run)
        logger.info("Wrote %d transactions to journal", count)
        return count
    except OSError as exc:
        logger.error("Failed to write journal: %s", exc)
        return -1


def _stage_learn(run: ImportRun) -> list[str]:
    """Stage 6: Learn new rules from user corrections."""
    from hl.hl_import_learn import learn_from_corrections

    try:
        learned = learn_from_corrections(run, run.rules_path)
        if learned:
            for entry in learned:
                logger.info("New rule: %s", entry)
        return learned
    except (OSError, ValueError) as exc:
        logger.warning("Rule learning failed: %s", exc)
        return []


def _stage_archive(run: ImportRun, config: PipelineConfig) -> str:
    """Stage 7: Archive source CSV."""
    from hl.hl_import_archive import archive_csv

    return archive_csv(
        run,
        config.archive_dir,
        save_state=bool(config.save_state),
        state_csv_path=config.save_state or None,
        dry_run=config.dry_run,
    )


def _stage_manifest(run: ImportRun) -> str:
    """Stage 8: Write audit manifest."""
    from hl.hl_import_writer import write_manifest

    try:
        path = write_manifest(run)
        logger.info("Manifest written: %s", path)
        return path
    except OSError as exc:
        logger.warning("Manifest write failed: %s", exc)
        return ""


def _print_dry_run(run: ImportRun) -> None:
    """Print a dry-run summary."""
    from hl.hl_import_writer import format_journal_entry

    approved = [
        t for t in run.transactions
        if t.review_status in (ReviewStatus.APPROVED, ReviewStatus.CORRECTED)
    ]
    if not approved:
        print("No transactions to import.")
        return

    print(f"Dry run: {len(approved)} transaction(s) would be imported:\n")
    for txn in approved[:10]:
        print(format_journal_entry(txn))
    if len(approved) > 10:
        print(f"... and {len(approved) - 10} more\n")
