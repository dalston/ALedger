"""services.lint_diag — the one diagnostic shape for lint.

Every lint module builds findings through diag() so the dict
contract siblings depend on cannot drift:
  {file, line, col, severity, code, message, hint}
severity is error|warning|info; line/col are 1-based (col 1 when
a whole line is at fault); hint may be "".
Invariant: messages/hints never embed amounts, descriptions,
account names, patterns, or raw line content — file/line/col
locate the problem, the editor shows the text.
"""
from __future__ import annotations

__all__ = ["diag", "SEVERITIES", "MAX_DIAGNOSTICS"]

SEVERITIES = ("error", "warning", "info")
# Per-file cap: a badly broken file must not flood the editor or
# quickfix list. lint_text appends one info item when truncated.
MAX_DIAGNOSTICS = 200


def diag(file: str, line: int, col: int, severity: str, code: str,
         message: str, hint: str = "") -> dict:
    assert severity in SEVERITIES, severity
    return {"file": str(file), "line": max(1, int(line)),
            "col": max(1, int(col)), "severity": severity,
            "code": code, "message": message, "hint": hint}
