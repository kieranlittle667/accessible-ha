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
import threading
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
    validate.assert_called_once_with(destination, expected_version="1.2.3", requirement=None)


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


def test_macos_logs_use_writable_user_library(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    updater._write_update_log(Path("/Applications/accessible-ha.app"), "test update")
    assert "test update" in (tmp_path / "Library/Logs/accessible-ha/Update.log").read_text()


def test_macos_update_is_checked_and_staged_before_the_app_quits(tmp_path, signed_manifest, monkeypatch):
    monkeypatch.setattr(platform, "system", lambda: "Darwin")
    monkeypatch.setattr(platform, "machine", lambda: "arm64")
    target = make_bundle(tmp_path / "Renamed app.app", __version__)
    monkeypatch.setattr(updater, "installation_root", lambda: target)
    monkeypatch.setattr(updater, "_helper_parent", lambda: tmp_path)
    monkeypatch.setattr(updater, "_write_update_log", lambda *a: None)
    package = b"signed test archive"
    manifest = signed_manifest(package, system="Darwin", machine="arm64")
    responses = [io.BytesIO(manifest), io.BytesIO(package)]
    for response in responses:
        response.geturl = lambda: updater.PROJECT_URL
    monkeypatch.setattr(updater, "urlopen", lambda *a, **kw: responses.pop(0))
    monkeypatch.setattr(updater, "_extract_update_archive",
                        lambda archive, stage: make_bundle(stage / "accessible-ha.app"))
    monkeypatch.setattr(macos_update, "preflight", lambda _: None)
    monkeypatch.setattr(macos_update, "signing_requirement", lambda bundle: "pinned certificate")
    checks = []
    monkeypatch.setattr(macos_update, "validate_bundle", lambda bundle, **kw: checks.append(kw))
    monkeypatch.setattr(macos_update, "copy_bundle",
                        lambda source, destination, **kw: (shutil.copytree(source, destination), checks.append(kw)))
    installer = Mock()
    monkeypatch.setattr(macos_update, "start_installer", installer)
    assert updater.start_self_update(updater.Release("v99.0.0", "", "", ()))
    # The installed app, then the download and its staged copy against the pinned certificate.
    assert checks[1:] == [{"expected_version": "99.0.0", "requirement": "pinned certificate"}] * 2
    staged_target, staging, version, pid = installer.call_args.args[:4]
    assert (staged_target, version, pid) == (target, "99.0.0", os.getpid())
    assert staging.parent == target.parent and (staging / "new.app").is_dir()
    assert not list(tmp_path.glob("AccessibleHAUpdate-*")), "the download is removed once staged"


def test_failed_macos_update_leaves_nothing_beside_the_app(tmp_path, signed_manifest, monkeypatch):
    monkeypatch.setattr(platform, "system", lambda: "Darwin")
    monkeypatch.setattr(platform, "machine", lambda: "arm64")
    target = make_bundle(tmp_path / "apps/accessible-ha.app", __version__)
    monkeypatch.setattr(updater, "_helper_parent", lambda: tmp_path)
    monkeypatch.setattr(macos_update, "signing_requirement", lambda bundle: "pinned certificate")
    monkeypatch.setattr(updater, "_download_and_unpack",
                        lambda update, work, target: make_bundle(work / "accessible-ha.app"))
    monkeypatch.setattr(macos_update, "validate_bundle", lambda *a, **kw: None)
    monkeypatch.setattr(macos_update, "copy_bundle", Mock(side_effect=ValueError("wrong certificate")))
    with pytest.raises(ValueError, match="wrong certificate"):
        updater._prepare_macos_update(signed_manifest(system="Darwin", machine="arm64"), target)
    assert [path.name for path in target.parent.iterdir()] == ["accessible-ha.app"]
    assert not list(tmp_path.glob("AccessibleHAUpdate-*"))


def test_unsigned_copy_cannot_update_itself(tmp_path, monkeypatch):
    monkeypatch.setattr(macos_update, "run_tool", lambda *a, **kw: "designated => cdhash H\"0123\"\n")
    with pytest.raises(ValueError, match="isn't signed with a certificate"):
        macos_update.signing_requirement(tmp_path)


def test_signing_requirement_pins_the_installed_certificate(tmp_path, monkeypatch):
    requirement = 'identifier "com.kieranlittle.accessible-ha" and certificate root = H"abcd"'
    monkeypatch.setattr(macos_update, "run_tool", lambda *a, **kw: f"designated => {requirement}\n")
    assert macos_update.signing_requirement(tmp_path) == requirement


def test_update_result_is_reported_once(tmp_path):
    result = tmp_path / "last-update.txt"
    result.write_text("ok\n99.0.0\n")
    assert macos_update.take_install_result(result) == (True, "99.0.0")
    assert macos_update.take_install_result(result) is None
    result.write_text("error\nThe previous version was kept.\n")
    assert macos_update.take_install_result(result) == (False, "The previous version was kept.")


def test_unfinished_mac_swap_is_never_cleaned_up(tmp_path, monkeypatch):
    monkeypatch.setattr(platform, "system", lambda: "Darwin")
    target = make_bundle(tmp_path / "accessible-ha.app", __version__)
    unfinished = tmp_path / ".accessible-ha-update-abc"
    make_bundle(unfinished / "new.app")
    make_bundle(unfinished / "previous.app", "0.1.0")
    os.utime(unfinished, (0, 0))
    updater.remove_old_versions(target)
    assert (unfinished / "previous.app").is_dir()


def run_install_script(tmp_path, target, pid, *, staging=None):
    staging = staging or tmp_path / ".accessible-ha-update-test"
    result = tmp_path / "result.txt"
    script = macos_update.INSTALL_SCRIPT.replace("/usr/bin/open", "/usr/bin/true")
    subprocess.run(["/bin/sh", "-c", script, "test", str(pid), str(target), str(staging), "99.0.0",
                    str(result)], check=False, timeout=30)
    return macos_update.take_install_result(result)


posix_only = pytest.mark.skipif(NATIVE_SYSTEM == "Windows", reason="Runs the real install script with /bin/sh")


@posix_only
def test_install_script_swaps_bundles_and_removes_the_old_one(tmp_path):
    target = make_bundle(tmp_path / "Installed with spaces.app", __version__)
    staging = tmp_path / ".accessible-ha-update-test"
    make_bundle(staging / "new.app")
    finished = subprocess.Popen(["/bin/sh", "-c", "exit 0"])
    finished.wait()
    assert run_install_script(tmp_path, target, finished.pid) == (True, "99.0.0")
    assert plistlib.loads((target / "Contents/Info.plist").read_bytes())["CFBundleShortVersionString"] == "99.0.0"
    assert not staging.exists()


@posix_only
def test_install_script_waits_for_the_app_to_quit(tmp_path):
    target = make_bundle(tmp_path / "accessible-ha.app", __version__)
    staging = tmp_path / ".accessible-ha-update-test"
    make_bundle(staging / "new.app")
    running = subprocess.Popen(["/bin/sleep", "1"])
    # Reaped as soon as it ends, as launchd would reap the app; a zombie still answers kill -0.
    reaper = threading.Thread(target=running.wait)
    reaper.start()
    assert run_install_script(tmp_path, target, running.pid) == (True, "99.0.0")
    assert running.returncode is not None, "the swap happened only after the app quit"
    reaper.join()


@posix_only
def test_install_script_keeps_the_installed_app_when_the_new_one_is_missing(tmp_path):
    target = make_bundle(tmp_path / "accessible-ha.app", __version__)
    staging = tmp_path / ".accessible-ha-update-test"
    staging.mkdir()
    finished = subprocess.Popen(["/bin/sh", "-c", "exit 0"])
    finished.wait()
    installed, reason = run_install_script(tmp_path, target, finished.pid)
    assert not installed and "previous version was kept" in reason
    assert plistlib.loads((target / "Contents/Info.plist").read_bytes())["CFBundleShortVersionString"] == __version__
    assert not staging.exists()


@native_macos
def test_native_macos_package_is_checked_against_the_installed_certificate(tmp_path, signed_manifest, monkeypatch):
    """Real ditto and codesign; an ad hoc signature has no certificate, so it must be refused."""
    monkeypatch.setattr(platform, "system", lambda: "Darwin")
    monkeypatch.setattr(platform, "machine", lambda: NATIVE_MACHINE)
    source = make_bundle(tmp_path / "release/accessible-ha.app")
    executable = source / "Contents/MacOS/accessible-ha"
    subprocess.run(["/usr/bin/clang", "-x", "c", "-o", str(executable), "-"],
                   input="int main(void) { return 0; }\n", text=True, check=True)
    (source / "Contents/Resources").mkdir()
    (source / "Contents/Resources/marker").write_text("new")
    (source / "Contents/Resources/marker-link").symlink_to("marker")
    subprocess.run(["/usr/bin/codesign", "--force", "--deep", "--sign", "-", str(source)], check=True)
    package = tmp_path / "update.zip"
    macos_update.run_tool(["/usr/bin/ditto", "-c", "-k", "--keepParent", str(source), str(package)])
    manifest = signed_manifest(package.read_bytes(), system="Darwin", machine=macos_update.architecture())
    response = package.open("rb")
    response.geturl = lambda: updater.PROJECT_URL
    monkeypatch.setattr(updater, "urlopen", lambda *a, **kw: response)
    work = tmp_path / "work"
    work.mkdir()
    unpacked = updater._download_and_unpack(updater.verify_manifest(manifest), work, tmp_path / "x.app")
    macos_update.validate_bundle(unpacked, expected_version="99.0.0")
    assert (unpacked / "Contents/Resources/marker-link").is_symlink()
    with pytest.raises(ValueError, match="isn't signed with a certificate"):
        macos_update.signing_requirement(unpacked)
    with pytest.raises(ValueError, match="same certificate"):
        macos_update.validate_bundle(unpacked, requirement='certificate leaf = H"0000000000000000000000000000000000000000"')
