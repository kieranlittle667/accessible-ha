from __future__ import annotations

import importlib.util
import plistlib
from pathlib import Path
from unittest.mock import Mock

import pytest


def load_build_script():
    script_path = Path(__file__).resolve().parents[1] / "scripts" / "build-macos-app.py"
    spec = importlib.util.spec_from_file_location("build_macos_app", script_path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_project_version_reads_pyproject():
    module = load_build_script()

    assert module.project_version(Path(__file__).resolve().parents[1]) == "0.4.8"


def test_local_build_uses_the_stable_code_signing_identity_by_default():
    module = load_build_script()

    assert module.DEFAULT_CODESIGN_IDENTITY == "Accessible HA Local Code Signing"


def test_update_info_plist_sets_app_identity_and_local_network_usage(tmp_path):
    module = load_build_script()
    app_path = tmp_path / "accessible-ha.app"
    contents_path = app_path / "Contents"
    contents_path.mkdir(parents=True)
    plist_path = contents_path / "Info.plist"
    with plist_path.open("wb") as file:
        plistlib.dump({}, file)

    module.update_info_plist(app_path, "1.2.3")

    with plist_path.open("rb") as file:
        plist = plistlib.load(file)
    assert plist["CFBundleName"] == "accessible-ha"
    assert plist["CFBundleDisplayName"] == "accessible-ha"
    assert plist["CFBundleIdentifier"] == "com.kieranlittle.accessible-ha"
    assert plist["CFBundleShortVersionString"] == "1.2.3"
    assert plist["CFBundleVersion"] == "1.2.3"
    assert "_home-assistant._tcp" in plist["NSBonjourServices"]
    assert "Home Assistant" in plist["NSLocalNetworkUsageDescription"]


TEAM = "A1B2C3D4E5"
NAME = f"Developer ID Application: Test Developer ({TEAM})"
FINGERPRINT = "AB" * 20


@pytest.fixture
def signing_case(tmp_path, monkeypatch):
    module = load_build_script()
    app = tmp_path / "accessible-ha.app"
    contents = app / "Contents"
    (contents / "MacOS").mkdir(parents=True)
    (contents / "Info.plist").write_bytes(plistlib.dumps({
        "CFBundleIdentifier": module.BUNDLE_ID,
        "CFBundleExecutable": module.APP_NAME,
    }))
    (contents / "MacOS" / module.APP_NAME).write_bytes(bytes.fromhex("cffaedfe"))
    monkeypatch.setenv("APPLE_TEAM_ID", TEAM)
    monkeypatch.setenv("MACOS_CODESIGN_IDENTITY", FINGERPRINT)
    run = Mock()
    run.return_value.stdout = f'  1) {FINGERPRINT} "{NAME}"\n  1 valid identities found\n'
    monkeypatch.setattr(module.subprocess, "run", run)
    return module, app, run


def test_sign_only_signs_nested_code_first_without_building_or_running_app(signing_case, monkeypatch):
    module, app, run = signing_case
    framework = app / "Contents/Frameworks/Python.framework"
    extension = framework / "Versions/3.12/lib/module.so"
    extension.parent.mkdir(parents=True)
    extension.write_bytes(bytes.fromhex("cafebabe"))
    (framework / "data").write_text("Not executable")
    monkeypatch.setattr(module.sys, "platform", "darwin")
    monkeypatch.setattr(module.sys, "argv", ["build-macos-app.py", "--sign-only", str(app)])

    module.main()

    commands = [call.args[0] for call in run.call_args_list]
    assert commands[0] == ["/usr/bin/security", "find-identity", "-v", "-p", "codesigning"]
    for command in commands[1:]:
        assert command[0] == "/usr/bin/codesign"
    assert all(call.kwargs["check"] for call in run.call_args_list)
    assert len(commands) == 4
    sign = commands[1]
    assert "--deep" not in sign and "--timestamp" in sign
    assert sign[sign.index("--options") + 1] == "runtime"
    assert sign[sign.index("--sign") + 1] == FINGERPRINT
    assert [Path(item) for item in sign[sign.index("--sign") + 2:]] == [extension, framework, app]
    assert commands[-2][1:-1] == ["--verify", "--deep", "--strict"]
    assert commands[-1][1:-2] == ["--verify", "--strict", "--test-requirement"]
    assert TEAM in commands[-1][-2] and module.BUNDLE_ID in commands[-1][-2]
    assert "anchor apple generic" in commands[-1][-2]
    assert "1.2.840.113635.100.6.1.13" in commands[-1][-2]


def test_build_resolves_full_developer_id_name_to_fingerprint(signing_case, monkeypatch):
    module, app, run = signing_case
    monkeypatch.setenv("MACOS_CODESIGN_IDENTITY", NAME)
    module.sign_app(app)
    assert run.call_args_list[1].args[0][-2] == FINGERPRINT


@pytest.mark.parametrize("identity", ["-", "Accessible HA Local Code Signing"])
def test_local_build_does_not_use_developer_id(signing_case, monkeypatch, identity):
    module, app, run = signing_case
    monkeypatch.setenv("MACOS_CODESIGN_IDENTITY", identity)
    module.sign_app(app)
    commands = [call.args[0] for call in run.call_args_list]
    assert commands[1][-2] == identity
    assert all("--timestamp" not in cmd and "find-identity" not in cmd for cmd in commands)


@pytest.mark.parametrize("team,identity", [
    ("", NAME), ("A" * 10, FINGERPRINT), (TEAM, ""), (TEAM, "-"),
    (TEAM, "Developer ID Application"), (TEAM, "CC" * 20),
])
def test_refuses_missing_or_unexpected_identity_before_signing(signing_case, monkeypatch, team, identity):
    module, app, run = signing_case
    monkeypatch.setenv("APPLE_TEAM_ID", team)
    with pytest.raises(SystemExit):
        module.sign_for_distribution(app, identity)
    assert all(call.args[0][0] != "/usr/bin/codesign" for call in run.call_args_list)


def test_refuses_duplicate_names_or_wrong_certificate_type(signing_case):
    module, app, run = signing_case
    run.return_value.stdout += f'  2) {"CD" * 20} "{NAME}"\n'
    with pytest.raises(SystemExit, match="one valid"):
        module.sign_for_distribution(app, NAME)
    run.return_value.stdout = f'  1) {FINGERPRINT} "Apple Development: Example ({TEAM})"\n'
    with pytest.raises(SystemExit, match="one valid"):
        module.sign_for_distribution(app, FINGERPRINT)
    assert run.call_count == 2


def test_rejects_wrong_bundle_before_signing(signing_case):
    module, app, run = signing_case
    module.BUNDLE_ID = "org.example.other"
    with pytest.raises(SystemExit, match="org.example.other"):
        module.sign_for_distribution(app, FINGERPRINT)
    assert run.call_count == 1


def test_signing_rejects_external_link(signing_case):
    module, app, run = signing_case
    external = app.parent / "external"
    external.write_text("outside")
    try:
        (app / "Contents/link").symlink_to(external)
    except OSError:
        pytest.skip("Creating symlinks requires additional permissions on Windows")
    with pytest.raises(SystemExit, match="outside"):
        module.sign_for_distribution(app, FINGERPRINT)
    assert run.call_count == 1


def test_universal_app_requires_native_launch(tmp_path):
    module = load_build_script()
    app = tmp_path / "accessible-ha.app"
    (app / "Contents").mkdir(parents=True)
    info = app / "Contents/Info.plist"
    info.write_bytes(plistlib.dumps({}))
    module.update_info_plist(app, "1.2.3")
    assert "LSRequiresNativeExecution" not in plistlib.loads(info.read_bytes())
    module.update_info_plist(app, "1.2.3", universal=True)
    assert plistlib.loads(info.read_bytes())["LSRequiresNativeExecution"] is True


def test_universal_check_includes_nested_libraries(tmp_path, monkeypatch):
    module = load_build_script()
    library = tmp_path / "Python.framework/Versions/3.14/Python"
    library.parent.mkdir(parents=True)
    library.write_bytes(bytes.fromhex("cafebabe"))
    (tmp_path / "data").write_text("text")
    command = Mock()
    monkeypatch.setattr(module.subprocess, "run", command)
    command.return_value.stdout = "x86_64 arm64"
    module.check_universal_bundle(tmp_path)
    command.assert_called_once_with(["/usr/bin/lipo", "-archs", str(library)], check=True, capture_output=True, text=True)
    command.return_value.stdout = "arm64"
    with pytest.raises(SystemExit, match="Missing a processor"):
        module.check_universal_bundle(tmp_path)


def test_universal_build_refuses_mismatched_versions(tmp_path, monkeypatch):
    module = load_build_script()
    monkeypatch.setattr(module.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(module.platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(module.metadata, "distribution", lambda name: Mock(version="1", files=[]))
    monkeypatch.setattr(module.metadata, "distributions", lambda **kw: [Mock(version="2")])
    with pytest.raises(SystemExit, match="Apple silicon wheel"):
        module.prepare_universal_packages(tmp_path / "out", tmp_path / "arm64")


def test_universal_packages_include_compiled_audit_dependency(monkeypatch):
    module = load_build_script()
    monkeypatch.setattr(module.metadata, "files", lambda name: [Path("tomli/__init__.cpython-314-darwin.so")])
    assert "tomli" in module.universal_packages()
    monkeypatch.setattr(module.metadata, "files", lambda name: [Path("tomli/__init__.py")])
    assert "tomli" not in module.universal_packages()

    def missing(name):
        raise module.metadata.PackageNotFoundError(name)

    monkeypatch.setattr(module.metadata, "files", missing)
    assert "tomli" not in module.universal_packages()
