#!/usr/bin/env python3
"""Build a local Windows app folder with PyInstaller."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path


APP_NAME = "Accessible Home Assistant"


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
                shutil.rmtree(path)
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
        "--add-binary",
        f"{repo_root / 'resources' / 'Tolk.dll'};.",
        "--add-binary",
        f"{repo_root / 'resources' / 'nvdaControllerClient64.dll'};.",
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

    print(f"Built {app_path}")


if __name__ == "__main__":
    main()
