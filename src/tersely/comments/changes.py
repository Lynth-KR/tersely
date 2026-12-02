# SPDX-License-Identifier: MIT
"""The git plumbing that reads a diff, the kinds of files whose comments Tersely reads, and the check that a change
edits only comments."""

from __future__ import annotations

import ast
import difflib
import io
import re
import subprocess
import tokenize
from collections.abc import Hashable
from pathlib import Path

from tree_sitter_language_pack import get_parser

from tersely.comments.extract import comments_of, is_comment_node, syntax_of, ts_language_of
from tersely.paths import matches


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=True).stdout


def has_head(root: Path) -> bool:
    return (
        subprocess.run(["git", "rev-parse", "--verify", "HEAD"], cwd=root, capture_output=True, check=False).returncode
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


def readable(path: str, exclude: list[str] | None = None) -> bool:
    return not matches(path, exclude or []) and (
        path.endswith(".py") or ts_language_of(path) is not None or syntax_of(path) is not None
    )


def code_lines(path: str, text: str) -> list[tuple[int, str]] | None:
    """Returns each line of a file that holds code, without its comments, as (line number, text).
    Returns None if Tersely does not read the comments of the file."""
    found = comments_of(path, text)
    if found is None:
        return None
    lines = []
    for number, line in enumerate(text.splitlines(), 1):
        comment = found.get(number)
        if comment is not None and not comment.after_code:
            continue
        code = (line[: comment.column] if comment is not None else line).rstrip()
        if code:
            lines.append((number, code))
    return lines


Tokens = list[tuple[int, Hashable]]


def python_tokens(text: str) -> Tokens:
    """Returns the tokens of Python code as (line number, token), without its comments and its docstrings.
    Raise `SyntaxError` if Python cannot parse the code."""
    try:
        tree = ast.parse(text)
        tokens = list(tokenize.generate_tokens(io.StringIO(text).readline))
    except tokenize.TokenError as err:
        raise SyntaxError(str(err)) from err
    spans = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) or not node.body:
            continue
        first = node.body[0]
        if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
            spans.append(((first.lineno, first.col_offset), (first.end_lineno, first.end_col_offset)))
    out: Tokens = []
    after_docstring = False
    for token in tokens:
        if token.type in (tokenize.COMMENT, tokenize.NL):
            continue
        if token.type == tokenize.STRING and any(start <= token.start < end for start, end in spans):
            after_docstring = True
            continue
        if after_docstring and token.type == tokenize.NEWLINE:
            after_docstring = False
            continue
        after_docstring = False
        out.append((token.start[0], (token.type, token.string)))
    return out


def treesitter_tokens(text: str, lang: str) -> Tokens:
    """Returns the leaf nodes of a syntax tree as (line number, (type, text)), without the comments."""
    src = text.encode("utf-8")
    out: Tokens = []
    stack = [get_parser(lang).parse(src).root_node]
    while stack:
        node = stack.pop()
        if is_comment_node(node):
            continue
        if node.child_count == 0:
            out.append((node.start_point.row + 1, (node.type, src[node.start_byte : node.end_byte])))
        else:
            stack.extend(reversed(node.children))
    return out


def differences(old: Tokens, new: Tokens) -> list[int]:
    """Returns the line in the new text of each place where the tokens differ."""
    matcher = difflib.SequenceMatcher(None, [t for _, t in old], [t for _, t in new], autojunk=False)
    return [
        new[min(start, len(new) - 1)][0] if new else 1
        for tag, _, _, start, _ in matcher.get_opcodes()
        if tag != "equal"
    ]


def code_differences(path: str, old: str, new: str) -> list[tuple[int, str]]:
    """Returns each place where the new text differs from the old text in more than comments, as (line, message).
    Python and the languages of tree-sitter compare tokens, and the other kinds compare lines."""
    edits = "the change edits code, not only comments"
    if path.endswith(".py"):
        try:
            old_tokens = python_tokens(old)
        except SyntaxError:
            old_tokens = None
        if old_tokens is not None:
            try:
                return [(line, edits) for line in differences(old_tokens, python_tokens(new))]
            except SyntaxError as err:
                return [(err.lineno or 1, "Python cannot parse the file after the change")]
    elif (lang := ts_language_of(path)) is not None:
        return [(line, edits) for line in differences(treesitter_tokens(old, lang), treesitter_tokens(new, lang))]
    old_lines, new_lines = code_lines(path, old), code_lines(path, new)
    if old_lines is None or new_lines is None:
        return [(1, "Tersely does not read the comments of this kind of file")]
    return [(line, edits) for line in differences(list(old_lines), list(new_lines))]


def code_changes(root: Path, paths: list[str]) -> list[tuple[str, int, str]]:
    """Returns each place where the working tree differs from `HEAD` in more than comments, as (path, line, message).
    `paths` limits the files, and no path means every file of the repository."""
    out: list[tuple[str, int, str]] = []
    fields = git(root, "diff", "HEAD", "--no-renames", "--name-status", "-z", "--", *paths).split("\0")
    for status, path in zip(fields[0::2], fields[1::2], strict=False):
        if status in ("A", "D"):
            out.append((path, 1, "the change adds the file" if status == "A" else "the change deletes the file"))
            continue
        try:
            old = git(root, "show", f"HEAD:{path}")
            new = (root / path).read_text(encoding="utf-8")
        except (UnicodeDecodeError, subprocess.CalledProcessError):
            out.append((path, 1, "the file is not text that Tersely reads"))
            continue
        out.extend((path, line, message) for line, message in code_differences(path, old, new))
    untracked = git(root, "ls-files", "--others", "--exclude-standard", "-z", "--", *paths).split("\0")
    out.extend((path, 1, "the change adds the file") for path in untracked if path)
    return sorted(out)
