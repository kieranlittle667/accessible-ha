"""Native macOS bundle operations, with signatures preserved throughout."""

from __future__ import annotations

import os
from pathlib import Path
import platform
import plistlib
import stat
import struct
import subprocess
import tempfile

from accessible_ha.security.update_manifest import architecture

BUNDLE_ID = "com.kieranlittle.accessible-ha"
# Accept the old signing key only when checking an existing installation.
LEGACY_REQUIREMENT = (
    f'identifier "{BUNDLE_ID}" and certificate leaf = H"E0E0D710C116B4D3ED847D3877690C8062802585"'
)
# Apple TN3127. Check the Developer ID CA and Application certificate extensions
# as well as the team, so another Apple certificate type cannot sign an update.
DEVELOPER_ID_REQUIREMENT = (
    f'identifier "{BUNDLE_ID}" and anchor apple generic '
    'and certificate 1[field.1.2.840.113635.100.6.2.6] exists '
    'and certificate leaf[field.1.2.840.113635.100.6.1.13] exists '
    'and certificate leaf[subject.OU] = "2C88QC6Q3G"'
)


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


def _check_signer(bundle: Path, requirement: str) -> None:
    # Check the outer app's identity separately from --deep verification of its
    # nested code. Frameworks have their own identifiers.
    run_tool(["/usr/bin/codesign", "--verify", "--strict", "--all-architectures",
              "--test-requirement", "=" + requirement, str(bundle)])


def signing_requirement(bundle: Path) -> str:
    """Both trusted installations may move forwards only to Developer ID."""
    try:
        _check_signer(bundle, f"({LEGACY_REQUIREMENT}) or ({DEVELOPER_ID_REQUIREMENT})")
    except RuntimeError as error:
        raise ValueError("This copy of accessible-ha isn't signed by a recognised publisher. "
                         "Download the latest Mac version from the release page.") from error
    return DEVELOPER_ID_REQUIREMENT


# Mach-O constants from mach/machine.h, mach-o/loader.h and mach-o/fat.h.
# Match the generic CPUs exactly, not specialised arm64e or x86_64h variants.
_MAC_CPUS = {"arm64": (0x0100000C, 0), "x86_64": (0x01000007, 3)}
_MACH_HEADER = struct.Struct("<8I")
_FAT_RECORDS = {
    0xCAFEBABE: struct.Struct(">5I"), 0xBEBAFECA: struct.Struct("<5I"),
    0xCAFEBABF: struct.Struct(">IIQQII"), 0xBFBAFECA: struct.Struct("<IIQQII"),
}


def _supports_cpu(executable: Path, machine: str) -> bool:
    """Read the signed executable directly. lipo needs Apple's developer tools."""
    wanted = _MAC_CPUS[machine]
    with executable.open("rb") as source:
        length = os.fstat(source.fileno()).st_size

        def matches_slice(offset: int, size: int) -> bool:
            if size < _MACH_HEADER.size or offset + size > length:
                return False
            source.seek(offset)
            header = source.read(_MACH_HEADER.size)
            if len(header) != _MACH_HEADER.size:
                return False
            magic, cpu, subtype, kind, _, commands_size, _, _ = _MACH_HEADER.unpack(header)
            return (magic == 0xFEEDFACF and kind == 2  # MH_MAGIC_64, MH_EXECUTE
                    and (cpu, subtype & 0xFFFFFF) == wanted
                    and commands_size <= size - _MACH_HEADER.size)

        prefix = source.read(8)
        if len(prefix) != 8:
            return False
        magic = int.from_bytes(prefix[:4], "big")
        record = _FAT_RECORDS.get(magic)
        if record is None:
            return matches_slice(0, length)
        count = int.from_bytes(prefix[4:], "big" if record.format.startswith(">") else "little")
        if not 1 <= count <= 64:
            return False
        table = source.read(record.size * count)
        if len(table) != record.size * count:
            return False
        found = False
        for cpu, subtype, offset, size, *_ in record.iter_unpack(table):
            if offset < 8 + len(table) or size < _MACH_HEADER.size or offset + size > length:
                return False
            if (cpu, subtype & 0xFFFFFF) == wanted:
                # A fat table entry alone isn't enough. Check its slice as well.
                if found or not matches_slice(offset, size):
                    return False
                found = True
        return found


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
            _check_signer(bundle, requirement)
        except RuntimeError as error:
            raise ValueError("The update doesn't have the expected Developer ID signature. "
                             "Your current app has been kept.") from error
    if not _supports_cpu(executable, architecture()):
        raise ValueError("The macOS update's executable does not support this app's CPU architecture.")


def copy_bundle(source: Path, destination: Path, *, expected_version: str | None = None,
                requirement: str | None = None) -> None:
    if destination.exists() or destination.is_symlink():
        raise ValueError("The macOS bundle copy destination must not exist.")
    run_tool(["/usr/bin/ditto", "--rsrc", "--extattr", "--acl", "--qtn", str(source), str(destination)], timeout=180)
    validate_bundle(destination, expected_version=expected_version, requirement=requirement)


# Runs after the app quits, so it can't be part of it. The values arrive as arguments and
# never become part of the script. Keep the old bundle until macOS accepts the launch.
INSTALL_SCRIPT = r"""
pid=$1 target=$2 staging=$3 version=$4 result=$5
new="$staging/new.app"
old="$staging/previous.app"
trap '' HUP
finish() {
    printf '%s\n' "$1" "$2" > "$result"
    printf '%s\n' "$2"
}
move_bundle() {
    # mv would nest an app inside an occupied destination. Use rename(2).
    [ -d "$1" ] && [ ! -L "$1" ] && [ ! -e "$2" ] && [ ! -L "$2" ] &&
        /usr/bin/perl -e 'rename $ARGV[0], $ARGV[1] or die "rename: $!\n"' "$1" "$2"
}
discard_unused_stage() {
    [ ! -e "$old" ] && [ ! -L "$old" ] && /bin/rm -rf "$staging"
}
count=0
while /bin/kill -0 "$pid" 2>/dev/null; do
    count=$((count + 1))
    if [ "$count" -ge 600 ]; then
        finish error "accessible-ha didn't close within two minutes, so the update wasn't installed."
        discard_unused_stage
        exit 1
    fi
    /bin/sleep 0.2
done
# A starting app calls remove_old_versions. Its cleanup must ignore this
# directory during launch and after any failure that leaves a recovery copy.
if ! /bin/mkdir "$staging/keep" || ! move_bundle "$target" "$old"; then
    finish error "The update couldn't replace the app, so the previous version was kept."
    discard_unused_stage
    /usr/bin/open "$target"
    exit 1
fi
if ! move_bundle "$new" "$target"; then
    if move_bundle "$old" "$target"; then
        finish error "The new version couldn't be moved into place, so the previous version was kept."
        discard_unused_stage
        /usr/bin/open "$target"
    else
        finish error "The update failed and the previous version couldn't be put back. It's in $old."
    fi
    exit 1
fi
# The new process may read the result before open returns.
finish ok "$version"
if /usr/bin/open "$target"; then
    /bin/rm -rf "$staging"
    exit 0
fi
if move_bundle "$target" "$new" && move_bundle "$old" "$target"; then
    finish error "macOS couldn't open the update. The previous version was restored."
    # Only the failed replacement remains. Let normal stale-stage cleanup remove it.
    /bin/rmdir "$staging/keep"
    if ! /usr/bin/open "$target"; then
        finish error "macOS couldn't open either version. The previous version is back at $target."
    fi
else
    finish error "macOS couldn't open the update or restore the previous version. Recover it from $old."
fi
exit 1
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
