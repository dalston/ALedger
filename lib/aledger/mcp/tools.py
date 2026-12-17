"""mcp.tools — tool registry + handlers for the sandboxed MCP server.

Exposes balance/transactions/accounts/categorize/forecast/report,
confined file read/write/append, and allowlisted hledger_query.
Invariants (attack cases in tests_new/test_mcp.py): file tools resolve
through sandbox.resolve_in_data only; write tools refuse unless
``confirm`` is exactly JSON true (client-supplied — stops accidents,
not a hostile client; see SECURITY.md); unknown arguments rejected;
amounts are Decimal strings; errors carry codes, never financial
data or echoed user input. hledger rules live in mcp/hledger.py.
"""
from __future__ import annotations
import re
import subprocess
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Callable

from ..categorize import Categoriser
from ..core.atomic import atomic_write
from ..core.paths import is_valid_organization_id, organization_root
from ..forecast import forecast_monthly
from ..journal import JournalError, parse_file
from ..reports.compute import build_report, month_bounds, parse_month
from ..rules import Rules, parse_rules  # noqa: F401  (re-exported types)
from .hledger import HledgerError, run_hledger, validate_hledger_args
from .sandbox import (MAX_WRITE_BYTES, SandboxError, append_sandboxed,
                      read_sandboxed, resolve_in_data, sandbox_root)

__all__ = ["ToolError", "ToolContext", "TOOLS", "WRITE_TOOLS", "call_tool",
           "validate_hledger_args"]

WRITE_TOOLS = frozenset({"write_file", "append_file"})
_ACCOUNT_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_:.\-]*:?$")


