"""Regressions in the main window, dialogs and entity wording."""
import threading
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
import wx

from accessible_ha.accessibility.speech import ScreenReaderOutput
from accessible_ha.administration import AdministrationItem, LiveAdministrationController
from accessible_ha.demo import BlankEntityController, DemoEntityController
from accessible_ha.gui.administration import LiveAdministrationDialog
from accessible_ha.gui.developer import ActionRunnerDialog, StatesDialog
from accessible_ha.gui.dialogs import ConnectionDialog
from accessible_ha.gui.main_frame import MainFrame
from accessible_ha.gui.settings import CustomHotkeyDialog
from accessible_ha.homeassistant.auth import OAuthConfiguration
from accessible_ha.homeassistant.connection import ConnectionSettings
from accessible_ha.homeassistant.live_controller import LiveEntityController
from accessible_ha.homeassistant.rest_client import HomeAssistantRequestError
from accessible_ha.models import Entity, EntityCollection, calendar_event_lines
from tests.test_main_frame import DummyClient, DummyCredentialStore, MemoryConfig
from tests.wx_test_app import get_wx_app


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


@pytest.fixture
def make_frame(app):
    frames = []

    def make(controller=None, config=None, credentials=None):
        frame = MainFrame(controller or DemoEntityController(), config or MemoryConfig(), credentials)
        frames.append(frame)
        return frame

    yield make
    for frame in frames:
        frame.Destroy()
    wx.Yield()


# Main window

def test_moving_a_view_while_disconnected_keeps_the_other_saved_positions(make_frame):
    config = MemoryConfig()
    frame = make_frame(config=config)
    frame.views.SetSelection(frame.view_order.index("Lights"))
    while frame.views.GetSelection() > 0:
        frame.move_selected_view(-1)
    assert frame.view_order[0] == "Lights"

    offline = make_frame(BlankEntityController(), config)
    assert "Lights" not in offline.view_order
    offline.views.SetSelection(0)
    offline.move_selected_view(1)

    assert make_frame(config=config).view_order[0] == "Lights"


def test_a_favourite_chosen_during_a_refresh_appears_at_once(make_frame):
    frame = make_frame()
    entity = frame.entity_collection.in_domains("fan")[0]
    # A background refresh replaces every entity while the actions menu is open.
    frame.entity_collection = EntityCollection([Entity(entity.entity_id, entity.name, "on")])
    frame.set_favourite(entity, True)
    assert [item.entity_id for item in frame.entity_collection.favorites()] == [entity.entity_id]


def test_a_different_view_starts_at_its_first_item(make_frame):
    frame = make_frame()
    frame.go_to_view(frame.view_order.index("Logbook"))
    frame.item_list.SetSelection(1)
    frame.go_to_view(frame.view_order.index("All entities"))
    assert frame.item_list.GetSelection() == 0


def test_a_search_starts_at_its_first_match_and_is_announced(make_frame):
    frame = make_frame()
    frame.go_to_view(frame.view_order.index("All entities"))
    frame.item_list.SetSelection(3)
    with patch("accessible_ha.gui.main_frame.wx.TextEntryDialog") as dialog, \
            patch.object(frame, "announce_after_focus") as announce:
        dialog.return_value.ShowModal.return_value = wx.ID_OK
        dialog.return_value.GetValue.return_value = "light"
        frame.on_find(None)
    assert len(frame.items) > 1
    assert frame.item_list.GetSelection() == 0
    announce.assert_called_once_with(f"{len(frame.items)} matching entities.")


def test_a_second_action_is_refused_aloud(make_frame):
    entity = Entity("light.hall", "Hall", "on")
    controller = LiveEntityController(DummyClient([entity]))
    controller.refresh()
    frame = make_frame(controller)
    frame.action_in_progress = True
    with patch.object(frame, "announce_after_focus") as announce:
        frame.execute_entity_action(entity, "Turn off")
    announce.assert_called_once_with("An action is still in progress.")


