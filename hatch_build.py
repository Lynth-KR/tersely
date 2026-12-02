# SPDX-License-Identifier: MIT
"""Puts the binary of `tersely-vale` into the wheel, so a wheel of Tersely is for one platform.

The release names the binary and the platform tag of each wheel in the environment.
`TERSELY_VALE_BINARY` is the path of the binary, and `TERSELY_WHEEL_PLATFORM` is a tag such as `win_amd64`.
Without them, a build in a checkout takes `build/tersely-vale` if `scripts/build-vale.py` built it, for this machine.
Without a binary, the wheel is pure Python, and Tersely stops with an error until it finds a binary."""

from __future__ import annotations

import os
import platform
from pathlib import Path
from typing import Any

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class CustomBuildHook(BuildHookInterface):
    def initialize(self, version: str, build_data: dict[str, Any]) -> None:
        if self.target_name != "wheel":
            return
        named = os.environ.get("TERSELY_VALE_BINARY")
        tag = os.environ.get("TERSELY_WHEEL_PLATFORM")
        if named:
            binary = Path(named)
            if not tag:
                raise RuntimeError("TERSELY_VALE_BINARY needs TERSELY_WHEEL_PLATFORM")
        else:
            exe = "tersely-vale.exe" if platform.system() == "Windows" else "tersely-vale"
            binary = Path(self.root) / "build" / exe
            if not binary.is_file():
                return
        if not binary.is_file():
            raise RuntimeError(f"{binary} is not a file")
        name = "tersely-vale.exe" if binary.suffix == ".exe" else "tersely-vale"
        build_data["force_include"][str(binary)] = f"tersely/bin/{name}"
        # The binary links Vale and other Go modules, so their licenses go with it.
        licenses = binary.parent / "tersely-vale-licenses.txt"
        if not licenses.is_file():
            raise RuntimeError(f"{licenses} is missing: scripts/build-vale.py writes it next to the binary")
        build_data["force_include"][str(licenses)] = "tersely/bin/tersely-vale-licenses.txt"
        build_data["pure_python"] = False
        if tag:
            build_data["tag"] = f"py3-none-{tag}"
        else:
            build_data["infer_tag"] = True
