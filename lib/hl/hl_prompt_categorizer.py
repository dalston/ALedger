#!/usr/bin/env python3
"""hl_prompt_categorizer — Categorize user prompts and minimize AI usage.

Classifies user input into workflow categories using keyword matching,
identifies related expert commands, and detects when AI responses
request expert command execution.  The goal is to handle as much as
possible locally (via the expert system) before escalating to AI.

Usage as library:
    from hl.hl_prompt_categorizer import categorize_prompt, build_context_hint

Usage from CLI:
    python -m hl.hl_prompt_categorizer --help
"""
from __future__ import annotations

import argparse
import re
import sys
import textwrap

__all__ = [
    "categorize_prompt",
    "build_context_hint",
    "detect_execute_request",
    "augment_messages",
    "main",
]


# ── Prompt categorization ────────────────────────────────────────────


def categorize_prompt(
    text: str,
    workflow_categories: dict,
    expert_commands: list[dict],
) -> dict:
    """Categorize a user prompt and identify related expert commands.

    Returns a dict with:
        category       - matched category key (str) or None
        confidence     - 0.0–1.0 based on match quality
        expert_match   - (cmd_dict, extra_args) if exact expert match, else None
        related_commands - list of expert command dicts in the matched category
        needs_ai       - True if the prompt should be sent to an AI
    """
    if not text or not text.strip():
        return {
            "category": None,
            "confidence": 0.0,
            "expert_match": None,
            "related_commands": [],
            "needs_ai": False,
        }

    text_stripped = text.strip()
    text_lower = text_stripped.lower()

    exact_match, extra_args = _match_expert(text_stripped, expert_commands)
    if exact_match:
        cat = _classify_cmd(exact_match, workflow_categories)
        return {
            "category": cat,
            "confidence": 1.0,
            "expert_match": (exact_match, extra_args),
            "related_commands": _commands_in_category(
                cat, expert_commands, workflow_categories
            ),
            "needs_ai": bool(exact_match.get("output_to_ai")),
        }

    best_cat = None
    best_score = 0.0

    for cat_key, cat_info in workflow_categories.items():
        score = _keyword_score(text_lower, cat_info.get("keywords", []))
        if score > best_score:
            best_score = score
            best_cat = cat_key

    if best_cat and best_score > 0.0:
        related = _commands_in_category(
            best_cat, expert_commands, workflow_categories
        )
        return {
            "category": best_cat,
            "confidence": min(best_score, 1.0),
            "expert_match": None,
            "related_commands": related,
            "needs_ai": True,
        }

    return {
        "category": None,
        "confidence": 0.0,
        "expert_match": None,
        "related_commands": [],
        "needs_ai": True,
    }


# ── Context hint generation ──────────────────────────────────────────


def build_context_hint(
    category: str | None,
    related_commands: list[dict],
) -> str:
    """Build a system-message addendum listing available expert commands.

    The hint tells the AI which local commands can be executed and how
    to request their execution via the ``EXECUTE: <phrase>`` protocol.
    """
    if not related_commands:
        return ""

    lines: list[str] = []
    if category:
        lines.append(
            f"The user's question relates to the '{category}' category."
        )
    lines.append(
        "The following expert commands can be executed locally without "
        "tool calls. If any would help answer the question, respond with "
        "EXECUTE: <command phrase> on its own line and the system will "
        "run it and provide the output."
    )
    lines.append("")

    for cmd in related_commands:
        prompts = cmd.get("prompt", [])
        if isinstance(prompts, str):
            prompts = [prompts]
        desc = cmd.get("description", "")
        prompt_str = " / ".join(prompts)
        lines.append(f"  {prompt_str} — {desc}")

    return "\n".join(lines)


# ── Execute-request detection ────────────────────────────────────────


_EXECUTE_RE = re.compile(
    r"^EXECUTE:\s*(.+)$", re.MULTILINE | re.IGNORECASE
)


def detect_execute_request(
    ai_response_text: str,
    expert_commands: list[dict],
) -> list[str]:
    """Scan AI response text for ``EXECUTE: <phrase>`` patterns.

    Returns a list of command phrases that match known expert commands.
    Only returns phrases that actually match an expert command prompt
    (to avoid executing arbitrary text).
    """
    if not ai_response_text:
        return []

    known_prompts: set[str] = set()
    for cmd in expert_commands:
        prompts = cmd.get("prompt", [])
        if isinstance(prompts, str):
            prompts = [prompts]
        for p in prompts:
            known_prompts.add(p.lower().strip())

    results: list[str] = []
    for m in _EXECUTE_RE.finditer(ai_response_text):
        phrase = m.group(1).strip()
        phrase_lower = phrase.lower()
        base = phrase_lower.split()[0] if phrase_lower.split() else ""
        if phrase_lower in known_prompts or base in known_prompts:
            results.append(phrase)

    return results


# ── Message augmentation ─────────────────────────────────────────────


def augment_messages(
    messages: list[dict],
    category_result: dict,
) -> list[dict]:
    """Inject expert-command context hints into the message list.

    Adds a supplementary system message before the last user message
    so the AI knows which local commands are available.  Returns the
    (possibly modified) message list.  Does not mutate the original
    if no hint is needed.
    """
    related = category_result.get("related_commands", [])
    if not related:
        return messages

    hint = build_context_hint(
        category_result.get("category"),
        related,
    )
    if not hint:
        return messages

    hint_msg = {"role": "system", "content": hint}

    last_user_idx = None
    for i in range(len(messages) - 1, -1, -1):
        if messages[i].get("role") == "user":
            last_user_idx = i
            break

    if last_user_idx is not None:
        messages.insert(last_user_idx, hint_msg)
    else:
        messages.append(hint_msg)

    return messages


