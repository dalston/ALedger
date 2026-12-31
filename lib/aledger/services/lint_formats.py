"""services.lint_formats — .yaml / .csv / .json / .toml lint.

Purpose: the non-journal checks behind services.lint, mirroring
  the real parsers (rules.parse_rules grammar, core.yamlmini,
  csv_import header mapping) while collecting every diagnostic
  instead of stopping at the first failure.
Checks:
  (.rules checks live in lint_rules.)
  yaml   parse error with line/col, duplicate keys, and for the
         known config files (aledger.yaml, metadata.yaml)
         unknown top-level / section keys as warnings. Other
         YAML gets parse + duplicate-key checks only.
  csv    ragged rows, duplicate/empty headers, and — where a
         header maps a date or amount column (csv_import
         aliases) — unparseable dates/amounts. Cell contents
         are never embedded in messages.
  json/toml  parse errors with line/col.
Depends on: csv_import.generic, core.yamlmini (PyYAML only as
  out-of-subset fallback when installed), lint_diag. Never
  imports an interface.
"""
from __future__ import annotations

import csv
import io
import json
import re
from datetime import datetime
from pathlib import PurePosixPath

from ..csv_import.generic import _DATE_FORMATS, parse_amount
from .lint_diag import diag

__all__ = ["lint_yaml", "lint_csv", "lint_json",
           "lint_toml"]

_YAML_SCHEMAS = {
    "aledger.yaml": {
        "web": {"host", "port", "token", "token_required"},
        "ollama": {"endpoint", "model", "fallback_model",
                   "enabled", "timeout", "endpoints"},
        "currency": {"default", "rates_source"},
        "organizations": {"default"},
        "households": {"default"},  # legacy spelling, still read
    },
    "metadata.yaml": {"id": None, "name": None, "created_at": None,
                      "archived_at": None, "notes": None},
}
_DATE_COLS = {"date", "posted", "transaction date", "posting date",
              "posted date", "trans date", "value date",
              "effective date"}
_AMOUNT_COLS = {"amount", "transaction amount", "value",
                "net amount", "amt", "debit", "credit",
                "withdrawal", "withdrawals", "money out",
                "paid out", "deposit", "deposits", "money in",
                "paid in", "balance", "running balance",
                "ending balance", "current balance",
                "available balance"}
_AMOUNT_RE = re.compile(
    r"^\(?\s*[$₪€£]?\s*-?[\d,]+(\.\d+)?\s*"
    r"([A-Z]{3})?\s*(DR|CR)?\s*\)?-?$", re.I)


def _mini_duplicate_keys(node, relpath: str, items: list) -> None:
    from ..core.yamlmini import Mapping, Sequence
    if isinstance(node, Mapping):
        seen: set = set()
        for key, line, col, value in node.pairs:
            if isinstance(key, str):
                if key in seen:
                    items.append(diag(
                        relpath, line, col, "error",
                        "yaml-duplicate-key",
                        f"duplicate key '{key}'",
                        "the later value silently wins; "
                        "delete one"))
                seen.add(key)
            _mini_duplicate_keys(value, relpath, items)
    elif isinstance(node, Sequence):
        for child in node.items:
            _mini_duplicate_keys(child, relpath, items)


def lint_yaml(relpath: str, text: str,
              _force_mini: bool = False) -> list[dict]:
    """YAML lint via core.yamlmini (no PyYAML dependency). When
    PyYAML is installed and yamlmini rejects out-of-subset YAML
    (anchors etc.), fall back to PyYAML node checks."""
    from ..core import yamlmini
    try:
        node = yamlmini.parse_nodes(text)
    except yamlmini.YamlMiniError as exc:
        if not _force_mini:
            try:
                import yaml
                yaml.compose(text)
            except ImportError:
                pass
            except Exception:
                pass  # genuinely invalid; report mini error below
            else:
                return _lint_yaml_pyyaml(relpath, text)
        return [diag(relpath, exc.line, exc.col, "error",
                     "yaml-parse", f"invalid YAML: {exc.problem}",
                     "check indentation and quoting")]
    if node is None:
        return [diag(relpath, 1, 1, "info", "yaml-empty",
                     "file is empty")]
    items: list[dict] = []
    _mini_duplicate_keys(node, relpath, items)
    schema = _YAML_SCHEMAS.get(PurePosixPath(relpath).name)
    if schema is not None:
        if not isinstance(node, yamlmini.Mapping):
            items.append(diag(relpath, 1, 1, "error", "yaml-shape",
                              "config must be a mapping of keys"))
        else:
            for key, line, _col, value in node.pairs:
                if key not in schema:
                    items.append(diag(
                        relpath, line, 1, "warning",
                        "yaml-unknown-key",
                        f"unknown top-level key '{key}'",
                        "known keys: " + ", ".join(sorted(schema))))
                elif schema[key] and isinstance(
                        value, yamlmini.Mapping):
                    for sub, sub_line, _c, _v in value.pairs:
                        if sub not in schema[key]:
                            items.append(diag(
                                relpath, sub_line, 1, "warning",
                                "yaml-unknown-key",
                                f"unknown key '{key}.{sub}'",
                                "known keys: " + ", ".join(
                                    sorted(schema[key]))))
    return sorted(items, key=lambda d: (d["line"], d["col"]))


