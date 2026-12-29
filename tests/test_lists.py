import threading
from unittest.mock import Mock, patch

import pytest
import wx

from accessible_ha.administration import AdministrationItem
from accessible_ha.gui.administration import LiveAdministrationDialog, TraceDialog
from accessible_ha.gui.developer import ActionRunnerDialog, StatesDialog
from accessible_ha.gui.lists import MENU_TYPEAHEAD_RESET_SECONDS, TypeAhead, type_to_find
from accessible_ha.gui.settings import SettingsDialog
from accessible_ha.homeassistant.rest_client import HomeAssistantRequestError
from accessible_ha.models import Entity
from tests.wx_test_app import get_wx_app, run_events, wait_until


@pytest.fixture(scope="module")
def app():
    return get_wx_app()


@pytest.fixture
def parent(app):
    window = wx.Frame(None)
    window.announce_after_focus = Mock()
    yield window
    window.Destroy()
    wx.Yield()


def press(target, text):
    for character in text:
        event = wx.KeyEvent(wx.wxEVT_CHAR)
        event.SetEventObject(target)
        event.SetUnicodeKey(ord(character))
        target.GetEventHandler().ProcessEvent(event)


def choose(target, index):
    """Move to a row as an arrow key would."""
    target.SetSelection(index)
    event = wx.CommandEvent(wx.wxEVT_LISTBOX, target.GetId())
    event.SetEventObject(target)
    target.GetEventHandler().ProcessEvent(event)


def test_a_typed_name_is_found_and_reported_like_an_arrow_key(parent):
    names = wx.ListBox(parent, choices=["Kitchen", "Landing", "light.toggle", "light.turn_on", "Oven"])
    seen = []
    names.Bind(wx.EVT_LISTBOX, lambda event: seen.append(event.GetInt()))
    type_to_find(names)
    press(names, "light.turn_on")
    assert names.GetStringSelection() == "light.turn_on"
    assert seen == [1, 2, 3]


def test_separate_presses_move_one_at_a_time_in_short_lists():
    names = ["Dashboards", "Automations", "Scripts", "System information", "Assist"]
    typing = TypeAhead(MENU_TYPEAHEAD_RESET_SECONDS)
    current, visited = 0, []
    for number, letter in enumerate("ass"):
        current = typing.find(names, current, letter, now=1.0 + number * 0.4)
        visited.append(names[current])
    assert visited == ["Automations", "Scripts", "System information"]


@pytest.fixture
def administration(parent):
    controller = Mock()
    controller.items.side_effect = lambda section: [AdministrationItem(section, section, f"{section} item", "on", {})]
    dialog = LiveAdministrationDialog(parent, controller, Mock())
    controller.items.reset_mock()
    yield dialog, controller
    dialog.Destroy()


def test_only_the_category_stopped_on_is_loaded_and_without_a_dialog(administration):
    dialog, controller = administration
    with patch("accessible_ha.gui.administration.run_network_task") as waiting_dialog:
        for index in range(1, 5):
            choose(dialog.section, index)
            assert dialog.selected_item() is None
            assert not dialog.edit_button.IsEnabled()
        wait_until(lambda: dialog.items)
        waiting_dialog.assert_not_called()
    controller.items.assert_called_once_with("Repairs")
    assert dialog.list.GetStrings() == ["Repairs item, on"]
    assert dialog.list.GetSelection() == 0


def test_a_slow_category_does_not_replace_a_later_one(administration):
    dialog, controller = administration
    release = threading.Event()

    def items(section):
        if section == "Logs":
            release.wait(5)
        return [AdministrationItem(section, section, section, "on", {})]

    controller.items.side_effect = items
    choose(dialog.section, dialog.section.FindString("Logs"))
    wait_until(lambda: controller.items.called)
    choose(dialog.section, dialog.section.FindString("Scripts"))
    wait_until(lambda: dialog.items)
    release.set()
    run_events()
    assert [item.name for item in dialog.items] == ["Scripts"]


