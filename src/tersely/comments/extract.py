# SPDX-License-Identifier: MIT
"""Reads the comments of a file."""

from __future__ import annotations

import ast
import io
import re
import tokenize
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path

from tree_sitter_language_pack import Node, get_parser

from tersely.paths import matches


@dataclass(frozen=True)
class Syntax:
    line: str | None
    blocks: tuple[tuple[str, str], ...]
    quotes: str
    # In C++ and Rust, a single quote starts a character literal or a lifetime.
    chars: bool = False
    # A here-document line or a shell string can hold an odd number of quotes.
    # So a quote closes at the end of its line.
    one_line_quotes: bool = False


C_BLOCK = (("/*", "*/"),)
SYNTAXES: list[tuple[list[str], Syntax]] = [
    (["*.rs", "*.hpp", "*.cpp", "*.h"], Syntax("//", C_BLOCK, '"', chars=True)),
    (["*.ts", "*.js", "*.mjs"], Syntax("//", C_BLOCK, "\"'`")),
    (["*.svelte"], Syntax("//", (*C_BLOCK, ("<!--", "-->")), "\"'`")),
    (["*.css"], Syntax(None, C_BLOCK, "\"'")),
    (
        ["*.sh", "*.jl", "*CMakeLists.txt", "*.Containerfile", "*Dockerfile", "*.toml", "*.yml", "*.yaml"],
        Syntax("#", (), "\"'", one_line_quotes=True),
    ),
    ([".clang-format", "*.clang-tidy", ".clangd"], Syntax("#", (), "\"'", one_line_quotes=True)),
    (
        [".gitignore", ".dockerignore", "*.prettierignore", "*.vscodeignore", "_headers", "*/_headers"],
        Syntax("#", (), ""),
    ),
    (
        ["*.jsonc", ".devcontainer/devcontainer.json", ".vscode/*.json", "*/.vscode/*.json"],
        Syntax("//", C_BLOCK, '"'),
    ),
    (["*.tex"], Syntax("%", (), "")),
]
TS_LANGUAGES: list[tuple[list[str], str]] = [
    (["*.rs"], "rust"),
    (["*.c", "*.h"], "c"),
    (["*.hpp", "*.cpp", "*.cc", "*.cxx", "*.hh", "*.hxx"], "cpp"),
    (["*.go"], "go"),
    (["*.js", "*.mjs", "*.cjs", "*.jsx"], "javascript"),
    (["*.ts", "*.mts", "*.cts"], "typescript"),
    (["*.tsx"], "tsx"),
    (["*.java"], "java"),
    (["*.kt", "*.kts"], "kotlin"),
    (["*.cs"], "csharp"),
    (["*.swift"], "swift"),
    (["*.scala"], "scala"),
    (["*.dart"], "dart"),
    (["*.zig"], "zig"),
    (["*.sh", "*.bash", "*.zsh"], "bash"),
    (["*.rb"], "ruby"),
    (["*.lua"], "lua"),
    (["*.sql"], "sql"),
    (["*.css"], "css"),
    (["*.scss"], "scss"),
]

CHAR = re.compile(r"'(?:\\[^']*|[^'\\])'")
# A block comment that opens with `/**` or `/*!` is a doc comment.
# The pattern excludes `/**/` and a banner such as `/***`.
DOC_BLOCK = re.compile(r"/\*(\*(?![*/])|!)")
DOCSTRING_QUOTES = re.compile(r"[rRbBuU]?(\"\"\"|''')")


@dataclass
class Comment:
    text: str
    marker: str
    # The line is code that a doc comment shows, so the prose checks skip it.
    code: bool = False
    # Code comes before the comment on its line, so the comment is a label of that line.
    after_code: bool = False
    # The column where the comment starts, if code comes before it on its line.
    column: int = 0


def syntax_of(path: str) -> Syntax | None:
    for patterns, syntax in SYNTAXES:
        if matches(path, patterns):
            return syntax
    return None


