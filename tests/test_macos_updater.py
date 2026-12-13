"""Mac orchestration tests runnable on any host, plus actual Mac-native tests."""

import io
import json
import os
from pathlib import Path
import platform
import plistlib
import shutil
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock
from zipfile import ZipFile

import pytest

from accessible_ha import updater, __version__
from accessible_ha.security import macos_update

NATIVE_SYSTEM = platform.system()
NATIVE_MACHINE = platform.machine()
native_macos = pytest.mark.skipif(NATIVE_SYSTEM != "Darwin", reason="Requires real macOS ditto, codesign and renamex_np")


def make_bundle(path, version="99.0.0"):
    (path / "Contents/MacOS").mkdir(parents=True)
    executable = path / "Contents/MacOS/accessible-ha"
    executable.write_text("test executable")
    executable.chmod(0o755)
    (path / "Contents/Info.plist").write_bytes(plistlib.dumps({
        "CFBundleIdentifier": macos_update.BUNDLE_ID, "CFBundleExecutable": "accessible-ha",
        "CFBundlePackageType": "APPL", "CFBundleShortVersionString": version,
        "CFBundleVersion": version, "LSMinimumSystemVersion": "12.0",
    }))
    return path


@pytest.fixture
def mac_platform(monkeypatch):
    monkeypatch.setattr(platform, "system", lambda: "Darwin")
    monkeypatch.setattr(platform, "machine", lambda: "arm64")
    monkeypatch.setattr(platform, "mac_ver", lambda: ("15.0", (), "arm64"))


def test_bundle_copy_uses_ditto_and_verifies_the_copy(tmp_path, monkeypatch):
    source, destination = tmp_path / "original.app", tmp_path / "copy.app"
    run = Mock()
    validate = Mock()
    monkeypatch.setattr(macos_update, "run_tool", run)
    monkeypatch.setattr(macos_update, "validate_bundle", validate)
    macos_update.copy_bundle(source, destination, expected_version="1.2.3")
    run.assert_called_once_with(["/usr/bin/ditto", "--rsrc", "--extattr", "--acl", "--qtn",
                                 str(source), str(destination)], timeout=180)
    validate.assert_called_once_with(destination, expected_version="1.2.3")


def test_bundle_validation_checks_identity_version_os_architecture_and_signature(tmp_path, monkeypatch, mac_platform):
    bundle = make_bundle(tmp_path / "app.app")
    run = Mock(side_effect=["", "arm64 x86_64"])
    monkeypatch.setattr(macos_update, "run_tool", run)
    macos_update.validate_bundle(bundle, expected_version="99.0.0")
    assert run.call_args_list[0].args[0][0] == "/usr/bin/codesign"
    assert run.call_args_list[1].args[0][:2] == ["/usr/bin/lipo", "-archs"]


@pytest.mark.parametrize("change,error", [
    ({"CFBundleIdentifier": "another.app"}, "identity"),
    ({"CFBundleExecutable": "other"}, "identity"),
    ({"CFBundleShortVersionString": "0.1.0"}, "version"),
    ({"LSMinimumSystemVersion": "26.0"}, "requires macOS"),
])
def test_incompatible_bundle_is_rejected_before_install(tmp_path, monkeypatch, mac_platform, change, error):
    bundle = make_bundle(tmp_path / "app.app")
    info_path = bundle / "Contents/Info.plist"
    info = plistlib.loads(info_path.read_bytes())
    info.update(change)
    info_path.write_bytes(plistlib.dumps(info))
    run = Mock()
    monkeypatch.setattr(macos_update, "run_tool", run)
    with pytest.raises(ValueError, match=error):
        macos_update.validate_bundle(bundle, expected_version="99.0.0")
    run.assert_not_called()


def test_wrong_cpu_and_broken_signature_are_rejected(tmp_path, monkeypatch, mac_platform):
    bundle = make_bundle(tmp_path / "app.app")
    monkeypatch.setattr(macos_update, "run_tool", Mock(side_effect=["", "x86_64"]))
    with pytest.raises(ValueError, match="CPU architecture"):
        macos_update.validate_bundle(bundle)
    monkeypatch.setattr(macos_update, "run_tool", Mock(side_effect=RuntimeError("signature invalid")))
    with pytest.raises(RuntimeError, match="signature invalid"):
        macos_update.validate_bundle(bundle)


