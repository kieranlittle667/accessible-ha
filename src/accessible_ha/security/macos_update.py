"""Native macOS bundle operations, with signatures preserved throughout."""

from __future__ import annotations

import ctypes
import os
from pathlib import Path
import platform
import plistlib
import stat
import subprocess
import tempfile

from accessible_ha.security.update_manifest import architecture

BUNDLE_ID = "com.kieranlittle.accessible-ha"


def clean_environment() -> dict[str, str]:
    """System tools/new app instances must not inherit the helper's loader state."""
    return {key: value for key, value in os.environ.items()
            if not key.startswith(("DYLD_", "_PYI_"))
            and key not in {"PYTHONHOME", "PYTHONPATH", "DITTONORSRC"}}


def run_tool(arguments: list[str], *, timeout: float = 120) -> str:
    try:
        result = subprocess.run(arguments, check=True, capture_output=True, text=True,
                                env=clean_environment(), timeout=timeout)
    except subprocess.CalledProcessError as error:
        detail = (error.stderr or error.stdout or "The system tool rejected the operation.").strip()[:2000]
        raise RuntimeError(f"macOS {Path(arguments[0]).name} failed: {detail}") from error
    except subprocess.TimeoutExpired as error:
        raise TimeoutError(f"macOS {Path(arguments[0]).name} did not finish in time.") from error
    return result.stdout


def preflight(target: Path) -> None:
    """Fail while the original app is still open, with an actionable message."""
    if "AppTranslocation" in target.parts:
        raise ValueError("This app is running from macOS App Translocation. Quit it, move the app to Applications or your home Applications folder in Finder, then open that copy before updating.")
    volume = os.statvfs(target.parent)
    if volume.f_flag & os.ST_RDONLY:
        raise ValueError("The app is on a read-only volume or disk image. Move it to Applications or your home Applications folder and open that copy before updating.")
    flags = getattr(target.stat(), "st_flags", 0)
    if flags & (getattr(stat, "UF_IMMUTABLE", 2) | getattr(stat, "SF_IMMUTABLE", 131072)):
        raise ValueError("The application is locked. Unlock it using Finder Get Info before updating.")
    try:
        probe = Path(tempfile.mkdtemp(prefix=".accessible-ha-write-check-", dir=target.parent))
    except OSError as error:
        raise PermissionError("The app's folder is not writable. Move the app into your home Applications folder, open it there, and try again.") from error
    left, right = probe / "left", probe / "right"
    try:
        left.mkdir()
        right.mkdir()
        exchange_bundles(left, right)  # Prove volume support before the app closes.
    finally:
        for path in (left, right, probe):
            if path.is_dir():
                path.rmdir()


def validate_bundle(bundle: Path, *, expected_version: str | None = None) -> None:
    info_path = bundle / "Contents/Info.plist"
    try:
        with info_path.open("rb") as source:
            raw = source.read(64 * 1024 + 1)
        if len(raw) > 64 * 1024:
            raise ValueError("The application's Info.plist is too large.")
        info = plistlib.loads(raw)
    except (OSError, plistlib.InvalidFileException) as error:
        raise ValueError("The macOS update does not contain a readable application Info.plist.") from error
    if (not isinstance(info, dict) or info.get("CFBundleIdentifier") != BUNDLE_ID
            or info.get("CFBundleExecutable") != "accessible-ha"
            or info.get("CFBundlePackageType") != "APPL"):
        raise ValueError("The macOS update has an unexpected application identity.")
    if expected_version is not None and info.get("CFBundleShortVersionString") != expected_version:
        raise ValueError("The macOS app version does not match the signed release version.")
    minimum = info.get("LSMinimumSystemVersion", "12.0")
    try:
        required = tuple(int(part) for part in minimum.split("."))
        current = tuple(int(part) for part in platform.mac_ver()[0].split("."))
    except (AttributeError, ValueError) as error:
        raise ValueError("The macOS version requirement could not be verified.") from error
    if (current + (0, 0, 0))[:3] < (required + (0, 0, 0))[:3]:
        raise ValueError(f"This update requires macOS {minimum} or later. Your current app has been kept.")
    executable = bundle / "Contents/MacOS/accessible-ha"
    if not executable.is_file() or executable.is_symlink() or not os.access(executable, os.X_OK):
        raise ValueError("The macOS update's application executable is missing or not executable.")
    run_tool(["/usr/bin/codesign", "--verify", "--deep", "--strict", str(bundle)])
    supported = run_tool(["/usr/bin/lipo", "-archs", str(executable)]).split()
    if architecture() not in supported:
        raise ValueError("The macOS update's executable does not support this app's CPU architecture.")


def copy_bundle(source: Path, destination: Path, *, expected_version: str | None = None) -> None:
    if destination.exists() or destination.is_symlink():
        raise ValueError("The macOS bundle copy destination must not exist.")
    run_tool(["/usr/bin/ditto", "--rsrc", "--extattr", "--acl", "--qtn", str(source), str(destination)], timeout=180)
    validate_bundle(destination, expected_version=expected_version)


def exchange_bundles(target: Path, replacement: Path) -> None:
    """Atomically exchange two bundles on APFS/HFS+, retaining the old one.

    renamex_np(RENAME_SWAP) leaves both paths unchanged on failure. There is no
    fallback that temporarily removes the installed app if the volume cannot
    support atomic exchange.
    """
    libc = ctypes.CDLL(None, use_errno=True)
    exchange = libc.renamex_np
    exchange.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
    exchange.restype = ctypes.c_int
    if exchange(os.fsencode(target), os.fsencode(replacement), 0x00000002) != 0:
        error = ctypes.get_errno()
        raise OSError(error, "macOS could not atomically replace the app; the current installation was kept. "
                      "Use a writable local APFS/HFS+ Applications folder. " + os.strerror(error))


def restart(target: Path) -> None:
    # The helper has the same bundle ID as the app. -n is essential: otherwise
    # LaunchServices may activate that helper instead of launching the new app.
    environment = clean_environment()
    environment["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    try:
        subprocess.run(["/usr/bin/open", "-n", "-a", str(target)], check=True,
                       capture_output=True, text=True, timeout=30, env=environment)
    except (subprocess.SubprocessError, OSError) as error:
        raise RuntimeError(f"The update is installed, but macOS could not restart it. Open {target} in Finder. Your previous app remains in the recovery backup.") from error
