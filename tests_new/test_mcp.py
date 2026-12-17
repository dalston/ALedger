"""mcp — sandboxed MCP server: tools, protocol, attack cases.

Security invariants under test: file confinement to $ALEDGER_DATA
(../, absolute outside, symlink escape, hidden/secret files),
hledger allowlist (no flag injection, terms never split, argv only),
write confirm gate, no shell anywhere in the package, no financial
data in stderr logs, missing hledger = coded error not crash.
"""
from __future__ import annotations

import io
import json
import subprocess
from pathlib import Path

import pytest

from aledger.mcp import TOOLS, ToolContext, call_tool
from aledger.mcp.hledger import HledgerError, validate_hledger_args
from aledger.mcp.sandbox import SandboxError, resolve_in_data
from aledger.mcp.server import handle_message, main, serve
from aledger.mcp.tools import ToolError

JOURNAL = """2026-01-01 Opening
    assets:bank:checking  $1000.00
    equity:opening-balances  $-1000.00

2026-01-05 Salary
    assets:bank:checking  $3000.00
    income:salary  $-3000.00

2026-01-06 WALMART SUPERCENTER
    assets:bank:checking  $-200.00
    expenses:food:grocery  $200.00
"""


@pytest.fixture()
def ctx(tmp_path):
    jdir = tmp_path / "organizations" / "demo" / "journal"
    jdir.mkdir(parents=True)
    (jdir / "main.journal").write_text(JOURNAL)
    (tmp_path / "notes.txt").write_text("hello\n")
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / ".web-token").write_text("sekrit-token")
    return ToolContext(root=tmp_path, default_organization="demo",
                       hledger_binary="")


def code_of(fn):
    with pytest.raises(ToolError) as exc:
        fn()
    return exc.value.code


# --- happy-path tools -------------------------------------------------

def test_registry_lists_all_tools():
    names = {t["name"] for t in TOOLS}
    assert names == {"balance", "transactions", "accounts",
                     "categories",
                     "categorize", "forecast", "report", "read_file",
                     "write_file", "append_file", "hledger_query"}
    for t in TOOLS:
        assert t["inputSchema"]["additionalProperties"] is False


def test_balance_transactions_accounts(ctx):
    bal = call_tool(ctx, "balance", {})
    assert bal["balances"]["assets:bank:checking"] == {"USD": "3800.00"}
    txns = call_tool(ctx, "transactions", {"limit": 2})
    assert txns["count"] == 2
    assert txns["transactions"][-1]["description"] == "WALMART SUPERCENTER"
    cats = {c["account"] for c in call_tool(ctx, "accounts", {})["accounts"]}
    # Legacy tool/field still work.
    assert call_tool(ctx, "categories", {})["categories"]
    assert "expenses:food:grocery" in cats


def test_categorize_forecast_report(ctx):
    cat = call_tool(ctx, "categorize", {"description": "WALMART #123"})
    assert cat["account"] == "expenses:food:grocery"
    fc = call_tool(ctx, "forecast", {"months": 3})
    assert isinstance(fc["forecast"], dict)
    rep = call_tool(ctx, "report", {"month": "2026-01"})
    assert rep["totals"] and rep["balances"]


def test_read_write_append_roundtrip(ctx, tmp_path):
    assert call_tool(ctx, "read_file", {"path": "notes.txt"})["content"] \
        == "hello\n"
    out = call_tool(ctx, "write_file", {"path": "sub/new.txt",
                                        "content": "abc", "confirm": True})
    assert out["bytes_written"] == 3
    assert (tmp_path / "sub" / "new.txt").read_text() == "abc"
    assert oct((tmp_path / "sub" / "new.txt").stat().st_mode)[-3:] == "600"
    call_tool(ctx, "append_file", {"path": "sub/new.txt", "content": "d",
                                   "confirm": True})
    assert call_tool(ctx, "read_file",
                     {"path": "sub/new.txt"})["content"] == "abcd"


def test_unknown_tool_and_args_rejected(ctx):
    assert code_of(lambda: call_tool(ctx, "rm_rf", {})) == "unknown_tool"
    assert code_of(lambda: call_tool(ctx, "balance", {"evil": 1})) \
        == "invalid_arguments"
    assert code_of(lambda: call_tool(ctx, "balance",
                                     {"organization": "../etc"})) \
        == "invalid_organization"


# --- ATTACK: path confinement -----------------------------------------

