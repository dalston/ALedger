"""yamlparse — block-structure parser for yamlmini."""
from __future__ import annotations

from .yamlflow import scalar_node as _scalar_node
from .yamlmini import (Mapping, Scalar, Sequence, YamlMiniError,
                       _strip_comment, _typed)

__all__ = ["parse_nodes", "plain"]


def _split_key(content: str):
    """(key_text, rest) if content is 'key: ...', else None."""
    if content[:1] in "\"'":
        quote, i = content[0], 1
        while i < len(content):
            if content[i] == quote:
                if quote == "'" and content[i + 1:i + 2] == "'":
                    i += 2
                    continue
                break
            if quote == '"' and content[i] == "\\":
                i += 1
            i += 1
        else:
            return None
        rest = content[i + 1:]
        if rest.startswith(":") and rest[1:2] in ("", " "):
            return content[:i + 1], rest[1:].strip()
        return None
    depth = 0
    for i, ch in enumerate(content):
        if ch in "[{":
            depth += 1
        elif ch in "]}":
            depth -= 1
        elif ch == ":" and depth == 0 and content[i + 1:i + 2] in ("", " "):
            return content[:i].strip(), content[i + 1:].strip()
        elif ch == "#" and i > 0 and content[i - 1] == " ":
            break
    return None


class _Parser:
    def __init__(self, text: str):
        self.lines = []  # (indent, content, lineno)
        for lineno, raw in enumerate(text.splitlines(), 1):
            if "\t" in raw[:len(raw) - len(raw.lstrip())]:
                raise YamlMiniError("tab indentation", lineno)
            content = raw.strip()
            if not content or content.startswith("#") or \
                    content in ("---", "..."):
                continue
            self.lines.append((len(raw) - len(raw.lstrip(" ")),
                               content, lineno, raw))
        self.i = 0

    def peek(self):
        return self.lines[self.i] if self.i < len(self.lines) else None

    def parse(self):
        if not self.lines:
            return None
        node = self.block(self.lines[0][0])
        if self.i < len(self.lines):
            _, _, lineno, _ = self.lines[self.i]
            raise YamlMiniError("unexpected indentation", lineno)
        return node

    def block(self, indent: int):
        cur = self.peek()
        if cur is None or cur[0] < indent:
            return Scalar(None)
        ind, content, lineno, _ = cur
        if content == "-" or content.startswith("- "):
            return self.sequence(ind)
        if _split_key(content) is not None:
            return self.mapping(ind)
        self.i += 1
        parts = [_strip_comment(content)]
        while (nxt := self.peek()) is not None and nxt[0] > ind:
            parts.append(_strip_comment(nxt[1]))
            self.i += 1
        return _scalar_node(" ".join(parts), lineno, ind + 1)

    def sequence(self, indent: int) -> Sequence:
        node = Sequence(line=self.peek()[2], col=indent + 1)
        while (cur := self.peek()) is not None and cur[0] == indent \
                and (cur[1] == "-" or cur[1].startswith("- ")):
            _, content, lineno, _ = cur
            rest = content[1:].strip()
            self.i += 1
            if not rest:
                nxt = self.peek()
                node.items.append(
                    self.block(nxt[0]) if nxt and nxt[0] > indent
                    else Scalar(None, lineno, indent + 1))
            elif _split_key(rest) is not None:
                # '- key: value' — mapping whose indent is indent+2;
                # rewrite current item as a virtual line and parse.
                self.lines.insert(self.i, (indent + 2, rest, lineno, rest))
                node.items.append(self.mapping(indent + 2))
            else:
                node.items.append(
                    _scalar_node(rest, lineno, indent + 3))
        return node

    def mapping(self, indent: int) -> Mapping:
        node = Mapping(line=self.peek()[2], col=indent + 1)
        while (cur := self.peek()) is not None and cur[0] == indent:
            _, content, lineno, _ = cur
            split = _split_key(content)
            if split is None:
                raise YamlMiniError("expected 'key: value'", lineno,
                                    indent + 1)
            key_text, rest = split
            key = _scalar_node(key_text, lineno, indent + 1).value \
                if key_text[:1] in "\"'" else _typed(key_text)
            self.i += 1
            if rest and rest[0] in "|>" and rest[1:].strip("+-") == "":
                value = self.block_scalar(rest[0], indent, lineno)
            elif rest:
                value = _scalar_node(rest, lineno,
                                     indent + len(key_text) + 3)
            else:
                nxt = self.peek()
                if nxt is not None and nxt[0] > indent:
                    value = self.block(nxt[0])
                elif nxt is not None and nxt[0] == indent and \
                        (nxt[1] == "-" or nxt[1].startswith("- ")):
                    value = self.sequence(indent)  # indentless list
                else:
                    value = Scalar(None, lineno, indent + 1)
            node.pairs.append((key, lineno, indent + 1, value))
        return node

    def block_scalar(self, style: str, indent: int, lineno: int):
        rows = []
        base = None
        while (cur := self.peek()) is not None and cur[0] > indent:
            if base is None:
                base = cur[0]
            rows.append(cur[3][base:] if len(cur[3]) > base else "")
            self.i += 1
        text = "\n".join(rows)
        if style == ">":
            text = text.replace("\n", " ")
        return Scalar(text + ("\n" if rows else ""), lineno, indent + 1)




def parse_nodes(text: str):
    return _Parser(text).parse()


def plain(node):
    if node is None:
        return None
    if isinstance(node, Scalar):
        return node.value
    if isinstance(node, Sequence):
        return [plain(item) for item in node.items]
    return {key: plain(val) for key, _, _, val in node.pairs}


