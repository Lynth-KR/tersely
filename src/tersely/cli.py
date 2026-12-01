# SPDX-License-Identifier: MIT
"""Unified CLI for tersely: sync Vale, lint comments/prose, check commit messages, or initialize a project."""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import urllib.request
import zipfile
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from tersely import config
from tersely.paths import data_root, files, matches

VALE_VERSION = "3.29.0"
VALE_SHA256 = {
    "vale_3.29.0_Linux_64-bit.tar.gz": "00356ae1bacd1160aa415664f3ed0d34ce9ef5319c61d31123a97366ea1a2f64",
    "vale_3.29.0_Linux_arm64.tar.gz": "ffff63b3aaf97ca3c7e0a0c5226a8ddf7c21f21f1695e40461b0037d2189ba74",
    "vale_3.29.0_macOS_64-bit.tar.gz": "5c983d634074ea0a7a9b40e6450dff1035f2b406a3f79b130ec4cddd8ff14675",
    "vale_3.29.0_macOS_arm64.tar.gz": "62b0eb911aa9255ad4520afa5284d0b8a27f11eea5ffe40390a1eaaca9baab73",
    "vale_3.29.0_Windows_64-bit.zip": "5977efcb833248b69c870759c74d368cdaf8845103ac59b986cad1467affc1a0",
    "vale_3.29.0_Windows_arm64.zip": "139641ed5ef31b6a4b05b93570aa1be4246e64816c55fe20724abd07821d2c7c",
}
PLATFORMS = ("claude", "codex", "antigravity")
DEFAULT_REVIEWER_MODELS = {
    "claude": "haiku",
    "codex": "gpt-6-luna",
    "antigravity": "inherit",
}
DEFAULT_REASONING_EFFORT = {
    "codex": "low",
}
STOP_HOOK_ARGS = "lint comments --hook claude"


def pkg_version() -> str:
    """Return the version of Tersely.
    If Tersely is not installed, read `[project] version` from the `pyproject.toml` of the source.
    Raise RuntimeError if neither gives a version."""
    try:
        return version("tersely")
    except PackageNotFoundError:
        pass
    path = data_root() / "pyproject.toml"
    try:
        found = tomllib.loads(path.read_text(encoding="utf-8"))["project"]["version"]
    except (OSError, KeyError, TypeError, tomllib.TOMLDecodeError) as err:
        raise RuntimeError(f"cannot find the version of tersely: it is not installed, and {path} has none") from err
    if not isinstance(found, str):
        raise RuntimeError(f"cannot find the version of tersely: [project] version in {path} is not a string")
    return found


def vale_cache_dir() -> Path:
    base = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    return base / "tersely" / "vale" / VALE_VERSION


def cached_vale_bin() -> Path:
    exe = "vale.exe" if platform.system() == "Windows" else "vale"
    return vale_cache_dir() / exe


def find_vale() -> str | None:
    on_path = shutil.which("vale")
    if on_path:
        return on_path
    cached = cached_vale_bin()
    if cached.is_file():
        return str(cached)
    return None


def vale_platform_asset() -> tuple[str, str]:
    sys_name = platform.system()
    machine = platform.machine().lower()
    if machine in ("x86_64", "amd64"):
        arch = "64-bit"
    elif machine in ("arm64", "aarch64"):
        arch = "arm64"
    else:
        raise RuntimeError(f"unsupported architecture for Vale download: {sys_name} {machine}")
    if sys_name == "Linux":
        return f"vale_{VALE_VERSION}_Linux_{arch}.tar.gz", "tar.gz"
    if sys_name == "Darwin":
        return f"vale_{VALE_VERSION}_macOS_{arch}.tar.gz", "tar.gz"
    if sys_name == "Windows":
        return f"vale_{VALE_VERSION}_Windows_{arch}.zip", "zip"
    raise RuntimeError(f"unsupported platform for Vale download: {sys_name} {machine}")


