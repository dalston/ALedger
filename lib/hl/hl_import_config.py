"""hl_import_config — import pipeline configuration loader.

Loads and normalizes ``etc/import.yaml``, supporting both the legacy flat
format and the structured institution-registry format.  Provides
``resolve_institution()`` for mapping a CSV file (or ``--bank`` flag) to
the correct institution + account config.

Usage as library::

    from hl.hl_import_config import load_import_config, resolve_institution

    cfg = load_import_config()
    inst_key, account = resolve_institution(cfg, csv_path="import/export_123.csv")
"""
from __future__ import annotations

import fnmatch
import logging
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

try:
    import yaml
    _HAS_YAML = True
except ImportError:          # pragma: no cover
    _HAS_YAML = False

__all__ = [
    "load_import_config",
    "resolve_institution",
    "list_institutions",
    "slugify",
    "parse_download_filename",
    "build_download_filename",
    "build_journal_filename",
    "ParsedDownloadFilename",
    "ImportConfigError",
]

logger = logging.getLogger(__name__)


# ── Exceptions ────────────────────────────────────────────────────────


class ImportConfigError(ValueError):
    """Raised when the import configuration is invalid or missing."""


# ── Filename convention ──────────────────────────────────────────────


def slugify(name: str) -> str:
    """Replace spaces with underscores for use in filenames."""
    return name.replace(' ', '_')


@dataclass(frozen=True)
class ParsedDownloadFilename:
    """Components extracted from a standardized download CSV filename."""
    institution: str
    account: str
    begin: str
    end: str
    original: str


_DOWNLOAD_RE = re.compile(
    r'^(?P<inst>[^-]+)-(?P<acct>[^-]+)'
    r'-(?P<begin>\d{4}-\d{2}-\d{2})'
    r'-to-(?P<end>\d{4}-\d{2}-\d{2})'
    r'-(?P<orig>.+)$'
)


def parse_download_filename(filename: str) -> ParsedDownloadFilename | None:
    """Parse a standardized download filename into components.

    Expected format::

        {Institution}-{Account}-{YYYY-MM-DD}-to-{YYYY-MM-DD}-{original}
        Prosperity_Bank-Checking-2026-03-01-to-2026-03-16-export_20260316.csv

    Returns ``None`` if the filename does not match.
    """
    basename = os.path.basename(filename)
    m = _DOWNLOAD_RE.match(basename)
    if not m:
        return None
    return ParsedDownloadFilename(
        institution=m.group('inst'),
        account=m.group('acct'),
        begin=m.group('begin'),
        end=m.group('end'),
        original=m.group('orig'),
    )


def build_download_filename(
    institution_name: str,
    account_name: str,
    begin: str,
    end: str,
    original_filename: str,
) -> str:
    """Build a standardized download filename.

    Example::

        >>> build_download_filename('Prosperity Bank', 'Checking',
        ...     '2026-03-01', '2026-03-16', 'export_20260316.csv')
        'Prosperity_Bank-Checking-2026-03-01-to-2026-03-16-export_20260316.csv'
    """
    inst = slugify(institution_name)
    acct = slugify(account_name)
    return f"{inst}-{acct}-{begin}-to-{end}-{original_filename}"


def build_journal_filename(
    year: int | str,
    institution_name: str,
    account_name: str,
) -> str:
    """Build a standardized data journal filename.

    Example::

        >>> build_journal_filename(2026, 'Prosperity Bank', 'Checking')
        '2026-Prosperity_Bank-Checking.journal'
    """
    inst = slugify(institution_name)
    acct = slugify(account_name)
    return f"{year}-{inst}-{acct}.journal"


# ── Defaults ──────────────────────────────────────────────────────────

_DEFAULT_AUTO_APPROVE = 0.85
_DEFAULT_BATCH_SIZE = 15


# ── Path resolution ──────────────────────────────────────────────────


def _find_project_root() -> str:
    here = os.path.dirname(os.path.abspath(__file__))
    candidate = os.path.normpath(os.path.join(here, "..", ".."))
    if os.path.isfile(os.path.join(candidate, "main.journal")):
        return candidate
    return os.getcwd()


def _find_import_config(config_path: str | None = None) -> str:
    """Locate the import config file."""
    if config_path:
        return config_path
    root = _find_project_root()
    return os.path.join(root, "etc", "import.yaml")


# ── Legacy format synthesizer ─────────────────────────────────────────


