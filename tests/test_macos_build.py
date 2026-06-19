from __future__ import annotations

import importlib.util
import plistlib
from pathlib import Path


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

    assert module.project_version(Path(__file__).resolve().parents[1]) == "0.1.4"


def test_local_build_uses_the_stable_code_signing_identity_by_default():
    module = load_build_script()

    assert module.DEFAULT_CODESIGN_IDENTITY == "Accessible HA Local Code Signing"


def test_update_info_plist_sets_app_identity_and_local_network_usage(tmp_path):
    module = load_build_script()
    app_path = tmp_path / "Accessible Home Assistant.app"
    contents_path = app_path / "Contents"
    contents_path.mkdir(parents=True)
    plist_path = contents_path / "Info.plist"
    with plist_path.open("wb") as file:
        plistlib.dump({}, file)

    module.update_info_plist(app_path, "1.2.3")

    with plist_path.open("rb") as file:
        plist = plistlib.load(file)
    assert plist["CFBundleName"] == "Accessible Home Assistant"
    assert plist["CFBundleDisplayName"] == "Accessible Home Assistant"
    assert plist["CFBundleIdentifier"] == "com.kieranlittle.accessible-ha"
    assert plist["CFBundleShortVersionString"] == "1.2.3"
    assert plist["CFBundleVersion"] == "1.2.3"
    assert "_home-assistant._tcp" in plist["NSBonjourServices"]
    assert "Home Assistant" in plist["NSLocalNetworkUsageDescription"]
