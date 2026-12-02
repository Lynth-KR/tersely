# SPDX-License-Identifier: MIT
"""The helpers and the sample texts that the unit tests share."""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


# The linter reads a Rust attribute on any line, so the tests build the text of one at run time.
ALLOW = "allow"


def load_sync_agents() -> object:
    spec = importlib.util.spec_from_file_location("sync_agents", ROOT / "scripts" / "sync-agents.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def init_args(tmp: str, **overrides: object) -> object:
    values: dict[str, object] = {
        "dir": tmp,
        "force": False,
    }
    values.update(overrides)
    return type("Args", (), values)()


def run_check(
    cwd: str, *argv: str, stdin: str = "", env_extra: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """Runs `tersely check` in `cwd`."""
    return run_cli(cwd, "check", *argv, stdin=stdin, env_extra=env_extra)


def run_cli(
    cwd: str, *argv: str, stdin: str = "", env_extra: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """Runs `tersely` with the arguments in `cwd`."""
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src"), **(env_extra or {})}
    return subprocess.run(
        [sys.executable, "-m", "tersely.cli", *argv],
        cwd=cwd,
        env=env,
        input=stdin,
        capture_output=True,
        text=True,
        check=False,
    )


RULE_CASES = {
    "Modals": ("a.py", "# This may fail.\n"),
    "Semicolon": ("a.py", "# One; two.\n"),
    "British": ("a.py", "# The colour is red.\n"),
    "SentenceLength": ("a.py", "# " + " ".join(["ab"] * 26) + ".\n"),
    "Ascii": ("a.py", "# The caf\u00e9 is open.\n"),
    "OneSentencePerLine": ("a.py", "# One is here. Two is here.\n"),
    "LineBreak": ("a.py", "# One is\n# here.\n"),
    "LineLength": ("a.py", "# " + " ".join(["abcd"] * 25) + "\n"),
    "Banner": ("a.py", "# =====\n"),
    "CommentedOutCode": ("a.py", "# fn main() {\n"),
    "CppLineComment": ("a.cpp", "/* A block. */\nint x;\n"),
    "ExceptionReason": ("a.py", "x = 1  # noqa\n"),
    "Sentence": ("a.py", "x = 1  # the count\n"),
    "Fragment": ("a.py", "x = 1\n# No message: the runner reports it.\n"),
    "Suppression": ("a.py", "# tersely: ignore[Modals]\n"),
    "UnusedSuppression": ("a.py", "# tersely: ignore[Modals] the line quotes a style guide\n"),
}


FINDING = re.compile(r"^\S+:\d+:\d+: (?:error|warning|suggestion): \[(\w+)\] \S")


MIT_HEAD = """\
# MIT License
#
# Copyright (c) 2026 Someone
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

x = 1
"""


APACHE_HEAD = """\
// Copyright 2026 Someone
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//     http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.

int x;
"""


MIT_BLOCK = r"(?s)MIT License.*?DEALINGS IN\s+THE\s+SOFTWARE\."


APACHE_BLOCK = r"(?s)Licensed under the Apache License.*?limitations under the License\."


COPYRIGHT_LINE = r"Copyright (\(c\) )?\d{4}.*"


def no_vale_env(tmp: str) -> dict[str, str]:
    """An environment where only git is on PATH and the cache of Tersely is empty."""
    bin_dir = Path(tmp) / "bin"
    bin_dir.mkdir(exist_ok=True)
    if not (bin_dir / "git").exists():
        (bin_dir / "git").symlink_to(shutil.which("git") or "git")
    return {"PATH": str(bin_dir), "XDG_CACHE_HOME": str(Path(tmp) / "cache"), "TERSELY_VALE": str(Path(tmp) / "none")}


OUTPUT_LINE = re.compile(r"^(\S+):(\d+):(\d+): (\w+): \[(\w+)\] (.+)$")


PHRASAL = "An idiomatic phrasal verb: 'leave out'. Use the one verb that states the action."


PASSIVE = "STE: passive voice. Name the agent and use the active voice."


# The same sentences as a comment and as a paragraph of a Markdown file.
SENTENCES = ("Do not leave out a step.", "The file is read by the loader.", "This is robust.")


COMMENT_FILE = "".join(f"# {sentence}\n" for sentence in SENTENCES)


MARKDOWN_FILE = "\n\n".join(SENTENCES) + "\n"


BOTH = {"a.py": COMMENT_FILE, "a.md": MARKDOWN_FILE}


def parsed(stdout: str) -> list[tuple[str, int, int, str, str, str]]:
    """Returns each output line as (path, line, column, severity, rule, message)."""
    out = []
    for line in stdout.splitlines():
        match = OUTPUT_LINE.match(line)
        assert match is not None, line
        path, row, col, severity, rule, message = match.groups()
        out.append((path, int(row), int(col), severity, rule, message))
    return out