def _synthesize_institutions(raw: dict[str, Any]) -> dict[str, Any]:
    """Build an ``institutions`` dict from legacy flat config keys.

    Legacy format has ``bank_mappings``, ``csv_patterns``, and an optional
    ``download:`` block.  We turn each bank-mapping entry into a minimal
    institution definition so the rest of the pipeline can work uniformly.
    """
    mappings = raw.get("bank_mappings", {})
    if not isinstance(mappings, dict):
        return {}

    csv_pats = raw.get("csv_patterns", [])
    if isinstance(csv_pats, str):
        csv_pats = [csv_pats]

    dl = raw.get("download", {})
    if not isinstance(dl, dict):
        dl = {}

    institutions: dict[str, Any] = {}
    for prefix, bank_key in mappings.items():
        matching_pats = [p for p in csv_pats if prefix in p]
        if not matching_pats:
            matching_pats = [f"{prefix}*.csv"]

        inst: dict[str, Any] = {
            "name": bank_key.replace("_", " ").title(),
            "export_method": "playwright" if dl.get("bank_url") else "manual",
            "rules_file": bank_key,
            "accounts": [
                {
                    "id": "default",
                    "name": "Primary",
                    "type": "checking",
                    "ledger_account": "",
                    "csv_patterns": matching_pats,
                }
            ],
        }
        if dl.get("bank_url"):
            inst["download"] = {
                "bank_url": dl.get("bank_url", ""),
                "bank_username": dl.get("bank_username", ""),
                "bank_date_format": dl.get("bank_date_format", "%m/%d/%Y"),
                "selectors": dl.get("selectors", {}),
                "nav_steps": dl.get("nav_steps", []),
            }
        institutions[bank_key] = inst

    return institutions


# ── Main loader ───────────────────────────────────────────────────────


def load_import_config(path: str | None = None) -> dict[str, Any]:
    """Load and normalize import config.

    Supports both legacy flat format and new institution-registry format.
    Returns a normalized dict with keys:

    - ``downloads_dir`` (str)
    - ``ledger_file`` (str)
    - ``archive_dir`` (str)
    - ``state_dir`` (str)
    - ``pipeline`` (dict with thresholds, flags)
    - ``institutions`` (dict[str, institution_dict])

    Raises
    ------
    ImportConfigError
        If the config file is missing or cannot be parsed.
    """
    config_path = _find_import_config(path)
    if not os.path.isfile(config_path):
        raise ImportConfigError(f"Config file not found: {config_path}")

    if not _HAS_YAML:
        raise ImportConfigError(
            "PyYAML is required to read import config. "
            "Install it with: pip install pyyaml"
        )

    try:
        with open(config_path, "r", encoding="utf-8") as fh:
            raw = yaml.safe_load(fh) or {}
    except yaml.YAMLError as exc:
        raise ImportConfigError(f"Failed to parse {config_path}: {exc}") from exc

    if not isinstance(raw, dict):
        raise ImportConfigError(f"Expected a YAML mapping in {config_path}")

    root = os.path.dirname(os.path.dirname(config_path))

    cfg: dict[str, Any] = {
        "downloads_dir": str(raw.get("downloads_dir", "import")),
        "ledger_file": str(raw.get("ledger_file", "main.journal")),
        "archive_dir": str(raw.get("archive_dir", "imported")),
        "state_dir": str(raw.get("state_dir", "cache/import-state")),
        "_config_path": config_path,
        "_project_root": root,
    }

    pipeline_raw = raw.get("pipeline", {})
    if not isinstance(pipeline_raw, dict):
        pipeline_raw = {}

    cfg["pipeline"] = {
        "auto_approve_threshold": float(
            pipeline_raw.get("auto_approve_threshold", _DEFAULT_AUTO_APPROVE)
        ),
        "llm_enabled": bool(pipeline_raw.get("llm_enabled", True)),
        "llm_model": str(pipeline_raw.get("llm_model", "")),
        "batch_size": int(pipeline_raw.get("batch_size", _DEFAULT_BATCH_SIZE)),
        "backup_before_import": bool(
            pipeline_raw.get("backup_before_import", True)
        ),
        "auto_learn": bool(pipeline_raw.get("auto_learn", True)),
        "auto_archive": bool(pipeline_raw.get("auto_archive", True)),
    }

    if "institutions" in raw and isinstance(raw["institutions"], dict):
        cfg["institutions"] = raw["institutions"]
    else:
        cfg["institutions"] = _synthesize_institutions(raw)
        if cfg["institutions"]:
            logger.debug(
                "Synthesized %d institution(s) from legacy flat config. "
                "Consider migrating to the institutions: format.",
                len(cfg["institutions"]),
            )

    return cfg


# ── Institution resolution ────────────────────────────────────────────