def test_an_uppercase_http_address_reconnects_at_the_next_start(make_frame):
    frame = make_frame()
    settings = ConnectionSettings.create("HTTP://192.168.1.5:8123", allow_insecure_local=True)
    frame._save_connection_location(settings)
    assert frame._saved_connection_settings() == settings


def test_the_global_shortcut_leaves_focus_in_an_open_dialog(make_frame):
    frame = make_frame()
    dialog = wx.Dialog(frame)
    try:
        with patch.object(wx.Dialog, "IsModal", return_value=True), \
                patch.object(wx.Dialog, "IsShown", return_value=True), \
                patch.object(wx.Dialog, "Raise") as raise_dialog, \
                patch("accessible_ha.gui.main_frame.wx.CallAfter") as call_after:
            frame.on_global_hotkey(None)
        raise_dialog.assert_called_once_with()
        call_after.assert_not_called()
    finally:
        dialog.Destroy()


class FakeLogin:
    """A browser sign-in that nobody completes."""

    configuration = OAuthConfiguration("http://127.0.0.1:1/", "http://127.0.0.1:1/callback")

    def __init__(self):
        self.waiting = threading.Event()
        self.ended = threading.Event()

    def wait(self, _timeout, cancelled):
        self.waiting.set()
        while not cancelled():
            threading.Event().wait(0.01)
        self.ended.set()


def test_an_abandoned_browser_sign_in_does_not_block_another_connection(make_frame):
    frame = make_frame(BlankEntityController(), credentials=DummyCredentialStore())
    login = FakeLogin()
    dialog = Mock(use_browser=True)
    dialog.ShowModal.return_value = wx.ID_OK
    dialog.settings.return_value = ConnectionSettings.create("https://ha.example")
    dialog.access_token.return_value = "token"
    with patch("accessible_ha.gui.dialogs.ConnectionDialog", return_value=dialog), \
            patch("accessible_ha.gui.main_frame.LoopbackLogin", return_value=login), \
            patch("accessible_ha.gui.main_frame.webbrowser.open", return_value=True), \
            patch.object(frame, "announce_after_focus"), \
            patch.object(frame, "_connection_failed") as failed, \
            patch.object(frame, "_connect_live") as connect:
        frame.on_connect(None)
        assert login.waiting.wait(5)
        dialog.use_browser = False
        frame.on_connect(None)
        assert login.ended.wait(5)
        for _ in range(100):
            if connect.called:
                break
            wx.MilliSleep(10)
        wx.Yield()
    connect.assert_called_once_with(dialog.settings.return_value, "token")
    failed.assert_not_called()
    assert frame.connection_in_progress


def test_a_browser_that_will_not_open_is_reported(make_frame):
    frame = make_frame(BlankEntityController(), credentials=DummyCredentialStore())
    login = Mock(configuration=FakeLogin.configuration)
    with patch("accessible_ha.gui.main_frame.LoopbackLogin", return_value=login), \
            patch("accessible_ha.gui.main_frame.webbrowser.open", return_value=False), \
            patch("accessible_ha.gui.main_frame.wx.CallAfter", side_effect=lambda f, *a: f(*a)), \
            patch.object(frame, "announce_after_focus") as announce:
        frame._browser_login_worker(ConnectionSettings.create("https://ha.example"), threading.Event())
    login.wait.assert_not_called()
    assert "web browser could not be opened" in announce.call_args.args[0]


# Speech

def _speech(best):
    context = Mock()
    context.exists.return_value = False
    context.create_best.side_effect = lambda: best[0]
    speech = ScreenReaderOutput()
    speech._prism = SimpleNamespace(BackendId=SimpleNamespace(VOICE_OVER=1), Context=lambda: context)
    return speech