def scan(text: str, syntax: Syntax) -> dict[int, Comment]:
    found: dict[int, Comment] = {}
    block: tuple[str, str] | None = None
    block_marker = ""
    quote: str | None = None
    for number, line in enumerate(text.splitlines(), 1):
        if syntax.one_line_quotes:
            quote = None
        parts: list[str] = []
        marker = ""
        after_code = False
        column = 0
        continued = block is not None
        at = 0
        while at < len(line):
            if block:
                end = line.find(block[1], at)
                parts.append(line[at : len(line) if end < 0 else end])
                marker = marker or block_marker
                if end < 0:
                    break
                at = end + len(block[1])
                block = None
                continue
            char = line[at]
            if quote:
                if char == "\\":
                    at += 2
                    continue
                if char == quote:
                    quote = None
                at += 1
                continue
            if char in syntax.quotes:
                quote = char
                at += 1
                continue
            if char == "'" and syntax.chars:
                literal = CHAR.match(line, at)
                at = literal.end() if literal else at + 1
                continue
            if syntax.line and line.startswith(syntax.line, at):
                after_blank = at == 0 or line[at - 1].isspace()
                escaped = at > 0 and line[at - 1] == "\\"
                if (syntax.line != "#" or after_blank) and (syntax.line != "%" or not escaped):
                    if not parts and not continued and line[:at].strip():
                        after_code, column = True, at
                    rest = line[at + len(syntax.line) :]
                    marker = syntax.line + (rest[0] if rest[:1] in ("/", "!") else "")
                    parts.append(rest[len(marker) - len(syntax.line) :])
                    break
            opener = next((pair for pair in syntax.blocks if line.startswith(pair[0], at)), None)
            if opener:
                if not parts and not continued and line[:at].strip() and not after_code:
                    after_code, column = True, at
                block = opener
                block_marker = opener[0]
                at += len(opener[0])
                if opener[0] == "/*" and (doc := DOC_BLOCK.match(line, at - 2)):
                    block_marker = "/*" + doc.group(1)
                    at += 1
                continue
            at += 1
        if parts:
            text_part = " ".join(part.strip() for part in parts if part.strip())
            text_part = re.sub(r"^\*(?!/)\s?", "", text_part)
            found[number] = Comment(text_part, marker, after_code=after_code, column=column)
    return found


METADATA_START = re.compile(r"# /// [a-zA-Z0-9-]+")
METADATA_LINE = re.compile(r"#( .*)?")


def mark_script_metadata(lines: list[str], found: dict[int, Comment]) -> None:
    """Marks the lines of each inline script metadata block (PEP 723) as code.
    The block holds TOML, not prose, from a `# /// TYPE` line to a `# ///` line."""
    start = None
    for index, line in enumerate(lines):
        if start is None:
            start = index if METADATA_START.fullmatch(line) else None
        elif line == "# ///":
            for number in range(start + 1, index + 2):
                if number in found:
                    found[number].code = True
            start = None
        elif not METADATA_LINE.fullmatch(line):
            start = None


def python_comments(text: str) -> dict[int, Comment]:
    found: dict[int, Comment] = {}
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(text).readline))
        tree = ast.parse(text)
    except (SyntaxError, tokenize.TokenError):
        return found
    for token in tokens:
        if token.type == tokenize.COMMENT:
            after_code = bool(token.line[: token.start[1]].strip())
            column = token.start[1] if after_code else 0
            text_part = token.string[1:].removeprefix(" ")
            found[token.start[0]] = Comment(text_part, "#", after_code=after_code, column=column)
    lines = text.splitlines()
    mark_script_metadata(lines, found)
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) or not node.body:
            continue
        first = node.body[0]
        if not (isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant)):
            continue
        if not isinstance(first.value.value, str) or first.end_lineno is None:
            continue
        for number in range(first.lineno, first.end_lineno + 1):
            line = lines[number - 1]
            # The docstring's own indent is not part of its text, so an indent that remains marks code.
            indent = min(first.col_offset, len(line) - len(line.lstrip(" ")))
            found[number] = Comment(DOCSTRING_QUOTES.sub("", line[indent:]).rstrip(), '"""')
    return found