def install_vale(force: bool = False) -> Path:
    dest = cached_vale_bin()
    if dest.is_file() and not force:
        return dest
    asset, kind = vale_platform_asset()
    expected_sha = VALE_SHA256[asset]
    url = f"https://github.com/errata-ai/vale/releases/download/v{VALE_VERSION}/{asset}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    # Stage next to dest, so the final replace stays on one filesystem and is atomic.
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        tmp_dir = Path(tmp)
        archive = tmp_dir / asset
        with urllib.request.urlopen(url, timeout=30) as resp:
            data = resp.read()
        actual_sha = hashlib.sha256(data).hexdigest()
        if actual_sha != expected_sha:
            raise RuntimeError(f"SHA-256 mismatch for {asset}: expected {expected_sha}, got {actual_sha}")
        archive.write_bytes(data)
        exe_name = "vale.exe" if kind == "zip" else "vale"
        if kind == "tar.gz":
            with tarfile.open(archive, "r:gz") as tf:
                if sys.version_info >= (3, 12):
                    tf.extract(exe_name, path=tmp_dir, filter="data")
                else:
                    tf.extract(exe_name, path=tmp_dir)
        else:
            with zipfile.ZipFile(archive) as zf:
                zf.extract(exe_name, path=tmp_dir)
        staged = tmp_dir / exe_name
        if platform.system() != "Windows":
            staged.chmod(0o755)
        staged.replace(dest)
    return dest


def vale_ini_text(styles_path: str, min_alert_level: str, packages: str | None = None) -> str:
    """Returns a `.vale.ini` that checks the documents with the Tersely rules.
    Tersely reads the comments of code files itself, so the file has no section for them."""
    pkg_line = f"Packages = {packages}\n" if packages else ""
    return (
        f"StylesPath = {styles_path}\nMinAlertLevel = {min_alert_level}\n{pkg_line}\n[*.md]\nBasedOnStyles = Tersely\n"
    )


def prepare_vale_styles(vale_bin: str) -> Path:
    """Returns a StylesPath that holds the Tersely rules."""
    styles = vale_cache_dir() / "styles"
    styles.mkdir(parents=True, exist_ok=True)
    install_rules(data_root() / "vale" / "Tersely", styles / "Tersely")
    return styles


def tree_digest(folder: Path) -> str:
    digest = hashlib.sha256()
    for file in sorted(path for path in folder.rglob("*") if path.is_file()):
        digest.update(file.relative_to(folder).as_posix().encode("utf-8") + b"\0" + file.read_bytes())
    return digest.hexdigest()


def install_rules(source: Path, rules: Path) -> None:
    """Put a copy of the Tersely rules at `rules`, if the copy there differs from `source`.
    Another run of Tersely can read `rules` at the same time.
    So the new copy is staged next to it and moved in by a rename, and an equal copy is left as it is."""
    digest = tree_digest(source)
    stamp = rules / ".digest"
    if stamp.is_file() and stamp.read_text(encoding="utf-8") == digest:
        return
    rules.parent.mkdir(parents=True, exist_ok=True)
    staged = Path(tempfile.mkdtemp(prefix=".Tersely-new-", dir=rules.parent))
    shutil.copytree(source, staged, dirs_exist_ok=True)
    (staged / ".digest").write_text(digest, encoding="utf-8")
    retired = Path(tempfile.mkdtemp(prefix=".Tersely-old-", dir=rules.parent))
    with contextlib.suppress(FileNotFoundError):
        rules.rename(retired / rules.name)
    try:
        staged.rename(rules)
    except OSError:
        # Another run moved its own copy in first, and that copy is the same.
        shutil.rmtree(staged, ignore_errors=True)
    shutil.rmtree(retired, ignore_errors=True)


def render_skill(template: str, platform_name: str, model: str) -> str:
    if platform_name == "claude":
        step = (
            f"   - Start the `comment-reviewer` subagent with `model: {model}` and the template below.\n"
            "     If Tersely is installed as a plugin, start `tersely:comment-reviewer` instead.\n"
            "     Its cost is small, so it needs no separate approval."
        )
    else:
        step = (
            "   - If a `comment-reviewer` subagent is available, start it with the template below.\n"
            "     Otherwise, read the rule files again and do a second full pass over the batch."
        )
    return template.replace("{{REVIEWER_STEP}}", step)


