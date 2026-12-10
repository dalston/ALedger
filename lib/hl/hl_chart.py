"""hl_chart -- generate charts from CSV data.

Reads CSV data from stdin and generates bar, line, pie, scatter,
and area charts using matplotlib, or Mermaid diagram text output.
"""
from __future__ import annotations

import argparse
import csv
import logging
import sys
import textwrap
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Optional

from hl.hl_csv import setup_logging, write_atomic

__all__ = [
    "parse_date",
    "read_csv_from_stdin",
    "get_column_values",
    "get_numeric_column_data",
    "get_date_column_data",
    "generate_bar_chart",
    "generate_line_chart",
    "generate_pie_chart",
    "generate_scatter_chart",
    "generate_area_chart",
    "generate_mermaid_chart",
    "main",
]

logger = logging.getLogger(__name__)

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    plt.rcParams["font.family"] = "sans-serif"
    plt.rcParams["font.size"] = 10
    _HAS_MATPLOTLIB = True
except ImportError:  # pragma: no cover
    _HAS_MATPLOTLIB = False


def _require_matplotlib() -> None:
    if not _HAS_MATPLOTLIB:
        print(
            "Error: matplotlib and numpy are required for chart generation.\n"
            "Install them with:  pip install matplotlib numpy",
            file=sys.stderr,
        )
        raise SystemExit(1)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def parse_date(date_str: str) -> Optional[datetime]:
    if not date_str:
        return None
    date_formats = [
        "%Y-%m-%d",
        "%m/%d/%Y",
        "%d/%m/%Y",
        "%Y/%m/%d",
        "%m-%d-%Y",
        "%d-%m-%Y",
        "%Y-%m-%d %H:%M:%S",
    ]
    for fmt in date_formats:
        try:
            return datetime.strptime(date_str, fmt)
        except ValueError:
            continue
    return None


def read_csv_from_stdin() -> list[dict[str, str]]:
    try:
        reader = csv.DictReader(sys.stdin)
        return list(reader)
    except (OSError, csv.Error) as e:
        logger.error("Error reading CSV from stdin: %s", e)
        print(f"Error reading CSV from stdin: {e}", file=sys.stderr)
        raise SystemExit(1)


def get_column_values(data: list[dict], column_name: str) -> list[str]:
    return [row[column_name] for row in data if column_name in row]


def get_numeric_column_data(data: list[dict], column_name: str) -> list[Decimal]:
    values: list[Decimal] = []
    for row in data:
        if column_name in row and row[column_name]:
            try:
                value = row[column_name].replace(",", "").replace("$", "").strip()
                if value:
                    values.append(Decimal(value))
            except (ValueError, ArithmeticError, InvalidOperation):
                continue
    return values


def get_date_column_data(data: list[dict], column_name: str) -> list[datetime]:
    dates: list[datetime] = []
    for row in data:
        if column_name in row and row[column_name]:
            date_val = parse_date(row[column_name])
            if date_val:
                dates.append(date_val)
    return dates


# ---------------------------------------------------------------------------
# Chart generators
# ---------------------------------------------------------------------------

def generate_bar_chart(
    data: list[dict],
    x_column: str,
    y_column: str,
    output_file: str,
    title: Optional[str],
    xlabel: Optional[str],
    ylabel: Optional[str],
) -> None:
    _require_matplotlib()
    x_vals = get_column_values(data, x_column)
    y_vals = get_numeric_column_data(data, y_column)

    if not x_vals or not y_vals:
        print("Error: No data available for chart generation", file=sys.stderr)
        raise SystemExit(1)

    x_vals = x_vals[:50]
    y_vals = y_vals[:50]
    y_floats = [float(v) for v in y_vals]

    plt.figure(figsize=(10, 6))
    bars = plt.bar(range(len(y_floats)), y_floats)

    plt.xticks(range(len(x_vals)), x_vals, rotation=45, ha="right")
    plt.title(title or f"Bar Chart: {y_column} vs {x_column}")
    plt.xlabel(xlabel or x_column)
    plt.ylabel(ylabel or y_column)

    for bar, val in zip(bars, y_floats):
        plt.text(
            bar.get_x() + bar.get_width() / 2,
            bar.get_height() + max(y_floats) * 0.01,
            f"{val:.2f}",
            ha="center",
            va="bottom",
        )

    plt.tight_layout()
    plt.savefig(output_file, dpi=300, bbox_inches="tight")
    plt.close()


