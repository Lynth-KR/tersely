# SPDX-License-Identifier: MIT
"""The settings of Tersely for a repository."""

from __future__ import annotations

import re
import subprocess
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from tersely.comments.rules import SEVERITIES, SUPPRESSIBLE


def git_root() -> Path | None:
    try:
        proc = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=False)
    except OSError:
        return None
    if proc.returncode == 0 and proc.stdout.strip():
        return Path(proc.stdout.strip())
    return None


def project_root() -> Path:
    """Returns the folder whose configuration applies.
    In a git repository, it is the root of the repository.
    Outside one, it is the nearest folder at or above the current folder that holds `.tersely.toml` or `pyproject.toml`.
    If there is no such folder, it is the current folder, and the defaults apply."""
    root = git_root()
    if root is not None:
        return root
    here = Path.cwd().resolve()
    for folder in (here, *here.parents):
        if (folder / ".tersely.toml").is_file() or (folder / "pyproject.toml").is_file():
            return folder
    return here


@dataclass(frozen=True)
class Config:
    exclude: list[str] = field(default_factory=list)
    ignore: list[str] = field(default_factory=list)
    trailers: list[str] = field(default_factory=list)
    per_file_ignores: dict[str, list[str]] = field(default_factory=dict)
    # The severity of each rule that the configuration changes.
    severity: dict[str, str] = field(default_factory=dict)
    min_severity: str = "warning"
    line_length: int = 120
    line_tags: list[str] = field(default_factory=list)
    paragraph_tags: list[str] = field(default_factory=list)
    block_ignores: list[str] = field(default_factory=list)
    token_ignores: list[str] = field(default_factory=list)


CONFIG_KEYS = (
    "block-ignores",
    "exclude",
    "ignore",
    "line-length",
    "line-tags",
    "min-severity",
    "paragraph-tags",
    "per-file-ignores",
    "severity",
    "token-ignores",
    "trailers",
)


def string_list(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def load_config(root: Path) -> Config:
    """Reads the settings of Tersely for the repository at `root`.
    The file `.tersely.toml` holds the keys at its top level.
    If it does not exist, the table `[tool.tersely]` of `pyproject.toml` holds them.
    A missing file, table or key gives the default.
    Raise ValueError if the file is not valid TOML, or if a table, a key or a value is wrong.
    An unknown rule ID is a wrong value."""
    own = root / ".tersely.toml"
    path = own if own.is_file() else root / "pyproject.toml"
    if not path.is_file():
        return Config()
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as err:
        raise ValueError(f"{path} is not valid TOML: {err}") from err
    prefix = ""
    if path is not own:
        tool = data.get("tool", {})
        if not isinstance(tool, dict):
            raise ValueError(f"[tool] in {path} must be a table")
        data = tool.get("tersely", {})
        if not isinstance(data, dict):
            raise ValueError(f"[tool.tersely] in {path} must be a table")
        prefix = "[tool.tersely] "
    for key in data:
        if key not in CONFIG_KEYS:
            raise ValueError(f'unknown key "{key}" in {prefix}{path}: the keys are {", ".join(CONFIG_KEYS)}')
    for key in (
        "block-ignores",
        "exclude",
        "ignore",
        "line-tags",
        "paragraph-tags",
        "token-ignores",
        "trailers",
    ):
        if key in data and not string_list(data[key]):
            raise ValueError(f"{prefix}{key} in {path} must be a list of strings")
    for key in ("block-ignores", "token-ignores"):
        for pattern in data.get(key, []):
            try:
                re.compile(pattern)
            except re.error as err:
                raise ValueError(f'invalid regular expression "{pattern}" in {prefix}{key} of {path}: {err}') from err
    for rule in data.get("ignore", []):
        if rule not in SUPPRESSIBLE:
            raise ValueError(f'unknown rule "{rule}" in {prefix}ignore of {path}')
    severity = data.get("severity", {})
    if not isinstance(severity, dict):
        raise ValueError(f"{prefix}severity in {path} must be a table of rule IDs")
    for rule, level in severity.items():
        if rule not in SUPPRESSIBLE:
            raise ValueError(f'unknown rule "{rule}" in {prefix}severity of {path}')
        if level not in SEVERITIES:
            raise ValueError(f"{prefix}severity.{rule} in {path} must be one of {', '.join(SEVERITIES)}")
    min_severity = data.get("min-severity", "warning")
    if min_severity not in SEVERITIES:
        raise ValueError(f"{prefix}min-severity in {path} must be one of {', '.join(SEVERITIES)}")
    line_length = data.get("line-length", 120)
    # TOML reads true as a bool, and bool is a subclass of int.
    if isinstance(line_length, bool) or not isinstance(line_length, int) or line_length < 1:
        raise ValueError(f"{prefix}line-length in {path} must be a positive integer")
    ignores = data.get("per-file-ignores", {})
    if not isinstance(ignores, dict) or not all(string_list(value) for value in ignores.values()):
        raise ValueError(f"{prefix}per-file-ignores in {path} must be a table of lists of rule IDs")
    for glob, rules in ignores.items():
        for rule in rules:
            if rule not in SUPPRESSIBLE:
                raise ValueError(f'unknown rule "{rule}" for "{glob}" in {prefix}per-file-ignores of {path}')
    return Config(
        exclude=data.get("exclude", []),
        ignore=data.get("ignore", []),
        trailers=data.get("trailers", []),
        per_file_ignores=ignores,
        severity=severity,
        min_severity=min_severity,
        line_length=line_length,
        line_tags=[tag.lstrip("@\\") for tag in data.get("line-tags", [])],
        paragraph_tags=[tag.lstrip("@\\") for tag in data.get("paragraph-tags", [])],
        block_ignores=data.get("block-ignores", []),
        token_ignores=data.get("token-ignores", []),
    )
