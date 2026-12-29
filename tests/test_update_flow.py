"""When updates are checked for, and what cancelling one does."""
from datetime import datetime, timedelta, timezone
import threading
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
import wx

from accessible_ha import updater
from accessible_ha.demo import DemoEntityController
from accessible_ha.gui.main_frame import LAST_UPDATE_CHECK_KEY, UPDATE_CHECK_FREQUENCY_KEY, MainFrame
from accessible_ha.gui.network_task import NetworkTaskCancelled, run_network_task
from accessible_ha.security import macos_update
from accessible_ha.security.update_manifest import architecture
from tests.test_macos_updater import make_bundle
from tests.test_main_frame import MemoryConfig
from tests.wx_test_app import get_wx_app


@pytest.fixture(scope="module")
def app():
    return get_wx_app()


@pytest.fixture
def frame(app):
    window = MainFrame(DemoEntityController(), MemoryConfig())
    yield window
    window.Destroy()
    wx.Yield()


def save_settings(frame, frequency):
    dialog = Mock()
    dialog.ShowModal.return_value = wx.ID_OK
    dialog.hidden_domains.return_value = set()
    dialog.hotkey.return_value = ""
    dialog.update_frequency.return_value = frequency
    dialog.startup_summary.return_value = set()
    dialog.battery_level.return_value = 20
    with patch("accessible_ha.gui.settings.SettingsDialog", return_value=dialog), \
            patch.object(frame, "_begin_update_check") as check:
        frame.on_view_settings(None)
    return check


def test_saving_other_settings_does_not_check_for_updates(frame):
    save_settings(frame, "Startup").assert_not_called()


def test_a_new_check_frequency_applies_when_settings_are_saved(frame):
    save_settings(frame, "Daily").assert_called_once_with(manual=False)
    assert frame.update_check_timer.IsRunning()


def test_a_failed_check_is_tried_again_at_the_next_start(frame):
    earlier = (datetime.now(timezone.utc) - timedelta(days=8)).isoformat()
    frame.config.Write(UPDATE_CHECK_FREQUENCY_KEY, "Weekly")
    frame.config.Write(LAST_UPDATE_CHECK_KEY, earlier)
    frame._complete_update_check(None, OSError("offline"), False)
    with patch.object(frame, "_begin_update_check") as check:
        frame.start_automatic_update_checks()
    check.assert_called_once_with(manual=False)


def test_a_check_that_is_already_running_is_announced(frame):
    frame.update_check_in_progress = True
    with patch.object(frame, "announce_after_focus") as announce:
        frame.on_check_for_updates(None)
        frame.on_version_history(None)
    assert [call.args[0] for call in announce.call_args_list] == ["An update check is already running."] * 2


def test_the_packaged_architecture_is_used_when_windows_emulates_it(monkeypatch):
    # An x64 build on Windows for ARM: the computer is ARM64 but the app is not.
    monkeypatch.setattr("platform.system", lambda: "Windows")
    monkeypatch.setattr("platform.machine", lambda: "ARM64")
    monkeypatch.setattr("sysconfig.get_platform", lambda: "win-amd64")
    assert architecture() == "x86_64"


# Cancelling

def press_cancel(title):
    for window in wx.GetTopLevelWindows():
        if window.GetTitle() == title:
            wx.PostEvent(window.FindWindow(wx.ID_CANCEL), wx.CommandEvent(wx.EVT_BUTTON.typeId, wx.ID_CANCEL))


def test_cancelling_tells_the_task_to_stop(app):
    parent = wx.Frame(None)
    cancelled = threading.Event()
    wx.CallLater(200, press_cancel, "Updating")
    with pytest.raises(NetworkTaskCancelled, match="Update cancelled"):
        run_network_task(parent, lambda: cancelled.wait(5), "Working", "Updating",
                         cancelled=cancelled, cancel_message="Update cancelled.")
    assert cancelled.is_set()
    parent.Destroy()