def _lint_yaml_pyyaml(relpath: str, text: str) -> list[dict]:
    """Out-of-subset YAML that PyYAML accepts: duplicate-key and
    unknown-key checks over its node tree."""
    import yaml
    node = yaml.compose(text)
    if node is None:
        return [diag(relpath, 1, 1, "info", "yaml-empty",
                     "file is empty")]
    items: list[dict] = []

    def dup(n) -> None:
        if isinstance(n, yaml.MappingNode):
            seen: set = set()
            for key_node, value_node in n.value:
                key = getattr(key_node, "value", None)
                if isinstance(key, str) and key in seen:
                    items.append(diag(
                        relpath, key_node.start_mark.line + 1,
                        key_node.start_mark.column + 1, "error",
                        "yaml-duplicate-key",
                        f"duplicate key '{key}'",
                        "the later value silently wins; delete one"))
                seen.add(key)
                dup(value_node)
        elif isinstance(n, yaml.SequenceNode):
            for child in n.value:
                dup(child)

    dup(node)
    schema = _YAML_SCHEMAS.get(PurePosixPath(relpath).name)
    if schema is not None and isinstance(node, yaml.MappingNode):
        for key_node, value_node in node.value:
            key = getattr(key_node, "value", "")
            if key not in schema:
                items.append(diag(
                    relpath, key_node.start_mark.line + 1, 1,
                    "warning", "yaml-unknown-key",
                    f"unknown top-level key '{key}'",
                    "known keys: " + ", ".join(sorted(schema))))
            elif schema[key] and isinstance(value_node,
                                            yaml.MappingNode):
                for sub_node, _ in value_node.value:
                    sub = getattr(sub_node, "value", "")
                    if sub not in schema[key]:
                        items.append(diag(
                            relpath, sub_node.start_mark.line + 1, 1,
                            "warning", "yaml-unknown-key",
                            f"unknown key '{key}.{sub}'",
                            "known keys: " + ", ".join(
                                sorted(schema[key]))))
    return sorted(items, key=lambda d: (d["line"], d["col"]))


def _date_ok(value: str) -> bool:
    for fmt in _DATE_FORMATS:
        try:
            datetime.strptime(value, fmt)
            return True
        except ValueError:
            continue
    return False


def lint_csv(relpath: str, text: str) -> list[dict]:
    items: list[dict] = []

    def add(line, severity, code, message, hint=""):
        items.append(diag(relpath, line, 1, severity, code,
                          message, hint))

    reader = csv.reader(io.StringIO(text.lstrip("\ufeff")),
                        strict=True)
    header: list[str] | None = None
    date_cols: list[int] = []
    amount_cols: list[int] = []
    try:
        for row in reader:
            lineno = reader.line_num
            if not any(cell.strip() for cell in row):
                continue
            if header is None:
                header = row
                names = [" ".join(c.strip().lower()
                                  .replace("_", " ").split())
                          for c in row]
                if any(not n for n in names):
                    add(lineno, "warning", "csv-empty-header",
                        "header row has an empty column name")
                if len(set(names)) != len(names):
                    add(lineno, "warning", "csv-duplicate-header",
                        "header row repeats a column name")
                date_cols = [i for i, n in enumerate(names)
                             if n in _DATE_COLS]
                amount_cols = [i for i, n in enumerate(names)
                               if n in _AMOUNT_COLS]
                if not date_cols and not amount_cols:
                    add(lineno, "info", "csv-unmapped",
                        "no date/amount columns recognised; only "
                        "row structure checked")
                continue
            if len(row) != len(header):
                add(lineno, "error", "csv-ragged-row",
                    f"row has {len(row)} fields, header has "
                    f"{len(header)}",
                    "quote fields containing commas; check for "
                    "a stray or missing comma")
                continue
            for i in date_cols:
                value = row[i].strip()
                if not value:
                    add(lineno, "warning", "csv-empty-date",
                        "date column is empty")
                elif not _date_ok(value):
                    add(lineno, "error", "csv-bad-date",
                        "date column is not a recognisable date",
                        "use YYYY-MM-DD or MM/DD/YYYY")
            for i in amount_cols:
                value = row[i].strip()
                if value and not _AMOUNT_RE.match(value):
                    add(lineno, "error", "csv-bad-amount",
                        "amount column is not a recognisable "
                        "amount")
                elif value:
                    try:
                        parse_amount(value)
                    except Exception:
                        add(lineno, "error", "csv-bad-amount",
                            "amount column is not a recognisable "
                            "amount")
    except csv.Error:
        add(max(1, reader.line_num), "error", "csv-parse",
            "CSV cannot be parsed (unbalanced quoting?)")
    if header is None:
        add(1, "warning", "csv-empty", "file has no header row")
    return items


def lint_json(relpath: str, text: str) -> list[dict]:
    try:
        json.loads(text)
    except json.JSONDecodeError as exc:
        return [diag(relpath, exc.lineno, exc.colno, "error",
                     "json-parse", f"invalid JSON: {exc.msg}")]
    return []


def lint_toml(relpath: str, text: str) -> list[dict]:
    import tomllib
    try:
        tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        m = re.search(r"line (\d+), column (\d+)", str(exc))
        line, col = (int(m.group(1)), int(m.group(2))) if m \
            else (1, 1)
        # Message text may quote the offending line; keep generic.
        return [diag(relpath, line, col, "error", "toml-parse",
                     "invalid TOML")]
    return []