def test_a_screen_reader_started_later_takes_over_from_the_speech_engine():
    engine = Mock(features=SimpleNamespace(is_screen_reader=False))
    reader = Mock(features=SimpleNamespace(is_screen_reader=True))
    best = [engine]
    speech = _speech(best)
    with patch("accessible_ha.accessibility.speech.platform.system", return_value="Windows"):
        speech.speak("One")
        best[0] = reader
        speech.speak("Two")
    engine.speak.assert_called_once_with("One", True)
    reader.speak.assert_called_once_with("Two", True)


# Dialogs

def test_a_plain_http_address_reports_the_problem_that_blocks_it(parent):
    dialog = ConnectionDialog(parent, "http://ha.example.com")
    dialog._validate(None)
    assert "only for localhost or private-network" in dialog.status.GetLabel()


def test_a_shortcut_without_a_modifier_is_refused_aloud(parent):
    dialog = CustomHotkeyDialog(parent)
    dialog.included_modifiers.clear()
    dialog._validate(None)
    parent.announce_after_focus.assert_called_once_with(
        "Include at least one modifier before saving the shortcut.")


def _administration(parent):
    controller = Mock()
    item = AdministrationItem("automation.hall", "Automations", "Hall", "on", {})
    controller.items.return_value = [item]
    controller.configuration.return_value = {"alias": "Hall"}
    dialog = LiveAdministrationDialog(parent, controller, Mock())
    dialog.section.SetStringSelection("Automations")
    return dialog, controller


def test_a_failed_save_keeps_the_edits_open(parent):
    dialog, controller = _administration(parent)
    controller.save_configuration.side_effect = [ValueError("Invalid actions: bad"), "Saved."]
    answers = iter([wx.ID_OK, wx.ID_OK])
    seen = []

    def edit(editor):
        seen.append(editor.status.GetLabel())
        if len(seen) == 1:
            editor.configuration.SetValue('{"alias": "My edits"}')
        return next(answers)

    with patch("accessible_ha.gui.administration.LiveJsonEditorDialog.ShowModal", edit), \
            patch("accessible_ha.gui.administration.wx.MessageDialog") as confirm:
        confirm.return_value.ShowModal.return_value = wx.ID_YES
        dialog.on_edit(None)
    assert seen == ["", "Invalid actions: bad"]
    assert [call.args[1] for call in controller.save_configuration.call_args_list] == [{"alias": "My edits"}] * 2
    assert dialog.status.GetLabel() == "Saved."


def test_declining_to_save_returns_to_the_editor(parent):
    dialog, controller = _administration(parent)
    answers = iter([wx.ID_OK, wx.ID_CANCEL])
    with patch("accessible_ha.gui.administration.LiveJsonEditorDialog.ShowModal", lambda _self: next(answers)), \
            patch("accessible_ha.gui.administration.wx.MessageDialog") as confirm:
        confirm.return_value.ShowModal.return_value = wx.ID_NO
        dialog.on_edit(None)
    assert next(answers, None) is None
    controller.save_configuration.assert_not_called()


def test_a_failed_creation_keeps_the_new_configuration_open(parent):
    dialog, controller = _administration(parent)
    controller.create.side_effect = [ValueError("Invalid triggers: bad"), "Automation created."]
    seen = []

    def edit(editor):
        seen.append(editor.status.GetLabel())
        editor.name.SetValue("Porch")
        return wx.ID_OK

    with patch("accessible_ha.gui.administration.ConfigurationEditorDialog.ShowModal", edit):
        dialog.on_new(None)
    assert seen == ["", "Invalid triggers: bad"]
    assert controller.create.call_count == 2


# Administration

def _live_administration():
    live = Mock()
    live.cached_entities.return_value = EntityCollection([])
    return LiveAdministrationController(live), live.client


def test_a_new_script_never_replaces_one_whose_entity_was_renamed():
    controller, client = _live_administration()
    client.websocket_command.return_value = {"actions": {"valid": True}}
    client.ui_configuration.return_value = {"alias": "Good night"}
    with pytest.raises(ValueError, match="already exists"):
        controller.create("Scripts", "Good night", {"sequence": []})
    client.save_ui_configuration.assert_not_called()


