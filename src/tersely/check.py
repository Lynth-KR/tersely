# SPDX-License-Identifier: MIT
"""The `check` command.
It checks the comments of code files and the Markdown files under one configuration."""

from __future__ import annotations

import argparse
import difflib
import json
import os
import subprocess
import sys
from collections.abc import Callable, Iterable
from dataclasses import asdict, replace
from pathlib import Path
from typing import TextIO

from tersely import baseline, fix, markdown
from tersely.comments import changes
from tersely.comments import findings as comment_findings
from tersely.comments.changes import readable
from tersely.comments.rules import SUPPRESSIBLE, Finding, rank
from tersely.config import Config, Resolver, git_root, load_config_file, project_root
from tersely.output import render, render_statistics
from tersely.paths import files, kind_path, matches

# A fix can make a new finding that another fix removes, so the fixes run in rounds, at most this many.
FIX_ROUNDS = 10
# The path that means standard input.
STDIN = "-"


class UsageError(Exception):
    """A wrong path, configuration or setup, which makes the exit status 2."""


def supported(path: str, extensions: dict[str, str] | None = None) -> bool:
    kind = kind_path(path, extensions)
    return readable(kind) or markdown.is_markdown(kind)


def key_of(root: Path, file: Path) -> str:
    """Returns the path of a file relative to the project root, which the globs of the configuration match."""
    return Path(os.path.relpath(file, root)).as_posix()


def files_under(root: Path, in_git: bool, folder: Path) -> list[Path]:
    """Returns the files under a folder.
    Inside a git repository, these are the files that git tracks or lists as new, so .gitignore applies.
    Elsewhere, these are the files under the folder, except those in a folder whose name starts with a dot."""
    if in_git and folder.is_relative_to(root):
        return [root / name for name in files(root, key_of(root, folder))]
    found: list[Path] = []
    for here, folders, names in os.walk(folder):
        folders[:] = sorted(name for name in folders if not name.startswith("."))
        found += [Path(here) / name for name in sorted(names)]
    return found


def targets(
    root: Path,
    in_git: bool,
    given: list[str],
    exclude: list[str],
    extensions: dict[str, str] | None = None,
    config_of: Callable[[str], Config] | None = None,
    warn_ignored: bool = True,
) -> list[str]:
    """Returns each file that the passed files and folders name, once each, in the order of the paths.
    No path means the current folder.
    A folder yields its files that Tersely reads and that `exclude` does not name.
    It checks a named file even if git ignores it or it is outside the project.
    If `exclude` names it, or Tersely does not read its kind, it skips the file.
    Then it prints a note, unless `warn_ignored` is false.
    If the caller gives `config_of`, the settings of each file give its `exclude` and `extensions`.
    Raise `UsageError` for a path that does not exist."""
    found: dict[str, None] = {}

    def excluded(key: str) -> bool:
        return matches(key, config_of(key).exclude if config_of else exclude)

    def readable_kind(key: str) -> bool:
        return supported(key, config_of(key).extensions if config_of else extensions)

    for raw in given or ["."]:
        path = Path.cwd() / raw
        if path.is_dir():
            for file in files_under(root, in_git, path.resolve()):
                key = key_of(root, file)
                if readable_kind(key) and not excluded(key):
                    found[key] = None
        elif path.is_file():
            key = key_of(root, path.resolve())
            if excluded(key):
                note = f"the configuration excludes {raw}, so it is not checked"
            elif not readable_kind(key):
                note = f"Tersely does not read {raw}: it is not Markdown and has no comments that Tersely knows"
            else:
                found[key] = None
                continue
            if warn_ignored:
                print(f"note: {note}", file=sys.stderr)
        else:
            raise UsageError(f"{raw} does not exist")
    return list(found)


def vale_of() -> tuple[str, Path]:
    """Returns the binary of `tersely-vale` and the `StylesPath` with the Tersely rules.
    If no binary is available, raise `UsageError`."""
    from tersely import cli

    vale_bin = cli.find_vale()
    if vale_bin is None:
        raise UsageError(
            "tersely-vale not found: install the wheel of Tersely for your platform,"
            " or run `python3 scripts/build-vale.py` in a checkout of Tersely"
        )
    return vale_bin, cli.prepare_vale_styles(vale_bin)


def run(
    root: Path,
    paths: Iterable[str],
    config: Config | Resolver,
    vale: tuple[str, Path],
    texts: dict[str, str] | None = None,
) -> list[tuple[str, Finding]]:
    """Returns every finding of the files, each under its own settings.
    `texts` gives the text of a path that Tersely does not read from disk.
    Raise `RuntimeError` if Vale fails, and `ValueError` if a configuration is wrong."""
    resolver = config if isinstance(config, Resolver) else Resolver(root, fixed=config)
    groups: dict[Path | None, list[str]] = {}
    for key in paths:
        groups.setdefault(resolver.source(key), []).append(key)
    found: list[tuple[str, Finding]] = []
    for source, group in groups.items():
        settings_of_group = resolver.load(source)
        found += comment_findings.check(root, group, settings_of_group, vale, texts)
        found += markdown.check(root, group, settings_of_group, vale, texts)
    return sorted(found, key=lambda item: (item[0], item[1].line, item[1].column, item[1].rule))


