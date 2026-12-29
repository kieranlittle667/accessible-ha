"""Controls stay available when Home Assistant has no current value for them."""
import ctypes
from ctypes import wintypes
from unittest.mock import Mock

import pytest
import wx

from accessible_ha.gui.dialogs import SecondaryControlDialog
from accessible_ha.homeassistant.live_controller import LiveEntityController
from accessible_ha.models import Entity
from tests.wx_test_app import get_wx_app

GW_CHILD = 5
LIMITS = {"min_temp": 7, "max_temp": 35}


def purifier(**attributes):
    """A VeSync purifier, which reports no speed while a preset is on."""
    return Entity("fan.purifier", "Purifier", "on", attributes={
        "supported_features": 1 | 8 | 16 | 32, "percentage": None, "percentage_step": 25.0,
        "preset_modes": ["auto", "pet", "sleep"], "preset_mode": "auto", **attributes})


def entity(domain, state, features=0, **attributes):
    return Entity(f"{domain}.test", "Test", state, attributes={"supported_features": features, **attributes})


@pytest.mark.parametrize("item, action, start", [
    (purifier(), "Set speed", 25),
    (purifier(percentage_step=100 / 6), "Set speed", 16),
    (purifier(percentage_step=None), "Set speed", 1),
    (entity("number", "unknown", min=5, max=60), "Set value", 5),
    (entity("cover", "unknown", 4), "Set position", 50),
    (entity("cover", "open", 4, current_position=None), "Set position", 100),
    (entity("cover", "closed", 4), "Set position", 0),
    (entity("valve", "closed", 4), "Set valve position", 0),
    (entity("climate", "off", 1, temperature=None, current_temperature=19.5, **LIMITS), "Set temperature", 19.5),
    (entity("climate", "off", 1, current_temperature=3, **LIMITS), "Set temperature", 7),
    (entity("climate", "off", 2, **LIMITS), "Set low temperature", 7),
    (entity("climate", "off", 2, **LIMITS), "Set high temperature", 35),
    (entity("humidifier", "off", min_humidity=30, max_humidity=80, current_humidity=44), "Set humidity", 44),
    (entity("water_heater", "eco", 1, min_temp=30, max_temp=60), "Set water temperature", 30),
    (entity("media_player", "idle", 4), "Set volume", 0),
])
def test_a_supported_control_is_offered_without_a_current_value(item, action, start):
    control = item.control_for_action(action)
    assert (control.value, control.reported) == (start, False)
    assert control.minimum <= control.value <= control.maximum
    assert action in item.available_actions()


@pytest.mark.parametrize("item", [
    entity("fan", "on", 8 | 48, percentage=None),
    entity("cover", "unknown", 3),
    entity("valve", "unknown", 3),
    entity("climate", "off", 128 | 256),
    entity("water_heater", "eco", 8),
    entity("media_player", "idle", 1),
    Entity("cover.test", "Test", "unknown"),
])
def test_a_control_the_entity_does_not_support_is_not_offered(item):
    assert item.adjustable_controls() == []


def test_volume_is_not_offered_if_home_assistant_does_not_say_it_can_be_set():
    assert Entity("media_player.test", "Test", "idle").control_for_action("Set volume") is None


def test_a_reported_value_is_still_used():
    control = purifier(percentage=75, preset_mode=None).control_for_action("Set speed")
    assert (control.value, control.reported) == (75, True)
    assert entity("number", "12.5").control_for_action("Set value").reported


def test_a_thermostat_only_offers_the_targets_its_mode_uses():
    both = 1 | 2
    heating = entity("climate", "heat", both, temperature=20, target_temp_low=None, target_temp_high=None)
    assert [control.action for control in heating.adjustable_controls()] == ["Set temperature"]
    ranged = entity("climate", "heat_cool", both, temperature=None, target_temp_low=18, target_temp_high=22)
    assert [control.action for control in ranged.adjustable_controls()] == ["Set low temperature", "Set high temperature"]


def test_setting_the_speed_during_a_preset_reaches_home_assistant():
    client = Mock()
    LiveEntityController(client).perform_action(purifier(), "Set speed", 50)
    client.call_service.assert_called_once_with("fan", "set_percentage", "fan.purifier", {"percentage": 50})


def test_setting_one_end_of_an_unreported_range_leaves_the_other_open():
    client = Mock()
    item = entity("climate", "off", 2, **LIMITS)
    LiveEntityController(client).perform_action(item, "Set low temperature", 18)
    client.call_service.assert_called_once_with(
        "climate", "set_temperature", "climate.test", {"target_temp_low": 18.0, "target_temp_high": 35.0})


def test_the_dialog_says_the_value_is_not_reported():
    app = get_wx_app()  # keep it for as long as the windows exist
    assert app
    parent = wx.Frame(None)
    for item, expected in ((purifier(), True), (purifier(percentage=50), False)):
        dialog = SecondaryControlDialog(parent, item, item.control_for_action("Set speed"))
        labels = [child.GetLabel() for child in dialog.GetChildren() if isinstance(child, wx.StaticText)]
        assert any("current value not reported" in label for label in labels) is expected
        assert ("current value not reported" in dialog.value_control.GetName()) is expected
        assert dialog.selected_value() == (25 if expected else 50)
        if wx.Platform == "__WXMSW__":
            # Windows names a field after the label before it.
            first = ctypes.windll.user32.GetWindow(wintypes.HWND(dialog.value_control.GetHandle()), GW_CHILD)
            label = wx.FindWindowById(ctypes.windll.user32.GetDlgCtrlID(wintypes.HWND(first)), dialog)
            assert isinstance(label, wx.StaticText) and not label.IsShown()
            assert label.GetLabel() == dialog.value_control.GetName()
        dialog.Destroy()
    parent.Destroy()