def test_preflight_rejects_translocation_without_network_or_closing_app(tmp_path, monkeypatch):
    target = tmp_path / "AppTranslocation/id/d/accessible-ha.app"
    monkeypatch.setattr(updater, "installation_root", lambda: target)
    monkeypatch.setattr(updater, "_validate_installation", lambda _: None)
    monkeypatch.setattr(platform, "system", lambda: "Darwin")
    network, launch = Mock(), Mock()
    monkeypatch.setattr(updater, "urlopen", network)
    monkeypatch.setattr(updater.subprocess, "Popen", launch)
    with pytest.raises(ValueError, match="App Translocation"):
        updater.start_self_update(updater.Release("v99.0.0", "", "", ()))
    network.assert_not_called()
    launch.assert_not_called()


def test_readonly_volume_and_folder_permissions_have_recovery_instructions(tmp_path, monkeypatch):
    target = make_bundle(tmp_path / "app.app")
    monkeypatch.setattr(os, "ST_RDONLY", 1, raising=False)
    monkeypatch.setattr(os, "statvfs", lambda _: SimpleNamespace(f_flag=1), raising=False)
    with pytest.raises(ValueError, match="read-only"):
        macos_update.preflight(target)
    monkeypatch.setattr(os, "statvfs", lambda _: SimpleNamespace(f_flag=0), raising=False)
    monkeypatch.setattr(macos_update.tempfile, "mkdtemp", Mock(side_effect=PermissionError("denied")))
    with pytest.raises(PermissionError, match="home Applications"):
        macos_update.preflight(target)


def test_helper_timeout_does_not_quit_original_app(tmp_path):
    process = Mock()
    process.poll.return_value = None
    with pytest.raises(TimeoutError, match="still open"):
        updater._wait_for_helper_ready(process, tmp_path, timeout=0)
    process.terminate.assert_called_once()


def test_helper_error_and_early_exit_are_reported(tmp_path):
    process = Mock()
    process.poll.return_value = 1
    with pytest.raises(RuntimeError, match="exited before"):
        updater._wait_for_helper_ready(process, tmp_path)
    (tmp_path / "startup-error.txt").write_text("Bundle is invalid")
    with pytest.raises(RuntimeError, match="Bundle is invalid"):
        updater._wait_for_helper_ready(process, tmp_path)


def test_ready_helper_allows_update_flow_to_continue(tmp_path):
    (tmp_path / "ready").touch()
    process = Mock()
    updater._wait_for_helper_ready(process, tmp_path)
    process.terminate.assert_not_called()


def test_restart_opens_explicit_new_instance_with_fresh_loader_state(tmp_path, monkeypatch):
    monkeypatch.setenv("_PYI_APPLICATION_HOME_DIR", "/old/helper")
    monkeypatch.setenv("DYLD_LIBRARY_PATH", "/old/helper/lib")
    monkeypatch.setenv("PYTHONPATH", "/old/helper/python")
    run = Mock()
    monkeypatch.setattr(macos_update.subprocess, "run", run)
    target = tmp_path / "App with spaces.app"
    macos_update.restart(target)
    assert run.call_args.args[0] == ["/usr/bin/open", "-n", "-a", str(target)]
    environment = run.call_args.kwargs["env"]
    assert environment["PYINSTALLER_RESET_ENVIRONMENT"] == "1"
    assert not {"_PYI_APPLICATION_HOME_DIR", "DYLD_LIBRARY_PATH", "PYTHONPATH"} & environment.keys()
    assert os.environ["DYLD_LIBRARY_PATH"] == "/old/helper/lib"


def test_restart_failure_reports_installed_app_and_manual_recovery(tmp_path, monkeypatch):
    monkeypatch.setattr(macos_update.subprocess, "run", Mock(side_effect=subprocess.CalledProcessError(1, "open")))
    with pytest.raises(RuntimeError, match="update is installed"):
        macos_update.restart(tmp_path / "app.app")


