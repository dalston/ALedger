"""yamlflow — flow-style {..}/[..] values for yamlmini."""
from __future__ import annotations

from .yamlmini import (Mapping, Scalar, Sequence, YamlMiniError,
                       _double_quoted, _single_quoted, _strip_comment,
                       _typed)

__all__ = ["scalar_node"]


class _Flow:
    """Recursive-descent parser for one flow value {..} / [..]."""

    def __init__(self, text: str, line: int):
        self.s, self.i, self.line = text, 0, line

    def error(self, problem: str):
        raise YamlMiniError(problem, self.line, self.i + 1)

    def skip(self):
        while self.i < len(self.s) and self.s[self.i] in " \t":
            self.i += 1

    def parse(self):
        node = self.value()
        self.skip()
        rest = self.s[self.i:]
        if rest and not rest.startswith("#"):
            self.error("trailing characters after value")
        return node

    def value(self):
        self.skip()
        if self.i >= len(self.s):
            self.error("unexpected end of flow value")
        ch = self.s[self.i]
        if ch == "{":
            return self.mapping()
        if ch == "[":
            return self.sequence()
        if ch in "\"'":
            start = self.i
            text = self.quoted()
            return Scalar(text, self.line, start + 1)
        start = self.i
        while self.i < len(self.s) and self.s[self.i] not in ",}]:":
            self.i += 1
        raw = self.s[start:self.i].strip()
        if raw[:1] in "&*!":
            self.error("anchors/tags not supported; install PyYAML")
        return Scalar(_typed(raw), self.line, start + 1)

    def quoted(self) -> str:
        quote, start = self.s[self.i], self.i
        self.i += 1
        while self.i < len(self.s):
            if self.s[self.i] == quote:
                if quote == "'" and self.s[self.i + 1:self.i + 2] == "'":
                    self.i += 2
                    continue
                self.i += 1
                raw = self.s[start:self.i]
                return (_double_quoted(raw, self.line) if quote == '"'
                        else _single_quoted(raw, self.line))
            if quote == '"' and self.s[self.i] == "\\":
                self.i += 1
            self.i += 1
        self.error("unterminated quoted string")

    def mapping(self) -> Mapping:
        node = Mapping(line=self.line, col=self.i + 1)
        self.i += 1
        self.skip()
        if self.i < len(self.s) and self.s[self.i] == "}":
            self.i += 1
            return node
        while True:
            self.skip()
            kcol = self.i + 1
            key_node = self.value()
            self.skip()
            if self.i >= len(self.s) or self.s[self.i] != ":":
                self.error("expected ':' in flow mapping")
            self.i += 1
            val = self.value()
            node.pairs.append((key_node.value, self.line, kcol, val))
            self.skip()
            if self.i < len(self.s) and self.s[self.i] == ",":
                self.i += 1
                continue
            if self.i < len(self.s) and self.s[self.i] == "}":
                self.i += 1
                return node
            self.error("expected ',' or '}' in flow mapping")

    def sequence(self) -> Sequence:
        node = Sequence(line=self.line, col=self.i + 1)
        self.i += 1
        self.skip()
        if self.i < len(self.s) and self.s[self.i] == "]":
            self.i += 1
            return node
        while True:
            node.items.append(self.value())
            self.skip()
            if self.i < len(self.s) and self.s[self.i] == ",":
                self.i += 1
                continue
            if self.i < len(self.s) and self.s[self.i] == "]":
                self.i += 1
                return node
            self.error("expected ',' or ']' in flow sequence")


def scalar_node(text: str, line: int, col: int):
    text = text.strip()
    if text[:1] in "{[":
        return _Flow(text, line).parse()
    if text.startswith('"'):
        return Scalar(_double_quoted(text, line), line, col)
    if text.startswith("'"):
        return Scalar(_single_quoted(text, line), line, col)
    if text[:1] in "&*!":
        raise YamlMiniError(
            "anchors/aliases/tags not supported; install PyYAML", line)
    return Scalar(_typed(_strip_comment(text)), line, col)