def skill_dest(platform_name: str, skill_name: str) -> Path:
    """Return the path of a skill under the project root.
    Codex and Antigravity read the same file, so they share one path."""
    folder = ".claude" if platform_name == "claude" else ".agents"
    return Path(folder) / "skills" / skill_name / "SKILL.md"


def agent_dest(platform_name: str, agent_name: str) -> Path:
    """Return the path of a subagent file under the project root."""
    if platform_name == "codex":
        return Path(".codex") / "agents" / f"{agent_name}.toml"
    folder = ".claude" if platform_name == "claude" else ".agents"
    return Path(folder) / "agents" / f"{agent_name}.md"


def toml_basic_string(text: str) -> str:
    """Return `text` as a TOML basic string on one line."""
    out: list[str] = []
    for ch in text:
        if ch in '"\\':
            out.append("\\" + ch)
        elif ord(ch) < 0x20 or ord(ch) == 0x7F:
            out.append({"\n": "\\n", "\t": "\\t", "\r": "\\r"}.get(ch, f"\\u{ord(ch):04x}"))
        else:
            out.append(ch)
    return '"' + "".join(out) + '"'


def toml_multiline_string(text: str) -> str:
    """Return `text` as a TOML multi-line basic string that starts on its own line."""
    out: list[str] = []
    for ch in text:
        if ch == "\\":
            out.append("\\\\")
        elif ch == "\n" or ch == "\t":
            out.append(ch)
        elif ord(ch) < 0x20 or ord(ch) == 0x7F:
            out.append("\\r" if ch == "\r" else f"\\u{ord(ch):04x}")
        else:
            out.append(ch)
    body = "".join(out).replace('"""', '""\\"')
    if body.endswith('"'):
        body = body[:-1] + '\\"'
    return '"""\n' + body + '"""'


def split_agent_template(template: str) -> tuple[dict[str, str], str]:
    """Split the template of an agent into the keys of its frontmatter and its body."""
    parts = template.split("---\n", 2)
    if len(parts) != 3 or parts[0] != "":
        raise ValueError("the agent template has no frontmatter")
    keys: dict[str, str] = {}
    for line in parts[1].splitlines():
        key, _, value = line.partition(":")
        keys[key.strip()] = value.strip()
    return keys, parts[2].lstrip("\n")


def render_agent(template: str, platform_name: str, model: str, effort: str | None = None) -> str:
    """Render the reviewer agent for a platform.
    Claude and Antigravity get Markdown with the model set.
    The Antigravity copy has no `tools` key, because its format is not documented.
    Codex gets a TOML file with the body as `developer_instructions`.
    A Codex file cannot make the agent read-only, so the body must forbid edits."""
    if platform_name == "codex":
        keys, body = split_agent_template(template)
        effort = effort or DEFAULT_REASONING_EFFORT["codex"]
        return (
            f"name = {toml_basic_string(keys['name'])}\n"
            f"description = {toml_basic_string(keys['description'])}\n"
            f"model = {toml_basic_string(model)}\n"
            f"model_reasoning_effort = {toml_basic_string(effort)}\n"
            f"developer_instructions = {toml_multiline_string(body)}\n"
        )
    lines: list[str] = []
    for line in template.splitlines(keepends=True):
        if line.startswith("model:"):
            lines.append(f"model: {model}\n")
        elif not (line.startswith("tools:") and platform_name == "antigravity"):
            lines.append(line)
    return "".join(lines)


def stop_hook_command(tersely_version: str) -> str:
    return f"uvx tersely@{tersely_version} {STOP_HOOK_ARGS}"


def stop_hook_entry(tersely_version: str) -> dict[str, object]:
    return {"hooks": [{"type": "command", "command": stop_hook_command(tersely_version)}]}


def is_tersely_hook(command: object) -> bool:
    return isinstance(command, str) and command.startswith("uvx tersely@") and command.endswith(STOP_HOOK_ARGS)


def detect_indent(text: str) -> str | int:
    """Return the indent of the first indented line, or 2 if no line is indented."""
    match = re.search(r"^([ \t]+)\S", text, re.MULTILINE)
    return match.group(1) if match else 2


