# SPDX-License-Identifier: MIT
"""Checks the comments that a change adds, for the comment rules that a program can check.

A change is the difference between HEAD and the working tree.
Each line of a new file is in the change.
With --base, the change starts at the merge base of HEAD and the named commit.
The checks are:

- No comment uses the modal verbs `should`, `would`, `may`, `might`, `could` or `shall`.
- No comment uses a semicolon.
- No sentence of a comment has more than 25 words.
- Each sentence of a comment starts on a line of its own.
  A line breaks inside a sentence only where the next word does not fit in 120 columns.
- No comment has a character outside ASCII, unless the character is in backticks.
- No comment uses a British spelling that BRITISH names.
- No comment is a banner, and no comment looks like code that is commented out.
- Each linter exception has its reason in a comment on its line or on the line above it.
  A license line or a doc comment above the line is not a reason.
  A doc comment is a `///`, `//!`, `/**` or `/*!` comment, or a Python docstring.
  The check of the Rust `allow` and `expect` attributes runs only on Rust files.
- A C++ comment on lines of its own uses `//`.
  A `/* */` comment inside a line of code is allowed.
  The rule covers only the C++ extensions that CPP lists, so a `.h` file is C and the rule skips it.

    lint-comments               check the change in the working tree
    lint-comments --base main   check the change since main
    lint-comments --all [PATH]  check each comment of each file, or of the passed files and folders
    lint-comments --hook [MODE] check as an agent hook (claude or generic)

Outside a git repository, --hook exits 0 with no output, and every other mode prints an error and exits 2.
In hook mode, an error in the configuration is a finding, so the loop guard of the hook applies to it.
Outside hook mode, an error in the configuration prints an error and exits 2.
The globs of each --exclude name files to skip.
The list `[tool.tersely] exclude` in `pyproject.toml` at the repository root adds more globs.

It reads the comments of Rust, C++, TypeScript, JavaScript, Svelte, CSS, shell, Julia, CMake, TeX and Python files.
It also reads the `#` comments of TOML, YAML, Dockerfile, Containerfile and ignore files.
It reads the `#` comments of `.clang-format`, `.clang-tidy`, `.clangd` and `_headers` too.
It reads the `//` comments of JSON files that allow comments.

A folder as PATH means each file under it that git tracks or lists as new.
A PATH outside the repository, or with no file that git tracks or lists as new, prints an error and exits 2.
A tracked file that this script does not read is skipped.

The prose checks skip text in backticks and in double quotes, and the lines that a doc comment indents as code.
The check of ASCII skips only text in backticks.
"""

from __future__ import annotations

import argparse
import ast
import io
import json
import re
import subprocess
import sys
import tokenize
import tomllib
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path

from tree_sitter_language_pack import Node, get_parser


def git_root() -> Path | None:
    try:
        proc = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=False)
    except OSError:
        return None
    if proc.returncode == 0 and proc.stdout.strip():
        return Path(proc.stdout.strip())
    return None


GIT_ROOT: Path | None = git_root()
ROOT: Path = GIT_ROOT or Path.cwd()


def files(*paths: str) -> list[str]:
    cmd = ["git", "-C", str(ROOT), "ls-files", "-z", "--cached", "--others", "--exclude-standard"]
    if paths:
        cmd.extend(["--", *paths])
    proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return [p for p in proc.stdout.split("\0") if p]


def matches(path: str, patterns: list[str]) -> bool:
    return any(fnmatchcase(path, pat) for pat in patterns)


NOT_OWN: list[str] = []


def pyproject_list(root: Path, key: str) -> list[str]:
    """Reads the list `[tool.tersely] <key>` from `pyproject.toml`.
    A missing file, table or key gives no items.
    Raise ValueError if the file is not valid TOML.
    Raise ValueError if `tool` or `tool.tersely` is not a table, or if the value is not a list of strings."""
    path = root / "pyproject.toml"
    if not path.is_file():
        return []
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as err:
        raise ValueError(f"{path} is not valid TOML: {err}") from err
    tool = data.get("tool", {})
    if not isinstance(tool, dict):
        raise ValueError(f"[tool] in {path} must be a table")
    table = tool.get("tersely", {})
    if not isinstance(table, dict):
        raise ValueError(f"[tool.tersely] in {path} must be a table")
    if key not in table:
        return []
    value = table[key]
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError(f"[tool.tersely] {key} in {path} must be a list of strings")
    return value


