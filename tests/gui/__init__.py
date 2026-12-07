"""GUI tests.  Screenshots go to ``$ORION_GUI_SCREENSHOTS`` (a fresh temporary folder per test session when
unset, see ``conftest.py``), never into the tracked ``tests/gui/screenshots/``."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

SCREENSHOT_ENV = "ORION_GUI_SCREENSHOTS"


def screenshot_dir(*parts: str) -> Path:
    """The folder for screenshots (created): ``$ORION_GUI_SCREENSHOTS/<parts>``."""
    root = os.environ.get(SCREENSHOT_ENV)
    if not root:
        root = tempfile.mkdtemp(prefix="orion-gui-screenshots-")
        os.environ[SCREENSHOT_ENV] = root
    folder = Path(root, *parts)
    folder.mkdir(parents=True, exist_ok=True)
    return folder
