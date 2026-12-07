"""Linux specifics: settings location and packaged-app environment."""

from __future__ import annotations

import os
from pathlib import Path
import sys


def config_file() -> Path:
    """Settings file under XDG_CONFIG_HOME (default ~/.config), created private to the user."""
    base = os.environ.get("XDG_CONFIG_HOME", "")
    root = Path(base) if base and os.path.isabs(base) else Path.home() / ".config"
    folder = root / "accessible-ha"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    return folder / "accessible-ha.conf"


def restore_library_path() -> None:
    """Stop the packaged app's own libraries leaking into programs it starts.

    PyInstaller points LD_LIBRARY_PATH at the bundle, which can stop a web browser
    opened from the app from starting. The dynamic loader read the variable at
    startup, so changing it now does not affect this process.
    """
    if sys.platform != "linux" or not getattr(sys, "frozen", False):
        return
    original = os.environ.pop("LD_LIBRARY_PATH_ORIG", None)
    if original is None:
        os.environ.pop("LD_LIBRARY_PATH", None)
    else:
        os.environ["LD_LIBRARY_PATH"] = original
