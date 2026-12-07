"""Deleting the copies of earlier versions that updates leave beside the app."""

import os
import platform
import plistlib
import time

import pytest

from accessible_ha import __version__, updater


@pytest.fixture
def windows(monkeypatch):
    monkeypatch.setattr(platform, "system", lambda: "Windows")


@pytest.fixture
def mac(monkeypatch):
    monkeypatch.setattr(platform, "system", lambda: "Darwin")
    monkeypatch.setattr(updater, "_write_update_log", lambda *a: None)


def make_folder(root, suffix, *entries, age=0):
    folder = root / f".accessible-ha-update-{suffix}"
    folder.mkdir()
    for entry in entries:
        (folder / entry).mkdir()
        (folder / entry / "file").write_text("x")
    if age:
        stamp = time.time() - age
        os.utime(folder, (stamp, stamp))
    return folder


def test_replaced_windows_versions_are_removed_at_once(tmp_path, windows):
    target = tmp_path / "accessible-ha"
    target.mkdir()
    first = make_folder(tmp_path, "one", "previous")
    second = make_folder(tmp_path, "two", "previous", age=200_000)
    updater.remove_old_versions(target)
    assert not first.exists() and not second.exists()
    assert target.is_dir()
    assert "Removed the earlier version" in (target / "Logs/Update.log").read_text(encoding="utf-8")


def test_staged_update_is_only_removed_once_stale(tmp_path, windows):
    recent = make_folder(tmp_path, "recent", "new")
    empty = make_folder(tmp_path, "empty")
    stale = make_folder(tmp_path, "stale", "new", age=200_000)
    updater.remove_old_versions(tmp_path / "accessible-ha")
    assert recent.is_dir() and empty.is_dir()
    assert not stale.exists()


def test_unfinished_swaps_and_unknown_contents_are_kept(tmp_path, windows):
    unfinished = make_folder(tmp_path, "swap", "new", "previous", age=200_000)
    unknown = make_folder(tmp_path, "mine", "previous", "photos", age=200_000)
    unrelated = tmp_path / "previous"
    unrelated.mkdir()
    updater.remove_old_versions(tmp_path / "accessible-ha")
    assert unfinished.is_dir() and unknown.is_dir() and unrelated.is_dir()


@pytest.mark.parametrize("version,removed", [("0.0.1", True), (__version__, False), ("99.0.0", False)])
def test_mac_bundle_is_removed_only_if_older_than_the_running_app(tmp_path, mac, version, removed):
    folder = make_folder(tmp_path, "mac", "previous.app")
    contents = folder / "previous.app/Contents"
    contents.mkdir()
    (contents / "Info.plist").write_bytes(plistlib.dumps({"CFBundleShortVersionString": version}))
    updater.remove_old_versions(tmp_path / "accessible-ha.app")
    assert folder.exists() is not removed


def test_nothing_is_removed_when_running_from_source_or_on_linux(tmp_path, monkeypatch):
    folder = make_folder(tmp_path, "one", "previous")
    monkeypatch.setattr(updater, "installation_root", lambda: None)
    updater.remove_old_versions()
    monkeypatch.setattr(platform, "system", lambda: "Linux")
    updater.remove_old_versions(tmp_path / "accessible-ha")
    assert folder.is_dir()
