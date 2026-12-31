#!/usr/bin/env python3
"""Build a Linux app folder and tar.gz with PyInstaller."""

from __future__ import annotations

import fnmatch
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path


APP_NAME = "accessible-ha"
ARCHIVE_NAME = "accessible-ha-Linux-x86_64.tar.gz"
NOTICE_FILES = ("LICENSE", "PRIVACY.md", "THIRD_PARTY_NOTICES.md",
                "PYTHON-LICENSE.txt", "PYTHON-THIRD-PARTY.txt")

# Libraries the desktop provides. Bundled copies are built against the build
# machine's versions and break on other distributions, and the GTK, ATK and AT-SPI
# libraries have to match the running desktop for Orca to see the interface.
SYSTEM_LIBRARIES = (
    "libgtk-3.so*", "libgdk-3.so*", "libgdk_pixbuf-2.0.so*", "libgio-2.0.so*",
    "libglib-2.0.so*", "libgobject-2.0.so*", "libgmodule-2.0.so*", "libgthread-2.0.so*",
    "libpango-1.0.so*", "libpangocairo-1.0.so*", "libpangoft2-1.0.so*",
    "libcairo.so*", "libcairo-gobject.so*", "libatk-1.0.so*", "libatk-bridge-2.0.so*",
    "libatspi.so*", "libdbus-1.so*", "libasound.so*", "libpulse.so*", "libpulse-simple.so*",
    "libpulsecommon-*.so*", "libsystemd.so*", "libmount.so*", "libblkid.so*", "libuuid.so*",
    "libselinux.so*", "libpcre2-8.so*", "libfontconfig.so*", "libfreetype.so*",
    "libharfbuzz.so*", "libX11.so*", "libX11-xcb.so*", "libxcb*.so*", "libXext.so*",
    "libXi.so*", "libXrender.so*", "libXfixes.so*", "libXcursor.so*", "libXdamage.so*",
    "libXcomposite.so*", "libXrandr.so*", "libXinerama.so*", "libwayland-*.so*",
    "libxkbcommon.so*", "libEGL.so*", "libGL.so*", "libGLX.so*", "libGLdispatch.so*",
)


def remove_system_libraries(app_path: Path) -> list[str]:
    removed = []
    for path in sorted(app_path.rglob("*.so*")):
        if path.is_file() or path.is_symlink():
            if any(fnmatch.fnmatch(path.name, pattern) for pattern in SYSTEM_LIBRARIES):
                removed.append(path.name)
                path.unlink()
    return removed


def make_archive(dist_dir: Path, app_path: Path) -> Path:
    archive = dist_dir / ARCHIVE_NAME
    archive.unlink(missing_ok=True)
    with tarfile.open(archive, "w:gz") as bundle:
        bundle.add(app_path, arcname=APP_NAME)
    return archive


def main() -> None:
    if sys.platform != "linux":
        raise SystemExit("Linux app bundles can only be built on Linux.")

    repo_root = Path(__file__).resolve().parents[1]
    dist_dir = repo_root / "dist" / "linux"
    build_dir = repo_root / "build" / "pyinstaller" / "linux"
    spec_dir = repo_root / "build" / "pyinstaller" / "spec"
    app_path = dist_dir / APP_NAME

    for path in (app_path, build_dir):
        shutil.rmtree(path, ignore_errors=True)
    dist_dir.mkdir(parents=True, exist_ok=True)
    build_dir.mkdir(parents=True, exist_ok=True)
    spec_dir.mkdir(parents=True, exist_ok=True)

    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--name", APP_NAME,
        "--noconfirm",
        "--strip",  # wxPython is built from source here and carries debug symbols
        f"--distpath={dist_dir}",
        f"--workpath={build_dir}",
        f"--specpath={spec_dir}",
        "--collect-all", "prism",
        "--collect-data", "certifi",
        "--copy-metadata", "wxPython",
        "--copy-metadata", "certifi",
        "--copy-metadata", "websocket-client",
        "--copy-metadata", "PyYAML",
        "--copy-metadata", "cffi",
        "--copy-metadata", "cryptography",
        "--recursive-copy-metadata", "keyring",
        "--copy-metadata", "pyinstaller",
        "--hidden-import", "keyring.backends.SecretService",
        "--hidden-import", "keyring.backends.kwallet",
        "--hidden-import", "secretstorage",
        "--hidden-import", "wx.adv",
        "--collect-submodules", "jeepney",
        str(repo_root / "src" / "accessible_ha" / "app.py"),
    ]
    subprocess.run(cmd, cwd=repo_root, check=True)

    executable = app_path / APP_NAME
    if not executable.exists():
        raise SystemExit(f"PyInstaller did not create {executable}")

    removed = remove_system_libraries(app_path)
    print(f"Left {len(removed)} system libraries to the desktop.")
    for name in NOTICE_FILES:
        shutil.copy2(repo_root / name, app_path / name)
    shutil.copy2(repo_root / "packaging" / "accessible-ha.desktop", app_path / "accessible-ha.desktop")

    archive = make_archive(dist_dir, app_path)
    print(f"Built {app_path} and {archive}")


if __name__ == "__main__":
    main()
