import base64
import io
import json
from pathlib import Path
import stat
import time
from unittest.mock import Mock, patch
from urllib.request import Request
from zipfile import ZipFile, ZipInfo

import pytest

from accessible_ha import updater
from accessible_ha.security.update_archive import validate_archive
from accessible_ha.security.update_manifest import MAX_MANIFEST_BYTES, verify_manifest


def test_valid_signature_binds_version_platform_architecture_size_and_hash(signed_manifest):
    manifest = signed_manifest(b"archive", tag="v1.2.3")
    update = verify_manifest(manifest, current_version="1.2.2", system="Windows", machine="amd64")
    assert update.size == 7
    assert update.download_url == "https://github.com/kieranlittle667/accessible-ha/releases/download/v1.2.3/accessible-ha-Windows-x86_64.zip"
    for options in ({"expected_tag": "v1.2.4"}, {"current_version": "1.2.3"},
                    {"current_version": "2.0.0"}, {"system": "Darwin"}, {"machine": "arm64"}):
        args = {"current_version": "1.2.2", "system": "Windows", "machine": "x86_64", **options}
        with pytest.raises(ValueError):
            verify_manifest(manifest, **args)


@pytest.mark.parametrize("field,value", [("tag", "v100.0.0"), ("repository", "attacker/repo"),
                                        ("expires", 9999999999), ("assets", [])])
def test_changed_payload_cannot_use_original_signature(signed_manifest, field, value):
    outer = json.loads(signed_manifest())
    payload = json.loads(base64.b64decode(outer["payload"]))
    payload[field] = value
    outer["payload"] = base64.b64encode(json.dumps(payload).encode()).decode()
    with pytest.raises(ValueError, match="signature is invalid"):
        verify_manifest(json.dumps(outer).encode())


@pytest.mark.parametrize("mutation", ["key", "signature", "unsigned", "oversized", "duplicate"])
def test_untrusted_envelopes_are_rejected(signed_manifest, mutation):
    outer = json.loads(signed_manifest())
    if mutation == "key":
        outer["keyid"] = "f" * 64
    elif mutation == "signature":
        outer["signature"] = base64.b64encode(bytes(64)).decode()
    elif mutation == "unsigned":
        del outer["signature"]
    content = json.dumps(outer).encode()
    if mutation == "oversized":
        content = b" " * (MAX_MANIFEST_BYTES + 1)
    if mutation == "duplicate":
        content = content[:-1] + b', "signature": "duplicate"}'
    with pytest.raises(ValueError):
        verify_manifest(content)


@pytest.mark.parametrize("fields", [
    {"issued": 10, "expires": 20}, {"issued": 9999999990, "expires": 9999999999},
    {"issued": 0, "expires": 9999999999}, {"schema": True}, {"repository": "another/app"},
    {"tag": "v01.0.0"}, {"url": "https://attacker.invalid/payload"}, {"assets": None},
])
def test_even_signed_invalid_metadata_is_refused(signed_manifest, fields):
    with pytest.raises(ValueError):
        verify_manifest(signed_manifest(**fields))


@pytest.mark.parametrize("url", ["http://github.com/a", "https://evil.invalid/a", "file:///tmp/a",
    "https://github.com.evil.invalid/a", "https://github.com@evil.invalid/a",
    "https://user@github.com/a", "https://github.com:444/a", "https://github.com/a#fragment"])
def test_redirect_policy_rejects_each_unsafe_hop(url):
    with pytest.raises(ValueError, match="HTTPS"):
        updater._UpdateRedirects().redirect_request(Request(updater.PROJECT_URL), None, 302, "Found", {}, url)


def test_only_github_cdn_https_redirect_is_allowed():
    redirected = updater._UpdateRedirects().redirect_request(Request(updater.PROJECT_URL), None, 302, "Found", {},
        "https://release-assets.githubusercontent.com/asset?signature=abc")
    assert redirected.full_url.startswith("https://release-assets.githubusercontent.com/")


@pytest.mark.parametrize("name", ["../escape", "/absolute", "a/../../escape", "a\\..\\escape",
    "a/drive:stream", "a/CON.txt", "a/file.", "a/file ", "a//file", "a/./file", "C:/escape", "a/\x00escape"])
def test_archive_unsafe_paths_rejected_before_extraction(tmp_path, name):
    data = io.BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr(name.replace("\x00", "Q"), b"bad")
    if "\x00" in name:
        data = io.BytesIO(data.getvalue().replace(b"a/Qescape", b"a/\x00escape"))
    with ZipFile(data) as archive, pytest.raises(ValueError):
        validate_archive(archive, tmp_path / "stage")
    assert not (tmp_path / "stage").exists()


def make_link(archive, name, destination):
    info = ZipInfo(name)
    info.create_system = 3
    info.external_attr = (stat.S_IFLNK | 0o777) << 16
    archive.writestr(info, destination)


