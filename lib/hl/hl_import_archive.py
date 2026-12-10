"""hl_import_archive -- archive source CSV after a successful import.

Moves the source CSV to an archive directory with a timestamped name,
optionally preserves the pipeline state CSV, and logs a final summary.
"""
from __future__ import annotations

import logging
import os
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

from hl.hl_pipeline import ImportRun

__all__ = ["archive_csv", "archive_summary"]

logger = logging.getLogger(__name__)


# ── Core ──────────────────────────────────────────────────────────────


def archive_csv(
    run: ImportRun,
    archive_dir: str = "imported",
    *,
    save_state: bool = False,
    state_csv_path: str | None = None,
    dry_run: bool = False,
) -> str:
    """Move the source CSV to *archive_dir* with a timestamped name.

    Returns the archive destination path.  If *save_state* is True and
    *state_csv_path* exists, copies the state CSV alongside the manifest.

    Updates ``run.stages_completed`` and ``run.completed_at``.
    """
    csv_path = Path(run.csv_path)
    if not csv_path.exists():
        raise FileNotFoundError(f"Source CSV not found: {run.csv_path}")

    now = datetime.now(timezone.utc)
    timestamp = now.strftime("%Y%m%d-%H%M%S")
    stem = csv_path.stem
    suffix = csv_path.suffix
    dest_name = f"{stem}-imported-{timestamp}{suffix}"
    dest_dir = Path(archive_dir)
    dest = dest_dir / dest_name

    if dry_run:
        logger.info("Would archive %s -> %s", csv_path, dest)
    else:
        dest_dir.mkdir(parents=True, exist_ok=True)
        shutil.move(str(csv_path), str(dest))
        logger.info("Archived %s -> %s", csv_path, dest)

    if save_state and state_csv_path and os.path.exists(state_csv_path):
        state_dest = _state_archive_path(run, archive_dir, timestamp)
        if dry_run:
            logger.info("Would preserve state CSV -> %s", state_dest)
        else:
            Path(state_dest).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(state_csv_path, state_dest)
            logger.info("Preserved state CSV -> %s", state_dest)

    if not run.completed_at:
        run.completed_at = now.isoformat()

    if "archive" not in run.stages_completed:
        run.stages_completed.append("archive")

    return str(dest)


def _state_archive_path(
    run: ImportRun, archive_dir: str, timestamp: str
) -> str:
    """Derive the archive path for a state CSV.

    Places the state CSV alongside the manifest if one exists,
    otherwise alongside the archived CSV in *archive_dir*.
    """
    if run.manifest_path:
        base = str(Path(run.manifest_path).parent)
    else:
        base = archive_dir
    stem = Path(run.csv_path).stem
    return str(Path(base) / f"{stem}-state-{timestamp}.csv")


def archive_summary(
    run: ImportRun,
    archive_path: str,
    rules_learned: int = 0,
) -> str:
    """Format a human-readable import summary.

    Returns a multi-line string suitable for terminal display.
    """
    total = len(run.transactions)
    from hl.hl_pipeline import ReviewStatus

    auto = sum(
        1 for t in run.transactions
        if t.review_status == ReviewStatus.APPROVED
        and t.user_correction == ""
    )
    reviewed = sum(
        1 for t in run.transactions
        if t.review_status == ReviewStatus.CORRECTED
    )
    imported = auto + reviewed
    skipped = sum(
        1 for t in run.transactions
        if t.review_status == ReviewStatus.SKIPPED
    )

    lines = [
        f"[OK] Import complete: {imported} transactions imported"
        f" ({auto} auto, {reviewed} reviewed)",
    ]
    if skipped:
        lines[0] += f", {skipped} skipped"
    if run.manifest_path:
        lines.append(f"     Manifest: {run.manifest_path}")
    lines.append(f"     CSV archived: {archive_path}")
    if rules_learned:
        lines.append(f"     {rules_learned} new rule(s) learned")
    return "\n".join(lines)
