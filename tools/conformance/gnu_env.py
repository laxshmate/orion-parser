"""Where the GNU toolchain (cpp / gcc) of the conformance tools runs, and how it sees a path.

``ORION_GNU_PREFIX`` (split as a shell would) is put before every GNU command, e.g. a wrapper that enters a
container with the reference toolchain.  Unset: ``wsl -e`` on Windows, nothing elsewhere (the tool is called directly).
Only WSL needs other path spellings (``C:/x`` <-> ``/mnt/c/x``).
"""
from __future__ import annotations

import os
import re
import shlex


def gnu_prefix():
    """The words before a GNU command."""
    value = os.environ.get("ORION_GNU_PREFIX")
    if value:
        return shlex.split(value)
    return ["wsl", "-e"] if os.name == "nt" else []


def uses_wsl():
    prefix = gnu_prefix()
    return bool(prefix) and os.path.basename(prefix[0]).lower() in ("wsl", "wsl.exe")


def gnu_path(path):
    """``path`` as the GNU side sees it (with "/" separators)."""
    p = str(path).replace("\\", "/")
    m = re.match(r"^([A-Za-z]):/(.*)$", p)
    return "/mnt/" + m.group(1).lower() + "/" + m.group(2) if m and uses_wsl() else p


def native_path(path):
    """A file name in GNU output as this side spells it."""
    m = re.match(r"^/mnt/([a-z])/(.*)$", path)
    return f"{m[1].upper()}:/{m[2]}" if m and uses_wsl() else path