class ToolError(Exception):
    """Coded tool failure; message is safe to return/log (no data)."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass
class ToolContext:
    root: Path | None = None            # default: $ALEDGER_DATA
    default_organization: str | None = None
    hledger_binary: str | None = None   # None=PATH lookup, ""=absent
    runner: Callable = subprocess.run   # injectable for tests

def _schema(props, required=()):
    return {"type": "object", "properties": props, "required": list(required),
            "additionalProperties": False}


_ORG = {"type": "string", "description": "organization id (slug)"}
_STR, _INT = {"type": "string"}, {"type": "integer"}
_CONFIRM = {"type": "boolean", "description": "must be true to write"}
def _tool(name, desc, props, required=()):
    return {"name": name, "description": desc,
            "inputSchema": _schema(props, required)}
TOOLS: list[dict] = [
    _tool("balance", "Account balances per commodity.",
          {"organization": _ORG, "account_prefix": _STR}),
    _tool("transactions", "Recent journal transactions.",
          {"organization": _ORG, "limit": _INT, "account_prefix": _STR,
           "begin": _STR, "end": _STR, "query": _STR}),
    _tool("accounts", "Accounts used in the journal.",
          {"organization": _ORG}),
    _tool("categories", "Legacy alias of accounts.",
          {"organization": _ORG}),
    _tool("categorize", "Suggest an expense account for a description "
          "(rules/keyword; writes nothing).",
          {"organization": _ORG, "description": _STR}, ("description",)),
    _tool("forecast", "Mean monthly spend forecast.",
          {"organization": _ORG, "months": _INT, "prefix": _STR}),
    _tool("report", "Monthly income/expense report.",
          {"organization": _ORG, "month": _STR}),
    _tool("read_file", "Read a text file inside $ALEDGER_DATA.",
          {"path": _STR}, ("path",)),
    _tool("write_file", "Write a text file inside $ALEDGER_DATA "
          "(atomic, 0600). Requires confirm=true.",
          {"path": _STR, "content": _STR, "confirm": _CONFIRM},
          ("path", "content")),
    _tool("append_file", "Append text to a file inside $ALEDGER_DATA. "
          "Requires confirm=true.",
          {"path": _STR, "content": _STR, "confirm": _CONFIRM},
          ("path", "content")),
    _tool("hledger_query", "Allowlisted hledger query (bal|reg|print|"
          "check|accounts; flags --begin/--end/--period/-p/--depth).",
          {"organization": _ORG, "command": _STR,
           "flags": {"type": ["object", "array"]},
           "terms": {"type": ["array", "string"]}}, ("command",)),
]
_ALLOWED = {t["name"]: set(t["inputSchema"]["properties"]) for t in TOOLS}

def _check_args(name: str, args: dict) -> None:
    if not isinstance(args, dict):
        raise ToolError("invalid_arguments", "arguments must be an object")
    unknown = set(args) - _ALLOWED[name]
    if unknown:
        raise ToolError("invalid_arguments", f"unknown argument(s) for {name}")
    required = next(t for t in TOOLS if t["name"] == name)["inputSchema"]["required"]
    for req in required:
        if req not in args:
            raise ToolError("invalid_arguments", f"{name} requires {req}")

def _org(ctx: ToolContext, args: dict) -> str:
    org = args.get("organization") or ctx.default_organization
    if not org:
        raise ToolError("missing_organization", "pass organization or --organization")
    if not isinstance(org, str) or not is_valid_organization_id(org):
        raise ToolError("invalid_organization", "invalid organization id")
    return org

def _journal(ctx: ToolContext, org: str) -> Path:
    return organization_root(org, sandbox_root(ctx.root)) / "journal" / "main.journal"

def _txns(ctx: ToolContext, org: str) -> list:
    path = _journal(ctx, org)
    if not path.is_file():
        return []
    try:
        return parse_file(path)
    except (JournalError, ValueError, OSError):
        raise ToolError("journal_parse_error", "journal could not be parsed") from None

def _str_arg(args, key, default="", max_len=500) -> str:
    val = args.get(key, default)
    if not isinstance(val, str) or len(val) > max_len:
        raise ToolError("invalid_arguments", f"{key} must be a short string")
    return val

def _int_arg(args: dict, key: str, default: int, lo: int, hi: int) -> int:
    val = args.get(key, default)
    if isinstance(val, bool) or not isinstance(val, int) or not lo <= val <= hi:
        raise ToolError("invalid_arguments", f"{key} must be an integer {lo}..{hi}")
    return val

def _prefix(args, key="account_prefix", default="") -> str:
    val = _str_arg(args, key, default, 200)
    if val and not _ACCOUNT_RE.match(val):
        raise ToolError("invalid_arguments", f"invalid {key}")
    return val

def _balance(ctx, args):
    org, prefix = _org(ctx, args), _prefix(args)
    sums: dict[tuple[str, str], Decimal] = {}
    for txn in _txns(ctx, org):
        for p in txn.postings:
            if p.money is None or (prefix and not p.account.startswith(prefix)):
                continue
            key = (p.account, p.money.commodity)
            sums[key] = sums.get(key, Decimal(0)) + p.money.amount
    out: dict[str, dict[str, str]] = {}
    for (acct, comm), total in sorted(sums.items()):
        out.setdefault(acct, {})[comm] = str(total)
    return {"organization": org, "balances": out}

def _transactions(ctx, args):
    org, limit = _org(ctx, args), _int_arg(args, "limit", 50, 1, 500)
    prefix, query = _prefix(args), _str_arg(args, "query").lower()
    begin, end = _str_arg(args, "begin", "", 10), _str_arg(args, "end", "", 10)
    for val in (begin, end):
        if val and not re.match(r"^\d{4}-\d{2}-\d{2}$", val):
            raise ToolError("invalid_arguments", "dates must be YYYY-MM-DD")
    rows = []
    for txn in _txns(ctx, org):
        iso = txn.date.isoformat()
        if (begin and iso < begin) or (end and iso > end):
            continue
        if query and query not in txn.description.lower():
            continue
        if prefix and not any(p.account.startswith(prefix) for p in txn.postings):
            continue
        postings = [{"account": p.account,
                     "amount": None if p.money is None else str(p.money.amount),
                     "commodity": None if p.money is None else p.money.commodity}
                    for p in txn.postings]
        rows.append({"date": iso, "description": txn.description,
                     "postings": postings})
    return {"organization": org, "count": min(len(rows), limit),
            "transactions": rows[-limit:]}  # most recent `limit`

def _categories(ctx, args):
    org = _org(ctx, args)
    counts: dict[str, int] = {}
    for txn in _txns(ctx, org):
        for p in txn.postings:
            counts[p.account] = counts.get(p.account, 0) + 1
    cats = [{"account": a, "postings": n} for a, n in sorted(counts.items())]
    return {"organization": org, "accounts": cats,
            "categories": cats}  # legacy alias

def _categorize(ctx, args):
    org = _org(ctx, args)
    desc = _str_arg(args, "description", "", 500)
    rules = Rules()
    base = organization_root(org, sandbox_root(ctx.root)) / "rules"
    for name in ("prosperity.rules", "learned.rules"):
        path = base / name
        if path.is_file():
            try:
                parsed = parse_rules(path.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                raise ToolError("rules_parse_error", "rules file unparsable") from None
            rules.rules.extend(parsed.rules)
            rules.default_account = parsed.default_account
    r = Categoriser(rules).categorise(desc)
    return {"account": r.account, "source": r.source, "confidence": r.confidence}

def _forecast(ctx, args):
    org, months = _org(ctx, args), _int_arg(args, "months", 3, 1, 12)
    prefix = _prefix(args, "prefix", "expenses:")
    fc = forecast_monthly(_txns(ctx, org), months=months, prefix=prefix)
    fc = {a: {"amount": str(m.amount), "commodity": m.commodity}
          for a, m in sorted(fc.items())}
    return {"organization": org, "months": months, "forecast": fc}

def _report(ctx, args):
    org = _org(ctx, args)
    month = _str_arg(args, "month", date.today().strftime("%Y-%m"), 7)
    try:
        year, mon = parse_month(month)
    except ValueError:
        raise ToolError("invalid_arguments", "month must be YYYY-MM") from None
    start, end = month_bounds(year, mon)
    rep = build_report(_txns(ctx, org), start, end, month)
    def conv(rows):
        return [{**{k: getattr(r, k) for k in ("section", "account", "commodity")
                    if hasattr(r, k)}, "amount": str(r.amount)} for r in rows]
    totals = [{**t, "amount": str(t["amount"])} for t in rep["totals"]]
    return {"organization": org, "month": month, "rows": conv(rep["rows"]),
            "totals": totals, "balances": conv(rep["balances"])}

def _read_file(ctx, args):
    path = resolve_in_data(_str_arg(args, "path", "", 1000), ctx.root)
    try:
        data = read_sandboxed(path, ctx.root)
    except FileNotFoundError:
        raise ToolError("not_found", "file not found in data directory") from None
    except IsADirectoryError:
        raise ToolError("not_a_file", "path is a directory") from None
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise ToolError("not_text", "file is not UTF-8 text") from None
    rel = str(path.relative_to(sandbox_root(ctx.root)))
    return {"path": rel, "content": text, "bytes": len(data)}

def _write(ctx, args, append: bool):
    if args.get("confirm") is not True:
        raise ToolError("confirmation_required", "write tools require confirm=true")
    content = args.get("content")
    if not isinstance(content, str) or len(content.encode()) > MAX_WRITE_BYTES:
        raise ToolError("invalid_arguments", f"content must be text <= {MAX_WRITE_BYTES} bytes")
    path = resolve_in_data(_str_arg(args, "path", "", 1000), ctx.root)
    if path == sandbox_root(ctx.root) or path.is_dir():
        raise ToolError("not_a_file", "path is a directory")
    if append:
        append_sandboxed(path, content.encode("utf-8"), ctx.root)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        resolve_in_data(str(path), ctx.root)  # parent re-check post-mkdir
        atomic_write(path, content)
    rel = str(path.relative_to(sandbox_root(ctx.root)))
    return {"path": rel, "bytes_written": len(content.encode()),
            "mode": "append" if append else "write"}

def _hledger(ctx, args):
    org = _org(ctx, args)
    return run_hledger(_journal(ctx, org), sandbox_root(ctx.root),
                       args.get("command"), args.get("flags"),
                       args.get("terms"), binary=ctx.hledger_binary,
                       runner=ctx.runner)


_HANDLERS = {"balance": _balance, "transactions": _transactions,
             "accounts": _categories, "categories": _categories,
             "categorize": _categorize,
             "forecast": _forecast, "report": _report, "read_file": _read_file,
             "write_file": lambda c, a: _write(c, a, False),
             "append_file": lambda c, a: _write(c, a, True),
             "hledger_query": _hledger}

def call_tool(ctx: ToolContext, name: str, args: dict | None) -> dict:
    """Dispatch one tool. Raises ToolError (coded) on any refusal."""
    if name not in _HANDLERS:
        raise ToolError("unknown_tool", "unknown tool")
    args = args or {}
    _check_args(name, args)
    try:
        return _HANDLERS[name](ctx, args)
    except (SandboxError, HledgerError) as exc:
        raise ToolError(exc.code, str(exc)) from None
    except OSError:
        raise ToolError("io_error", "file operation failed") from None
