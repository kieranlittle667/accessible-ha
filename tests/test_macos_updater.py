"""Mac orchestration tests runnable on any host, plus actual Mac-native tests."""

import io
import json
import os
from pathlib import Path
import platform
import plistlib
import shutil
import struct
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
native_macos = pytest.mark.skipif(NATIVE_SYSTEM != "Darwin", reason="Requires macOS ditto, codesign and clang")


def macho(cpu=0x0100000C, subtype=0, kind=2):
    return struct.pack("<8I", 0xFEEDFACF, cpu, subtype, kind, 0, 0, 0, 0)


def make_bundle(path, version="99.0.0"):
    (path / "Contents/MacOS").mkdir(parents=True)
    executable = path / "Contents/MacOS/accessible-ha"
    executable.write_bytes(macho())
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
    run = Mock(return_value="")
    monkeypatch.setattr(macos_update, "run_tool", run)
    macos_update.validate_bundle(bundle, expected_version="99.0.0")
    run.assert_called_once_with(["/usr/bin/codesign", "--verify", "--deep", "--strict", str(bundle)])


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
    (bundle / "Contents/MacOS/accessible-ha").write_bytes(macho(0x01000007, 3))
    monkeypatch.setattr(macos_update, "run_tool", Mock(return_value=""))
    with pytest.raises(ValueError, match="CPU architecture"):
        macos_update.validate_bundle(bundle)
    monkeypatch.setattr(macos_update, "run_tool", Mock(side_effect=RuntimeError("signature invalid")))
    with pytest.raises(RuntimeError, match="signature invalid"):
        macos_update.validate_bundle(bundle)


@pytest.mark.parametrize("endian", [">", "<"])
@pytest.mark.parametrize("fat64", [True, False])
def test_universal_macho_checks_table_and_actual_slice(tmp_path, endian, fat64):
    executable = tmp_path / "accessible-ha"
    record = struct.Struct(endian + ("IIQQII" if fat64 else "5I"))
    offset = 8 + record.size * 2
    table = struct.pack(endian + "II", 0xCAFEBABF if fat64 else 0xCAFEBABE, 2)
    reserved = (0,) if fat64 else ()
    table += record.pack(0x01000007, 3, offset, 32, 0, *reserved)
    table += record.pack(0x0100000C, 0, offset + 32, 32, 0, *reserved)
    intel = macho(0x01000007, 3)
    executable.write_bytes(table + intel + macho())
    assert macos_update._supports_cpu(executable, "arm64")
    assert macos_update._supports_cpu(executable, "x86_64")
    for invalid in (table[:-1], table + intel, table + intel + intel):
        executable.write_bytes(invalid)
        assert not macos_update._supports_cpu(executable, "arm64")


@pytest.mark.parametrize("contents", [
    b"", b"arm64", macho()[:-1], macho(kind=6), macho(subtype=2), macho(0x01000007, 8),
    struct.pack(">II", 0xCAFEBABE, 0xFFFFFFFF),
])
def test_unrecognised_or_malformed_macho_fails_closed(tmp_path, contents):
    executable = tmp_path / "accessible-ha"
    executable.write_bytes(contents)
    for machine in ("arm64", "x86_64"):
        assert not macos_update._supports_cpu(executable, machine)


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
    requests = []

    def respond(request, **kwargs):
        requests.append(request.full_url)
        return responses.pop(0)

    monkeypatch.setattr(updater, "urlopen", respond)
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
    assert requests == [
        updater.PROJECT_URL + "/releases/download/v99.0.0/accessible-ha-update.json",
        updater.PROJECT_URL + "/releases/download/v99.0.0/accessible-ha-macOS-arm64.zip",
    ]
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


def test_only_the_installed_copy_can_use_the_old_certificate(tmp_path, monkeypatch, mac_platform):
    bundle = make_bundle(tmp_path / "app.app")
    legacy = ('identifier "com.kieranlittle.accessible-ha" and certificate leaf = '
              'H"E0E0D710C116B4D3ED847D3877690C8062802585"')
    developer_id = (
        'identifier "com.kieranlittle.accessible-ha" and anchor apple generic '
        'and certificate 1[field.1.2.840.113635.100.6.2.6] exists '
        'and certificate leaf[field.1.2.840.113635.100.6.1.13] exists '
        'and certificate leaf[subject.OU] = "2C88QC6Q3G"'
    )
    run = Mock(side_effect=["", "", ""])
    monkeypatch.setattr(macos_update, "run_tool", run)
    requirement = macos_update.signing_requirement(bundle)
    assert requirement == developer_id
    macos_update.validate_bundle(bundle, expected_version="99.0.0", requirement=requirement)
    calls = [call.args[0] for call in run.call_args_list]
    assert calls[0][-3:] == ["--test-requirement", f"=({legacy}) or ({developer_id})", str(bundle)]
    assert calls[1] == ["/usr/bin/codesign", "--verify", "--deep", "--strict", str(bundle)]
    assert calls[2] == ["/usr/bin/codesign", "--verify", "--strict", "--all-architectures",
                        "--test-requirement", "=" + developer_id, str(bundle)]


def test_unrecognised_installed_signer_stops_before_download(tmp_path, signed_manifest, monkeypatch, mac_platform):
    download = Mock()
    monkeypatch.setattr(updater, "_download_and_unpack", download)
    monkeypatch.setattr(macos_update, "run_tool", Mock(side_effect=RuntimeError("unknown signer")))
    with pytest.raises(ValueError, match="recognised publisher"):
        updater._prepare_macos_update(signed_manifest(system="Darwin", machine="arm64"), tmp_path / "app.app")
    download.assert_not_called()


