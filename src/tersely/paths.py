# SPDX-License-Identifier: MIT
"""Where the data files of Tersely are, and which files of a repository a check takes."""

from __future__ import annotations

import subprocess
from fnmatch import fnmatchcase
from pathlib import Path


def data_root() -> Path:
    """The folder that holds `vale/` and `ai/`: the packaged data, or the source tree."""
    packaged = Path(__file__).resolve().parent / "data"
    if packaged.is_dir():
        return packaged
    return Path(__file__).resolve().parents[2]


def kind_path(path: str, extensions: dict[str, str] | None) -> str:
    """Returns the path that sets the kind of a file: the path with its extension mapped by `extensions`.
    `extensions` maps an extension, without its dot, to an extension that Tersely reads, such as `inc` to `cpp`."""
    stem, dot, suffix = path.rpartition(".")
    if dot and extensions and suffix in extensions and "/" not in suffix:
        return f"{stem}.{extensions[suffix]}"
    return path


def matches(path: str, patterns: list[str]) -> bool:
    return any(fnmatchcase(path, pat) for pat in patterns)


def files(root: Path, *paths: str) -> list[str]:
    """The files under `paths` that git tracks or lists as new, relative to `root`."""
    cmd = ["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"]
    if paths:
        cmd.extend(["--", *paths])
    proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return [p for p in proc.stdout.split("\0") if p]