def generate_line_chart(
    data: list[dict],
    x_column: str,
    y_column: str,
    output_file: str,
    title: Optional[str],
    xlabel: Optional[str],
    ylabel: Optional[str],
) -> None:
    _require_matplotlib()
    x_vals = get_date_column_data(data, x_column)
    y_vals = get_numeric_column_data(data, y_column)

    if not x_vals or not y_vals:
        print("Error: No data available for chart generation", file=sys.stderr)
        raise SystemExit(1)

    min_len = min(len(x_vals), len(y_vals))
    x_vals = x_vals[:min_len]
    y_vals = y_vals[:min_len]

    y_floats = [float(v) for v in y_vals]

    plt.figure(figsize=(10, 6))
    plt.plot(range(len(y_floats)), y_floats, marker="o", linestyle="-", linewidth=2, markersize=4)

    plt.xticks(
        range(len(x_vals)),
        [x.strftime("%Y-%m-%d") for x in x_vals],
        rotation=45,
        ha="right",
    )
    plt.title(title or f"Line Chart: {y_column} vs {x_column}")
    plt.xlabel(xlabel or x_column)
    plt.ylabel(ylabel or y_column)

    plt.tight_layout()
    plt.savefig(output_file, dpi=300, bbox_inches="tight")
    plt.close()


def generate_pie_chart(
    data: list[dict],
    category_column: str,
    value_column: str,
    output_file: str,
    title: Optional[str],
) -> None:
    _require_matplotlib()
    categories = get_column_values(data, category_column)
    values = get_numeric_column_data(data, value_column)

    if not categories or not values:
        print("Error: No data available for chart generation", file=sys.stderr)
        raise SystemExit(1)

    categories = categories[:20]
    values = values[:20]

    val_floats = [float(v) for v in values]

    plt.figure(figsize=(8, 8))
    wedges, texts, autotexts = plt.pie(
        val_floats, labels=categories, autopct="%1.1f%%", startangle=90,
    )

    plt.title(title or f"Pie Chart: {value_column} by {category_column}")

    for autotext in autotexts:
        autotext.set_color("white")
        autotext.set_fontweight("bold")

    plt.axis("equal")
    plt.tight_layout()
    plt.savefig(output_file, dpi=300, bbox_inches="tight")
    plt.close()


def generate_scatter_chart(
    data: list[dict],
    x_column: str,
    y_column: str,
    output_file: str,
    title: Optional[str],
    xlabel: Optional[str],
    ylabel: Optional[str],
) -> None:
    _require_matplotlib()
    x_vals = get_numeric_column_data(data, x_column)
    y_vals = get_numeric_column_data(data, y_column)

    if not x_vals or not y_vals:
        print("Error: No data available for chart generation", file=sys.stderr)
        raise SystemExit(1)

    min_len = min(len(x_vals), len(y_vals))
    x_vals = x_vals[:min_len]
    y_vals = y_vals[:min_len]

    x_floats = [float(v) for v in x_vals]
    y_floats = [float(v) for v in y_vals]

    plt.figure(figsize=(10, 6))
    plt.scatter(x_floats, y_floats, alpha=0.7, s=60)

    plt.title(title or f"Scatter Plot: {y_column} vs {x_column}")
    plt.xlabel(xlabel or x_column)
    plt.ylabel(ylabel or y_column)

    if len(x_floats) > 1:
        z = np.polyfit(x_floats, y_floats, 1)
        p = np.poly1d(z)
        plt.plot(x_floats, p(x_floats), "r--", alpha=0.8)

    plt.tight_layout()
    plt.savefig(output_file, dpi=300, bbox_inches="tight")
    plt.close()


def generate_area_chart(
    data: list[dict],
    x_column: str,
    y_column: str,
    output_file: str,
    title: Optional[str],
    xlabel: Optional[str],
    ylabel: Optional[str],
) -> None:
    _require_matplotlib()
    x_vals = get_date_column_data(data, x_column)
    y_vals = get_numeric_column_data(data, y_column)

    if not x_vals or not y_vals:
        print("Error: No data available for chart generation", file=sys.stderr)
        raise SystemExit(1)

    min_len = min(len(x_vals), len(y_vals))
    x_vals = x_vals[:min_len]
    y_vals = y_vals[:min_len]

    y_floats = [float(v) for v in y_vals]

    plt.figure(figsize=(10, 6))
    plt.fill_between(range(len(y_floats)), y_floats, alpha=0.3)
    plt.plot(range(len(y_floats)), y_floats, linewidth=2)

    plt.xticks(
        range(len(x_vals)),
        [x.strftime("%Y-%m-%d") for x in x_vals],
        rotation=45,
        ha="right",
    )
    plt.title(title or f"Area Chart: {y_column} vs {x_column}")
    plt.xlabel(xlabel or x_column)
    plt.ylabel(ylabel or y_column)

    plt.tight_layout()
    plt.savefig(output_file, dpi=300, bbox_inches="tight")
    plt.close()