@pytest.mark.parametrize("reason", ["old leaf", "wrong team", "wrong app ID", "Apple Development"])
def test_wrong_update_signer_is_rejected_before_staging(
    tmp_path, signed_manifest, monkeypatch, mac_platform, reason,
):
    target = make_bundle(tmp_path / "installed.app")
    monkeypatch.setattr(updater, "_helper_parent", lambda: tmp_path)
    monkeypatch.setattr(updater, "_download_and_unpack",
                        lambda update, work, target: make_bundle(work / "accessible-ha.app"))
    run = Mock(side_effect=["", "", RuntimeError(reason)])
    monkeypatch.setattr(macos_update, "run_tool", run)
    install = Mock()
    monkeypatch.setattr(macos_update, "start_installer", install)
    with pytest.raises(ValueError, match="expected Developer ID"):
        updater._prepare_macos_update(signed_manifest(system="Darwin", machine="arm64"), target)
    assert run.call_args.args[0][-2] == "=" + macos_update.DEVELOPER_ID_REQUIREMENT
    install.assert_not_called()
    assert list(tmp_path.iterdir()) == [target]


def test_correctly_named_mac_zip_with_changed_contents_is_rejected(
    tmp_path, signed_manifest, monkeypatch, mac_platform,
):
    target = make_bundle(tmp_path / "installed.app")
    response = io.BytesIO(b"changed")
    response.geturl = lambda: updater.PROJECT_URL
    monkeypatch.setattr(updater, "urlopen", lambda *a, **kw: response)
    monkeypatch.setattr(updater, "_helper_parent", lambda: tmp_path)
    monkeypatch.setattr(macos_update, "run_tool", Mock(return_value=""))
    extract = Mock()
    monkeypatch.setattr(updater, "_extract_update_archive", extract)
    with pytest.raises(ValueError, match="SHA-256"):
        updater._prepare_macos_update(signed_manifest(b"trusted", system="Darwin", machine="arm64"), target)
    extract.assert_not_called()
    assert list(tmp_path.iterdir()) == [target]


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


def run_install_script(tmp_path, target, pid, *, staging=None, opener="return 0"):
    staging = staging or tmp_path / ".accessible-ha-update-test"
    result = tmp_path / "result.txt"
    script = f"test_open() {{\n{opener}\n}}\n" + macos_update.INSTALL_SCRIPT.replace("/usr/bin/open", "test_open")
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
@pytest.mark.parametrize("reopen", [True, False])
def test_failed_open_restores_the_previous_app_and_attempts_to_reopen_it(tmp_path, reopen):
    target = make_bundle(tmp_path / "Installed with spaces.app", __version__)
    staging = tmp_path / ".accessible-ha-update-test"
    make_bundle(staging / "new.app")
    opener = """
        [ "$1" = "$target" ] && [ -d "$target" ] || exit 2
        if [ ! -f "$result.first" ]; then
            [ -d "$old" ] && [ -d "$staging/keep" ] || exit 2
            /bin/cp "$result" "$result.first"
            return 1
        fi
        /bin/cp "$result" "$result.retry"
    """ + ("return 0" if reopen else "return 1")
    installed, reason = run_install_script(tmp_path, target, 2147483647, opener=opener)
    assert not installed
    assert (tmp_path / "result.txt.first").read_text() == "ok\n99.0.0\n"
    assert "previous version was restored" in (tmp_path / "result.txt.retry").read_text()
    assert ("previous version was restored" if reopen else "couldn't open either version") in reason
    assert plistlib.loads((target / "Contents/Info.plist").read_bytes())["CFBundleShortVersionString"] == __version__
    assert (staging / "new.app").is_dir() and not (staging / "keep").exists()


@posix_only
def test_blocked_rollback_keeps_a_recoverable_backup(tmp_path, mac_platform):
    target = make_bundle(tmp_path / "accessible-ha.app", "0.1.0")
    staging = tmp_path / ".accessible-ha-update-test"
    make_bundle(staging / "new.app")
    installed, reason = run_install_script(tmp_path, target, 2147483647, opener='/bin/mkdir "$new" && return 1')
    backup = staging / "previous.app"
    assert not installed and str(backup) in reason
    assert not list((staging / "new.app").iterdir())  # No app nested inside the occupied directory.
    assert plistlib.loads((target / "Contents/Info.plist").read_bytes())["CFBundleShortVersionString"] == "99.0.0"
    (staging / "new.app").rmdir()
    os.utime(staging, (0, 0))
    updater.remove_old_versions(target)
    assert plistlib.loads((backup / "Contents/Info.plist").read_bytes())["CFBundleShortVersionString"] == "0.1.0"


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
    # Under Rosetta the compiler may only be available as an arm64 binary.
    # Run it natively, targeting the architecture of the Python test process.
    translated = subprocess.run(["/usr/sbin/sysctl", "-in", "sysctl.proc_translated"],
                                capture_output=True, text=True, check=False)
    prefix = ["/usr/bin/arch", "-arm64"] if translated.stdout.strip() == "1" else []
    subprocess.run([*prefix, "/usr/bin/clang", "-arch", NATIVE_MACHINE, "-x", "c", "-o", str(executable), "-"],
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
    with pytest.raises(ValueError, match="recognised publisher"):
        macos_update.signing_requirement(unpacked)
    with pytest.raises(ValueError, match="expected Developer ID"):
        macos_update.validate_bundle(unpacked, requirement=macos_update.DEVELOPER_ID_REQUIREMENT)
