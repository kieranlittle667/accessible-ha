#!/usr/bin/env python3
"""Build a local Windows app folder with PyInstaller."""

from __future__ import annotations

import shutil
import os
import stat
import subprocess
import sys
from pathlib import Path


APP_NAME = "accessible-ha"
NOTICE_FILES = ("LICENSE", "PRIVACY.md", "THIRD_PARTY_NOTICES.md",
                "PYTHON-LICENSE.txt", "PYTHON-THIRD-PARTY.txt")


def remove_readonly(function, path, error) -> None:
    """Clean generated metadata even when Windows marks it read-only."""
    if not isinstance(error, PermissionError) or os.stat(path).st_mode & stat.S_IWRITE:
        raise error
    os.chmod(path, stat.S_IWRITE)
    function(path)


def main() -> None:
    if sys.platform != "win32":
        raise SystemExit("Windows app bundles can only be built on Windows.")

    repo_root = Path(__file__).resolve().parents[1]
    dist_dir = repo_root / "dist" / "windows"
    build_dir = repo_root / "build" / "pyinstaller" / "windows"
    spec_dir = repo_root / "build" / "pyinstaller" / "spec"
    app_path = dist_dir / APP_NAME

    for path in (app_path, build_dir):
        if path.exists():
            if path.is_dir():
                shutil.rmtree(path, onexc=remove_readonly)
            else:
                path.unlink()
    dist_dir.mkdir(parents=True, exist_ok=True)
    build_dir.mkdir(parents=True, exist_ok=True)
    spec_dir.mkdir(parents=True, exist_ok=True)

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--name",
        APP_NAME,
        "--windowed",
        "--noconfirm",
        f"--distpath={dist_dir}",
        f"--workpath={build_dir}",
        f"--specpath={spec_dir}",
        "--collect-all",
        "prism",
        "--copy-metadata", "wxPython",
        "--copy-metadata", "websocket-client",
        "--copy-metadata", "PyYAML",
        "--copy-metadata", "cffi",
        "--copy-metadata", "cryptography",
        "--recursive-copy-metadata", "keyring",
        "--copy-metadata", "pywin32-ctypes",
        "--copy-metadata", "pyinstaller",
        "--hidden-import",
        "keyring.backends.Windows",
        "--hidden-import",
        "wx.adv",
        "--collect-submodules",
        "win32ctypes.core",
        "--collect-submodules",
        "win32ctypes.pywin32",
        str(repo_root / "src" / "accessible_ha" / "app.py"),
    ]
    subprocess.run(cmd, cwd=repo_root, check=True)

    exe_path = app_path / f"{APP_NAME}.exe"
    if not exe_path.exists():
        raise SystemExit(f"PyInstaller did not create {exe_path}")

    for name in NOTICE_FILES:
        shutil.copy2(repo_root / name, app_path / name)

    print(f"Built {app_path}")


if __name__ == "__main__":
    main()