def merge_stop_hook(settings_path: Path, tersely_version: str) -> str:
    """Add the Stop hook to a settings file and keep every other key and hook.
    A hook of Tersely with another version gets the new command in place.
    The file never holds two hooks of Tersely.
    Raise ValueError if the file holds bad settings."""
    command = stop_hook_command(tersely_version)
    settings: object = {}
    indent: str | int = 2
    created = not settings_path.is_file()
    if not created:
        text = settings_path.read_text(encoding="utf-8")
        indent = detect_indent(text)
        try:
            settings = json.loads(text)
        except json.JSONDecodeError as err:
            raise ValueError(f"{settings_path} is not valid JSON ({err}); it is not changed") from err
    if not isinstance(settings, dict):
        raise ValueError(f"{settings_path} does not hold a JSON object; it is not changed")
    hooks = settings.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise ValueError(f'"hooks" of {settings_path} is not an object; it is not changed')
    stops = hooks.setdefault("Stop", [])
    if not isinstance(stops, list):
        raise ValueError(f'"hooks.Stop" of {settings_path} is not a list; it is not changed')
    changed = False
    found = False
    kept: list[object] = []
    for group in stops:
        inner = group.get("hooks") if isinstance(group, dict) else None
        if not isinstance(inner, list):
            kept.append(group)
            continue
        entries: list[object] = []
        for hook in inner:
            if not isinstance(hook, dict) or not is_tersely_hook(hook.get("command")):
                entries.append(hook)
            elif not found:
                found = True
                if hook["command"] != command:
                    hook["command"] = command
                    changed = True
                entries.append(hook)
            else:
                changed = True
        if entries or not inner:
            group["hooks"] = entries
            kept.append(group)
    if not found:
        kept.append(stop_hook_entry(tersely_version))
    elif not changed:
        return "skipped (hook exists)"
    status = "updated" if found else "merged"
    stops[:] = kept
    settings_path.parent.mkdir(parents=True, exist_ok=True)
    settings_path.write_text(json.dumps(settings, indent=indent, ensure_ascii=False) + "\n", encoding="utf-8")
    return "created" if created else status


def run_lint_comments(args: argparse.Namespace) -> int:
    from tersely.comments import main as comments_main

    comments_argv: list[str] = []
    if getattr(args, "all", False):
        comments_argv.append("--all")
    if getattr(args, "base", None):
        comments_argv.extend(["--base", args.base])
    for pat in getattr(args, "exclude", []):
        comments_argv.extend(["--exclude", pat])
    if getattr(args, "hook", None):
        comments_argv.extend(["--hook", args.hook])
    if getattr(args, "no_vale", False):
        comments_argv.append("--no-vale")
    if getattr(args, "list_rules", False):
        comments_argv.append("--list-rules")
    comments_argv.extend(getattr(args, "paths", []))

    old_argv = sys.argv
    try:
        sys.argv = ["lint-comments", *comments_argv]
        return comments_main.main()
    finally:
        sys.argv = old_argv


VALE_BATCH = 1000


def vale_targets(given: list[str]) -> list[str]:
    """Returns the paths that `lint vale` passes to Vale.
    In a git repository, a folder becomes the files under it that git tracks or lists as new.
    It omits the files that `exclude` of the configuration names.
    Raise ValueError if the configuration is wrong."""
    root = config.git_root()
    if root is None:
        return given or ["."]
    exclude = config.load_config(root).exclude
    inside, outside = [], []
    for raw in given or ["."]:
        relative = os.path.relpath(Path(raw).resolve(), root)
        (outside if relative.startswith("..") else inside).append(relative)
    names = files(root, *inside) if inside else []
    return [*outside, *(os.path.relpath(root / name) for name in names if not matches(name, exclude))]


def run_vale(cmd: list[str], targets: list[str]) -> int:
    """Runs Vale on the targets in batches, so a long list does not pass the limit of a command line."""
    failed = False
    for start in range(0, len(targets), VALE_BATCH):
        failed |= subprocess.run([*cmd, *targets[start : start + VALE_BATCH]], check=False).returncode != 0
    return 1 if failed else 0


