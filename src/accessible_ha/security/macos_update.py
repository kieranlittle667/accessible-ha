"""Native macOS bundle operations, with signatures preserved throughout."""

from __future__ import annotations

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
    probe.rmdir()


def signing_requirement(bundle: Path) -> str:
    """The installed app's designated requirement: which certificate an update must be signed with.

    Neither the app nor its updates carry an Apple Team ID, so pinning the running app's own
    certificate is what proves an update came from the same signer.
    """
    output = run_tool(["/usr/bin/codesign", "--display", "--requirements", "-", str(bundle)])
    for line in output.splitlines():
        designated, separator, requirement = line.partition("designated => ")
        if separator and not designated.strip() and "certificate" in requirement:
            return requirement.strip()
    raise ValueError("This copy of accessible-ha isn't signed with a certificate, so it can't update itself. "
                     "Download the new version from the release page instead.")


def validate_bundle(bundle: Path, *, expected_version: str | None = None,
                    requirement: str | None = None) -> None:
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
    if requirement is not None:
        try:
            run_tool(["/usr/bin/codesign", "--verify", "--deep", "--strict",
                      "--test-requirement", "=" + requirement, str(bundle)])
        except RuntimeError as error:
            raise ValueError("The update isn't signed with the same certificate as this copy of "
                             "accessible-ha, so it wasn't installed.") from error
    supported = run_tool(["/usr/bin/lipo", "-archs", str(executable)]).split()
    if architecture() not in supported:
        raise ValueError("The macOS update's executable does not support this app's CPU architecture.")


def copy_bundle(source: Path, destination: Path, *, expected_version: str | None = None,
                requirement: str | None = None) -> None:
    if destination.exists() or destination.is_symlink():
        raise ValueError("The macOS bundle copy destination must not exist.")
    run_tool(["/usr/bin/ditto", "--rsrc", "--extattr", "--acl", "--qtn", str(source), str(destination)], timeout=180)
    validate_bundle(destination, expected_version=expected_version, requirement=requirement)


# Runs after the app quits, so it can't be part of it. The values arrive as arguments and
# never become part of the script. On any failure the installed app is kept or put back.
INSTALL_SCRIPT = r"""
pid=$1 target=$2 staging=$3 version=$4 result=$5
new="$staging/new.app"
old="$staging/previous.app"
trap '' HUP
finish() {
    printf '%s\n' "$1" "$2" > "$result"
    printf '%s\n' "$2"
}
count=0
while /bin/kill -0 "$pid" 2>/dev/null; do
    count=$((count + 1))
    if [ "$count" -ge 600 ]; then
        finish error "accessible-ha didn't close within two minutes, so the update wasn't installed."
        /bin/rm -rf "$staging"
        exit 1
    fi
    /bin/sleep 0.2
done
if ! /bin/mv "$target" "$old"; then
    finish error "The update couldn't replace the app, so the previous version was kept."
    /bin/rm -rf "$staging"
    /usr/bin/open "$target"
    exit 1
fi
if ! /bin/mv "$new" "$target"; then
    if /bin/mv "$old" "$target"; then
        finish error "The new version couldn't be moved into place, so the previous version was kept."
        /bin/rm -rf "$staging"
        /usr/bin/open "$target"
    else
        finish error "The update failed and the previous version couldn't be put back. It's in $old."
    fi
    exit 1
fi
finish ok "$version"
/bin/rm -rf "$staging"
/usr/bin/open "$target"
"""


def start_installer(target: Path, staging: Path, version: str, pid: int, result: Path, log: Path) -> None:
    """Start the script that swaps the bundles once this process has quit."""
    if not (staging / "new.app").is_dir() or staging.parent != target.parent:
        raise ValueError("The update was not staged beside the installed app.")
    result.parent.mkdir(parents=True, exist_ok=True)
    result.unlink(missing_ok=True)
    with log.open("a", encoding="utf-8") as output:
        subprocess.Popen(
            ["/bin/sh", "-c", INSTALL_SCRIPT, "accessible-ha-update",
             str(pid), str(target), str(staging), version, str(result)],
            stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT,
            env=clean_environment(), close_fds=True, start_new_session=True,
        )


def take_install_result(result: Path) -> tuple[bool, str] | None:
    """What the last update did, once: (True, version) or (False, reason)."""
    try:
        with result.open("rb") as source:
            lines = source.read(4096).decode("utf-8", errors="replace").splitlines()
        result.unlink()
    except OSError:
        return None
    if len(lines) < 2 or lines[0] not in {"ok", "error"}:
        return None
    return lines[0] == "ok", lines[1]