def pyproject_excludes(root: Path) -> list[str]:
    """Reads `[tool.tersely] exclude` from `pyproject.toml`, as pyproject_list reads it."""
    return pyproject_list(root, "exclude")


MAX_WORDS = 25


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
CPP = ["*.hpp", "*.cpp", "*.cc", "*.cxx", "*.hh", "*.hxx"]

CHAR = re.compile(r"'(?:\\[^']*|[^'\\])'")
LICENSE = re.compile(r"SPDX-License-Identifier:|SPDX-FileCopyrightText:|REUSE-Ignore(Start|End)")
# A block comment that opens with `/**` or `/*!` is a doc comment.
# The pattern excludes `/**/` and a banner such as `/***`.
DOC_BLOCK = re.compile(r"/\*(\*(?![*/])|!)")
DOCSTRING_QUOTES = re.compile(r"[rRbBuU]?(\"\"\"|''')")
SPAN = re.compile(r"`[^`]*`")
QUOTED = re.compile(r'"[^"]*"')
MODAL = re.compile(r"\b(?:[Ss]hould|[Ww]ould|may|[Mm]ight|[Cc]ould|[Ss]hall)\b")
BRITISH = re.compile(
    r"\b(\w*(colour|flavour|behaviour|favour|honour|labour|neighbour|harbour)\w*"
    r"|centres?|fibres?|metres?|litres?|licences?|analys(e|ed|es|ing)|catalogues?|greys?|artefacts?"
    r"|model(led|ling)|label(led|ling)|travel(led|ling)|cancel(led|ling)|programmes?"
    r"|(initiali|normali|seriali|deseriali|optimi|organi|recogni|reali|minimi|maximi|utili|summari|customi"
    r"|prioriti|visuali|synchroni|categori|emphasi|standardi|tokeni|parameteri)s(e|ed|es|ing|ation|ations|er|ers))\b",
    re.IGNORECASE,
)
BANNER = re.compile(r"\s*([=\-*#/~_+])\1{4,}\s*|\s*([=\-*#~_+])\2{2,}.*\2{3,}\s*")
CODE_LIKE = re.compile(r"[{}]\s*$|\)\s*;\s*$|^\s*(fn|pub fn|def|let mut|#include|from \S+ import)\s|^\s*import \w+$")
LIST_ITEM = re.compile(r"^\s*([-*]|\d+\.)\s")
# A period after `e.g.`, `i.e.`, `etc.` or `vs.` ends no sentence.
# The next word can start with a lowercase letter, such as a code name.
SENTENCE_END = re.compile(r"(?<!\be\.g\.)(?<!\bi\.e\.)(?<!\betc\.)(?<!\bvs\.)(?<=[.!?])\s+(?=[A-Za-z0-9\"'(\[`*_<>])")
# The pattern includes the codes that follow a directive, so the rest of the comment is its reason.
DIRECTIVE = re.compile(
    r"\bnoqa(?::\s*[A-Z]+[0-9]+(?:[\s,]+[A-Z]+[0-9]+)*)?"
    r"|\btype:\s*ignore(?:\[[^\]]*\])?|\bpyright:\s*ignore(?:\[[^\]]*\])?"
    r"|\bNOLINT(?:NEXTLINE|BEGIN)?(?:\([^)]*\))?"
    r"|\beslint-disable(?:-next-line|-line)?(?:\s+[\w@/-]+(?:\s*,\s*[\w@/-]+)*)?"
    r"|@ts-(?:ignore|expect-error|nocheck)|\bprettier-ignore|\bclang-format off|\bfmt:\s*(?:off|skip)"
    r"|\bshellcheck disable=[\w,]+|\bsvelte-ignore(?:\s+[\w-]+)?"
)
RUST_ALLOW = re.compile(r"#!?\[(allow|expect)\(")


