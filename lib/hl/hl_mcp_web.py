"""hl_mcp_web -- MCP tools for controlling the web interface.

Provides AI-callable tools for changing views, adjusting filters,
batch transaction modifications, and presenting custom charts in the
web dashboard.

    hl mcp-web --list-tools
    hl mcp-web --execute web_switch_view --args '{"view":"budget"}'
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from collections import deque

__all__ = [
    "TOOLS",
    "execute",
    "drain_commands",
    "main",
]

logger = logging.getLogger(__name__)

# ── Command Queue ────────────────────────────────────────────────────────
# Tools push UI commands here; the web endpoint drains them after each
# agent turn and ships them to the frontend for execution.

_command_queue: deque[dict] = deque(maxlen=50)


def drain_commands() -> list[dict]:
    """Return and clear all queued UI commands."""
    cmds = list(_command_queue)
    _command_queue.clear()
    return cmds


def _enqueue(action: str, **params: object) -> str:
    """Push a UI command and return a confirmation string."""
    cmd = {"action": action, **params}
    _command_queue.append(cmd)
    return json.dumps(cmd)


# ── Tool Schemas ─────────────────────────────────────────────────────────

TOOLS: list[dict] = [
    {
        "type": "function",
        "function": {
            "name": "web_switch_view",
            "description": (
                "Switch the web interface to a different main view. "
                "Valid views: dashboards, budget, transactions, calendar."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "view": {
                        "type": "string",
                        "enum": [
                            "dashboards",
                            "budget",
                            "transactions",
                            "calendar",
                        ],
                        "description": "The view to switch to",
                    },
                },
                "required": ["view"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "web_set_filter",
            "description": (
                "Set search and filter criteria on the web interface. "
                "Clears any parameter not provided."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "search": {
                        "type": "string",
                        "description": "Search text for the search box",
                    },
                    "category": {
                        "type": "string",
                        "description": (
                            "Category filter (e.g. expenses:food:grocery)"
                        ),
                    },
                    "date_begin": {
                        "type": "string",
                        "description": "Start date filter YYYY-MM-DD",
                    },
                    "date_end": {
                        "type": "string",
                        "description": "End date filter YYYY-MM-DD",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "web_get_state",
            "description": (
                "Get the current state of the web interface including "
                "active view, filters, and selection."
            ),
            "parameters": {
                "type": "object",
                "properties": {},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "web_show_transactions",
            "description": (
                "Switch to the transactions view and apply filters to "
                "show a specific set of transactions."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "search": {
                        "type": "string",
                        "description": "Search text filter",
                    },
                    "category": {
                        "type": "string",
                        "description": "Category filter",
                    },
                    "date_begin": {
                        "type": "string",
                        "description": "Start date YYYY-MM-DD",
                    },
                    "date_end": {
                        "type": "string",
                        "description": "End date YYYY-MM-DD",
                    },
                    "sort": {
                        "type": "string",
                        "enum": ["date", "amount", "description", "category"],
                        "description": "Sort column (default: date)",
                    },
                    "sort_dir": {
                        "type": "string",
                        "enum": ["asc", "desc"],
                        "description": "Sort direction (default: desc)",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "web_show_chart_transactions",
            "description": (
                "Open the chart-transactions sidebar panel with filters "
                "to drill into a specific set of transactions."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "category": {
                        "type": "string",
                        "description": "Category to drill into",
                    },
                    "date_begin": {
                        "type": "string",
                        "description": "Start date YYYY-MM-DD",
                    },
                    "date_end": {
                        "type": "string",
                        "description": "End date YYYY-MM-DD",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "web_add_dashboard_widget",
            "description": (
                "Add a widget to the current dashboard page. "
                "Widget types: monthly-chart, category-bars, balance-chart, "
                "income-expense, budget-table, top-merchants."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "type": {
                        "type": "string",
                        "enum": [
                            "monthly-chart",
                            "category-bars",
                            "balance-chart",
                            "income-expense",
                            "budget-table",
                            "top-merchants",
                        ],
                        "description": "Widget type to add",
                    },
                    "title": {
                        "type": "string",
                        "description": "Custom title for the widget",
                    },
                    "page": {
                        "type": "integer",
                        "description": (
                            "Dashboard page index (default: current page)"
                        ),
                    },
                },
                "required": ["type"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "web_toast",
            "description": "Show a brief toast notification in the web UI.",
            "parameters": {
                "type": "object",
                "properties": {
                    "message": {
                        "type": "string",
                        "description": "Toast message text",
                    },
                    "duration": {
                        "type": "integer",
                        "description": "Duration in milliseconds (default 2000)",
                    },
                },
                "required": ["message"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "web_show_chart",
            "description": (
                "Show a quick chart of transaction data in the web UI. "
                "Generates a temporary chart view from filtered transactions."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "chart_type": {
                        "type": "string",
                        "enum": ["bar", "pie", "line", "scatter", "heatmap"],
                        "description": "Type of chart to display",
                    },
                    "search": {
                        "type": "string",
                        "description": "Search filter",
                    },
                    "category": {
                        "type": "string",
                        "description": "Category filter",
                    },
                    "date_begin": {
                        "type": "string",
                        "description": "Start date YYYY-MM-DD",
                    },
                    "date_end": {
                        "type": "string",
                        "description": "End date YYYY-MM-DD",
                    },
                },
                "required": ["chart_type"],
            },
        },
    },
]


# ── Execution ────────────────────────────────────────────────────────────

_VALID_VIEWS = {"dashboards", "budget", "transactions", "calendar"}
_VALID_CHART_TYPES = {"bar", "pie", "line", "scatter", "heatmap"}
_VALID_WIDGET_TYPES = {
    "monthly-chart",
    "category-bars",
    "balance-chart",
    "income-expense",
    "budget-table",
    "top-merchants",
}


def execute(tool_name: str, arguments: dict, **kwargs: object) -> str:
    """Execute a web UI tool call, queuing commands for the frontend."""
    if tool_name == "web_switch_view":
        view = arguments.get("view", "")
        if view not in _VALID_VIEWS:
            return f"Error: invalid view '{view}'. Valid: {sorted(_VALID_VIEWS)}"
        return _enqueue("switchView", view=view)

    if tool_name == "web_set_filter":
        return _enqueue(
            "setFilter",
            search=arguments.get("search", ""),
            category=arguments.get("category", ""),
            date_begin=arguments.get("date_begin", ""),
            date_end=arguments.get("date_end", ""),
        )

    if tool_name == "web_get_state":
        return _enqueue("getState")

    if tool_name == "web_show_transactions":
        return _enqueue(
            "showTransactions",
            search=arguments.get("search", ""),
            category=arguments.get("category", ""),
            date_begin=arguments.get("date_begin", ""),
            date_end=arguments.get("date_end", ""),
            sort=arguments.get("sort", "date"),
            sort_dir=arguments.get("sort_dir", "desc"),
        )

    if tool_name == "web_show_chart_transactions":
        return _enqueue(
            "showChartTxns",
            category=arguments.get("category", ""),
            date_begin=arguments.get("date_begin", ""),
            date_end=arguments.get("date_end", ""),
        )

    if tool_name == "web_add_dashboard_widget":
        wtype = arguments.get("type", "")
        if wtype not in _VALID_WIDGET_TYPES:
            return (
                f"Error: invalid widget type '{wtype}'. "
                f"Valid: {sorted(_VALID_WIDGET_TYPES)}"
            )
        return _enqueue(
            "addWidget",
            widget_type=wtype,
            title=arguments.get("title", ""),
            page=arguments.get("page"),
        )

    if tool_name == "web_toast":
        msg = arguments.get("message", "")
        dur = arguments.get("duration", 2000)
        return _enqueue("toast", message=msg, duration=dur)

    if tool_name == "web_show_chart":
        chart_type = arguments.get("chart_type", "")
        if chart_type not in _VALID_CHART_TYPES:
            return (
                f"Error: invalid chart type '{chart_type}'. "
                f"Valid: {sorted(_VALID_CHART_TYPES)}"
            )
        return _enqueue(
            "showChart",
            chart_type=chart_type,
            search=arguments.get("search", ""),
            category=arguments.get("category", ""),
            date_begin=arguments.get("date_begin", ""),
            date_end=arguments.get("date_end", ""),
        )

    return f"Error: unknown web tool '{tool_name}'"


# ── CLI ──────────────────────────────────────────────────────────────────


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="hl mcp-web",
        description="MCP tools for controlling the hl web interface.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            examples:
              hl mcp-web --list-tools
              hl mcp-web --execute web_switch_view --args '{"view":"budget"}'
        """),
    )
    p.add_argument(
        "--list-tools",
        action="store_true",
        help="list all tool schemas as JSON",
    )
    p.add_argument("--execute", metavar="TOOL", help="execute a tool by name")
    p.add_argument(
        "--args",
        default="{}",
        help="JSON arguments for --execute (default: {})",
    )
    p.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="enable debug logging",
    )
    return p


try:
    import textwrap  # noqa: F811 (re-import at module level for epilog)
except ImportError:
    pass


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(levelname)s: %(message)s",
    )
    if args.list_tools:
        print(json.dumps(TOOLS, indent=2))
        return 0
    if args.execute:
        try:
            tool_args = json.loads(args.args)
        except json.JSONDecodeError as exc:
            print(f"Error: invalid JSON args: {exc}", file=sys.stderr)
            return 1
        result = execute(args.execute, tool_args)
        print(result)
        return 0
    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