def generate_mermaid_chart(
    data: list[dict],
    chart_type: str,
    x_column: str,
    y_column: str,
    output_file: str,
) -> None:
    if chart_type == "bar":
        mermaid_content = "graph TD\n"
        x_vals = get_column_values(data, x_column)
        y_vals = get_numeric_column_data(data, y_column)

        for i, (x_val, y_val) in enumerate(zip(x_vals[:20], y_vals[:20])):
            mermaid_content += f'    A{i}["{x_val}: {y_val}"]\n'
        mermaid_content += "\n"

        for i in range(len(x_vals[:20]) - 1):
            mermaid_content += f"    A{i} --> A{i+1}\n"

        write_atomic(output_file, lambda fh: fh.write(mermaid_content))

    elif chart_type == "pie":
        mermaid_content = "pie\n"
        categories = get_column_values(data, x_column)
        values = get_numeric_column_data(data, y_column)

        for category, value in zip(categories[:20], values[:20]):
            mermaid_content += f'    "{category} ({value})" : {value}\n'

        write_atomic(output_file, lambda fh: fh.write(mermaid_content))

    else:
        print(
            f"Warning: Mermaid support for chart type '{chart_type}' not fully implemented",
            file=sys.stderr,
        )
        mermaid_content = "graph LR\n"
        mermaid_content += "    start([Start])\n"
        mermaid_content += "    end([End])\n"
        mermaid_content += "    start --> end\n"

        write_atomic(output_file, lambda fh: fh.write(mermaid_content))


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="hl chart",
        description="Generate charts from CSV data piped from stdin.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            examples:
              hledger bal -M -O csv | hl chart --type bar --x-column period --y-column total --output bar.png
              hl chart --type pie --x-column account --y-column total --output pie.svg --format svg
              hl chart --type line --x-column date --y-column amount --output trend.png --title "Spending Trend"
              hl chart --type bar --x-column account --y-column total --output chart.md --format mermaid
        """),
    )
    p.add_argument(
        "--type",
        choices=["bar", "line", "pie", "scatter", "area"],
        required=True,
        help="Type of chart to generate",
    )
    p.add_argument("--x-column", required=True, help="Column name for x-axis data")
    p.add_argument("--y-column", required=True, help="Column name for y-axis data")
    p.add_argument("--output", required=True, help="Output file path")
    p.add_argument("--title", help="Chart title")
    p.add_argument("--xlabel", help="X-axis label")
    p.add_argument("--ylabel", help="Y-axis label")
    p.add_argument(
        "--format",
        choices=["png", "svg", "pdf", "mermaid"],
        default="png",
        help="Output format (default: png)",
    )
    p.add_argument(
        "--no-stdin",
        action="store_true",
        help="Skip reading from stdin (reserved for future use)",
    )
    p.add_argument("-v", "--verbose", action="store_true", help="Enable verbose logging")
    return p


def main(argv: list[str] | None = None) -> int:
    try:
        parser = _build_parser()
        args = parser.parse_args(argv)
        setup_logging(__name__, verbose=args.verbose)

        if args.no_stdin:
            print("No stdin data - this feature isn't fully implemented yet", file=sys.stderr)
            return 1

        data = read_csv_from_stdin()
        if not data:
            print("No data provided", file=sys.stderr)
            return 1

        try:
            if args.format == "mermaid":
                generate_mermaid_chart(data, args.type, args.x_column, args.y_column, args.output)
            else:
                chart_args = (data, args.x_column, args.y_column, args.output)
                if args.type == "bar":
                    generate_bar_chart(*chart_args, args.title, args.xlabel, args.ylabel)
                elif args.type == "line":
                    generate_line_chart(*chart_args, args.title, args.xlabel, args.ylabel)
                elif args.type == "pie":
                    generate_pie_chart(data, args.x_column, args.y_column, args.output, args.title)
                elif args.type == "scatter":
                    generate_scatter_chart(*chart_args, args.title, args.xlabel, args.ylabel)
                elif args.type == "area":
                    generate_area_chart(*chart_args, args.title, args.xlabel, args.ylabel)

            print(f"Chart saved to {args.output}")
            return 0

        except (OSError, ValueError, KeyError) as e:
            logger.error("Error generating chart: %s", e)
            print(f"Error generating chart: {e}", file=sys.stderr)
            return 1
    except KeyboardInterrupt:
        print("\nAborted.", file=sys.stderr)
        return 130
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    sys.exit(main())