@dataclass
class Comment:
    text: str
    marker: str
    # The line is code that a doc comment shows, so the prose checks skip it.
    code: bool = False
    # Code comes before the comment on its line, so the comment is a label of that line.
    after_code: bool = False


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
                    after_code = after_code or (not parts and not continued and bool(line[:at].strip()))
                    rest = line[at + len(syntax.line) :]
                    marker = syntax.line + (rest[0] if rest[:1] in ("/", "!") else "")
                    parts.append(rest[len(marker) - len(syntax.line) :])
                    break
            opener = next((pair for pair in syntax.blocks if line.startswith(pair[0], at)), None)
            if opener:
                after_code = after_code or (not parts and not continued and bool(line[:at].strip()))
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
            found[number] = Comment(re.sub(r"^\*(?!/)\s?", "", text_part), marker, after_code=after_code)
    return found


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
            found[token.start[0]] = Comment(token.string[1:].removeprefix(" "), "#", after_code=after_code)
    lines = text.splitlines()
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
        marker, parts = strip_comment_delimiters(raw)
        for offset, part in enumerate(parts):
            line_no = start_row + 1 + offset
            is_after_code = after_code if offset == 0 else False
            if line_no in found:
                prev = found[line_no]
                joined = f"{prev.text} {part}".strip() if part else prev.text
                found[line_no] = Comment(joined, prev.marker, after_code=prev.after_code)
            else:
                found[line_no] = Comment(part, marker, after_code=is_after_code)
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
        comment.code = fenced or comment.text.startswith("    ") or comment.text.lstrip().startswith((">>>", "$ "))
    return found


def prose(text: str) -> str:
    return QUOTED.sub(" QUOTE ", SPAN.sub(" CODE ", text))


def line_problems(comment: Comment) -> list[str]:
    if comment.code or LICENSE.search(comment.text):
        return []
    found = []
    text = prose(comment.text)
    if BANNER.fullmatch(comment.text):
        return ["a banner comment"]
    if CODE_LIKE.search(SPAN.sub(" CODE ", comment.text)):
        return ["a comment that looks like commented-out code"]
    found.extend(f'the modal verb "{modal}": use can, will or must' for modal in MODAL.findall(text))
    if ";" in text:
        found.append("a semicolon: write two sentences")
    if re.search(r"[^\x00-\x7f]", SPAN.sub("", comment.text)):
        found.append("a character outside ASCII: if the comment is about the character, put it in backticks")
    found.extend(f'the British spelling "{british.group()}"' for british in BRITISH.finditer(text))
    return found


def runs(comments: dict[int, Comment]) -> list[list[int]]:
    groups: list[list[int]] = []
    last = None
    last_marker = None
    for number in sorted(comments):
        comment = comments[number]
        if comment.code or not comment.text.strip() or LICENSE.search(comment.text):
            last = None
            last_marker = None
            continue
        if comment.after_code:
            groups.append([number])
            last = None
            last_marker = None
            continue
        if last is None or number != last + 1 or comment.marker != last_marker or LIST_ITEM.match(comment.text):
            groups.append([])
        groups[-1].append(number)
        last = number
        last_marker = comment.marker
    return groups


def long_sentences(comments: dict[int, Comment], added: set[int] | None) -> list[tuple[int, str]]:
    found = []
    for group in runs(comments):
        joined = ""
        ranges = []
        for number in group:
            start = len(joined)
            joined += LIST_ITEM.sub("", prose(comments[number].text), count=1).strip() + " "
            ranges.append((start, len(joined), number))
        begin = 0
        for sentence in SENTENCE_END.split(joined):
            begin = joined.index(sentence, begin)
            end = begin + len(sentence)
            spanned = [number for start, stop, number in ranges if start < end and begin < stop]
            words = len([word for word in sentence.split() if re.search(r"\w", word)])
            if words > MAX_WORDS and (added is None or set(spanned) & added):
                found.append((spanned[0], f"a sentence of {words} words, more than {MAX_WORDS}"))
            begin = end
    return found


