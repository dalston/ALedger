"""yamlmini — internal YAML subset; zero runtime dependencies.

Purpose: the Docker image build must need no apt and no pip/PyPI
network (both failed on David's workstation: PyPI unreachable, then
apt sources unreachable/incomplete). PyYAML was the app's only
runtime dependency, used for exactly three file shapes:
  - config/aledger.yaml   nested maps of scalars
  - organizations/<id>/config/metadata.yaml  flat scalar map
  - config/users.yaml     users -> organizations -> role maps
plus .yaml linting (parse error line/col, duplicate keys,
unknown-key warnings). This module covers that subset completely:
block/flow maps and lists, quoted/plain scalars, comments,
block scalars (| >), null/bool/int/float typing.
Out of subset (anchors/aliases/tags/merge keys): load() falls back
to real PyYAML when it happens to be installed; without it, a
coded YamlMiniError names the line. Timestamps load as strings
(PyYAML would make datetimes; app code only ever stores them as
ISO strings, so strings are the safer shape).
Invariants: dump() output always re-loads to the same value
(round-trip tested for every config shape); dump is deterministic
(insertion order preserved); no eval, no arbitrary objects.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

__all__ = ["YamlMiniError", "Scalar", "Mapping", "Sequence",
           "parse_nodes", "load", "dump"]


class YamlMiniError(ValueError):
    def __init__(self, problem: str, line: int = 1, col: int = 1):
        super().__init__(f"line {line}: {problem}")
        self.problem, self.line, self.col = problem, line, col


@dataclass
class Scalar:
    value: object
    line: int = 1
    col: int = 1


@dataclass
class Mapping:
    pairs: list = field(default_factory=list)  # [(key, line, col, node)]
    line: int = 1
    col: int = 1


@dataclass
class Sequence:
    items: list = field(default_factory=list)
    line: int = 1
    col: int = 1


_NULLS = {"", "~", "null", "Null", "NULL"}
_BOOLS = {"true": True, "True": True, "TRUE": True,
          "false": False, "False": False, "FALSE": False,
          "yes": True, "Yes": True, "YES": True,
          "no": False, "No": False, "NO": False,
          "on": True, "On": True, "ON": True,
          "off": False, "Off": False, "OFF": False}
_INT_RE = re.compile(r"^[+-]?(\d[\d_]*|0x[0-9a-fA-F_]+|0o[0-7_]+)$")
_FLOAT_RE = re.compile(
    r"^[+-]?(\d[\d_]*)?\.[\d_]*([eE][+-]?\d+)?$|"
    r"^[+-]?\d[\d_]*[eE][+-]?\d+$")
_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "0": "\0", "\\": "\\",
            '"': '"', "/": "/", "b": "\b", "f": "\f", " ": " "}


def _typed(text: str):
    if text in _NULLS:
        return None
    if text in _BOOLS:
        return _BOOLS[text]
    if _INT_RE.match(text):
        t = text.replace("_", "")
        try:
            return int(t, 0) if t.lstrip("+-").startswith(("0x", "0o")) \
                else int(t)
        except ValueError:
            pass
    low = text.lower()
    if low in (".inf", "+.inf"):
        return float("inf")
    if low == "-.inf":
        return float("-inf")
    if low == ".nan":
        return float("nan")
    if _FLOAT_RE.match(text):
        try:
            return float(text.replace("_", ""))
        except ValueError:
            pass
    return text


def _double_quoted(text: str, line: int) -> str:
    out, i = [], 1
    while i < len(text):
        ch = text[i]
        if ch == '"':
            if text[i + 1:].strip() not in ("",) and \
                    not text[i + 1:].strip().startswith("#"):
                raise YamlMiniError("trailing characters after string",
                                    line)
            return "".join(out)
        if ch == "\\" and i + 1 < len(text):
            nxt = text[i + 1]
            if nxt == "u":
                out.append(chr(int(text[i + 2:i + 6], 16)))
                i += 6
                continue
            if nxt == "x":
                out.append(chr(int(text[i + 2:i + 4], 16)))
                i += 4
                continue
            out.append(_ESCAPES.get(nxt, nxt))
            i += 2
            continue
        out.append(ch)
        i += 1
    raise YamlMiniError("unterminated double-quoted string", line)


def _single_quoted(text: str, line: int) -> str:
    out, i = [], 1
    while i < len(text):
        if text[i] == "'":
            if text[i + 1:i + 2] == "'":
                out.append("'")
                i += 2
                continue
            return "".join(out)
        out.append(text[i])
        i += 1
    raise YamlMiniError("unterminated single-quoted string", line)


def _strip_comment(text: str) -> str:
    for i, ch in enumerate(text):
        if ch == "#" and i > 0 and text[i - 1] in " \t":
            return text[:i].rstrip()
    return text.rstrip()




def parse_nodes(text: str):
    """Node tree (Scalar/Mapping/Sequence) or None for empty input."""
    from .yamlparse import parse_nodes as _parse
    return _parse(text)


def load(text: str):
    """safe_load equivalent for the app subset. Falls back to real
    PyYAML (only when installed) for out-of-subset YAML."""
    from .yamlparse import plain
    try:
        return plain(parse_nodes(text))
    except YamlMiniError as mini_exc:
        try:
            import yaml
        except ImportError:
            raise mini_exc from None
        try:
            return yaml.safe_load(text)
        except Exception:
            raise mini_exc from None  # invalid: mini names line


def dump(data) -> str:
    """safe_dump(sort_keys=False) equivalent; see yamldump."""
    from .yamldump import dump as _dump
    return _dump(data)
