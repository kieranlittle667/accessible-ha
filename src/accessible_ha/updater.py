"""GitHub release checks and the portable self-update helper."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import hashlib
import os
from pathlib import Path
import platform
import plistlib
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from typing import Iterable
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zipfile import ZipFile

from accessible_ha import __version__
from accessible_ha.security.update_manifest import (
    MANIFEST_NAME, MAX_MANIFEST_BYTES, asset_name, architecture, release_url, verify_manifest,
)
from accessible_ha.security.update_archive import validate_archive
from accessible_ha.security import macos_update


PROJECT_URL = "https://github.com/kieranlittle667/accessible-ha"
RELEASES_API_URL = "https://api.github.com/repos/kieranlittle667/accessible-ha/releases?per_page=100"
APP_NAME = "accessible-ha"
LEGACY_APP_NAME = "Accessible Home Assistant"
USER_AGENT = f"{APP_NAME}/{__version__} updater"
PRESERVED_NAMES = frozenset({"Backups", "Config", "Logs", "Settings"})
FILE_WAIT_SECONDS = 30


@dataclass(frozen=True, slots=True)
class ReleaseAsset:
    name: str
    download_url: str
    digest: str = ""


@dataclass(frozen=True, slots=True)
class Release:
    tag: str
    page_url: str
    notes: str
    assets: tuple[ReleaseAsset, ...]
    draft: bool = False
    prerelease: bool = False

    @property
    def version_text(self) -> str:
        return self.tag.strip().lstrip("vV")


class _UpdateRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _validate_download_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _validate_download_url(url: str) -> None:
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or parsed.username is not None or parsed.password is not None
            or parsed.port not in (None, 443) or parsed.fragment
            or any(c.isspace() or ord(c) < 32 for c in url)
            or parsed.hostname not in {"github.com", "api.github.com", "release-assets.githubusercontent.com"}):
        raise ValueError("Updates require HTTPS on an approved GitHub download host.")


urlopen = build_opener(_UpdateRedirects()).open


def _read_bounded(response, limit: int) -> bytes:
    data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("The update response exceeds its size limit.")
    return data


def safe_release_page(release: Release) -> str:
    try:
        return release_url(release.tag)
    except ValueError:
        return f"{PROJECT_URL}/releases"


def parse_version(value: str) -> tuple[int, ...] | None:
    """Return a comparable numeric release version, ignoring a leading v."""
    text = value.strip().lstrip("vV")
    parts = text.split(".")
    if not parts or any(not part.isdigit() for part in parts):
        return None
    numbers = tuple(int(part) for part in parts)
    return numbers + (0,) * (3 - len(numbers))


def releases_from_json(payload: str) -> list[Release]:
    rows = json.loads(payload)
    if not isinstance(rows, list):
        raise ValueError("GitHub returned an unexpected releases response.")
    releases: list[Release] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        assets = tuple(
            ReleaseAsset(
                str(asset.get("name", "")),
                str(asset.get("browser_download_url", "")),
                str(asset.get("digest", "") or ""),
            )
            for asset in (row.get("assets") if isinstance(row.get("assets"), list) else [])
            if isinstance(asset, dict)
        )
        releases.append(
            Release(
                tag=str(row.get("tag_name", "")),
                page_url=str(row.get("html_url", "")),
                notes=str(row.get("body", "") or ""),
                assets=assets,
                draft=bool(row.get("draft", False)),
                prerelease=bool(row.get("prerelease", False)),
            )
        )
    return releases


def fetch_releases(timeout: float = 20) -> list[Release]:
    request = Request(
        RELEASES_API_URL,
        headers={"Accept": "application/vnd.github+json", "User-Agent": USER_AGENT},
    )
    with urlopen(request, timeout=timeout) as response:
        _validate_download_url(response.geturl())
        return releases_from_json(_read_bounded(response, 4 * 1024 * 1024).decode("utf-8"))


def latest_release(releases: Iterable[Release]) -> Release | None:
    versioned = [
        (version, release)
        for release in releases
        if not release.draft
        and not release.prerelease
        and (version := parse_version(release.version_text)) is not None
    ]
    return max(versioned, key=lambda item: item[0])[1] if versioned else None


def newer_releases(
    releases: Iterable[Release], current_version: str = __version__
) -> list[Release]:
    current = parse_version(current_version)
    if current is None:
        return []
    result = [
        release
        for release in releases
        if not release.draft
        and not release.prerelease
        and (version := parse_version(release.version_text)) is not None
        and version > current
    ]
    return sorted(result, key=lambda release: parse_version(release.version_text) or ())


def update_release_notes(releases: Iterable[Release], current_version: str = __version__) -> str:
    updates = newer_releases(releases, current_version)
    latest = updates[-1].version_text if updates else current_version
    lines = [
        f"Your version: {current_version}",
        f"New version: {latest}",
        "",
        f"Changes between {current_version} and {latest}",
    ]
    for release in updates:
        lines.extend(("", release.tag, format_release_notes(release.notes)))
    if not updates:
        lines.extend(("", "No release notes were provided for this update."))
    return "\n".join(lines).rstrip()


def format_release_notes(markdown: str) -> str:
    if not markdown.strip():
        return "No release notes were provided for this update."
    result: list[str] = []
    previous_blank = True
    for raw_line in markdown.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw_line.rstrip()
        stripped = line.lstrip()
        if not stripped:
            if not previous_blank:
                result.append("")
            previous_blank = True
            continue
        if stripped.startswith("#"):
            line = stripped.lstrip("#").strip()
        result.append(line)
        previous_blank = False
    return "\n".join(result).rstrip()


def release_asset(release: Release, system: str | None = None) -> ReleaseAsset | None:
    try:
        wanted = asset_name(system or platform.system(), architecture())
    except ValueError:
        return None
    return next((asset for asset in release.assets if asset.name == wanted), None)


def installation_root(executable: Path | None = None, system: str | None = None) -> Path | None:
    if not getattr(sys, "frozen", False) and executable is None:
        return None
    executable = (executable or Path(sys.executable)).resolve()
    system = system or platform.system()
    if system == "Darwin":
        for parent in executable.parents:
            if parent.suffix == ".app":
                return parent
        return None
    return executable.parent


def _helper_parent() -> Path:
    # mkdtemp creates an unpredictable, mode-0700 directory on POSIX. Windows
    # uses the current user's private temporary directory and inherited ACLs.
    return Path(tempfile.gettempdir()).resolve()


class UpdateCancelled(Exception):
    """The update was cancelled before anything was installed."""


def _stop_if_cancelled(cancelled: threading.Event | None) -> None:
    if cancelled is not None and cancelled.is_set():
        raise UpdateCancelled("Update cancelled. Nothing was installed.")


def start_self_update(release: Release, cancelled: threading.Event | None = None) -> bool:
    """Authenticate metadata before closing the app or copying the helper."""
    target = installation_root()
    if target is None or platform.system() not in {"Windows", "Darwin"}:
        return False
    _validate_installation(target)
    if platform.system() == "Darwin":
        macos_update.preflight(target)
        macos_update.validate_bundle(target, expected_version=__version__)
    url = release_url(release.tag, MANIFEST_NAME)
    with urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=20) as response:
        _validate_download_url(response.geturl())
        manifest = _read_bounded(response, MAX_MANIFEST_BYTES)
    verify_manifest(manifest, expected_tag=release.tag)
    _validate_installation(target)
    if platform.system() == "Darwin":
        _prepare_macos_update(manifest, target, cancelled)
        return True
    _stop_if_cancelled(cancelled)
    helper_root = Path(tempfile.mkdtemp(prefix="AccessibleHAUpdater-", dir=_helper_parent()))
    helper_app = helper_root / "app"
    shutil.copytree(target, helper_app)
    relative_executable = Path(sys.executable).resolve().relative_to(target)
    helper_executable = helper_app / relative_executable
    (helper_root / MANIFEST_NAME).write_bytes(manifest)
    (helper_root / "request.json").write_text(json.dumps({
        "target": str(target), "pid": os.getpid(), "tag": release.tag,
    }), encoding="utf-8")
    environment = os.environ.copy()
    environment["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    try:
        _stop_if_cancelled(cancelled)
        process = subprocess.Popen([str(helper_executable), "--apply-update"], cwd=helper_app,
                                   close_fds=True, env=environment)
        _wait_for_helper_ready(process, helper_root)
        if cancelled is not None and cancelled.is_set():
            process.terminate()  # It would install the update once this app is closed.
            _stop_if_cancelled(cancelled)
    except BaseException:
        _mark_helper_finished(helper_root)
        raise
    return True


def _mark_helper_finished(helper_root: Path) -> None:
    """Let a later start delete this copy of the app, whether or not the update worked."""
    try:
        (helper_root / "completed").touch()
    except OSError:
        pass


def _prepare_macos_update(
    manifest: bytes, target: Path, cancelled: threading.Event | None = None,
) -> None:
    """Download, check and stage the new app while this one is still open.

    Once that has all worked, a small script waits for this app to quit, swaps the
    bundles, deletes the old one and opens the new one. Nothing else is left behind.
    """
    update = verify_manifest(manifest)
    version = update.tag[1:]
    requirement = macos_update.signing_requirement(target)
    work = Path(tempfile.mkdtemp(prefix="AccessibleHAUpdate-", dir=_helper_parent()))
    staging = None
    try:
        source = _download_and_unpack(update, work, target)
        macos_update.validate_bundle(source, expected_version=version, requirement=requirement)
        # Staged on the app's own volume, so the swap is two renames.
        staging = Path(tempfile.mkdtemp(prefix=".accessible-ha-update-", dir=target.parent))
        macos_update.copy_bundle(source, staging / "new.app", expected_version=version,
                                 requirement=requirement)
        _stop_if_cancelled(cancelled)
        _write_update_log(target, f"Update {update.tag} downloaded and checked. Installing it once accessible-ha closes.")
        macos_update.start_installer(target, staging, version, os.getpid(),
                                     _macos_result_path(), _macos_log_root() / "Update.log")
    except BaseException:
        if staging is not None:
            shutil.rmtree(staging, ignore_errors=True)
        raise
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _macos_log_root() -> Path:
    return Path.home() / "Library/Logs/accessible-ha"


def _macos_result_path() -> Path:
    return _macos_log_root() / "last-update.txt"


def take_macos_update_result() -> tuple[bool, str] | None:
    """How the last Mac update went, once: (True, version) or (False, reason)."""
    if platform.system() != "Darwin":
        return None
    return macos_update.take_install_result(_macos_result_path())


def _wait_for_helper_ready(process, helper_root: Path, timeout: float = 30) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        error = helper_root / "startup-error.txt"
        if error.is_file():
            with error.open("rb") as source:
                message = _read_bounded(source, 8192).decode("utf-8", errors="replace")
            raise RuntimeError(f"The updater could not start. Your app is still open. {message}")
        if (helper_root / "ready").is_file():
            return
        if process.poll() is not None:
            raise RuntimeError("The updater exited before it was ready. Your app is still open; try again or install the signed release manually.")
        time.sleep(0.1)
    if process.poll() is None:
        process.terminate()  # Only the helper created by this call; parent stays open.
    raise TimeoutError("The updater did not become ready. Your app is still open; no replacement was started.")


def _validate_installation(target: Path) -> None:
    if not target.is_absolute() or target == Path(target.anchor) or target.is_symlink() or target.is_junction():
        raise ValueError("The update target must be an existing application directory.")
    # Reject linked parents as well: portable installation paths must be stable.
    for path in (target, *target.parents):
        if path.is_symlink() or path.is_junction():
            raise ValueError("Updates cannot replace a linked installation path.")
    executable = target / ("Contents/MacOS/accessible-ha" if target.suffix == ".app" else "accessible-ha.exe")
    if not target.is_dir() or not executable.is_file() or executable.is_symlink():
        raise ValueError("The update target is not an accessible-ha installation.")


def apply_update_from_command_line(arguments: list[str]) -> bool:
    """The helper derives its request location; URLs/restart commands are not CLI options."""
    if "--apply-update" not in arguments:
        return False
    target = None
    helper_root = None
    helper_ready = False
    try:
        # Only Windows uses the copied helper. Mac updates must always use
        # _prepare_macos_update and its native code signature checks.
        if platform.system() != "Windows" or arguments != ["--apply-update"] or not getattr(sys, "frozen", False):
            raise ValueError("Update mode can only run from the packaged update helper.")
        helper_app = installation_root()
        if helper_app is None:
            raise ValueError("Invalid update helper location.")
        helper_candidate = helper_app.parent
        if (helper_candidate.parent != _helper_parent() or not helper_candidate.name.startswith("AccessibleHAUpdater-")
                or helper_candidate.is_symlink() or helper_candidate.is_junction()):
            raise ValueError("Invalid update helper location.")
        helper_root = helper_candidate
        request_path = helper_root / "request.json"
        manifest_path = helper_root / MANIFEST_NAME
        if request_path.is_symlink() or manifest_path.is_symlink():
            raise ValueError("Linked update requests are not supported.")
        with request_path.open("rb") as source:
            request = json.loads(_read_bounded(source, 4096))
        with manifest_path.open("rb") as source:
            manifest = _read_bounded(source, MAX_MANIFEST_BYTES)
        update = verify_manifest(manifest, expected_tag=request["tag"])
        candidate = Path(request["target"])
        _validate_installation(candidate)
        candidate = candidate.resolve()
        if candidate == helper_root or helper_root in candidate.parents or candidate in helper_root.parents:
            raise ValueError("The update target overlaps the helper.")
        pid = request["pid"]
        if type(pid) is not int or pid <= 0 or pid == os.getpid():
            raise ValueError("Invalid update parent process.")
        target = candidate
        (helper_root / "ready").touch()
        helper_ready = True
        _write_update_log(target, f"Preparing authenticated update {update.tag}.")
        _apply_downloaded_update(manifest, target, helper_root, wait_pid=pid)
        _write_update_log(target, "Update applied. Restarting accessible-ha.")
        _start_app(target)
    except Exception as error:
        if target is not None:
            _write_update_log(target, f"ERROR: {error}")
        if helper_root is not None and not helper_ready:
            try:
                (helper_root / "startup-error.txt").write_bytes(str(error).encode("utf-8")[:8192])
            except OSError:
                _show_updater_error(str(error))
        else:
            _show_updater_error(str(error))
        if helper_ready:
            _reopen_after_failure(target, pid)
    if helper_root is not None:
        _mark_helper_finished(helper_root)
    return True


def _start_app(target: Path) -> None:
    # Not from the app folder, so the app doesn't keep that folder in use.
    subprocess.Popen([str(target / "accessible-ha.exe")], cwd=Path.home(), close_fds=True)


def _reopen_after_failure(target: Path, pid: int) -> None:
    """The app closed for the update, so open the copy that is still installed."""
    try:
        _wait_for_process_exit(pid, 0)  # Raises if it never closed.
        _validate_installation(target)
        _start_app(target)
    except Exception as error:
        _write_update_log(target, f"Could not reopen accessible-ha: {error}")


def _replace_installed_files(target: Path, replacement: Path, backup: Path) -> None:
    """Swap the app's files one at a time, leaving the app folder where it is.

    Windows won't rename a folder that File Explorer or a terminal is using, but it
    will move the files inside it. Preserved folders are never moved.
    """
    _wait_until_not_running(target / "accessible-ha.exe")
    preserved = {name.casefold() for name in PRESERVED_NAMES}
    moved: list[tuple[Path, Path]] = []

    def move(source: Path, destination: Path) -> None:
        destination.parent.mkdir(parents=True, exist_ok=True)
        _move_file(source, destination)
        moved.append((source, destination))

    try:
        for path in _files_below(target):
            relative = path.relative_to(target)
            if relative.parts[0].casefold() not in preserved:
                move(path, backup / relative)
        # Folders the new version doesn't have, such as an old library's, go too.
        _remove_empty_folders(target, keep=preserved)
        for path in _files_below(replacement):
            relative = path.relative_to(replacement)
            destination = target / relative
            if relative.parts[0].casefold() not in preserved or not os.path.lexists(destination):
                move(path, destination)
    except Exception as error:
        try:
            for source, destination in reversed(moved):
                source.parent.mkdir(parents=True, exist_ok=True)
                _move_file(destination, source)
        except OSError as rollback_error:
            raise RuntimeError(
                f"The update failed and the previous files could not all be put back. They are in "
                f"{backup}. Install the latest release by hand.\n\n{rollback_error}"
            ) from error
        shutil.rmtree(backup.parent, ignore_errors=True)  # Only the unused new version is left.
        if isinstance(error, PermissionError):
            raise RuntimeError(
                "A file in the app folder is in use by another program, so the update was not "
                f"installed. Close it, then check for updates again.\n\n{error}"
            ) from error
        raise
    # What's left of the new version is empty folders. Only "previous" should remain.
    shutil.rmtree(replacement, ignore_errors=True)


def _files_below(folder: Path) -> list[Path]:
    """Every file below a folder. A link or junction is listed, never followed."""
    files: list[Path] = []
    for entry in list(folder.iterdir()):
        if entry.is_dir() and not entry.is_symlink() and not entry.is_junction():
            files.extend(_files_below(entry))
        else:
            files.append(entry)
    return files


def _remove_empty_folders(folder: Path, keep: set[str] = frozenset()) -> None:
    for entry in list(folder.iterdir()):
        if (entry.name.casefold() in keep or not entry.is_dir()
                or entry.is_symlink() or entry.is_junction()):
            continue
        _remove_empty_folders(entry)
        try:
            entry.rmdir()
        except OSError:
            pass  # Not empty, or being looked at. An empty folder does no harm.


def _move_file(source: Path, destination: Path) -> None:
    """Rename a file, waiting a while if another program still has it open."""
    deadline = time.monotonic() + FILE_WAIT_SECONDS
    while True:
        try:
            source.rename(destination)
            return
        except PermissionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.5)


def _wait_until_not_running(executable: Path) -> None:
    """Windows lets a running program be moved, so check no other copy is open first."""
    deadline = time.monotonic() + FILE_WAIT_SECONDS
    while True:
        try:
            with executable.open("r+b"):  # Refused while it is running. Nothing is written.
                return
        except PermissionError as error:
            if time.monotonic() >= deadline:
                raise RuntimeError(
                    "Another copy of accessible-ha is open from this folder, so the update was not "
                    "installed. Close it, then check for updates again."
                ) from error
            time.sleep(0.5)


def _apply_downloaded_update(
    manifest: bytes, target: Path, temp_root: Path, *, wait_pid: int = 0,
) -> None:
    update = verify_manifest(manifest)
    _validate_installation(target)
    work = Path(tempfile.mkdtemp(prefix="payload-", dir=temp_root))
    source = _download_and_unpack(update, work, target)
    transaction = Path(tempfile.mkdtemp(prefix=".accessible-ha-update-", dir=target.parent))
    replacement, backup = transaction / "new", transaction / "previous"
    shutil.copytree(source, replacement)
    _wait_for_process_exit(wait_pid)
    verify_manifest(manifest)
    _validate_installation(target)
    _replace_installed_files(target, replacement, backup)


def _download_and_unpack(update, work: Path, target: Path) -> Path:
    """Download the signed package into work, check it, and return the unpacked app."""
    archive = work / "update.zip"
    stage = work / "stage"
    stage.mkdir()
    request = Request(update.download_url, headers={"User-Agent": USER_AGENT})
    deadline = time.monotonic() + 300
    with urlopen(request, timeout=30) as response, archive.open("xb") as output:
        _validate_download_url(response.geturl())
        total = 0
        while chunk := response.read(min(1024 * 1024, update.size - total + 1)):
            total += len(chunk)
            if total > update.size or time.monotonic() > deadline:
                raise ValueError("The update download exceeded its signed size or time limit.")
            output.write(chunk)
    if total != update.size:
        raise ValueError("The update download does not match its signed size.")
    _verify_digest(archive, "sha256:" + update.sha256)
    _extract_update_archive(archive, stage)
    source = _find_update_source(stage, target)
    if source is None:
        raise ValueError("The downloaded ZIP does not contain the expected application layout.")
    return source


def _verify_digest(archive: Path, expected_digest: str) -> None:
    if not expected_digest:
        raise ValueError("The release asset does not include a SHA-256 digest.")
    algorithm, separator, expected = expected_digest.partition(":")
    if separator != ":" or algorithm.casefold() != "sha256" or len(expected) != 64:
        raise ValueError("The release asset has an invalid SHA-256 digest.")
    checksum = hashlib.sha256()
    with archive.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            checksum.update(chunk)
    actual = checksum.hexdigest()
    if actual.casefold() != expected.casefold():
        raise ValueError("The downloaded update failed its SHA-256 integrity check.")


def _safe_extract(archive: ZipFile, destination: Path) -> None:
    _validate_archive_paths(archive, destination)
    archive.extractall(destination)


def _validate_archive_paths(archive: ZipFile, destination: Path) -> None:
    validate_archive(archive, destination, allow_symlinks=platform.system() == "Darwin")


def _extract_update_archive(archive_path: Path, destination: Path) -> None:
    if platform.system() == "Darwin":
        # Release bundles are made with ditto; using it to unpack retains executable
        # modes, framework symlinks, extended attributes, and the code signature.
        with ZipFile(archive_path) as archive:
            _validate_archive_paths(archive, destination)
        macos_update.run_tool(
            ["/usr/bin/ditto", "-x", "-k", "--rsrc", "--extattr", "--acl", "--qtn",
             str(archive_path), str(destination)], timeout=180,
        )
        _validate_extracted_symlinks(destination)
        return
    with ZipFile(archive_path) as archive:
        _safe_extract(archive, destination)


def _find_update_source(stage: Path, target: Path) -> Path | None:
    source = stage / ("accessible-ha.app" if target.suffix == ".app" else APP_NAME)
    executable = source / ("Contents/MacOS/accessible-ha" if target.suffix == ".app" else "accessible-ha.exe")
    if source.is_symlink() or not executable.is_file() or executable.is_symlink():
        return None
    return source


def _validate_extracted_symlinks(destination: Path) -> None:
    root = destination.resolve()
    for path in destination.rglob("*"):
        if not path.is_symlink():
            continue
        resolved = path.resolve()
        if resolved != root and root not in resolved.parents:
            raise ValueError("The update ZIP contains an unsafe symbolic link.")


def _wait_for_process_exit(pid: int, timeout: float = 30) -> None:
    if pid <= 0:
        return
    if platform.system() == "Windows":
        # os.kill(pid, 0) terminates a process on Windows; it is only a probe on POSIX.
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.WaitForSingleObject.restype = wintypes.DWORD
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        handle = kernel32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE only
        if not handle:
            error = ctypes.get_last_error()
            if error == 87:  # ERROR_INVALID_PARAMETER: process already exited
                return
            raise ctypes.WinError(error)
        try:
            status = kernel32.WaitForSingleObject(handle, max(0, int(timeout * 1000)))
            if status == 0:
                return
            if status != 0x102:  # WAIT_TIMEOUT
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            kernel32.CloseHandle(handle)
        raise TimeoutError("The app is still running; the update was not applied.")
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        time.sleep(0.25)
    raise TimeoutError("The app is still running; the update was not applied.")


def _write_update_log(target: Path, message: str) -> None:
    try:
        log_root = (Path.home() / "Library/Logs/accessible-ha" if target.suffix == ".app"
                    else target / "Logs")
        log_root.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")
        with (log_root / "Update.log").open("a", encoding="utf-8") as log:
            log.write(f"{timestamp} {message}\n")
    except OSError:
        pass


def _show_updater_error(message: str) -> None:
    try:
        import wx

        app = wx.App(False)
        wx.MessageBox(
            f"accessible-ha update failed:\n\n{message}",
            "accessible-ha updater",
            wx.OK | wx.ICON_ERROR,
        )
        app.Destroy()
    except Exception:
        pass


def remove_old_versions(target: Path | None = None, max_age_seconds: int = 86_400) -> None:
    """Delete the earlier copies of the app that updates leave beside it.

    Only call this from a running app: that it started is the evidence that the
    previous version is no longer needed for recovery.
    """
    target = target or installation_root()
    if target is None or platform.system() not in {"Windows", "Darwin"}:
        return
    cutoff = time.time() - max_age_seconds
    for folder in target.parent.glob(".accessible-ha-update-*"):
        try:
            if folder.is_symlink() or folder.is_junction() or not folder.is_dir():
                continue
            names = {entry.name for entry in folder.iterdir()}
            # Anything else in there was not put there by the updater. Both
            # "new" and "previous" mean a swap that never finished, where
            # "previous" may hold the only copy of someone's settings.
            if (not names <= {"new", "new.app", "previous", "previous.app"} or {"new", "previous"} <= names
                    or {"new.app", "previous.app"} <= names):
                continue
            # A recent folder may belong to an update that is still being staged.
            if not _holds_replaced_version(folder, names) and folder.stat().st_mtime >= cutoff:
                continue
            shutil.rmtree(folder)
            _write_update_log(target, f"Removed the earlier version in {folder.name}.")
        except OSError:
            pass  # Still in use or not ours to delete; the next start tries again.


def _holds_replaced_version(folder: Path, names: set[str]) -> bool:
    if names == {"previous"}:  # Windows only leaves this once the old files are out.
        return True
    if names != {"previous.app"}:
        return False
    # On Mac the same path holds the new bundle until the two are exchanged.
    try:
        with (folder / "previous.app/Contents/Info.plist").open("rb") as source:
            info = plistlib.loads(source.read(64 * 1024))
        version = parse_version(str(info["CFBundleShortVersionString"]))
    except (OSError, ValueError, KeyError, TypeError):
        return False
    return version is not None and version < parse_version(__version__)


def remove_old_versions_in_background() -> None:
    threading.Thread(target=remove_old_versions, daemon=True).start()


def cleanup_stale_updaters(max_age_seconds: int = 86_400) -> None:
    cutoff = time.time() - max_age_seconds
    for path in _helper_parent().glob("AccessibleHAUpdater-*"):
        try:
            if (path.is_symlink() or path.is_junction() or not path.is_dir()
                    or not (path / "completed").is_file()):
                continue
            if path.stat().st_mtime < cutoff:
                # Never traverse a redirected tree during unattended cleanup.
                # macOS helper bundles contain legitimate internal links, so
                # rmtree uses its native no-follow handling for those entries.
                shutil.rmtree(path)
        except OSError:
            pass