def run_lint_vale(args: argparse.Namespace) -> int:
    vale_bin = find_vale()
    if not vale_bin:
        print("error: vale not found; run `tersely vale sync` first.", file=sys.stderr)
        return 1
    try:
        targets = vale_targets(getattr(args, "paths", []))
    except ValueError as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    if not targets:
        return 0
    local_ini = Path(".vale.ini")
    if local_ini.is_file() and "Tersely" in local_ini.read_text(encoding="utf-8", errors="ignore"):
        cmd = [vale_bin]
        if getattr(args, "min_alert_level", None):
            cmd.extend(["--minAlertLevel", args.min_alert_level])
        return run_vale(cmd, targets)

    vale_styles = prepare_vale_styles(vale_bin)
    level = getattr(args, "min_alert_level", None) or "error"
    with tempfile.TemporaryDirectory() as tmp:
        ini_path = Path(tmp) / ".vale.ini"
        ini_path.write_text(vale_ini_text(str(vale_styles), level), encoding="utf-8")
        return run_vale([vale_bin, "--config", str(ini_path)], targets)


def cmd_lint_all(args: argparse.Namespace) -> int:
    rc_comments = run_lint_comments(args)
    if getattr(args, "hook", None) or getattr(args, "no_vale", False) or not find_vale():
        return rc_comments
    rc_vale = run_lint_vale(args)
    return 1 if (rc_comments != 0 or rc_vale != 0) else 0


def cmd_vale_sync(args: argparse.Namespace) -> int:
    vale_bin = find_vale()
    if not vale_bin or args.force:
        vale_bin = str(install_vale(force=args.force))
        print(f"vale: installed at {vale_bin}")
    else:
        print(f"vale: using {vale_bin}")
    prepare_vale_styles(vale_bin)
    if Path(".vale.ini").is_file():
        return subprocess.run([vale_bin, "sync"], check=False).returncode
    return 0


def write_if_missing(dest: Path, content: str, force: bool) -> str:
    if dest.exists() and not force:
        return "skipped (exists)"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(content, encoding="utf-8")
    return "written"


def cmd_init(args: argparse.Namespace) -> int:
    if args.agent == "all" and args.reviewer_model:
        print("error: --reviewer-model needs one platform; run `init` once per --agent", file=sys.stderr)
        return 1
    root = Path(args.dir).resolve()
    src_data = data_root()
    platforms = list(PLATFORMS) if args.agent == "all" else [args.agent]

    exit_code = 0
    if "claude" in platforms and not args.no_hook:
        settings = root / ".claude" / "settings.json"
        try:
            status = merge_stop_hook(settings, pkg_version())
        except (ValueError, RuntimeError) as err:
            print(f"error: {err}", file=sys.stderr)
            exit_code = 1
        else:
            print(f"{settings.relative_to(root)}: {status}")

    skill_tpl = (src_data / "ai" / "skills" / "tersely" / "SKILL.md").read_text(encoding="utf-8")
    agent_tpl = (src_data / "ai" / "agents" / "comment-reviewer.md").read_text(encoding="utf-8")
    written: set[Path] = set()
    for p_name in platforms:
        model = args.reviewer_model or DEFAULT_REVIEWER_MODELS[p_name]
        files = {
            skill_dest(p_name, "tersely"): render_skill(skill_tpl, p_name, model),
            agent_dest(p_name, "comment-reviewer"): render_agent(agent_tpl, p_name, model),
        }
        for rel, content in files.items():
            if rel in written:
                continue
            written.add(rel)
            print(f"{rel}: {write_if_missing(root / rel, content, args.force)}")

    if not args.no_vale_ini:
        vale_ini = root / ".vale.ini"
        ini_content = vale_ini_text(
            "styles",
            "warning",
            "https://github.com/Lynth-KR/tersely/releases/latest/download/Tersely.zip",
        )
        print(f".vale.ini: {write_if_missing(vale_ini, ini_content, args.force)}")
    return exit_code


