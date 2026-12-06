#!/usr/bin/env python3
"""Build a local macOS .app bundle with PyInstaller."""

from __future__ import annotations

import os
import plistlib
import shutil
import stat
import subprocess
import sys
import tomllib
from pathlib import Path


APP_NAME = "accessible-ha"
BUNDLE_ID = "com.kieranlittle.accessible-ha"
DEFAULT_CODESIGN_IDENTITY = "Accessible HA Local Code Signing"
MINIMUM_MACOS = "12.0"
LOCAL_NETWORK_USAGE = (
    "accessible-ha connects to your Home Assistant instance on your local network."
)
BONJOUR_SERVICES = ("_home-assistant._tcp", "_http._tcp", "_https._tcp")
NOTICE_FILES = ("LICENSE", "PRIVACY.md", "THIRD_PARTY_NOTICES.md",
                "PYTHON-LICENSE.txt", "PYTHON-THIRD-PARTY.txt")


def remove_readonly(function, path, error) -> None:
    if not isinstance(error, PermissionError) or os.stat(path).st_mode & stat.S_IWRITE:
        raise error
    os.chmod(path, stat.S_IWRITE)
    function(path)


def main() -> None:
    if sys.platform != "darwin":
        raise SystemExit("macOS app bundles can only be built on macOS.")

    repo_root = Path(__file__).resolve().parents[1]
    dist_dir = repo_root / "dist" / "macos"
    build_dir = repo_root / "build" / "pyinstaller" / "macos"
    spec_dir = repo_root / "build" / "pyinstaller" / "spec"
    app_path = dist_dir / f"{APP_NAME}.app"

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
        f"--osx-bundle-identifier={BUNDLE_ID}",
        "--collect-all",
        "prism",
        "--collect-data",
        "certifi",
        "--copy-metadata", "wxPython",
        "--copy-metadata", "websocket-client",
        "--copy-metadata", "cffi",
        "--copy-metadata", "cryptography",
        "--recursive-copy-metadata", "keyring",
        "--copy-metadata", "pyinstaller",
        "--recursive-copy-metadata", "pyobjc-framework-Cocoa",
        "--hidden-import",
        "keyring.backends.macOS",
        "--hidden-import",
        "wx.adv",
        str(repo_root / "src" / "accessible_ha" / "app.py"),
    ]
    subprocess.run(cmd, cwd=repo_root, check=True)

    if not app_path.exists():
        raise SystemExit(f"PyInstaller did not create {app_path}")

    update_info_plist(app_path, project_version(repo_root))
    copy_notices(app_path, repo_root)
    sign_app(app_path)
    print(f"Built {app_path}")


def project_version(repo_root: Path) -> str:
    with (repo_root / "pyproject.toml").open("rb") as file:
        pyproject = tomllib.load(file)
    return pyproject["project"]["version"]


def update_info_plist(app_path: Path, version: str) -> None:
    plist_path = app_path / "Contents" / "Info.plist"
    with plist_path.open("rb") as file:
        plist = plistlib.load(file)

    plist.update(
        {
            "CFBundleName": APP_NAME,
            "CFBundleDisplayName": APP_NAME,
            "CFBundleIdentifier": BUNDLE_ID,
            "CFBundleShortVersionString": version,
            "CFBundleVersion": version,
            "LSMinimumSystemVersion": MINIMUM_MACOS,
            "LSApplicationCategoryType": "public.app-category.utilities",
            "NSBonjourServices": list(BONJOUR_SERVICES),
            "NSLocalNetworkUsageDescription": LOCAL_NETWORK_USAGE,
            "NSHighResolutionCapable": True,
            "NSHumanReadableCopyright": "Copyright (c) 2026 Kieran Little.",
        }
    )

    with plist_path.open("wb") as file:
        plistlib.dump(plist, file)


def copy_notices(app_path: Path, repo_root: Path) -> None:
    resources = app_path / "Contents" / "Resources"
    resources.mkdir(parents=True, exist_ok=True)
    for name in NOTICE_FILES:
        shutil.copy2(repo_root / name, resources / name)


def sign_app(app_path: Path) -> None:
    identity = os.environ.get("MACOS_CODESIGN_IDENTITY", DEFAULT_CODESIGN_IDENTITY)
    env = os.environ.copy()
    subprocess.run(["/usr/bin/xattr", "-cr", str(app_path)], check=False, env=env)
    subprocess.run(
        ["/usr/bin/codesign", "--force", "--deep", "--sign", identity, str(app_path)],
        check=True,
        env=env,
    )

    subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", str(app_path)], check=True)


if __name__ == "__main__":
    main()