@pytest.mark.parametrize("path", [
    "../outside.txt", "../../etc/passwd", "a/../../outside.txt",
    "/etc/passwd", "/etc/shadow", "~/secret", "~/.ssh/id_rsa",
    "organizations/demo/../../../etc/passwd",
])
def test_traversal_rejected(ctx, path):
    assert code_of(lambda: call_tool(ctx, "read_file", {"path": path})) \
        in ("path_outside_sandbox", "invalid_path")


@pytest.mark.parametrize("path", ["../x.txt", "/tmp/x.txt", "/etc/cron.d/x"])
def test_write_traversal_rejected(ctx, path):
    assert code_of(lambda: call_tool(
        ctx, "write_file",
        {"path": path, "content": "x", "confirm": True})) \
        == "path_outside_sandbox"


def test_symlink_escape_rejected(ctx, tmp_path):
    outside = tmp_path.parent / "outside-secret.txt"
    outside.write_text("outside")
    (tmp_path / "link.txt").symlink_to(outside)
    (tmp_path / "linkdir").symlink_to(tmp_path.parent)
    for path in ("link.txt", "linkdir/outside-secret.txt"):
        assert code_of(lambda p=path: call_tool(
            ctx, "read_file", {"path": p})) == "path_outside_sandbox"
    assert code_of(lambda: call_tool(
        ctx, "append_file",
        {"path": "link.txt", "content": "x", "confirm": True})) \
        == "path_outside_sandbox"
    assert outside.read_text() == "outside"  # untouched


def test_hidden_and_secret_files_denied(ctx):
    for path in ("config/.web-token", ".env", "key.pem", "my-secret.txt"):
        assert code_of(lambda p=path: call_tool(
            ctx, "read_file", {"path": p})) == "path_denied"


def test_absolute_path_inside_sandbox_allowed(ctx, tmp_path):
    out = call_tool(ctx, "read_file", {"path": str(tmp_path / "notes.txt")})
    assert out["content"] == "hello\n"
    with pytest.raises(SandboxError):
        resolve_in_data("/etc/passwd", tmp_path)


# --- ATTACK: write confirmation gate ----------------------------------

@pytest.mark.parametrize("confirm", [None, False, "true", 1, "yes"])
def test_write_requires_exact_confirm_true(ctx, tmp_path, confirm):
    args = {"path": "nope.txt", "content": "x"}
    if confirm is not None:
        args["confirm"] = confirm
    assert code_of(lambda: call_tool(ctx, "write_file", args)) \
        == "confirmation_required"
    assert code_of(lambda: call_tool(ctx, "append_file", args)) \
        == "confirmation_required"
    assert not (tmp_path / "nope.txt").exists()


# --- ATTACK: hledger flag injection -----------------------------------

@pytest.mark.parametrize("command,flags,terms", [
    ("bal", {"-f": "/etc/passwd"}, []),
    ("bal", {"--file": "/etc/passwd"}, []),
    ("bal", {"-o": "/tmp/pwned"}, []),
    ("bal", {"--output": "/tmp/pwned"}, []),
    ("bal", {"--rules-file": "/etc/passwd"}, []),
    ("bal", ["-f", "/etc/passwd"], []),
    ("bal", ["--file=/etc/passwd"], []),
    ("bal", {"--unknown": "x"}, []),
    ("bal", {"--begin": "2026-01-01; rm -rf /"}, []),
    ("bal", {"--begin": "-f"}, []),
    ("bal", {"--depth": "999"}, []),
    ("bal", {"--period": "monthly -o /tmp/x"}, []),
    ("bal", {}, ["-f", "/etc/passwd"]),
    ("bal", {}, ["expenses;rm -rf /"]),
    ("bal", {}, ["$(whoami)"]),
    ("bal", {}, ["a b"]),               # whitespace: never split
    ("bal", {}, "expenses -o /tmp/x"),  # string term stays one term
    ("shell", {}, []),
    ("bal; rm -rf /", {}, []),
    ("import", {}, []),
    ("", {}, []),
])
def test_hledger_injection_rejected(command, flags, terms):
    with pytest.raises(HledgerError) as exc:
        validate_hledger_args(command, flags, terms)
    assert exc.value.code == "hledger_not_allowed"