def shown_path(root: Path, key: str) -> str:
    """Returns the path of a file relative to the current folder, as the output shows it."""
    return Path(os.path.relpath(root / key, Path.cwd())).as_posix()


def rule_list(values: list[str], option: str) -> list[str]:
    """Returns the rule IDs of an option that can repeat and that separates its rules with commas.
    Raise `UsageError` for an unknown rule ID."""
    rules = [name.strip() for value in values for name in value.split(",") if name.strip()]
    for rule in rules:
        if rule not in SUPPRESSIBLE:
            raise UsageError(f'{option} names "{rule}", which is not a rule ID: see `tersely rules`')
    return rules


def with_arguments(config: Config, args: argparse.Namespace) -> Config:
    """Returns the configuration with the options of the command line applied.
    `--select` replaces `select`, and `--exclude` and `--ignore` add to `exclude` and `ignore`."""
    selected = rule_list(args.select, "--select")
    return replace(
        config,
        exclude=[*config.exclude, *args.exclude],
        select=selected or config.select,
        ignore=[*config.ignore, *rule_list(args.ignore, "--ignore")],
        use_directives=not args.ignore_directives,
    )


def main(args: argparse.Namespace) -> int:
    if args.comments_only:
        return comments_only(args)
    git = git_root()
    root = project_root()
    try:
        with_arguments(Config(), args)
    except UsageError as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    try:
        fixed = Config() if args.isolated else (load_config_file(Path(args.config), root) if args.config else None)
        resolver = Resolver(root, fixed, adjust=lambda found: with_arguments(found, args))
        config = resolver.for_folder(root)
        if args.show_settings:
            given = [path for path in args.paths if path != STDIN]
            key = key_of(root, (Path.cwd() / given[0]).resolve()) if given else None
            shown = resolver.for_path(key) if key else config
            if args.config or args.isolated:
                source = args.config
            else:
                source = resolver.source(key) if key else resolver.folder_source(root)
            print(json.dumps({"file": str(source) if source else None, **asdict(shown)}, indent=2))
            return 0
    except ValueError as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    texts: dict[str, str] = {}
    try:
        given = [path for path in args.paths if path != STDIN]
        if args.stdin_filename and STDIN not in args.paths:
            raise UsageError("--stdin-filename needs the path -")
        if STDIN in args.paths:
            if not args.stdin_filename:
                raise UsageError("reading standard input needs --stdin-filename")
            texts[key_of(root, (Path.cwd() / args.stdin_filename).resolve())] = sys.stdin.read()
        if texts and not given:
            paths = []
        else:
            paths = targets(
                root,
                git is not None,
                given,
                config.exclude,
                config.extensions,
                resolver.for_path,
                not args.no_warn_ignored,
            )
        paths += [key for key in texts if key not in paths]
        if args.show_files:
            sys.stdout.write("".join(shown_path(root, key) + "\n" for key in sorted(paths)))
            return 0
        fixing = args.fix or args.fix_dry_run
        if args.unsafe_fixes and not fixing:
            raise UsageError("--unsafe-fixes needs --fix or --fix-dry-run")
        if not paths and not args.no_warn_ignored:
            print("note: no file to check", file=sys.stderr)
        try:
            vale = vale_of()
            if fixing:
                found, fixed = fix_all(root, paths, resolver, vale, texts, args.unsafe_fixes)
            else:
                found, fixed = run(root, paths, resolver, vale, texts), {}
            found, unpruned = suppress(root, args, found, set(paths))
        except RuntimeError as err:
            raise UsageError(str(err)) from err
    except (UsageError, ValueError, subprocess.CalledProcessError) as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    if args.fix_dry_run:
        diff = "".join(
            line
            for path, (old, new) in sorted(fixed.items())
            for line in difflib.unified_diff(
                old.splitlines(keepends=True), new.splitlines(keepends=True), f"a/{path}", f"b/{path}"
            )
        )
        sys.stdout.write(diff)
        return 1 if diff else 0
    output = sys.stdout
    for path, (_, new) in sorted(fixed.items()):
        if path in texts:
            # A fix of standard input goes to standard output, so the findings go to standard error.
            sys.stdout.write(new)
            output = sys.stderr
        else:
            (root / path).write_text(new, encoding="utf-8", newline="")
    if args.fix:
        print(f"note: --fix changed {len(fixed)} file{'s' if len(fixed) != 1 else ''}", file=sys.stderr)
        if STDIN in args.paths and not fixed:
            sys.stdout.write(next(iter(texts.values())))
            output = sys.stderr
    found = [(shown_path(root, path), f) for path, f in found]
    if unpruned and not args.pass_on_unpruned_suppressions:
        for key, rule, recorded, now in unpruned:
            print(
                f"error: {shown_path(root, key)}: the suppressions file records {recorded} {rule}, and {now} remain",
                file=sys.stderr,
            )
        print("error: run `tersely check --prune-suppressions` to update the suppressions file", file=sys.stderr)
        report(found, args, config, output)
        return 2
    return report(found, args, config, output)


