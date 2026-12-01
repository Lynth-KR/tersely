# SPDX-License-Identifier: MIT
"""The `check` command.
It checks the comments of code files and the Markdown files under one configuration."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

from tersely import markdown
from tersely.comments import findings as comment_findings
from tersely.comments.changes import change, git, readable
from tersely.comments.rules import Finding, rank
from tersely.config import Config, git_root, load_config, project_root
from tersely.output import render
from tersely.paths import files, matches

# The path that means standard input.
STDIN = "-"
HOOK_ADVICE = (
    "\nThese comments break the comment rules of this repository."
    "\nRead the comment rules again, fix each comment, and then end the turn."
    "\nIf a finding is wrong, suppress it with `tersely: ignore[Rule] <reason>` and say so to the user."
)


class UsageError(Exception):
    """A wrong path, configuration or setup, which makes the exit status 2."""


def supported(path: str) -> bool:
    return readable(path) or markdown.is_markdown(path)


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


def targets(root: Path, in_git: bool, given: list[str], exclude: list[str]) -> dict[str, set[int] | None]:
    """Returns each file that the passed files and folders name, with None for "every line".
    No path means the current folder.
    A folder yields its files that Tersely reads and that `exclude` does not name.
    It checks a named file even if git ignores it or it is outside the project.
    If `exclude` names it, or Tersely does not read its kind, it skips the file and prints a note.
    Raise UsageError for a path that does not exist."""
    found: dict[str, set[int] | None] = {}
    for raw in given or ["."]:
        path = Path.cwd() / raw
        if path.is_dir():
            for file in files_under(root, in_git, path.resolve()):
                key = key_of(root, file)
                if supported(key) and not matches(key, exclude):
                    found[key] = None
        elif path.is_file():
            key = key_of(root, path.resolve())
            if matches(key, exclude):
                print(f"note: the configuration excludes {raw}, so it is not checked", file=sys.stderr)
            elif not supported(key):
                print(
                    f"note: Tersely does not read {raw}: it is not Markdown and has no comments that Tersely knows",
                    file=sys.stderr,
                )
            else:
                found[key] = None
        else:
            raise UsageError(f"{raw} does not exist")
    return found


def changed(root: Path, base: str | None, given: list[str], exclude: list[str]) -> dict[str, set[int] | None]:
    """Returns the files of the change and the lines that it adds, within the passed paths if there are any."""
    paths = {
        path: lines for path, lines in change(root, base).items() if supported(path) and not matches(path, exclude)
    }
    if given:
        wanted = targets(root, True, given, exclude)
        paths = {path: lines for path, lines in paths.items() if path in wanted}
    return paths


def vale_of(required: bool) -> tuple[str, Path] | None:
    """Returns the Vale binary and the StylesPath with the Tersely rules.
    If no Vale is available, raise UsageError if `required`, or else return None with a note."""
    from tersely import cli

    vale_bin = cli.find_vale()
    if vale_bin is None:
        if required:
            raise UsageError("vale not found: run `tersely vale sync`, or pass --no-vale")
        print("note: vale not found, so only the structural checks run: run `tersely vale sync`.", file=sys.stderr)
        return None
    return vale_bin, cli.prepare_vale_styles(vale_bin)


def run(
    root: Path,
    paths: dict[str, set[int] | None],
    config: Config,
    vale: tuple[str, Path] | None,
    texts: dict[str, str] | None = None,
) -> list[tuple[str, Finding]]:
    """Returns every finding of the files.
    `texts` gives the text of a path that Tersely does not read from disk.
    Raise RuntimeError if Vale fails."""
    found = comment_findings.check(root, paths, config, vale, texts) + markdown.check(root, paths, config, vale, texts)
    return sorted(found, key=lambda item: (item[0], item[1].line, item[1].column, item[1].rule))


def shown_path(root: Path, key: str) -> str:
    """Returns the path of a file relative to the current folder, as the output shows it."""
    return Path(os.path.relpath(root / key, Path.cwd())).as_posix()


def hook(root: Path, errors: list[str], mode: str) -> int:
    """Reports the errors to an agent.
    If the same errors repeat on consecutive runs of a Claude Code hook, exit 0, so a wrong finding cannot loop."""
    active = False
    if mode == "claude":
        try:
            active = bool(json.loads(sys.stdin.read() or "{}").get("stop_hook_active"))
        except json.JSONDecodeError:
            active = False
    state = root / git(root, "rev-parse", "--git-path", "tersely-comments-hook").strip()
    if not errors:
        state.unlink(missing_ok=True)
        return 0
    report = "\n".join(errors)
    print(report, file=sys.stderr)
    if mode == "claude" and active and state.is_file() and state.read_text(encoding="utf-8") == report:
        return 0
    state.write_text(report, encoding="utf-8")
    print(HOOK_ADVICE, file=sys.stderr)
    return 2 if mode == "claude" else 1


def main(args: argparse.Namespace) -> int:
    git = git_root()
    if args.hook and git is None:
        return 0
    root = project_root()
    try:
        config = load_config(root)
    except ValueError as err:
        if args.hook:
            return hook(root, [f"error: {err}"], args.hook)
        print(f"error: {err}", file=sys.stderr)
        return 2
    config = replace(config, exclude=[*config.exclude, *args.exclude])
    texts: dict[str, str] = {}
    try:
        given = [path for path in args.paths if path != STDIN]
        if args.stdin_filename and STDIN not in args.paths:
            raise UsageError("--stdin-filename needs the path -")
        if STDIN in args.paths:
            if not args.stdin_filename:
                raise UsageError("reading standard input needs --stdin-filename")
            if args.diff or args.base or args.hook:
                raise UsageError("standard input does not go with --diff, --base or --hook")
            texts[key_of(root, (Path.cwd() / args.stdin_filename).resolve())] = sys.stdin.read()
        if args.diff or args.base:
            if git is None:
                raise UsageError("--diff and --base need a git repository")
            paths = changed(root, args.base, given, config.exclude)
        elif texts and not given:
            paths = {}
        else:
            paths = targets(root, git is not None, given, config.exclude)
        paths.update(dict.fromkeys(texts))
        if not paths and not (args.diff or args.base or args.hook):
            print("note: no file to check", file=sys.stderr)
        vale = None if args.no_vale else vale_of(required=not args.hook)
        try:
            found = run(root, paths, config, vale, texts)
        except RuntimeError as err:
            if not args.hook:
                raise UsageError(str(err)) from err
            print(f"note: {err}, so only the structural checks run", file=sys.stderr)
            found = run(root, paths, config, None, texts)
    except (UsageError, subprocess.CalledProcessError) as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    found = [(shown_path(root, path), f) for path, f in found]
    errors = [(path, f) for path, f in found if f.severity == "error"]
    if args.hook:
        # A hook asks the agent to fix the errors only, so it shows no other severity.
        return hook(root, render(errors, "text").splitlines(), args.hook)
    floor = rank(args.min_severity or config.min_severity)
    shown = render([(path, f) for path, f in found if rank(f.severity) >= floor], args.format)
    sys.stdout.write(shown)
    return 1 if errors else 0