WIDTH: int = 120


def full_line_runs(lines: list[str], comments: dict[int, Comment]) -> list[list[tuple[int, str]]]:
    found: list[list[tuple[int, str]]] = []
    last: int | None = None
    last_marker: str | None = None
    in_item = False
    for number in sorted(comments):
        comment = comments[number]
        if comment.marker in BLOCK_MARKERS:
            text, alone = comment.text, not comment.after_code
        else:
            stripped = lines[number - 1].lstrip()
            alone = stripped.startswith(comment.marker)
            text = stripped[len(comment.marker) :].removeprefix(" ")
        verbatim = not alone or comment.code or not text.strip() or LICENSE.search(text)
        verbatim = verbatim or text.lstrip().startswith(("|", "#", "```"))
        # A linter directive alone on its line, such as NOLINTEND, is not prose.
        verbatim = verbatim or bool(DIRECTIVE.match(text) and not DIRECTIVE.sub("", text).strip())
        continues = (
            in_item
            and text.startswith("  ")
            and not text.startswith("    ")
            and last == number - 1
            and comment.marker == last_marker
        )
        if verbatim or (text.startswith(" ") and not continues):
            last, last_marker, in_item = None, None, False
            continue
        if continues:
            found[-1].append((number, text.strip()))
        elif last != number - 1 or comment.marker != last_marker or LIST_ITEM.match(text) or DIRECTIVE.match(text):
            found.append([(number, text)])
            in_item = bool(LIST_ITEM.match(text))
        else:
            found[-1].append((number, text))
        last = number
        last_marker = comment.marker
    return found


def line_breaks(lines: list[str], comments: dict[int, Comment], added: set[int] | None) -> list[tuple[int, str]]:
    found = []
    for run in full_line_runs(lines, comments):
        joined = ""
        ends = []
        for number, text in run:
            # A placeholder without spaces joins the spans in `a`..`b`, so the second span does not start a sentence.
            spans = QUOTED.sub("QUOTE", SPAN.sub("CODE", text))
            joined += LIST_ITEM.sub("", spans, count=1).strip() + " "
            ends.append((len(joined) - 1, number))
        boundaries = {match.start() for match in SENTENCE_END.finditer(joined)}
        start = 0
        for (end, number), (at, _) in zip(ends, [*ends[1:], (None, None)], strict=True):
            if any(start <= boundary < end for boundary in boundaries):
                found.append((number, "two sentences on one line: start the second on a line of its own"))
            if at is not None and end not in boundaries:
                following = run[[n for _, n in ends].index(number) + 1][1]
                word = following.split()[0] if following.split() else ""
                if len(lines[number - 1].rstrip()) + 1 + len(word) <= WIDTH:
                    found.append((number, "a sentence breaks before its line is full: join the next line to it"))
            start = end + 1
    return [(number, problem) for number, problem in found if added is None or number in added]


DOC_MARKERS = ("///", "//!", "/**", "/*!", '"""')
# The marker of a block comment as one comment, doc or not.
BLOCK_MARKERS = ('"""', "/*", "/**", "/*!", "--[[", "<!--")


def has_reason(comments: dict[int, Comment], number: int, own: str) -> bool:
    if len(re.findall(r"[A-Za-z]{2,}", own)) >= 3:
        return True
    above = comments.get(number - 1)
    # A license line or a doc comment above the line belongs to something else.
    return bool(
        above
        and above.text.strip()
        and not DIRECTIVE.search(above.text)
        and not above.code
        and not LICENSE.search(above.text)
        and above.marker not in DOC_MARKERS
    )


