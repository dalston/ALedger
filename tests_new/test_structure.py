"""test_structure — vibe-coding structure rules, enforced.

Standing rule (David, Dec 16 2026): all interfaces share the same
back-end libraries; thin adapters; libraries sized for optimum
vibe coding (~120-250 lines, hard cap 300); no duplicated domain
logic; no interface-to-interface imports. See
docs/codebase-structure.md + docs/vibe-coding.md.
"""
from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "lib" / "aledger"
MAX_LINES = 300

# Composition-root exceptions: the CLI launcher may start the web
# server / TUI screens; workflow runs allowlisted CLI commands.
# Nothing else may import across interfaces.
ALLOWED_CROSS = {
    ("cli.py", "aledger.web"),
    ("cli_dispatch.py", "aledger.tui"),
    ("ops/workflow.py", "aledger.cli"),
}
INTERFACES = {"web", "tui"}
DOMAIN = {"services", "core", "journal", "rules", "categorize",
          "budget", "forecast", "reports", "entry", "org", "auth",
          "csv_import", "pipeline", "ai", "currency", "plugins"}


def _modules():
    return sorted(ROOT.rglob("*.py"))


def _imports(path: Path) -> list[str]:
    tree = ast.parse(path.read_text())
    rel = path.relative_to(ROOT)
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module:
                out.append(node.module)
            elif node.level > 0:
                base = list(rel.parts[:-1])
                up = node.level - 1
                base = base[:len(base) - up] if up else base
                mod = "aledger" + ("." + ".".join(base) if base else "")
                if node.module:
                    mod += "." + node.module
                out.append(mod)
        elif isinstance(node, ast.Import):
            out.extend(a.name for a in node.names)
    return [m for m in out if m == "aledger"
            or m.startswith("aledger.")]


def _pkg(path: Path) -> str:
    parts = path.relative_to(ROOT).parts
    return parts[0] if len(parts) > 1 else "(top)"


def test_module_size_cap():
    over = {str(p.relative_to(ROOT)): len(p.read_text().splitlines())
            for p in _modules()
            if len(p.read_text().splitlines()) > MAX_LINES}
    assert over == {}


def test_no_cross_interface_imports():
    violations = []
    for path in _modules():
        rel = str(path.relative_to(ROOT))
        src = _pkg(path)
        for mod in _imports(path):
            parts = mod.split(".")
            dst = parts[1] if len(parts) > 1 else "(top)"
            if dst == src:
                continue
            bad = (
                (src in INTERFACES and dst in INTERFACES)
                or (src in DOMAIN and dst in INTERFACES)
                or (src == "services" and dst in INTERFACES)
                or (dst in INTERFACES and src not in INTERFACES
                    and rel not in ("cli.py", "cli_dispatch.py"))
                or mod.endswith("_cmd") and src == "web")
            if bad and (rel, mod) not in ALLOWED_CROSS and not any(
                    rel == a and mod.startswith(b + ".")
                    for a, b in ALLOWED_CROSS):
                violations.append(f"{rel} -> {mod}")
    assert violations == []


def test_single_definition_per_concern():
    """Canonical homes; adapters import, never re-define."""
    canonical = {
        "is_uncategorized_account": "services/filtering.py",
        "txn_is_uncategorized": "services/filtering.py",
        "balances": "services/accounts.py",
        "validate_account": "services/journal_store.py",
        "load_journal": "services/journal_store.py",
        "apply_classification": "services/classify.py",
        "plan_changes": "services/recategorize.py",
        "parse_month": "core/dates.py",
        "bold": "cli_helpers.py",
        "esc": "web/html.py",
        "format_balances": "core/money.py",
    }
    found: dict[str, list[str]] = {k: [] for k in canonical}
    for path in _modules():
        tree = ast.parse(path.read_text())
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) \
                    and node.name in found:
                found[node.name].append(
                    str(path.relative_to(ROOT)))
    for name, home in canonical.items():
        # pipeline/ops.load_journal is a different concern (path in,
        # txns out) — named in docs; exclude it explicitly.
        locs = [loc for loc in found[name]
                if not (name == "load_journal"
                        and loc == "pipeline/ops.py")]
        assert locs == [home], f"{name}: {locs} != [{home}]"


def test_services_do_not_import_interfaces():
    for path in (ROOT / "services").glob("*.py"):
        for mod in _imports(path):
            assert not mod.startswith(("aledger.web", "aledger.tui")), \
                f"{path.name} -> {mod}"
            assert not mod.endswith("_cmd"), f"{path.name} -> {mod}"
