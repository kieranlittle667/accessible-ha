from pathlib import Path
import hashlib
from unittest.mock import patch
from zipfile import ZipFile

import pytest

from accessible_ha import updater
from accessible_ha.updater import (
    _apply_downloaded_update,
    Release,
    ReleaseAsset,
    _find_update_source,
    _safe_extract,
    _verify_digest,
    apply_update_from_command_line,
    latest_release,
    newer_releases,
    parse_version,
    release_asset,
    releases_from_json,
    update_release_notes,
)


def sample_release(tag: str, *, draft: bool = False, prerelease: bool = False) -> Release:
    return Release(
        tag,
        f"https://example.test/{tag}",
        f"# What's new in {tag}\n\n- Change in {tag}",
        (
            ReleaseAsset("accessible-ha-Windows-x86_64.zip", "https://example.test/windows", "sha256:" + "0" * 64),
            ReleaseAsset("accessible-ha-macOS-x86_64.zip", "https://example.test/macos", "sha256:" + "0" * 64),
        ),
        draft,
        prerelease,
    )


def test_parse_version_accepts_the_release_tag_format() -> None:
    assert parse_version("v1.2") == (1, 2, 0)
    assert parse_version("0.1.8") == (0, 1, 8)
    assert parse_version("release-1") is None


def test_release_parser_reads_assets_and_flags() -> None:
    releases = releases_from_json(
        '[{"tag_name":"v1.2.3","html_url":"https://example.test/release",'
        '"body":"notes","draft":false,"prerelease":false,"assets":'
        '[{"name":"Windows.zip","browser_download_url":"https://example.test/file",'
        '"digest":"sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}]}]'
    )
    assert releases[0].version_text == "1.2.3"
    assert releases[0].assets[0].download_url == "https://example.test/file"
    assert releases[0].assets[0].digest.startswith("sha256:")


def test_latest_release_ignores_drafts_and_prereleases() -> None:
    releases = [sample_release("v1.1.0"), sample_release("v2.0.0", prerelease=True), sample_release("v3.0.0", draft=True)]
    assert latest_release(releases).tag == "v1.1.0"


def test_release_notes_accumulate_every_version_being_installed() -> None:
    releases = [sample_release("v0.1.9"), sample_release("v0.2.0"), sample_release("v0.1.8")]
    assert [release.tag for release in newer_releases(releases, "0.1.8")] == ["v0.1.9", "v0.2.0"]
    notes = update_release_notes(releases, "0.1.8")
    assert "Your version: 0.1.8" in notes
    assert "New version: 0.2.0" in notes
    assert "v0.1.9" in notes
    assert "v0.2.0" in notes


def test_release_asset_selects_only_the_current_platform_package(monkeypatch) -> None:
    monkeypatch.setattr("accessible_ha.updater.platform.machine", lambda: "x86_64")
    release = sample_release("v1.0.0")
    assert release_asset(release, "Windows").download_url.endswith("windows")
    assert release_asset(release, "Darwin").download_url.endswith("macos")
    assert release_asset(release, "Linux") is None


def test_safe_extract_rejects_parent_directory_paths(tmp_path: Path) -> None:
    archive_path = tmp_path / "unsafe.zip"
    with ZipFile(archive_path, "w") as archive:
        archive.writestr("../escaped.txt", "unsafe")
    with ZipFile(archive_path) as archive, pytest.raises(ValueError, match="unsafe path"):
        _safe_extract(archive, tmp_path / "stage")
    assert not (tmp_path / "escaped.txt").exists()


def test_update_digest_must_match_download(tmp_path: Path) -> None:
    archive = tmp_path / "update.zip"
    archive.write_bytes(b"release payload")
    digest = "sha256:" + hashlib.sha256(archive.read_bytes()).hexdigest()
    _verify_digest(archive, digest)
    with pytest.raises(ValueError, match="integrity check"):
        _verify_digest(archive, "sha256:" + "0" * 64)
    with pytest.raises(ValueError, match="does not include"):
        _verify_digest(archive, "")