def file_problems(path: str, text: str, added: set[int] | None) -> list[str]:
    comments = comments_of(path, text)
    if comments is None:
        return []
    lines = text.splitlines()
    rust = ts_language_of(path) == "rust"
    numbers = range(1, len(lines) + 1) if added is None else sorted(added)
    found: list[tuple[int, str]] = []
    for number in numbers:
        if number > len(lines):
            continue
        comment = comments.get(number)
        if comment:
            found += [(number, problem) for problem in line_problems(comment)]
            # A /* */ comment inside a line of code, such as a parameter's name, has no // form.
            raw = lines[number - 1]
            on_own_lines = raw.lstrip().startswith("/*") or "/*" not in raw
            if comment.marker in ("/*", "/**", "/*!") and matches(path, CPP) and on_own_lines:
                found.append((number, "a /* */ comment on lines of its own in C++: use // comments"))
            clean_text = SPAN.sub(" CODE ", comment.text)
            directive = DIRECTIVE.search(clean_text)
            if directive and not has_reason(comments, number, DIRECTIVE.sub("", clean_text)):
                found.append((number, f'the linter exception "{directive.group()}" has no reason next to it'))
        line = lines[number - 1]
        if rust and RUST_ALLOW.search(line):
            attr_block = "\n".join(lines[number - 1 : min(len(lines), number + 5)]).split("]", 1)[0]
            if "reason" not in attr_block and not has_reason(comments, number, comment.text if comment else ""):
                found.append((number, "a Rust allow or expect attribute has no reason next to it"))
    found += long_sentences(comments, added)
    found += line_breaks(lines, comments, added)
    return [f"{path}:{number}: {problem}" for number, problem in sorted(set(found))]


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout


def has_head() -> bool:
    return (
        subprocess.run(["git", "rev-parse", "--verify", "HEAD"], cwd=ROOT, capture_output=True, check=False).returncode
        == 0
    )


EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"


C_ESCAPES = {"a": 7, "b": 8, "f": 12, "n": 10, "r": 13, "t": 9, "v": 11, "\\": 92, '"': 34}


def unquote_c(quoted: str) -> str:
    """Undoes the C-style quoting that git gives a name with a double quote, a backslash or a control character."""
    out = bytearray()
    at = 1
    while at < len(quoted) - 1:
        char = quoted[at]
        if char != "\\":
            out += char.encode("utf-8")
            at += 1
        elif quoted[at + 1] in "01234567":
            digits = re.match(r"[0-7]{1,3}", quoted[at + 1 :])
            assert digits is not None
            out.append(int(digits.group(), 8) & 0xFF)
            at += 1 + len(digits.group())
        else:
            out.append(C_ESCAPES.get(quoted[at + 1], ord(quoted[at + 1])))
            at += 2
    return out.decode("utf-8", "replace")


def diff_path(header: str) -> str | None:
    """Returns the new path of a `+++` header, or None if the header names no `b/` path."""
    # Git ends an unquoted name with a TAB when the name has a space.
    header = unquote_c(header) if header.startswith('"') else header.removesuffix("\t")
    return header.removeprefix("b/") if header.startswith("b/") else None


def change(base: str | None) -> dict[str, set[int] | None]:
    """A new file maps to None, because each of its lines is added."""
    if base and has_head():
        start = git("merge-base", base, "HEAD").strip()
    elif has_head():
        start = "HEAD"
    else:
        start = EMPTY_TREE
    added: dict[str, set[int] | None] = {}
    new = git("-c", "diff.relative=false", "diff", "--name-only", "--diff-filter=A", "-z", start).split("\0")
    untracked = git("ls-files", "--others", "--exclude-standard", "-z").split("\0")
    for path in [*new, *untracked]:
        if path:
            added[path] = None
    path = None
    diff_out = git(
        "-c",
        "diff.noprefix=false",
        "-c",
        "diff.mnemonicPrefix=false",
        "-c",
        "diff.relative=false",
        "-c",
        "core.quotePath=false",
        "diff",
        "--unified=0",
        "--no-color",
        "--no-ext-diff",
        "-M",
        start,
    )
    for line in diff_out.splitlines():
        if line.startswith("+++ "):
            path = diff_path(line[4:])
            continue
        hunk = re.match(r"@@ -\S+ \+(\d+)(?:,(\d+))? @@", line)
        if path is None or hunk is None:
            continue
        lines = added.setdefault(path, set())
        if lines is not None:
            first, count = int(hunk.group(1)), int(hunk.group(2) or 1)
            lines.update(range(first, first + count))
    return added