def git_trailers(lines: list[str]) -> set[str]:
    """Returns the trailers that git finds in the message, each unfolded onto one line.
    Returns no trailer if git is not available."""
    try:
        proc = subprocess.run(
            ["git", "interpret-trailers", "--parse"],
            input="\n".join(lines) + "\n",
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return set()
    if proc.returncode != 0:
        return set()
    return {line.rstrip() for line in proc.stdout.splitlines() if line.strip()}


DEFAULT_TRAILER_KEYS = frozenset(
    key.lower()
    for key in ("Change-Id", "Fixes", "Closes", "Resolves", "Refs", "See-also", "Cc", "Bug", "Link", "Issue", "Ticket")
)


def is_known_trailer_key(key: str, extra: frozenset[str]) -> bool:
    """A key is known if it ends in `-by`, is in the default list, or is in the configured keys.
    The comparison ignores case, and `extra` holds lower case keys."""
    lowered = key.strip().lower()
    return lowered.endswith("-by") or lowered in DEFAULT_TRAILER_KEYS or lowered in extra


def strip_trailers(lines: list[str], extra: frozenset[str] = frozenset()) -> list[str]:
    """Removes the trailers from the last paragraph of the message.
    A line is a trailer if git reports it as one and its key is known.
    A continuation line stays with its trailer."""
    if "" not in lines:
        return lines
    trailers = git_trailers(lines)
    if not trailers:
        return lines
    start = len(lines) - lines[::-1].index("")
    entries: list[list[str]] = []
    for line in lines[start:]:
        if line[:1] in (" ", "\t") and entries:
            entries[-1].append(line)
        else:
            entries.append([line])

    def is_trailer(entry: list[str]) -> bool:
        return " ".join(part.strip() for part in entry) in trailers and is_known_trailer_key(
            entry[0].partition(":")[0], extra
        )

    kept = [e for e in entries if not is_trailer(e)]
    rest = lines[:start] + [line for e in kept for line in e]
    while rest and not rest[-1].strip():
        rest.pop()
    return rest


def clean_commit_message(raw: str, extra_trailers: frozenset[str] = frozenset()) -> str:
    lines: list[str] = []
    for line in raw.splitlines():
        if line.startswith("# ------------------------ >8 ------------------------"):
            break
        if line.startswith("#"):
            continue
        lines.append(line)
    while lines and not lines[-1].strip():
        lines.pop()
    lines = strip_trailers(lines, extra_trailers)
    if lines:
        lines[0] = re.sub(r"^[A-Za-z][A-Za-z0-9_-]{1,15}(?:\([^)]+\))?!?:\s*", "", lines[0])
    return "\n".join(lines).strip() + "\n"


def configured_trailers() -> frozenset[str]:
    """Reads `trailers` from the configuration at the repository root, as config.load_config reads it.
    Outside a repository, it returns no keys.
    Raise ValueError if the configuration is invalid."""

    root = config.git_root()
    if root is None:
        return frozenset()
    return frozenset(key.strip().lower() for key in config.load_config(root).trailers)


def cmd_check_msg(args: argparse.Namespace) -> int:
    try:
        extra_trailers = configured_trailers()
    except ValueError as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    vale_bin = find_vale()
    if not vale_bin:
        print("error: vale not found; run `tersely vale sync` first.", file=sys.stderr)
        return 1
    raw = Path(args.file).read_text(encoding="utf-8")
    cleaned = clean_commit_message(raw, extra_trailers)
    if not cleaned.strip():
        return 0
    vale_styles = data_root() / "vale"
    with tempfile.TemporaryDirectory() as tmp:
        ini_path = Path(tmp) / ".vale.ini"
        msg_path = Path(tmp) / "COMMIT_MSG.md"
        ini_path.write_text(
            f"StylesPath = {vale_styles}\nMinAlertLevel = {args.min_alert_level}\n\n[*.md]\nBasedOnStyles = Tersely\n",
            encoding="utf-8",
        )
        msg_path.write_text(cleaned, encoding="utf-8")
        proc = subprocess.run([vale_bin, "--config", str(ini_path), str(msg_path)], check=False)
    return 1 if proc.returncode != 0 else 0


def add_comments_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--all", action="store_true", help="Check all comments, not only added lines.")
    p.add_argument("--base", help="Check changes since merge base with this commit.")
    p.add_argument("--exclude", action="append", default=[], help="Glob pattern to exclude.")
    p.add_argument("--hook", nargs="?", const="claude", choices=["claude", "generic"], help="Run as an agent hook.")


def main() -> int:
    parser = argparse.ArgumentParser(prog="tersely", description="Terse, unambiguous English linter and skills CLI.")
    try:
        shown_version = pkg_version()
    except RuntimeError:
        shown_version = "unknown"
    parser.add_argument("--version", action="version", version=f"%(prog)s {shown_version}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_lint = sub.add_parser("lint", help="Run tersely linters.")
    lint_sub = p_lint.add_subparsers(dest="lint_target", required=True)

    p_lc = lint_sub.add_parser("comments", help="Run structural comment linter.")
    add_comments_args(p_lc)
    p_lc.add_argument("--no-vale", action="store_true", help="Run the structural checks only, not Vale.")
    p_lc.add_argument("--list-rules", action="store_true", help="Print each rule ID with its description.")
    p_lc.add_argument("paths", nargs="*", help="Files or folders to check.")
    p_lc.set_defaults(func=run_lint_comments)

    p_lv = lint_sub.add_parser("vale", help="Run Vale Tersely rules.")
    p_lv.add_argument("--min-alert-level", default=None, choices=["suggestion", "warning", "error"])
    p_lv.add_argument("paths", nargs="*", help="Files or folders to check.")
    p_lv.set_defaults(func=run_lint_vale)

    p_la = lint_sub.add_parser("all", help="Run both lint-comments and Vale.")
    add_comments_args(p_la)
    p_la.add_argument("--no-vale", action="store_true", help="Skip Vale checks.")
    p_la.add_argument("--min-alert-level", default=None, choices=["suggestion", "warning", "error"])
    p_la.add_argument("paths", nargs="*", help="Files or folders to check.")
    p_la.set_defaults(func=cmd_lint_all)

    p_vale = sub.add_parser("vale", help="Manage Vale binary and packages.")
    vale_sub = p_vale.add_subparsers(dest="vale_action", required=True)
    p_vs = vale_sub.add_parser("sync", help="Install Vale into cache if needed and run `vale sync`.")
    p_vs.add_argument("--force", action="store_true", help="Re-download Vale binary even if cached.")
    p_vs.set_defaults(func=cmd_vale_sync)

    p_check = sub.add_parser("check", help="Alias for `tersely lint all`.")
    add_comments_args(p_check)
    p_check.add_argument("--no-vale", action="store_true", help="Skip Vale checks.")
    p_check.add_argument("--min-alert-level", default=None, choices=["suggestion", "warning", "error"])
    p_check.add_argument("paths", nargs="*", help="Files or folders to check.")
    p_check.set_defaults(func=cmd_lint_all)

    p_init = sub.add_parser(
        "init", help="Install tersely skills, agents, the Claude Code Stop hook and .vale.ini into a project."
    )
    p_init.add_argument("--agent", default="claude", choices=[*PLATFORMS, "all"])
    p_init.add_argument("--reviewer-model", help="Override the reviewer subagent model. Not allowed with --agent all.")
    p_init.add_argument("--dir", default=".", help="Target project directory.")
    p_init.add_argument("--no-vale-ini", action="store_true", help="Do not create .vale.ini.")
    p_init.add_argument("--no-hook", action="store_true", help="Do not add the Stop hook to .claude/settings.json.")
    p_init.add_argument("--force", action="store_true", help="Overwrite existing files.")
    p_init.set_defaults(func=cmd_init)

    p_msg = sub.add_parser(
        "check-msg", help="Check a commit message file against Tersely rules, except its known trailers."
    )
    p_msg.add_argument("file", help="Path to the commit message file (e.g., .git/COMMIT_EDITMSG).")
    p_msg.add_argument("--min-alert-level", default="error", choices=["suggestion", "warning", "error"])
    p_msg.set_defaults(func=cmd_check_msg)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