def test_hledger_allowlist_happy():
    argv = validate_hledger_args(
        "bal", {"--begin": "2026-01-01", "--end": "2026-02",
                "-p": "monthly", "--depth": 2}, ["expenses:food"])
    assert argv == ["bal", "--begin", "2026-01-01", "--end", "2026-02",
                    "--period", "monthly", "--depth", "2", "expenses:food"]
    assert validate_hledger_args("check", None, None) == ["check"]


def test_hledger_absent_binary_coded_error(ctx):
    assert code_of(lambda: call_tool(ctx, "hledger_query",
                                     {"command": "bal"})) \
        == "hledger_not_found"


def test_hledger_argv_no_shell(ctx):
    seen = {}

    def fake_runner(argv, **kw):
        seen["argv"], seen["kw"] = argv, kw
        return subprocess.CompletedProcess(argv, 0, stdout="ok", stderr="")

    ctx.hledger_binary, ctx.runner = "/usr/bin/hledger", fake_runner
    out = call_tool(ctx, "hledger_query",
                    {"command": "bal", "terms": ["expenses:food"]})
    assert out["stdout"] == "ok" and out["exit_code"] == 0
    assert seen["kw"]["shell"] is False
    assert seen["argv"][1] == "-f"
    assert seen["argv"][2].endswith("organizations/demo/journal/main.journal")
    assert seen["argv"][3:] == ["bal", "expenses:food"]


def test_no_shell_in_package():
    pkg = Path(__file__).resolve().parent.parent / "lib" / "aledger" / "mcp"
    for src in pkg.glob("*.py"):
        text = src.read_text()
        assert "shell=True" not in text, src
        assert "os.system" not in text, src
        assert "shlex" not in text, src
        assert "lib.hl" not in text and "from hl" not in text, src
        assert len(text.splitlines()) <= 300, src


# --- protocol ----------------------------------------------------------

def _rpc(ctx, msg):
    log = io.StringIO()
    return handle_message(ctx, msg, log), log.getvalue()


def test_protocol_initialize_list_call(ctx):
    resp, _ = _rpc(ctx, {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                         "params": {"protocolVersion": "2024-11-05"}})
    assert resp["result"]["serverInfo"]["name"] == "aledger-mcp"
    resp, _ = _rpc(ctx, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    assert len(resp["result"]["tools"]) == len(TOOLS)
    resp, log = _rpc(ctx, {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                           "params": {"name": "balance", "arguments": {}}})
    assert resp["result"]["isError"] is False
    assert "3800" in resp["result"]["content"][0]["text"]
    assert "3800" not in log and "checking" not in log  # no data in logs


def test_protocol_errors_and_notifications(ctx):
    resp, _ = _rpc(ctx, {"jsonrpc": "2.0", "id": 1, "method": "nope"})
    assert resp["error"]["code"] == -32601
    resp, _ = _rpc(ctx, {"jsonrpc": "2.0", "method": "notifications/initialized"})
    assert resp is None
    resp, log = _rpc(ctx, {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                           "params": {"name": "read_file",
                                      "arguments": {"path": "/etc/passwd"}}})
    assert resp["result"]["isError"] is True
    payload = json.loads(resp["result"]["content"][0]["text"])
    assert payload["error"]["code"] == "path_outside_sandbox"
    assert "passwd" not in log


def test_serve_stdio_roundtrip(ctx, tmp_path):
    lines = "\n".join(json.dumps(m) for m in [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
         "params": {"name": "categories", "arguments": {}}},
    ]) + "\nnot json\n"
    out, log = io.StringIO(), io.StringIO()
    assert serve(ctx, io.StringIO(lines), out, log) == 0
    replies = [json.loads(l) for l in out.getvalue().splitlines()]
    assert [r["id"] for r in replies] == [1, 2, None]  # parse error last
    assert replies[-1]["error"]["code"] == -32700


def test_main_entrypoint(tmp_path, monkeypatch):
    monkeypatch.setenv("ALEDGER_DATA", str(tmp_path))
    jdir = tmp_path / "organizations" / "demo" / "journal"
    jdir.mkdir(parents=True)
    (jdir / "main.journal").write_text(JOURNAL)
    stdin = io.StringIO(json.dumps(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
         "params": {"name": "balance", "arguments": {}}}) + "\n")
    out, err = io.StringIO(), io.StringIO()
    assert main(["mcp-server", "--organization", "demo"],
                stdin=stdin, stdout=out, stderr=err) == 0
    assert json.loads(out.getvalue())["result"]["isError"] is False
    assert "3800" not in err.getvalue()