def readable(path: str) -> bool:
    return not matches(path, NOT_OWN) and (
        path.endswith(".py") or ts_language_of(path) is not None or syntax_of(path) is not None
    )


def expand(given: list[str]) -> dict[str, set[int] | None]:
    """Returns the readable files that the passed files and folders name.
    Raise ValueError for a path outside the repository, and for a path with no tracked or new file."""
    root_resolved = ROOT.resolve()
    found: list[str] = []
    for raw_path in given:
        p = Path(raw_path)
        resolved = p.resolve() if p.is_absolute() else (Path.cwd() / p).resolve()
        try:
            rel = str(resolved.relative_to(root_resolved))
        except ValueError:
            raise ValueError(f"{raw_path} is outside the repository") from None
        named = files(rel)
        if not named:
            raise ValueError(f"{raw_path} names no file that git tracks or lists as new")
        found += [name for name in named if readable(name)]
    return dict.fromkeys(found)


def check(paths: dict[str, set[int] | None]) -> list[str]:
    found: list[str] = []
    for path, added in sorted(paths.items()):
        file = ROOT / path
        if matches(path, NOT_OWN) or not file.is_file() or added == set():
            continue
        data = file.read_bytes()
        if b"\0" in data:
            continue
        found += file_problems(path, data.decode("utf-8", "replace"), added)
    return found


def hook(found: list[str], mode: str) -> int:
    """Avoid an infinite fix loop when a finding is a false positive.
    If the exact same findings repeat on consecutive hook runs, exit 0."""
    active = False
    if mode == "claude":
        try:
            active = bool(json.loads(sys.stdin.read() or "{}").get("stop_hook_active"))
        except json.JSONDecodeError:
            active = False
    state = ROOT / git("rev-parse", "--git-path", "tersely-comments-hook").strip()
    if not found:
        state.unlink(missing_ok=True)
        return 0
    report = "\n".join(found)
    if mode == "claude" and active and state.is_file() and state.read_text(encoding="utf-8") == report:
        print(report, file=sys.stderr)
        return 0
    state.write_text(report, encoding="utf-8")
    print(report, file=sys.stderr)
    print(
        "\nThese comments break the comment rules of this repository."
        "\nRead the comment rules again, fix each comment, and then end the turn."
        "\nIf a finding is wrong, leave the comment and say so to the user.",
        file=sys.stderr,
    )
    return 2 if mode == "claude" else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base", help="check the change since the merge base of HEAD and this commit")
    parser.add_argument("--all", action="store_true", help="check each comment, not only the added ones")
    parser.add_argument(
        "--hook",
        nargs="?",
        const="claude",
        choices=["claude", "generic"],
        help="run as an agent hook (claude or generic)",
    )
    parser.add_argument("--exclude", action="append", default=[], help="glob pattern to exclude")
    parser.add_argument("paths", nargs="*", help="with --all, the files and folders to check")
    args = parser.parse_args()
    if GIT_ROOT is None:
        if args.hook:
            return 0
        print("error: not a git repository", file=sys.stderr)
        return 2
    try:
        configured = pyproject_excludes(ROOT)
    except ValueError as err:
        if args.hook:
            return hook([f"error: {err}"], args.hook)
        print(f"error: {err}", file=sys.stderr)
        return 2
    NOT_OWN[:] = [*configured, *args.exclude]

    try:
        if args.all:
            paths: dict[str, set[int] | None] = expand(args.paths) if args.paths else dict.fromkeys(files())
        else:
            paths = change(args.base)
            if args.paths:
                wanted = set(expand(args.paths))
                paths = {k: v for k, v in paths.items() if k in wanted}
    except ValueError as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    found = check(paths)
    if args.hook:
        return hook(found, args.hook)
    if found:
        print("\n".join(found), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