def ts_language_of(path: str) -> str | None:
    name = Path(path).name
    for patterns, lang in TS_LANGUAGES:
        if any(fnmatchcase(name, pat) or fnmatchcase(path, pat) for pat in patterns):
            return lang
    return None


def strip_comment_delimiters(raw: str) -> tuple[str, list[str]]:
    if raw.startswith(("///", "//!")):
        marker = raw[:3]
        return marker, [raw[3:].removeprefix(" ")]
    if raw.startswith("//"):
        return "//", [raw[2:].removeprefix(" ")]
    if raw.startswith("#"):
        return "#", [raw[1:].removeprefix(" ")]
    if raw.startswith("--[["):
        body = raw[4:].removesuffix("]]")
        return "--[[", [line.strip() for line in body.splitlines()] or [""]
    if raw.startswith("--"):
        return "--", [raw[2:].removeprefix(" ")]
    if raw.startswith("<!--"):
        body = raw[4:].removesuffix("-->")
        return "<!--", [line.strip() for line in body.splitlines()] or [""]
    if raw.startswith("/*"):
        doc = DOC_BLOCK.match(raw)
        body = raw[3 if doc else 2 :].removesuffix("*/")
        lines = [re.sub(r"^\*(?!/)\s?", "", line.strip()) for line in body.splitlines()]
        return "/*" + (doc.group(1) if doc else ""), lines or [""]
    return "", [raw.strip()]


# Rust attaches an outer doc comment to its item, so the grammar does not mark it as an extra.
RUST_OUTER_DOC = {"line_outer_doc_comment", "block_outer_doc_comment"}


def is_comment_node(node: Node) -> bool:
    """A comment is an extra node of a comment type.
    A node such as the `comment_statement` of SQL has a comment type but holds code."""
    return (node.is_extra and "comment" in node.type) or node.type in RUST_OUTER_DOC


def treesitter_comments(text: str, lang: str) -> dict[int, Comment]:
    found: dict[int, Comment] = {}
    src = text.encode("utf-8")
    tree = get_parser(lang).parse(src)
    src_lines = text.splitlines()

    nodes = []
    stack = [tree.root_node]
    while stack:
        node = stack.pop()
        if is_comment_node(node):
            nodes.append(node)
        else:
            stack.extend(reversed(node.children))

    for node in nodes:
        raw = src[node.start_byte : node.end_byte].decode("utf-8", "replace").rstrip("\r\n")
        start_row = node.start_point.row
        line_bytes = src_lines[start_row].encode("utf-8") if start_row < len(src_lines) else b""
        after_code = bool(line_bytes[: node.start_point.column].strip())
        column = len(line_bytes[: node.start_point.column].decode("utf-8", "replace"))
        marker, parts = strip_comment_delimiters(raw)
        for offset, part in enumerate(parts):
            line_no = start_row + 1 + offset
            is_after_code = after_code if offset == 0 else False
            if line_no in found:
                prev = found[line_no]
                joined = f"{prev.text} {part}".strip() if part else prev.text
                found[line_no] = Comment(joined, prev.marker, after_code=prev.after_code, column=prev.column)
            else:
                found[line_no] = Comment(part, marker, after_code=is_after_code, column=column if is_after_code else 0)
    return found


def comments_of(path: str, text: str) -> dict[int, Comment] | None:
    if path.endswith(".py"):
        found = python_comments(text)
    elif (lang := ts_language_of(path)) is not None:
        found = treesitter_comments(text, lang)
    else:
        syntax = syntax_of(path)
        if syntax is None:
            return None
        found = scan(text, syntax)
    if found and text.startswith("#!"):
        found.pop(1, None)
    fenced = False
    for number in sorted(found):
        comment = found[number]
        if comment.text.lstrip().startswith("```"):
            fenced = not fenced
            comment.code = True
            continue
        indented = comment.text.startswith("    ") or comment.text.lstrip().startswith((">>>", "$ "))
        comment.code = comment.code or fenced or indented
    return found