def test_macos_logs_use_writable_user_library(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    updater._write_update_log(Path("/Applications/accessible-ha.app"), "test update")
    assert "test update" in (tmp_path / "Library/Logs/accessible-ha/Update.log").read_text()


def test_macos_helper_start_waits_for_ready_and_uses_verified_bundle_copy(tmp_path, signed_manifest, monkeypatch):
    monkeypatch.setattr(platform, "system", lambda: "Darwin")
    monkeypatch.setattr(platform, "machine", lambda: "arm64")
    target = make_bundle(tmp_path / "Renamed app.app", __version__)
    monkeypatch.setattr(updater, "installation_root", lambda: target)
    monkeypatch.setattr(sys, "executable", str(target / "Contents/MacOS/accessible-ha"))
    monkeypatch.setattr(updater, "_helper_parent", lambda: tmp_path)
    response = io.BytesIO(signed_manifest(system="Darwin", machine="arm64"))
    response.geturl = lambda: updater.PROJECT_URL
    monkeypatch.setattr(updater, "urlopen", lambda *a, **kw: response)
    monkeypatch.setattr(macos_update, "preflight", lambda _: None)
    monkeypatch.setattr(macos_update, "validate_bundle", lambda *a, **kw: None)
    copies = []
    def copy(source, destination, **kw):
        copies.append((source, destination, kw))
        shutil.copytree(source, destination)
    monkeypatch.setattr(macos_update, "copy_bundle", copy)
    launch = Mock()
    monkeypatch.setattr(updater.subprocess, "Popen", launch)
    ready = Mock()
    monkeypatch.setattr(updater, "_wait_for_helper_ready", ready)
    assert updater.start_self_update(updater.Release("v99.0.0", "", "", ()))
    assert copies[0][0] == target
    helper_app = copies[0][1]
    assert helper_app.name == target.name
    assert copies[0][2] == {"expected_version": __version__}
    assert launch.call_args.args[0] == [str(helper_app / "Contents/MacOS/accessible-ha"), "--apply-update"]
    assert launch.call_args.kwargs["env"]["PYINSTALLER_RESET_ENVIRONMENT"] == "1"
    ready.assert_called_once_with(launch.return_value, helper_app.parent)
    assert json.loads((helper_app.parent / "request.json").read_text())["target"] == str(target)


def test_native_exchange_uses_correct_abi_and_flags(tmp_path, monkeypatch):
    exchange = Mock(return_value=0)
    monkeypatch.setattr(macos_update.ctypes, "CDLL", lambda *a, **kw: SimpleNamespace(renamex_np=exchange))
    target, replacement = tmp_path / "app.app", tmp_path / "previous.app"
    macos_update.exchange_bundles(target, replacement)
    exchange.assert_called_once_with(os.fsencode(target), os.fsencode(replacement), 2)


def test_invalid_helper_location_cannot_write_startup_error(tmp_path, monkeypatch):
    helper = make_bundle(tmp_path / "arbitrary/app.app")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(updater, "installation_root", lambda: helper)
    monkeypatch.setattr(updater, "_helper_parent", lambda: tmp_path)
    monkeypatch.setattr(updater, "_show_updater_error", Mock())
    assert updater.apply_update_from_command_line(["--apply-update"])
    assert not (helper.parent / "startup-error.txt").exists()


def test_macos_install_verifies_staged_copy_then_exchanges_atomically(tmp_path, signed_manifest, monkeypatch):
    monkeypatch.setattr(platform, "system", lambda: "Darwin")
    monkeypatch.setattr(platform, "machine", lambda: "arm64")
    target = make_bundle(tmp_path / "installed.app", __version__)
    archive = io.BytesIO(b"signed test archive")
    manifest = signed_manifest(archive.getvalue(), system="Darwin", machine="arm64")
    archive.geturl = lambda: updater.PROJECT_URL
    events = []
    monkeypatch.setattr(updater, "urlopen", lambda *a, **kw: archive)
    monkeypatch.setattr(macos_update, "preflight", lambda _: None)
    monkeypatch.setattr(updater, "_write_update_log", lambda *a: None)
    monkeypatch.setattr(updater, "_extract_update_archive", lambda archive, stage: make_bundle(stage / "accessible-ha.app"))
    monkeypatch.setattr(macos_update, "validate_bundle", lambda *a, **kw: events.append("verified-source"))
    def copy(source, destination, **kwargs):
        shutil.copytree(source, destination)
        events.append("verified-copy")
    monkeypatch.setattr(macos_update, "copy_bundle", copy)
    monkeypatch.setattr(updater, "_wait_for_process_exit", lambda _: events.append("wait"))
    def swap(current, replacement):
        assert current == target
        assert replacement.name == "previous.app"
        assert replacement.is_dir()
        events.append("swap")
    monkeypatch.setattr(macos_update, "exchange_bundles", swap)
    updater._apply_downloaded_update(manifest, target, tmp_path)
    assert events == ["verified-source", "verified-copy", "wait", "swap"]


@native_macos
def test_native_macos_signed_zip_copy_metadata_and_atomic_exchange(tmp_path, signed_manifest, monkeypatch):
    """Actual native operations run on Mac CI; only HTTP and signing key are fixtures."""
    monkeypatch.setattr(platform, "system", lambda: "Darwin")
    monkeypatch.setattr(platform, "machine", lambda: NATIVE_MACHINE)
    target = make_bundle(tmp_path / "Installed with spaces.app", __version__)
    source = make_bundle(tmp_path / "release/accessible-ha.app")
    for bundle, marker in ((target, "old"), (source, "new")):
        executable = bundle / "Contents/MacOS/accessible-ha"
        subprocess.run(["/usr/bin/clang", "-x", "c", "-o", str(executable), "-"],
                       input="int main(void) { return 0; }\n", text=True, check=True)
        resources = bundle / "Contents/Resources"
        resources.mkdir()
        (resources / "marker").write_text(marker)
        (resources / "marker-link").symlink_to("marker")
        subprocess.run(["/usr/bin/xattr", "-w", "org.accessible-ha.update-test", marker, str(resources / "marker")], check=True)
        subprocess.run(["/usr/bin/codesign", "--force", "--deep", "--sign", "-", str(bundle)], check=True)
    helper_copy = tmp_path / "helper-copy.app"
    macos_update.copy_bundle(target, helper_copy, expected_version=__version__)
    package = tmp_path / "update.zip"
    macos_update.run_tool(["/usr/bin/ditto", "-c", "-k", "--keepParent", str(source), str(package)])
    manifest = signed_manifest(package.read_bytes(), system="Darwin", machine=macos_update.architecture())
    response = package.open("rb")
    response.geturl = lambda: updater.PROJECT_URL
    monkeypatch.setattr(updater, "urlopen", lambda *a, **kw: response)
    monkeypatch.setattr(updater, "_write_update_log", lambda *a: None)
    updater._apply_downloaded_update(manifest, target, tmp_path)
    backup = next(tmp_path.glob(".accessible-ha-update-*/previous.app"))
    assert (target / "Contents/Resources/marker").read_text() == "new"
    assert (backup / "Contents/Resources/marker").read_text() == "old"
    for bundle, version in ((target, "99.0.0"), (backup, __version__), (helper_copy, __version__)):
        macos_update.validate_bundle(bundle, expected_version=version)
        assert (bundle / "Contents/Resources/marker-link").is_symlink()
        marker = (bundle / "Contents/Resources/marker").read_text()
        assert macos_update.run_tool(["/usr/bin/xattr", "-p", "org.accessible-ha.update-test", str(bundle / "Contents/Resources/marker")]).strip() == marker


@native_macos
def test_native_failed_atomic_exchange_keeps_current_app(tmp_path):
    target = tmp_path / "installed.app"
    target.mkdir()
    (target / "marker").write_text("old")
    with pytest.raises(OSError):
        macos_update.exchange_bundles(target, tmp_path / "missing.app")
    assert (target / "marker").read_text() == "old"


def test_helper_that_does_not_start_is_left_for_cleanup(tmp_path, signed_manifest, monkeypatch):
    monkeypatch.setattr(platform, "system", lambda: "Darwin")
    monkeypatch.setattr(platform, "machine", lambda: "arm64")
    target = make_bundle(tmp_path / "accessible-ha.app", __version__)
    monkeypatch.setattr(updater, "installation_root", lambda: target)
    monkeypatch.setattr(sys, "executable", str(target / "Contents/MacOS/accessible-ha"))
    monkeypatch.setattr(updater, "_helper_parent", lambda: tmp_path)
    response = io.BytesIO(signed_manifest(system="Darwin", machine="arm64"))
    response.geturl = lambda: updater.PROJECT_URL
    monkeypatch.setattr(updater, "urlopen", lambda *a, **kw: response)
    monkeypatch.setattr(macos_update, "preflight", lambda _: None)
    monkeypatch.setattr(macos_update, "validate_bundle", lambda *a, **kw: None)
    monkeypatch.setattr(macos_update, "copy_bundle", lambda source, destination, **kw: shutil.copytree(source, destination))
    monkeypatch.setattr(updater.subprocess, "Popen", Mock())
    monkeypatch.setattr(updater, "_wait_for_helper_ready", Mock(side_effect=TimeoutError("not ready")))
    with pytest.raises(TimeoutError):
        updater.start_self_update(updater.Release("v99.0.0", "", "", ()))
    helpers = list(tmp_path.glob("AccessibleHAUpdater-*"))
    assert len(helpers) == 1 and (helpers[0] / "completed").is_file()