def test_a_category_that_cannot_be_loaded_says_why(administration, parent):
    dialog, controller = administration
    controller.items.side_effect = HomeAssistantRequestError("Not allowed.")
    choose(dialog.section, 1)
    wait_until(dialog.status.GetLabel)
    assert dialog.status.GetLabel() == "Not allowed."
    parent.announce_after_focus.assert_called_with("Not allowed.")
    assert dialog.list.GetCount() == 0


def test_closing_while_a_category_loads_is_safe(parent):
    controller, release = Mock(), threading.Event()
    controller.items.return_value = []
    dialog = LiveAdministrationDialog(parent, controller, Mock())
    controller.items.side_effect = lambda _section: release.wait(5) and []
    controller.items.reset_mock()
    choose(dialog.section, 1)
    wait_until(lambda: controller.items.called)
    dialog.Destroy()
    release.set()
    run_events()


def test_only_the_run_stopped_on_is_loaded(parent):
    controller = Mock()
    controller.trace_text.side_effect = lambda _item, run_id: f"text of {run_id}"
    runs = [{"run_id": str(number)} for number in range(6)]
    dialog = TraceDialog(parent, controller, AdministrationItem("a", "Automations", "A", "on", {}), runs)
    wait_until(lambda: dialog.details.GetValue() == "text of 0")
    controller.trace_text.reset_mock()
    for index in range(1, 6):
        choose(dialog.run_list, index)
        assert dialog.details.GetValue() == "Loading trace..."
    wait_until(lambda: dialog.details.GetValue() == "text of 5")
    assert controller.trace_text.call_count == 1
    dialog.Destroy()


@pytest.fixture
def client():
    client = Mock()
    client.action_descriptions.return_value = {
        "light": {name: {"target": {"entity": [{"domain": "light"}]}, "fields": {name: {}}}
                  for name in ("toggle", "turn_off", "turn_on")},
        "notify": {"send": {"fields": {}}},
    }
    client.states.return_value = [Entity("light.hall", "Hall", "on"), Entity("sensor.temp", "Temperature", "20")]
    client.target_registries.return_value = ([], [])
    return client


def test_targets_are_kept_between_actions_that_take_the_same_ones(parent, client):
    dialog = ActionRunnerDialog(parent, client)
    dialog.target_list.SetSelection(1)
    with patch.object(dialog.target_list, "Set", wraps=dialog.target_list.Set) as listed:
        choose(dialog.action_list, 2)
        dialog.action_pause.finish()
        listed.assert_not_called()
        assert dialog.target_list.GetSelection() == 0
        assert list(dialog.field_controls) == ["turn_on"]
        choose(dialog.action_list, 3)
        dialog.action_pause.finish()
        listed.assert_called_once()
    assert dialog.target_list.GetStrings() == ["No target"]
    dialog.Destroy()


def test_running_an_action_straight_away_uses_the_one_selected(parent, client):
    dialog = ActionRunnerDialog(parent, client)
    dialog.target_list.SetSelection(1)
    choose(dialog.action_list, 3)
    with patch.object(dialog, "EndModal"):
        dialog.on_run(None)
    client.call_developer_action.assert_called_once_with("notify", "send", {})
    dialog.Destroy()


def test_states_are_filtered_once_typing_stops(parent, client):
    dialog = StatesDialog(parent, client)
    with patch.object(dialog.list, "Set", wraps=dialog.list.Set) as listed:
        for text in ("t", "te", "tem"):
            dialog.filter.SetValue(text)
        listed.assert_not_called()
        wait_until(lambda: dialog.list.GetCount() == 1)
        listed.assert_called_once()
    assert dialog.selected_entity().name == "Temperature"
    dialog.Destroy()


def test_space_while_typing_a_name_does_not_hide_a_view(parent):
    dialog = SettingsDialog(parent, ["binary_sensor", "light"], set())
    press(dialog.domain_list, "binary")
    space = Mock()
    space.GetKeyCode.return_value = wx.WXK_SPACE
    dialog._on_domain_key(space)
    space.Skip.assert_called_once()
    assert dialog.hidden_domains() == set()
    dialog.domain_typeahead.text = ""
    dialog._on_domain_key(space)
    assert dialog.hidden_domains() == {"binary_sensor"}
    dialog.Destroy()