def test_find_windows_update_source_accepts_release_archive_layout(tmp_path: Path) -> None:
    source = tmp_path / "stage" / "accessible-ha"
    source.mkdir(parents=True)
    (source / "accessible-ha.exe").touch()
    target = tmp_path / "installed" / "Accessible Home Assistant"
    assert _find_update_source(tmp_path / "stage", target) == source


def test_downloaded_update_replaces_app_and_preserves_local_data(tmp_path: Path, signed_manifest) -> None:
    target = tmp_path / "installed" / "Accessible Home Assistant"
    target.mkdir(parents=True)
    (target / "accessible-ha.exe").write_text("old", encoding="utf-8")
    (target / "obsolete.dll").write_text("obsolete", encoding="utf-8")
    (target / "Logs").mkdir()
    (target / "Logs" / "user.log").write_text("keep", encoding="utf-8")
    archive_path = tmp_path / "release.zip"
    with ZipFile(archive_path, "w") as archive:
        archive.writestr("accessible-ha/accessible-ha.exe", "new")
        archive.writestr("accessible-ha/_internal/runtime.dll", "runtime")
    manifest = signed_manifest(archive_path.read_bytes())
    (tmp_path / "helper").mkdir()
    response = archive_path.open("rb")
    response.geturl = lambda: "https://release-assets.githubusercontent.com/update.zip"
    with (
        patch("accessible_ha.updater.urlopen", return_value=response),
        patch("accessible_ha.updater.platform.system", return_value="Windows"),
    ):
        _apply_downloaded_update(
            manifest, target, tmp_path / "helper"
        )
    assert (target / "accessible-ha.exe").read_text(encoding="utf-8") == "new"
    assert not (target / "Accessible Home Assistant.exe").exists()
    assert (target / "_internal" / "runtime.dll").is_file()
    assert (target / "Logs" / "user.log").read_text(encoding="utf-8") == "keep"
    assert not (target / "obsolete.dll").exists()


def test_updater_command_waits_applies_and_restarts(tmp_path: Path, signed_manifest, monkeypatch) -> None:
    import json
    import sys
    target = tmp_path / "installed"
    target.mkdir()
    restart = target / "accessible-ha.exe"
    restart.touch()
    helper = tmp_path / "AccessibleHAUpdater-test"
    app = helper / "app"
    app.mkdir(parents=True)
    manifest = signed_manifest()
    (helper / "accessible-ha-update.json").write_bytes(manifest)
    (helper / "request.json").write_text(json.dumps({"target": str(target), "pid": 42, "tag": "v99.0.0"}))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    with (
        patch("accessible_ha.updater.installation_root", return_value=app),
        patch("accessible_ha.updater._helper_parent", return_value=tmp_path),
        patch("accessible_ha.updater._apply_downloaded_update") as apply,
        patch("accessible_ha.updater._write_update_log"),
        patch("accessible_ha.updater.subprocess.Popen") as popen,
    ):
        handled = apply_update_from_command_line(["--apply-update"])
    assert handled
    apply.assert_called_once_with(manifest, target.resolve(), helper.resolve(), wait_pid=42)
    popen.assert_called_once_with([str(restart.resolve())], cwd=Path.home(), close_fds=True)
    assert (helper / "completed").is_file()


def test_a_helper_that_never_gets_ready_is_marked_for_cleanup(tmp_path: Path) -> None:
    from accessible_ha.updater import _mark_helper_finished, cleanup_stale_updaters
    import os
    helper = tmp_path / "AccessibleHAUpdater-test"
    helper.mkdir()
    _mark_helper_finished(helper)
    os.utime(helper, (0, 0))
    with patch("accessible_ha.updater._helper_parent", return_value=tmp_path):
        cleanup_stale_updaters()
    assert not helper.exists()