@pytest.mark.parametrize("kind", ["escape", "chain", "cycle", "write-through", "absolute"])
def test_macos_links_cannot_escape_or_redirect_extraction(tmp_path, kind):
    data = io.BytesIO()
    with ZipFile(data, "w") as archive:
        if kind == "escape":
            make_link(archive, "accessible-ha.app/link", "../../outside")
        elif kind == "absolute":
            make_link(archive, "accessible-ha.app/link", "/tmp/outside")
        elif kind == "cycle":
            make_link(archive, "accessible-ha.app/a", "b")
            make_link(archive, "accessible-ha.app/b", "a")
        elif kind == "chain":
            make_link(archive, "accessible-ha.app/a", "dir/b/../../outside")
            make_link(archive, "accessible-ha.app/dir/b", "..")
        else:
            make_link(archive, "accessible-ha.app/link", "real")
            archive.writestr("accessible-ha.app/link/overwrite", "bad")
    with ZipFile(data) as archive, pytest.raises(ValueError):
        validate_archive(archive, tmp_path / "stage", allow_symlinks=True)


def test_macos_framework_links_are_supported(tmp_path):
    data = io.BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr("accessible-ha.app/Contents/Frameworks/F/Versions/A/F", "binary")
        make_link(archive, "accessible-ha.app/Contents/Frameworks/F/Versions/Current", "A")
        make_link(archive, "accessible-ha.app/Contents/Frameworks/F/F", "Versions/Current/F")
    with ZipFile(data) as archive:
        validate_archive(archive, tmp_path / "stage", allow_symlinks=True)
    with ZipFile(data) as archive, pytest.raises(ValueError):
        validate_archive(archive, tmp_path / "stage", allow_symlinks=False)


def test_case_alias_and_archive_bomb_limits(tmp_path, monkeypatch):
    data = io.BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr("app/File", "payload")
        archive.writestr("app/file", "payload")
    with ZipFile(data) as archive, pytest.raises(ValueError, match="aliased"):
        validate_archive(archive, tmp_path / "stage")
    monkeypatch.setattr("accessible_ha.security.update_archive.MAX_EXPANDED_BYTES", 1)
    with ZipFile(data) as archive, pytest.raises(ValueError, match="limits"):
        validate_archive(archive, tmp_path / "stage")


def test_untrusted_manifest_never_downloads_or_modifies_installation(tmp_path):
    with patch.object(updater, "urlopen") as network, pytest.raises(ValueError):
        updater._apply_downloaded_update(b'{}', tmp_path / "app", tmp_path)
    network.assert_not_called()
    assert list(tmp_path.iterdir()) == []


def test_legacy_arbitrary_url_target_restart_cli_is_rejected():
    with patch.object(updater, "_show_updater_error") as error, patch.object(updater.subprocess, "Popen") as start:
        assert updater.apply_update_from_command_line(["--apply-update", "--update-url", "https://evil.invalid",
                                                       "--update-restart", "evil.exe"])
    error.assert_called_once()
    start.assert_not_called()


def test_release_links_never_open_feed_supplied_protocol_handlers():
    release = updater.Release("v1.0.0", "file:///evil.exe", "", ())
    assert updater.safe_release_page(release) == updater.PROJECT_URL + "/releases/tag/v1.0.0"


@pytest.mark.parametrize("content", [b"different bytes", b"", b"longer-than-expected-file"])
def test_bad_download_preserves_old_installation(tmp_path, signed_manifest, content):
    target = tmp_path / "app"
    target.mkdir()
    (target / "accessible-ha.exe").write_bytes(b"old")
    response = io.BytesIO(content)
    response.geturl = lambda: updater.PROJECT_URL
    with patch.object(updater, "urlopen", return_value=response), pytest.raises(ValueError):
        updater._apply_downloaded_update(signed_manifest(b"legitimate data"), target, tmp_path)
    assert (target / "accessible-ha.exe").read_bytes() == b"old"


def test_atomic_swap_failure_restores_old_app_and_settings(tmp_path, signed_manifest, monkeypatch):
    target = tmp_path / "app"
    (target / "Settings").mkdir(parents=True)
    (target / "accessible-ha.exe").write_bytes(b"old")
    (target / "Settings/user.txt").write_bytes(b"preferences")
    data = io.BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr("accessible-ha/accessible-ha.exe", b"new")
    content = data.getvalue()
    data.seek(0)
    data.geturl = lambda: updater.PROJECT_URL
    rename = Path.rename
    def fail_swap(path, destination):
        if "new" in path.parts:
            raise PermissionError("simulated locked target")
        return rename(path, destination)
    monkeypatch.setattr(Path, "rename", fail_swap)
    monkeypatch.setattr(updater, "FILE_WAIT_SECONDS", 0)
    with patch.object(updater, "urlopen", return_value=data), pytest.raises(RuntimeError, match="in use"):
        updater._apply_downloaded_update(signed_manifest(content), target, tmp_path)
    assert (target / "accessible-ha.exe").read_bytes() == b"old"
    assert (target / "Settings/user.txt").read_bytes() == b"preferences"