# ── Internal helpers ─────────────────────────────────────────────────


def _match_expert(
    text: str, expert_commands: list[dict]
) -> tuple[dict | None, str]:
    """Find an exact expert command match (longest-match wins)."""
    if not expert_commands:
        return None, ""
    text_lower = text.lower()
    best: dict | None = None
    best_len = 0
    best_extra = ""
    for cmd in expert_commands:
        prompts = cmd.get("prompt", [])
        if isinstance(prompts, str):
            prompts = [prompts]
        for p in prompts:
            p_lower = p.lower()
            if text_lower == p_lower and len(p_lower) > best_len:
                best = cmd
                best_len = len(p_lower)
                best_extra = ""
            elif (
                text_lower.startswith(p_lower + " ")
                and len(p_lower) > best_len
            ):
                best = cmd
                best_len = len(p_lower)
                best_extra = text[len(p) + 1 :]
    return best, best_extra


def _classify_cmd(cmd: dict, workflow_categories: dict) -> str | None:
    """Classify an expert command into a workflow category."""
    prompts = cmd.get("prompt", [])
    if isinstance(prompts, str):
        prompts = [prompts]
    command = cmd.get("command", "").lower()
    all_text = " ".join(p.lower() for p in prompts) + " " + command
    if cmd.get("output_to_ai"):
        return "analysis"
    for cat_key, cat_info in workflow_categories.items():
        for kw in cat_info.get("keywords", []):
            if kw in all_text:
                return cat_key
    return None


def _commands_in_category(
    category: str | None,
    expert_commands: list[dict],
    workflow_categories: dict,
) -> list[dict]:
    """Return expert commands belonging to a given category."""
    if not category or not expert_commands:
        return []
    result = []
    for cmd in expert_commands:
        if _classify_cmd(cmd, workflow_categories) == category:
            result.append(cmd)
    return result


def _keyword_score(text_lower: str, keywords: list[str]) -> float:
    """Score how well text matches a set of keywords.

    Multi-word keywords score higher than single-word ones.  The score
    is the fraction of keyword characters matched relative to the total
    keyword pool, biased toward longer phrase matches.
    """
    if not keywords:
        return 0.0
    total_weight = 0.0
    matched_weight = 0.0
    for kw in keywords:
        kw_lower = kw.lower()
        weight = len(kw_lower)
        total_weight += weight
        if len(kw_lower) <= 3:
            if re.search(r'\b' + re.escape(kw_lower) + r'\b', text_lower):
                matched_weight += weight
        elif kw_lower in text_lower:
            matched_weight += weight
    if total_weight == 0:
        return 0.0
    return matched_weight / total_weight


# ── CLI ──────────────────────────────────────────────────────────────


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hl_prompt_categorizer",
        description="Categorize prompts against workflow categories and expert commands.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            examples:
              hl_prompt_categorizer "bal expenses -M"
              hl_prompt_categorizer --detect "EXECUTE: bal"
              hl_prompt_categorizer --hint balances
        """),
    )
    parser.add_argument(
        "text",
        nargs="?",
        help="Prompt text to categorize",
    )
    parser.add_argument(
        "--detect",
        metavar="TEXT",
        help="Detect EXECUTE: requests in AI response text",
    )
    parser.add_argument(
        "--hint",
        metavar="CATEGORY",
        help="Generate a context hint for a category",
    )
    parser.add_argument(
        "--config",
        metavar="PATH",
        help="Path to hledger-ai.yaml config file",
    )
    return parser


def _load_expert_commands(config_path: str | None) -> list[dict]:
    """Load expert commands from a YAML config file."""
    if not config_path:
        return []
    try:
        import yaml  # type: ignore[import-untyped]

        with open(config_path) as f:
            data = yaml.safe_load(f) or {}
        return data.get("expert_system", {}).get("commands", [])
    except (ImportError, FileNotFoundError, OSError):
        return []


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    try:
        from hl.hl_ai_commands import WORKFLOW_CATEGORIES
    except ImportError:
        WORKFLOW_CATEGORIES = {}  # type: ignore[assignment]

    expert_commands = _load_expert_commands(args.config)

    if args.detect:
        matches = detect_execute_request(args.detect, expert_commands)
        if matches:
            for m in matches:
                print(m)
        else:
            print("No EXECUTE requests found.")
        return 0

    if args.hint:
        related = _commands_in_category(
            args.hint, expert_commands, WORKFLOW_CATEGORIES
        )
        hint = build_context_hint(args.hint, related)
        print(hint if hint else "No commands in this category.")
        return 0

    if not args.text:
        parser.print_help()
        return 1

    result = categorize_prompt(args.text, WORKFLOW_CATEGORIES, expert_commands)
    print(f"Category:    {result['category'] or '(none)'}")
    print(f"Confidence:  {result['confidence']:.2f}")
    print(f"Needs AI:    {result['needs_ai']}")
    if result["expert_match"]:
        cmd, extra = result["expert_match"]
        prompts = cmd.get("prompt", [])
        if isinstance(prompts, str):
            prompts = [prompts]
        print(f"Expert match: {' / '.join(prompts)}")
        if extra:
            print(f"Extra args:  {extra}")
    if result["related_commands"]:
        print(f"Related:     {len(result['related_commands'])} command(s)")

    return 0


if __name__ == "__main__":
    sys.exit(main())