def test_a_script_is_not_created_when_the_name_cannot_be_checked():
    controller, client = _live_administration()
    client.websocket_command.return_value = {"actions": {"valid": True}}
    client.ui_configuration.side_effect = HomeAssistantRequestError("Could not connect.")
    with pytest.raises(HomeAssistantRequestError, match="Could not connect"):
        controller.create("Scripts", "Good night", {"sequence": []})
    client.save_ui_configuration.assert_not_called()


def test_validation_falls_back_when_an_older_server_rejects_the_plural_names():
    controller, client = _live_administration()
    client.websocket_command.side_effect = [
        HomeAssistantRequestError("extra keys not allowed @ data['actions']. Got None"),
        {"action": {"valid": True}},
    ]
    controller._validate("Scripts", {"sequence": []})
    assert "action" in client.websocket_command.call_args.args[0]


# Developer tools

LIGHT_TURN_ON = {
    "target": {"entity": [{"domain": ["light"]}]},
    "fields": {
        "transition": {"selector": {"number": {}}},
        "additional_fields": {
            "collapsed": True,
            "fields": {"flash": {"selector": {"select": {}}}},
        },
    },
}


def _action_dialog(parent):
    client = Mock()
    client.action_descriptions.return_value = {"light": {"turn_on": LIGHT_TURN_ON}}
    client.states.return_value = [Entity("light.hall", "Hall", "on")]
    client.target_registries.return_value = ([("hall", "Hallway")], [("d1", "Hue bridge")])
    return ActionRunnerDialog(parent, client)


def test_an_action_for_entities_can_target_areas_and_devices(parent):
    labels = _action_dialog(parent).target_list.GetStrings()
    assert list(labels) == ["No target", "Hall, on", "Area: Hallway", "Device: Hue bridge"]


def test_fields_inside_a_section_are_offered(parent):
    assert list(_action_dialog(parent).field_controls) == ["transition", "flash"]


def test_refreshing_states_keeps_the_selected_entity(parent):
    client = Mock()
    client.states.return_value = [Entity("light.a", "A", "on"), Entity("light.b", "B", "on")]
    dialog = StatesDialog(parent, client)
    dialog.list.SetSelection(1)
    client.states.return_value = [Entity("light.0", "0", "on"), *client.states.return_value]
    dialog.refresh_entities()
    assert dialog.selected_entity().entity_id == "light.b"


# Entities

def test_a_running_water_heater_can_be_turned_off():
    def actions(state, features):
        return Entity("water_heater.tank", "Tank", state,
                      attributes={"supported_features": features}).available_actions()

    assert "Turn off" in actions("eco", 8)
    assert "Turn on" in actions("off", 8)
    assert not {"Turn on", "Turn off"} & set(actions("eco", 3))


def test_the_dimmest_light_is_one_percent():
    light = Entity("light.hall", "Hall", "on", attributes={"brightness": 1})
    assert light.state_summary() == "on, brightness 1 percent"
    assert light.control_for_action("Set brightness").value == 1


def test_a_text_entity_without_a_value_starts_empty():
    assert Entity("input_text.note", "Note", "unknown").control_for_action("Set text").value == ""


def test_calendar_events_over_several_days_say_when_they_end():
    assert calendar_event_lines([
        {"summary": "Holiday", "start": {"date": "2026-12-12"}, "end": {"date": "2026-12-15"}},
        {"summary": "Party", "start": {"dateTime": "2026-12-16T22:00:00"}, "end": {"dateTime": "2026-12-17T01:00:00"}},
    ]) == [
        "Sat 12 Dec to Mon 14 Dec, all day: Holiday",
        "Wed 16 Dec 22:00 to Thu 17 Dec 01:00: Party",
    ]
