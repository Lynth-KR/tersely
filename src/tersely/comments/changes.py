# SPDX-License-Identifier: MIT
"""The files and the lines that a change touches."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from tersely.comments.extract import matches, syntax_of, ts_language_of


def files(root: Path, *paths: str) -> list[str]:
    cmd = ["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"]
    if paths:
        cmd.extend(["--", *paths])
    proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return [p for p in proc.stdout.split("\0") if p]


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


def change(root: Path, base: str | None) -> dict[str, set[int] | None]:
    """A new file maps to None, because each of its lines is added."""
    if base and has_head(root):
        start = git(root, "merge-base", base, "HEAD").strip()
    elif has_head(root):
        start = "HEAD"
    else:
        start = EMPTY_TREE
    added: dict[str, set[int] | None] = {}
    new = git(root, "-c", "diff.relative=false", "diff", "--name-only", "--diff-filter=A", "-z", start).split("\0")
    untracked = git(root, "ls-files", "--others", "--exclude-standard", "-z").split("\0")
    for path in [*new, *untracked]:
        if path:
            added[path] = None
    path = None
    diff_out = git(
        root,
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


def readable(path: str, exclude: list[str] | None = None) -> bool:
    return not matches(path, exclude or []) and (
        path.endswith(".py") or ts_language_of(path) is not None or syntax_of(path) is not None
    )


def expand(root: Path, given: list[str], exclude: list[str]) -> dict[str, set[int] | None]:
    """Returns the readable files that the passed files and folders name.
    Raise ValueError for a path outside the repository, and for a path with no tracked or new file."""
    root_resolved = root.resolve()
    found: list[str] = []
    for raw_path in given:
        p = Path(raw_path)
        resolved = p.resolve() if p.is_absolute() else (Path.cwd() / p).resolve()
        try:
            rel = str(resolved.relative_to(root_resolved))
        except ValueError:
            raise ValueError(f"{raw_path} is outside the repository") from None
        named = files(root, rel)
        if not named:
            raise ValueError(f"{raw_path} names no file that git tracks or lists as new")
        found += [name for name in named if readable(name, exclude)]
    return dict.fromkeys(found)