def resolve_institution(
    config: dict[str, Any],
    csv_path: str | None = None,
    bank_name: str | None = None,
) -> tuple[str, dict[str, Any]]:
    """Determine which institution + account a CSV belongs to.

    Resolution order:

    1. Explicit ``bank_name`` (``--bank`` flag) → find institution by key.
    2. ``csv_path`` → match filename against each account's ``csv_patterns``.
    3. Single institution → use it automatically.

    Returns
    -------
    tuple[str, dict]
        ``(institution_key, account_dict)`` where *account_dict* is one
        entry from the institution's ``accounts`` list.

    Raises
    ------
    ImportConfigError
        If no institution can be resolved.
    """
    institutions = config.get("institutions", {})
    if not institutions:
        raise ImportConfigError(
            "No institutions configured. "
            "Add an institutions: section to etc/import.yaml"
        )

    if bank_name:
        if bank_name in institutions:
            inst = institutions[bank_name]
            accounts = inst.get("accounts", [])
            acct = accounts[0] if accounts else {"id": "default"}
            return bank_name, acct
        raise ImportConfigError(
            f"Institution {bank_name!r} not found. "
            f"Available: {', '.join(sorted(institutions))}"
        )

    if csv_path:
        basename = os.path.basename(csv_path)
        for inst_key, inst in institutions.items():
            for acct in inst.get("accounts", []):
                for pat in acct.get("csv_patterns", []):
                    if fnmatch.fnmatch(basename, pat):
                        return inst_key, acct
        dash = basename.find("-")
        if dash > 0:
            stripped = basename[dash + 1:]
            for inst_key, inst in institutions.items():
                for acct in inst.get("accounts", []):
                    for pat in acct.get("csv_patterns", []):
                        if fnmatch.fnmatch(stripped, pat):
                            return inst_key, acct

        basename_lower = basename.lower()
        best_id = ""
        best_match: tuple[str, dict] | None = None
        for inst_key, inst in institutions.items():
            for acct in inst.get("accounts", []):
                acct_id = acct.get("id", "")
                if acct_id and acct_id.lower() in basename_lower:
                    if len(acct_id) > len(best_id):
                        best_id = acct_id
                        best_match = (inst_key, acct)
        if best_match is not None:
            return best_match

    if len(institutions) == 1:
        inst_key = next(iter(institutions))
        inst = institutions[inst_key]
        accounts = inst.get("accounts", [])
        acct = accounts[0] if accounts else {"id": "default"}
        return inst_key, acct

    raise ImportConfigError(
        f"Cannot determine institution from CSV filename. "
        f"Use --bank to specify one of: {', '.join(sorted(institutions))}"
    )


# ── Listing ───────────────────────────────────────────────────────────


def list_institutions(config: dict[str, Any]) -> list[dict[str, Any]]:
    """Return a list of institution summaries for display.

    Each dict has keys: ``key``, ``name``, ``method``, ``rules_file``,
    ``accounts`` (list of account summary dicts).
    """
    result = []
    root = config.get("_project_root", "")
    for inst_key, inst in config.get("institutions", {}).items():
        rules_name = inst.get("rules_file", inst_key)
        rules_path = os.path.join(root, "rules", f"{rules_name}.rules")
        rule_count = 0
        if os.path.isfile(rules_path):
            try:
                with open(rules_path, "r", encoding="utf-8") as fh:
                    for line in fh:
                        if line.strip().startswith("if"):
                            rule_count += 1
            except OSError:
                logger.debug("Failed to read rules file for rule count", exc_info=True)

        accounts = []
        for acct in inst.get("accounts", []):
            accounts.append({
                "id": acct.get("id", ""),
                "name": acct.get("name", ""),
                "type": acct.get("type", ""),
                "ledger_account": acct.get("ledger_account", ""),
                "csv_patterns": acct.get("csv_patterns", []),
            })

        result.append({
            "key": inst_key,
            "name": inst.get("name", inst_key),
            "method": inst.get("export_method", "manual"),
            "rules_file": rules_name,
            "rules_path": rules_path,
            "rules_exist": os.path.isfile(rules_path),
            "rule_count": rule_count,
            "accounts": accounts,
        })
    return result


def format_institution_list(config: dict[str, Any]) -> str:
    """Format institution list for terminal display."""
    items = list_institutions(config)
    if not items:
        return "No institutions configured."

    lines: list[str] = []
    for inst in items:
        lines.append(
            f"{inst['key']} — {inst['name']} ({inst['method']})"
        )
        for acct in inst["accounts"]:
            check = "\u2713" if inst["rules_exist"] else "\u2717"
            lines.append(
                f"  {check} {acct['id']:20s}  {acct['name']:12s}  "
                f"{acct['ledger_account']}"
            )
            if inst["rules_exist"]:
                lines.append(
                    f"    rules: {inst['rules_path']} "
                    f"({inst['rule_count']} rules)"
                )
            pats = ", ".join(acct.get("csv_patterns", []))
            if pats:
                lines.append(f"    patterns: {pats}")
    return "\n".join(lines)