def comments_only(args: argparse.Namespace) -> int:
    """Reports each place where the working tree differs from `HEAD` in more than comments.
    The repository is the one that holds the first path, or the current folder."""
    writing = {
        "--fix": args.fix,
        "--fix-dry-run": args.fix_dry_run,
        "--unsafe-fixes": args.unsafe_fixes,
        "--suppress-all": args.suppress_all,
        "--suppress-rule": args.suppress_rule,
        "--prune-suppressions": args.prune_suppressions,
        "--show-settings": args.show_settings,
        "--show-files": args.show_files,
    }
    clashes = [name for name, value in writing.items() if value]
    if STDIN in args.paths:
        clashes.append("-")
    if clashes:
        print(f"error: --comments-only does not go with {', '.join(clashes)}", file=sys.stderr)
        return 2
    start = Path(args.paths[0]) if args.paths else Path.cwd()
    folder = start if start.is_dir() else start.parent
    try:
        root = Path(changes.git(folder, "rev-parse", "--show-toplevel").strip())
        if not changes.has_head(root):
            raise UsageError(f"{root} has no commit to compare with")
        paths = [key_of(root, Path(path).resolve()) for path in args.paths]
        found = changes.code_changes(root, [path for path in paths if path != "."])
    except (OSError, subprocess.CalledProcessError):
        print(f"error: {folder} is not in a git repository", file=sys.stderr)
        return 2
    except UsageError as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    for path, line, message in found:
        print(f"{path}:{line}: {message}")
    return 1 if found else 0


def suppress(
    root: Path, args: argparse.Namespace, found: list[tuple[str, Finding]], checked: set[str]
) -> tuple[list[tuple[str, Finding]], list[tuple[str, str, int, int]]]:
    """Records, prunes and applies the suppressions file, as the options ask.
    Returns the findings that remain, and each entry that records more errors than remain.
    Raise `ValueError` if the suppressions file is not valid."""
    location = Path(args.suppressions_location) if args.suppressions_location else root / baseline.DEFAULT_FILE
    table = baseline.load(location)
    rules = set(rule_list(args.suppress_rule, "--suppress-rule"))
    if args.suppress_all or rules:
        table = baseline.record(table, found, checked, None if args.suppress_all else rules)
        baseline.save(location, table)
        print(f"note: {location.name} records the errors of {len(checked)} files", file=sys.stderr)
    if args.prune_suppressions:
        table = baseline.prune(table, found, checked)
        baseline.save(location, table)
    if not table:
        return found, []
    return baseline.apply(found, table, checked)


def fix_all(
    root: Path,
    paths: Iterable[str],
    resolver: Resolver,
    vale: tuple[str, Path],
    texts: dict[str, str],
    unsafe: bool,
) -> tuple[list[tuple[str, Finding]], dict[str, tuple[str, str]]]:
    """Fixes the findings in rounds, until a round changes nothing, and returns the findings that remain.
    It also returns the old and the new text of each file that the fixes change.
    It changes no file on disk."""
    current = dict(texts)
    old: dict[str, str] = {}
    found = run(root, paths, resolver, vale, current)
    for _ in range(FIX_ROUNDS):
        by_path: dict[str, list[Finding]] = {}
        for path, finding in found:
            by_path.setdefault(path, []).append(finding)
        changed_any = False
        for path, items in by_path.items():
            text = current.get(path)
            if text is None:
                # `Path.read_text` takes `newline` only from Python 3.13, and Tersely runs on 3.11.
                with (root / path).open(encoding="utf-8", newline="") as file:
                    text = file.read()
            new = fix.apply(text, fix.edits_of(path, text, items, resolver.for_path(path), unsafe, vale))
            if new != text:
                old.setdefault(path, text)
                current[path] = new
                changed_any = True
        if not changed_any:
            break
        found = run(root, paths, resolver, vale, current)
    return found, {path: (text, current[path]) for path, text in old.items()}


def report(
    found: list[tuple[str, Finding]], args: argparse.Namespace, config: Config, output: TextIO = sys.stdout
) -> int:
    """Writes the findings of the severity `min-severity` and above, or their numbers, and returns the exit status.
    The status is 1 if an error remains or if the warnings pass `--max-warnings`, unless the command line has
    `--exit-zero`."""
    floor = rank(args.min_severity or config.min_severity)
    shown = [(path, f) for path, f in found if rank(f.severity) >= floor]
    text = render_statistics(shown, args.format) if args.statistics else render(shown, args.format)
    if args.output_file:
        Path(args.output_file).write_text(text, encoding="utf-8")
    else:
        output.write(text)
    warnings = sum(f.severity == "warning" for _, f in found)
    failed = any(f.severity == "error" for _, f in found) or (
        args.max_warnings is not None and warnings > args.max_warnings
    )
    return 0 if args.exit_zero or not failed else 1
