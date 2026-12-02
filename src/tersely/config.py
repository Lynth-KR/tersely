# SPDX-License-Identifier: MIT
"""The settings of Tersely for a repository."""

from __future__ import annotations

import re
import subprocess
import tomllib
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path

from tersely.comments.rules import SEVERITIES, SUPPRESSIBLE
from tersely.paths import kind_path, matches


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
    # The rules that apply, or every rule if the list is empty.
    select: list[str] = field(default_factory=list)
    ignore: list[str] = field(default_factory=list)
    trailers: list[str] = field(default_factory=list)
    per_file_ignores: dict[str, list[str]] = field(default_factory=dict)
    # The severity of each rule that the configuration changes.
    severity: dict[str, str] = field(default_factory=dict)
    min_severity: str = "warning"
    line_length: int = 120
    # A fragment of at most this many words is a finding of `Fragment`.
    fragment_words: int = 3
    line_tags: list[str] = field(default_factory=list)
    paragraph_tags: list[str] = field(default_factory=list)
    block_ignores: list[str] = field(default_factory=list)
    token_ignores: list[str] = field(default_factory=list)
    # The term of the project for each thing, and the other names of the thing that `Terms` reports.
    terms: dict[str, list[str]] = field(default_factory=dict)
    # An extension that Tersely reads in place of each extension of a file, such as `cpp` for `inc`.
    extensions: dict[str, str] = field(default_factory=dict)
    # A version specifier, such as `>=0.0.4`, that the version of Tersely must meet.
    required_version: str = ""
    # The command line can make the directives suppress nothing, to show every finding.
    use_directives: bool = True

    def kind(self, path: str) -> str:
        """Returns the path that sets the kind of the file at `path`, by `extensions`."""
        return kind_path(path, self.extensions)

    def rule_enabled(self, path: str, rule: str) -> bool:
        """Tells whether `rule` applies to the file at `path`, by `select`, `ignore` and `per-file-ignores`.
        The rule `Suppression` always applies."""
        if rule == "Suppression":
            return True
        if (self.select and rule not in self.select) or rule in self.ignore:
            return False
        return not any(rule in rules for glob, rules in self.per_file_ignores.items() if matches(path, [glob]))


CONFIG_KEYS = (
    "block-ignores",
    "exclude",
    "extend",
    "extensions",
    "fragment-words",
    "ignore",
    "line-length",
    "line-tags",
    "min-severity",
    "paragraph-tags",
    "per-file-ignores",
    "required-version",
    "select",
    "severity",
    "terms",
    "token-ignores",
    "trailers",
)


VERSION = re.compile(r"(\d+(?:\.\d+)*)(?:(a|b|rc)(\d+))?(?:\.dev(\d+))?")
SPECIFIER = re.compile(r"\s*(==|!=|>=|<=|>|<)\s*(\S+?)\s*")
COMPARE = {
    "==": lambda a, b: a == b,
    "!=": lambda a, b: a != b,
    ">=": lambda a, b: a >= b,
    "<=": lambda a, b: a <= b,
    ">": lambda a, b: a > b,
    "<": lambda a, b: a < b,
}


def version_key(text: str) -> tuple[tuple[int, ...], tuple[int, int], int]:
    """Returns a key that orders versions as PEP 440 orders a release, a pre-release and a development release.
    Raise `ValueError` if the text is not such a version."""
    found = VERSION.fullmatch(text)
    if found is None:
        raise ValueError(f'"{text}" is not a version, such as 0.0.4')
    release = tuple(int(part) for part in found.group(1).split("."))
    release = release + (0,) * (4 - len(release))
    phases = {"a": 0, "b": 1, "rc": 2}
    phase = (phases[found.group(2)], int(found.group(3))) if found.group(2) else (3, 0)
    # A development release comes before the release that it leads to.
    dev = int(found.group(4)) if found.group(4) is not None else 1 << 30
    return release, phase, dev


def version_meets(version: str, specifier: str) -> bool:
    """Tells whether `version` meets every clause of `specifier`, such as `>=0.0.4,<0.1`.
    Raise `ValueError` if a clause is not a comparison with a version."""
    have = version_key(version)
    for clause in specifier.split(","):
        found = SPECIFIER.fullmatch(clause)
        if found is None:
            raise ValueError(f'"{clause.strip()}" is not a comparison, such as >=0.0.4')
        if not COMPARE[found.group(1)](have, version_key(found.group(2))):
            return False
    return True