def _installation(tmp_path: Path) -> tuple[Path, Path, Path]:
    target = tmp_path / "app"
    replacement, backup = tmp_path / "update" / "new", tmp_path / "update" / "previous"
    for root, files in (
        (target, {"accessible-ha.exe": "old", "_internal/old-1.0/METADATA": "old",
                  "_internal/library.dll": "old", "Settings/user.txt": "mine"}),
        (replacement, {"accessible-ha.exe": "new", "_internal/library.dll": "new",
                       "Settings/user.txt": "default"}),
    ):
        for name, content in files.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text(content)
    return target, replacement, backup


def test_files_are_replaced_without_renaming_the_app_folder(tmp_path: Path, monkeypatch) -> None:
    target, replacement, backup = _installation(tmp_path)
    rename = Path.rename

    def folder_is_open_elsewhere(path, destination):
        assert path != target and not path.is_dir()
        return rename(path, destination)

    monkeypatch.setattr(Path, "rename", folder_is_open_elsewhere)
    updater._replace_installed_files(target, replacement, backup)
    assert (target / "accessible-ha.exe").read_text() == "new"
    assert (target / "_internal/library.dll").read_text() == "new"
    assert not (target / "_internal/old-1.0").exists()
    assert (target / "Settings/user.txt").read_text() == "mine"
    assert (backup / "_internal/old-1.0/METADATA").read_text() == "old"
    assert not replacement.exists()


def test_a_file_in_use_leaves_the_old_version_installed(tmp_path: Path, monkeypatch) -> None:
    target, replacement, backup = _installation(tmp_path)
    rename = Path.rename

    def new_library_is_locked(path, destination):
        if path == replacement / "_internal/library.dll":
            raise PermissionError("in use")
        return rename(path, destination)

    monkeypatch.setattr(Path, "rename", new_library_is_locked)
    monkeypatch.setattr(updater, "FILE_WAIT_SECONDS", 0)
    with pytest.raises(RuntimeError, match="in use"):
        updater._replace_installed_files(target, replacement, backup)
    for name in ("accessible-ha.exe", "_internal/library.dll", "_internal/old-1.0/METADATA"):
        assert (target / name).read_text() == "old"
    assert not (tmp_path / "update").exists()


def test_a_second_running_copy_stops_the_update(tmp_path: Path, monkeypatch) -> None:
    target, replacement, backup = _installation(tmp_path)
    open_file = Path.open

    def running(path, *args, **kwargs):
        if path == target / "accessible-ha.exe":
            raise PermissionError("running")
        return open_file(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", running)
    monkeypatch.setattr(updater, "FILE_WAIT_SECONDS", 0)
    with pytest.raises(RuntimeError, match="Another copy"):
        updater._replace_installed_files(target, replacement, backup)
    assert not backup.exists()


@pytest.mark.parametrize("still_running", [False, True])
def test_failed_update_reopens_the_app_only_once_it_has_closed(
    tmp_path: Path, signed_manifest, monkeypatch, still_running
) -> None:
    import json
    import sys
    target = tmp_path / "installed"
    target.mkdir()
    (target / "accessible-ha.exe").touch()
    helper = tmp_path / "AccessibleHAUpdater-test"
    (helper / "app").mkdir(parents=True)
    (helper / "accessible-ha-update.json").write_bytes(signed_manifest())
    (helper / "request.json").write_text(json.dumps({"target": str(target), "pid": 42, "tag": "v99.0.0"}))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    with (
        patch("accessible_ha.updater.installation_root", return_value=helper / "app"),
        patch("accessible_ha.updater._helper_parent", return_value=tmp_path),
        patch("accessible_ha.updater._apply_downloaded_update", side_effect=RuntimeError("folder in use")),
        patch("accessible_ha.updater._wait_for_process_exit",
              side_effect=TimeoutError if still_running else None),
        patch("accessible_ha.updater._write_update_log"),
        patch("accessible_ha.updater._show_updater_error") as show,
        patch("accessible_ha.updater.subprocess.Popen") as popen,
    ):
        apply_update_from_command_line(["--apply-update"])
    show.assert_called_once_with("folder in use")
    assert popen.call_count == (0 if still_running else 1)
    # A failed helper is still cleaned up by a later start.
    assert (helper / "completed").is_file()
