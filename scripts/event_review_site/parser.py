"""Small ordered Jomini reader for event review. Retain source spans for audit."""
from dataclasses import dataclass
import re
import sys
import textwrap

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

TOKEN = re.compile(r'"(?:\\.|[^"\\])*"|#[^\n]*|[{}]|[?!<>]=|[=<>]|[^\s{}"=#<>!?]+|[!?]')
OPS = {"=", "?=", "!=", "<=", ">=", "<", ">"}
DATABASE_OPS = {"INJECT", "TRY_INJECT", "REPLACE", "REPLACE_OR_CREATE"}


@dataclass
class Node:
    key: str
    op: str
    value: str
    children: list
    line: int
    raw: str

    @property
    def op_kind(self):
        prefix, sep, _ = self.key.partition(":")
        return prefix if sep and prefix in DATABASE_OPS else "base"

    def all(self, key):
        return [n for n in self.children if n.key == key]

    def first(self, key):
        return next((n for n in self.children if n.key == key), EMPTY)

    def get(self, key):
        return self.first(key).value

    def walk(self, path=()):
        for child in self.children:
            yield child, path
            yield from child.walk(path + (child,))


EMPTY = Node("", "", "", [], 0, "")


def parse(text, filename="<string>"):
    """Ordered assignments and bare list items. Preserve original spans and repeated keys."""
    text = text.lstrip('\ufeff')
    tokens = []
    end, line = 0, 1
    for m in TOKEN.finditer(text):
        if text[end:m.start()].strip():
            raise ValueError(f"{filename}:{line}: invalid token")
        line += text.count("\n", end, m.start())
        if not m[0].startswith("#"):
            tokens.append((m[0], line, m.start(), m.end()))
        line += m[0].count("\n")
        end = m.end()
    if text[end:].strip():
        raise ValueError(f"{filename}:{line}: incomplete string")
    pos = 0

    def peek():
        return tokens[pos][0] if pos < len(tokens) else None

    def block(nested):
        nonlocal pos
        result = []
        while peek() not in (None, "}"):
            key, number, start, _ = tokens[pos]
            op = value = ""
            children = []
            if key != "{":
                pos += 1
                if peek() in OPS:
                    op = peek()
                    pos += 1
                    if peek() in (None, "}"):
                        raise ValueError(f"{filename}:{number}: missing value")
                    if peek() != "{":
                        value = peek().removeprefix('"').removesuffix('"').replace(r'\"', '"')
                        pos += 1
            if (key == "{" or (op and not value)) and peek() == "{":
                pos += 1
                children = block(True)
            raw = text[start:tokens[pos-1][3]]
            indent = text[text.rfind("\n", 0, start)+1:start]
            if not indent.strip():
                raw = textwrap.dedent(indent + raw)
            result.append(Node(key, op, value, children, number, raw.expandtabs(4)))
        if nested != (peek() == "}"):
            raise ValueError(f"{filename}:{tokens[min(pos, len(tokens)-1)][1]}: unbalanced braces")
        if nested:
            pos += 1
        return result

    return block(False)


def read(path):
    return path.read_text(encoding="utf-8-sig")


def common(root, folder):
    for part in ("main_menu", "in_game"):
        yield from sorted((root / part / "common" / folder).rglob("*.txt"))


def definitions(path, body=None):
    for n in parse(read(path) if body is None else body, path):
        yield n.key.split(":")[-1], (path, n)


def duration(n):
    result = {}
    for k in ("years", "months", "days", "weeks"):
        unit = n.first(k)
        if unit.value:
            result[k] = unit.value
        elif len(unit.children) == 2 and all(not c.op for c in unit.children):
            result[k] = "–".join(c.key for c in unit.children)
    return result