def string_list(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def config_file(root: Path) -> Path | None:
    """Returns the file that holds the settings of the repository at `root`, or None if there is none.
    It is `.tersely.toml`, or else `pyproject.toml`."""
    for name in (".tersely.toml", "pyproject.toml"):
        if (root / name).is_file():
            return root / name
    return None


def load_config(root: Path) -> Config:
    """Reads the settings of Tersely for the repository at `root`.
    The file `.tersely.toml` holds the keys at its top level.
    If it does not exist, the table `[tool.tersely]` of `pyproject.toml` holds them.
    A missing file, table or key gives the default.
    Raise `ValueError` if the file is not valid TOML, or if a table, a key or a value is wrong.
    An unknown rule ID is a wrong value."""
    path = config_file(root)
    return Config() if path is None else load_config_file(path)


def folder_config(folder: Path) -> Path | None:
    """Returns the configuration file of a folder: `.tersely.toml`, or a `pyproject.toml` with `[tool.tersely]`."""
    own = folder / ".tersely.toml"
    if own.is_file():
        return own
    pyproject = folder / "pyproject.toml"
    if pyproject.is_file():
        try:
            if read_table(pyproject) is not None:
                return pyproject
        except ValueError:
            return pyproject
    return None


@dataclass
class Resolver:
    """Finds the settings of each file: those of the nearest folder at or above the file, up to the root.
    A fixed configuration, such as the one that `--config` names, applies to every file.
    `adjust` applies the options of the command line to each configuration."""

    root: Path
    fixed: Config | None = None
    adjust: Callable[[Config], Config] = field(default=lambda config: config)
    cache: dict[Path | None, Config] = field(default_factory=dict)
    # The configuration file of each folder that a lookup passed.
    folders: dict[Path, Path | None] = field(default_factory=dict)

    def source(self, key: str) -> Path | None:
        """Returns the configuration file of the file at `key`, a path from the root, or None for the defaults."""
        if self.fixed is not None:
            return None
        return self.folder_source((self.root / key).parent)

    def folder_source(self, folder: Path) -> Path | None:
        """Returns the configuration file of the nearest folder at or above `folder`, up to the root."""
        root = self.root.resolve()
        folder = folder.resolve()
        if not folder.is_relative_to(root):
            folder = root
        if folder not in self.folders:
            found = folder_config(folder)
            if found is None and folder != root:
                found = self.folder_source(folder.parent)
            self.folders[folder] = found
        return self.folders[folder]

    def load(self, source: Path | None) -> Config:
        if source not in self.cache:
            if self.fixed is not None:
                base = self.fixed
            else:
                base = Config() if source is None else load_config_file(source, self.root)
            self.cache[source] = self.adjust(base)
        return self.cache[source]

    def for_path(self, key: str) -> Config:
        """Returns the settings of the file at `key`, a path from the root.
        Raise `ValueError` if its configuration is wrong."""
        return self.load(self.source(key))

    def for_folder(self, folder: Path) -> Config:
        """Returns the settings of a folder, such as the root.
        Raise `ValueError` if its configuration is wrong."""
        return self.load(None if self.fixed is not None else self.folder_source(folder))


def settings(root: Path, path: str | None = None, isolated: bool = False) -> Config:
    """Returns the settings of a command.
    If `isolated` is true, they are the defaults.
    Otherwise, if `path` names a file, they come from that file, or else from the repository at `root`.
    Raise `ValueError` as `load_config` does."""
    if isolated:
        return Config()
    if path:
        return load_config_file(Path(path))
    return Resolver(root).for_folder(root)


def read_table(path: Path) -> tuple[dict[str, object], str] | None:
    """Returns the settings table of a file, and the prefix that names the table in a message.
    A file named `pyproject.toml` holds them in the table `[tool.tersely]`, and any other file at its top level.
    It returns None for a `pyproject.toml` without that table.
    Raise `ValueError` if the file does not exist, is not valid TOML, or holds a table of the wrong type."""
    if not path.is_file():
        raise ValueError(f"{path} does not exist")
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as err:
        raise ValueError(f"{path} is not valid TOML: {err}") from err
    if path.name != "pyproject.toml":
        return data, ""
    tool = data.get("tool", {})
    if not isinstance(tool, dict):
        raise ValueError(f"[tool] in {path} must be a table")
    if "tersely" not in tool:
        return None
    table = tool["tersely"]
    if not isinstance(table, dict):
        raise ValueError(f"[tool.tersely] in {path} must be a table")
    return table, "[tool.tersely] "


def load_config_file(path: Path, root: Path | None = None, depth: int = 0) -> Config:
    """Reads the settings of Tersely from one file.
    A glob of `exclude` and `per-file-ignores` matches a path from the folder of the file, which lies under `root`.
    With `extend`, the file takes the settings of another file, and each key of its own replaces the key of that file.
    Raise `ValueError` as `load_config` does, and if the file does not exist."""
    found = read_table(path)
    if found is None:
        return Config()
    data, prefix = found
    own = parse_config(data, path, prefix)
    folder = path.resolve().parent
    base = ""
    if root is not None and folder != root.resolve() and folder.is_relative_to(root.resolve()):
        base = folder.relative_to(root.resolve()).as_posix() + "/"
    own = replace(
        own,
        exclude=[base + glob for glob in own.exclude],
        per_file_ignores={base + glob: rules for glob, rules in own.per_file_ignores.items()},
    )
    extend = data.get("extend")
    if extend is None:
        return own
    if not isinstance(extend, str):
        raise ValueError(f"{prefix}extend in {path} must be the path of another configuration file")
    if depth >= 10:
        raise ValueError(f"{prefix}extend in {path} goes through more than 10 files")
    parent = load_config_file((path.parent / extend).resolve(), root, depth + 1)
    fields = {key.replace("-", "_") for key in data if key != "extend"}
    return replace(parent, **{name: getattr(own, name) for name in fields})


def parse_config(data: dict[str, object], path: Path, prefix: str) -> Config:
    """Returns the settings of a table, and checks each key and value.
    Raise `ValueError` for an unknown key or a wrong value."""
    for key in data:
        if key not in CONFIG_KEYS:
            raise ValueError(f'unknown key "{key}" in {prefix}{path}: the keys are {", ".join(CONFIG_KEYS)}')
    for key in (
        "block-ignores",
        "exclude",
        "ignore",
        "line-tags",
        "paragraph-tags",
        "select",
        "token-ignores",
        "trailers",
    ):
        if key in data and not string_list(data[key]):
            raise ValueError(f"{prefix}{key} in {path} must be a list of strings")
    for key in ("line-tags", "paragraph-tags"):
        for tag in data.get(key, []):
            if not re.fullmatch(r"[@\\]?[A-Za-z][\w-]*|[A-Za-z][\w-]*:", tag):
                raise ValueError(
                    f'invalid tag "{tag}" in {prefix}{key} of {path}: '
                    'write a name such as "@contract", or a label such as "Returns:"'
                )
    for key in ("block-ignores", "token-ignores"):
        for pattern in data.get(key, []):
            try:
                re.compile(pattern)
            except re.error as err:
                raise ValueError(f'invalid regular expression "{pattern}" in {prefix}{key} of {path}: {err}') from err
    for key in ("ignore", "select"):
        for rule in data.get(key, []):
            if rule not in SUPPRESSIBLE:
                raise ValueError(f'unknown rule "{rule}" in {prefix}{key} of {path}')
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
    fragment_words = data.get("fragment-words", 3)
    if isinstance(fragment_words, bool) or not isinstance(fragment_words, int) or fragment_words < 0:
        raise ValueError(f"{prefix}fragment-words in {path} must be an integer of 0 or more")
    extensions = data.get("extensions", {})
    if not isinstance(extensions, dict) or not all(
        isinstance(key, str) and isinstance(value, str) and re.fullmatch(r"\w+", key) and re.fullmatch(r"\w+", value)
        for key, value in extensions.items()
    ):
        raise ValueError(
            f'{prefix}extensions in {path} must be a table from an extension to an extension, such as inc = "cpp"'
        )
    required = data.get("required-version", "")
    if not isinstance(required, str):
        raise ValueError(f'{prefix}required-version in {path} must be a string, such as ">=0.0.4"')
    if required:
        from tersely.cli import pkg_version

        try:
            meets = version_meets(pkg_version(), required)
        except ValueError as err:
            raise ValueError(f"{prefix}required-version in {path}: {err}") from err
        if not meets:
            raise ValueError(
                f"{prefix}required-version in {path} asks for Tersely {required}, and this is {pkg_version()}"
            )
    terms = data.get("terms", {})
    if not isinstance(terms, dict) or not all(string_list(value) for value in terms.values()):
        raise ValueError(f"{prefix}terms in {path} must be a table from a term to a list of other names")
    seen: set[str] = set()
    for term, others in terms.items():
        for name in [term, *others]:
            if not name.strip():
                raise ValueError(f'an empty name for "{term}" in {prefix}terms of {path}')
        for other in others:
            if other.lower() in seen or other.lower() in (key.lower() for key in terms):
                raise ValueError(
                    f'"{other}" in {prefix}terms of {path} is in two places: name it once, as a term or as another name'
                )
            seen.add(other.lower())
    ignores = data.get("per-file-ignores", {})
    if not isinstance(ignores, dict) or not all(string_list(value) for value in ignores.values()):
        raise ValueError(f"{prefix}per-file-ignores in {path} must be a table of lists of rule IDs")
    for glob, rules in ignores.items():
        for rule in rules:
            if rule not in SUPPRESSIBLE:
                raise ValueError(f'unknown rule "{rule}" for "{glob}" in {prefix}per-file-ignores of {path}')
    return Config(
        exclude=data.get("exclude", []),
        select=data.get("select", []),
        ignore=data.get("ignore", []),
        trailers=data.get("trailers", []),
        per_file_ignores=ignores,
        severity=severity,
        min_severity=min_severity,
        line_length=line_length,
        fragment_words=fragment_words,
        line_tags=[tag.lstrip("@\\") for tag in data.get("line-tags", [])],
        paragraph_tags=[tag.lstrip("@\\") for tag in data.get("paragraph-tags", [])],
        block_ignores=data.get("block-ignores", []),
        token_ignores=data.get("token-ignores", []),
        terms=terms,
        extensions=extensions,
        required_version=required,
    )