def test_a_cancelled_update_is_not_reported_as_a_failure(frame):
    def cancel(_parent, _operation, *_args, cancelled, cancel_message):
        raise NetworkTaskCancelled(cancel_message)

    release = updater.Release("v99.0.0", "", "", ())
    with patch("accessible_ha.gui.updates.UpdateAvailableDialog") as offer, \
            patch("accessible_ha.gui.main_frame.release_asset"), \
            patch("accessible_ha.gui.main_frame.wx.MessageDialog") as confirm, \
            patch("accessible_ha.gui.main_frame.wx.MessageBox") as message_box, \
            patch("accessible_ha.gui.network_task.run_network_task", cancel), \
            patch.object(frame, "announce_after_focus") as announce, \
            patch.object(frame, "Close") as close:
        offer.return_value.install_id = 5000
        offer.return_value.ShowModal.return_value = 5000
        confirm.return_value.ShowModal.return_value = wx.ID_YES
        frame._show_update_available(release, [release])
    message_box.assert_not_called()
    close.assert_not_called()
    announce.assert_called_once_with("Update cancelled. Nothing was installed.")


def windows_update(tmp_path, monkeypatch, signed_manifest):
    import io

    target = tmp_path / "installed"
    target.mkdir()
    (target / "accessible-ha.exe").touch()
    helpers = tmp_path / "helpers"
    helpers.mkdir()
    response = io.BytesIO(signed_manifest())
    response.geturl = lambda: updater.PROJECT_URL
    monkeypatch.setattr(updater, "installation_root", lambda: target)
    monkeypatch.setattr(updater, "_helper_parent", lambda: helpers)
    monkeypatch.setattr(updater, "urlopen", lambda *_a, **_k: response)
    monkeypatch.setattr(updater.sys, "executable", str(target / "accessible-ha.exe"))
    process = Mock()
    process.poll.return_value = None
    popen = Mock(return_value=process)
    monkeypatch.setattr(updater.subprocess, "Popen", popen)
    return helpers, popen, process


def test_an_update_cancelled_early_never_starts_the_helper(tmp_path, monkeypatch, signed_manifest):
    _helpers, popen, _process = windows_update(tmp_path, monkeypatch, signed_manifest)
    cancelled = threading.Event()
    cancelled.set()
    with pytest.raises(updater.UpdateCancelled):
        updater.start_self_update(updater.Release("v99.0.0", "", "", ()), cancelled)
    popen.assert_not_called()


def test_an_update_cancelled_late_ends_the_helper_even_if_it_is_ready(tmp_path, monkeypatch, signed_manifest):
    helpers, popen, process = windows_update(tmp_path, monkeypatch, signed_manifest)
    cancelled = threading.Event()

    def start(*_args, **_kwargs):
        next(helpers.iterdir()).joinpath("ready").touch()
        cancelled.set()
        return process

    popen.side_effect = start
    with pytest.raises(updater.UpdateCancelled):
        updater.start_self_update(updater.Release("v99.0.0", "", "", ()), cancelled)
    process.terminate.assert_called_once_with()
    assert (next(helpers.iterdir()) / "completed").is_file()


def test_a_cancelled_mac_update_never_starts_the_installer(tmp_path, monkeypatch, signed_manifest):
    monkeypatch.setattr("platform.system", lambda: "Darwin")
    monkeypatch.setattr("platform.machine", lambda: "arm64")
    target = make_bundle(tmp_path / "apps/accessible-ha.app", "0.0.1")
    cancelled = threading.Event()
    monkeypatch.setattr(updater, "_helper_parent", lambda: tmp_path)
    monkeypatch.setattr(updater, "_write_update_log", lambda *_a: None)
    monkeypatch.setattr(updater, "_download_and_unpack",
                        lambda _update, work, _target: make_bundle(work / "accessible-ha.app"))
    monkeypatch.setattr(macos_update, "signing_requirement", lambda _bundle: "pinned certificate")
    monkeypatch.setattr(macos_update, "validate_bundle", lambda *_a, **_k: None)
    monkeypatch.setattr(macos_update, "copy_bundle", lambda *_a, **_k: cancelled.set())
    installer = Mock()
    monkeypatch.setattr(macos_update, "start_installer", installer)
    with pytest.raises(updater.UpdateCancelled):
        updater._prepare_macos_update(signed_manifest(system="Darwin", machine="arm64"), target, cancelled)
    installer.assert_not_called()
    assert [path.name for path in Path(target.parent).iterdir()] == ["accessible-ha.app"]
