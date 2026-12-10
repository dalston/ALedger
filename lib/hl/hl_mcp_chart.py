"""hl_mcp_chart -- ASCII chart MCP server: tool definitions + rendering.

Renders horizontal bar charts and budget progress charts in the terminal.
Works both as a standalone CLI and as a library for the AI module.

    hl mcp-chart --list-tools
    hl mcp-chart --execute chart_bar --args '{"title":"Test","data":"[[\"A\",10],[\"B\",20]]"}'
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
import textwrap
from decimal import Decimal

__all__ = [
    "TOOLS",
    "render_bar_chart",
    "render_progress_chart",
    "execute",
    "main",
]

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Tool schemas (OpenAI function-calling format)
# ---------------------------------------------------------------------------

TOOLS: list[dict] = [
    {
        'type': 'function',
        'function': {
            'name': 'chart_bar',
            'description': (
                'Render a horizontal ASCII bar chart in the terminal. '
                'Pass a title and a JSON array of [label, value] pairs. '
                'Returns a text bar chart string.'
            ),
            'parameters': {
                'type': 'object',
                'properties': {
                    'title': {
                        'type': 'string',
                        'description': 'Chart title displayed above the bars',
                    },
                    'data': {
                        'type': 'string',
                        'description': (
                            'JSON array of [label, value] pairs, e.g. '
                            '[["Groceries", 450.50], ["Dining", 120.00]]'
                        ),
                    },
                    'sort': {
                        'type': 'boolean',
                        'description': 'Sort bars by value descending (default true)',
                    },
                    'max_width': {
                        'type': 'integer',
                        'description': 'Maximum chart width in characters (default 60)',
                    },
                    'symbol': {
                        'type': 'string',
                        'description': 'Bar character (default "\u2588")',
                    },
                },
                'required': ['title', 'data'],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'chart_progress',
            'description': (
                'Render a budget progress chart showing actual vs budget '
                'amounts. Pass JSON array of [category, actual, budget] triples.'
            ),
            'parameters': {
                'type': 'object',
                'properties': {
                    'title': {
                        'type': 'string',
                        'description': 'Chart title',
                    },
                    'data': {
                        'type': 'string',
                        'description': (
                            'JSON array of [category, actual, budget] triples, e.g. '
                            '[["Groceries", 320, 400], ["Dining", 150, 100]]'
                        ),
                    },
                    'max_width': {
                        'type': 'integer',
                        'description': 'Maximum chart width in characters (default 60)',
                    },
                },
                'required': ['title', 'data'],
            },
        },
    },
]

# ---------------------------------------------------------------------------
# Renderers
# ---------------------------------------------------------------------------


def render_bar_chart(title: str, data: list, sort: bool = True,
                     max_width: int = 60, symbol: str = '\u2588') -> str:
    """Render a horizontal ASCII bar chart."""
    if not data:
        return '(no data to chart)'
    if sort:
        data = sorted(data, key=lambda x: x[1], reverse=True)
    max_val = max(abs(v) for _, v in data) if data else 1
    if max_val == 0:
        max_val = 1
    max_label = max(len(str(label)) for label, _ in data)
    bar_area = max_width - max_label - 15
    if bar_area < 10:
        bar_area = 10

    lines = []
    title_bar = '#' * (max_label + bar_area + 15)
    lines.append(title_bar)
    lines.append(f' {title}')
    lines.append(title_bar)
    for label, value in data:
        bar_len = int(abs(value) / max_val * bar_area) if max_val else 0
        bar = symbol * bar_len
        lines.append(f'{str(label):>{max_label}} | {bar} ${value:,.2f}')
    return '\n'.join(lines)


def render_progress_chart(title: str, data: list,
                          max_width: int = 60) -> str:
    """Render a budget progress chart with filled/over bars."""
    if not data:
        return '(no data to chart)'
    max_budget = max(abs(b) for _, _, b in data) if data else 1
    if max_budget == 0:
        max_budget = 1
    max_label = max(len(str(cat)) for cat, _, _ in data)
    bar_area = max_width - max_label - 20
    if bar_area < 10:
        bar_area = 10

    lines = []
    lines.append('#' * (max_label + bar_area + 20))
    lines.append(f' {title}')
    lines.append('#' * (max_label + bar_area + 20))
    for cat, actual, budget in data:
        pct = (actual / budget * 100) if budget else 0
        filled = int(min(actual, budget) / max_budget * bar_area)
        over = int(max(0, actual - budget) / max_budget * bar_area)
        bar = '\u2588' * filled + '\u2591' * over
        remaining = bar_area - filled - over
        if remaining > 0:
            bar += '\u2500' * remaining
        marker = '!' if pct > 100 else ' '
        lines.append(
            f'{str(cat):>{max_label}} |{bar}| '
            f'${actual:,.0f}/${budget:,.0f} ({pct:.0f}%){marker}')
    return '\n'.join(lines)


# ---------------------------------------------------------------------------
# Execution
# ---------------------------------------------------------------------------


def execute(tool_name: str, arguments: dict, **kwargs) -> str:
    """Execute a chart tool call and return the text output."""
    if tool_name == 'chart_bar':
        title = arguments.get('title', 'Chart')
        raw = arguments.get('data', '[]')
        if isinstance(raw, list):
            data = raw
        else:
            try:
                data = json.loads(raw)
            except (json.JSONDecodeError, TypeError):
                return f'Error: invalid JSON data: {raw}'
        if not isinstance(data, list):
            return 'Error: data must be a JSON array of [label, value] pairs'
        parsed = []
        for item in data:
            if isinstance(item, (list, tuple)) and len(item) >= 2:
                parsed.append((str(item[0]), Decimal(str(item[1]))))
            else:
                return f'Error: each item must be [label, value], got {item}'
        sort = arguments.get('sort', True)
        max_width = arguments.get('max_width', 60)
        symbol = arguments.get('symbol', '\u2588')
        return render_bar_chart(title, parsed, sort=sort,
                                max_width=max_width, symbol=symbol)

    elif tool_name == 'chart_progress':
        title = arguments.get('title', 'Budget Progress')
        raw = arguments.get('data', '[]')
        if isinstance(raw, list):
            data = raw
        else:
            try:
                data = json.loads(raw)
            except (json.JSONDecodeError, TypeError):
                return f'Error: invalid JSON data: {raw}'
        parsed = []
        for item in data:
            if isinstance(item, (list, tuple)) and len(item) >= 3:
                parsed.append((str(item[0]), Decimal(str(item[1])), Decimal(str(item[2]))))
            else:
                return (f'Error: each item must be [category, actual, budget]'
                        f', got {item}')
        max_width = arguments.get('max_width', 60)
        return render_progress_chart(title, parsed, max_width=max_width)

    return f'Unknown chart tool: {tool_name}'


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='hl mcp-chart',
        description='ASCII chart MCP server: tool definitions and rendering.',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            examples:
              %(prog)s --list-tools
              %(prog)s --execute chart_bar --args '{"title":"Spending","data":"[[\\\"Food\\\",300]]"}'
        """),
    )
    parser.add_argument('--list-tools', action='store_true',
                        help='list available tool schemas as JSON')
    parser.add_argument('--execute', metavar='TOOL',
                        help='execute a tool by name')
    parser.add_argument('--args', default='{}',
                        help='JSON arguments for the tool (default: {})')
    parser.add_argument('--verbose', '-v', action='store_true',
                        help='enable debug logging')
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.verbose:
        logging.basicConfig(level=logging.DEBUG)

    if args.list_tools:
        print(json.dumps(TOOLS, indent=2))
        return 0

    if args.execute:
        try:
            arguments = json.loads(args.args)
        except json.JSONDecodeError as e:
            print(f'Error: invalid JSON args: {e}', file=sys.stderr)
            return 1
        result = execute(args.execute, arguments)
        print(result)
        return 0

    parser.print_help()
    return 0


if __name__ == '__main__':
    sys.exit(main())
