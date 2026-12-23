"""yamldump — deterministic YAML writer for yamlmini.

safe_dump(sort_keys=False) equivalent for maps/lists/scalars;
output always re-loads through yamlmini to the same value.
"""
from __future__ import annotations

import json
import re

from .yamlmini import _BOOLS, _FLOAT_RE, _INT_RE, _NULLS

__all__ = ["dump"]


_DATE_LIKE = re.compile(r"^\d{4}-\d{2}-\d{2}([T ].*)?$")
_PLAIN_BAD_START = set("-?:,[]{}#&*!|>'\"%@`")


def _needs_quote(text: str) -> bool:
    if text == "" or text != text.strip():
        return True
    if text in _NULLS or text in _BOOLS or _INT_RE.match(text) or \
            _FLOAT_RE.match(text) or _DATE_LIKE.match(text):
        return True
    if text[0] in _PLAIN_BAD_START:
        return True
    return any(s in text for s in (": ", " #", "\n", "\t", "[", "]",
                                   "{", "}", ",")) or \
        text.endswith(":") or any(ord(c) < 0x20 for c in text)


def _scalar_text(value) -> str:
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value != value:
            return ".nan"
        if value in (float("inf"), float("-inf")):
            return ".inf" if value > 0 else "-.inf"
        return repr(value)
    text = str(value)
    return json.dumps(text, ensure_ascii=False) \
        if _needs_quote(text) else text


def dump(data) -> str:
    """safe_dump(sort_keys=False) equivalent for maps/lists/scalars."""
    lines: list[str] = []
    _dump_into(data, 0, lines)
    return "\n".join(lines) + "\n"


def _dump_into(data, indent: int, lines: list[str]) -> None:
    pad = " " * indent
    if isinstance(data, dict):
        if not data:
            lines.append(pad + "{}")
            return
        for key, val in data.items():
            k = _scalar_text(key)
            if isinstance(val, dict) and val:
                lines.append(f"{pad}{k}:")
                _dump_into(val, indent + 2, lines)
            elif isinstance(val, list) and val:
                lines.append(f"{pad}{k}:")
                _dump_into(val, indent, lines)  # indentless, like PyYAML
            elif isinstance(val, (dict, list)):
                lines.append(f"{pad}{k}: " + ("{}" if val == {} else "[]"))
            else:
                lines.append(f"{pad}{k}: {_scalar_text(val)}")
    elif isinstance(data, list):
        if not data:
            lines.append(pad + "[]")
            return
        for item in data:
            if isinstance(item, dict) and item:
                sub: list[str] = []
                _dump_into(item, indent + 2, sub)
                lines.append(pad + "- " + sub[0][indent + 2:])
                lines.extend(sub[1:])
            elif isinstance(item, list) and item:
                sub = []
                _dump_into(item, indent + 2, sub)
                lines.append(pad + "- " + sub[0][indent + 2:])
                lines.extend(sub[1:])
            elif isinstance(item, (dict, list)):
                lines.append(pad + "- " + ("{}" if item == {} else "[]"))
            else:
                lines.append(f"{pad}- {_scalar_text(item)}")
    else:
        lines.append(pad + _scalar_text(data))
