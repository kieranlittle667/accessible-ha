import json
from unittest.mock import Mock, patch

import pytest
import wx

from accessible_ha.action_yaml import ActionYamlError, dump, load, parse_action
from accessible_ha.gui.developer import ActionRunnerDialog
from accessible_ha.gui.network_task import NetworkTaskCancelled
from accessible_ha.homeassistant.connection import ConnectionSettings
from accessible_ha.homeassistant.rest_client import HomeAssistantRequestError, HomeAssistantRestClient
from accessible_ha.models import Entity
from tests.wx_test_app import get_wx_app

PLAY = """\
action: media_player.play_media
target:
  entity_id: media_player.lounge
data:
  media:
    media_content_id: https://example.com/song.mp3
    media_content_type: music
  announce: true
"""
PLAY_DATA = {
    "entity_id": "media_player.lounge", "announce": True,
    "media": {"media_content_id": "https://example.com/song.mp3", "media_content_type": "music"},
}


# Reading YAML

@pytest.mark.parametrize("text, value", [
    ("off", "off"), ("yes", "yes"), ("true", True), ("12:30:00", "12:30:00"), ("2026-01-01", "2026-01-01"),
    ("0123", "0123"), ("50", 50), ("-2", -2), ("2.5", 2.5), ("1_000", "1_000"), ("~", None), ("", None),
    ('{\n\t"a": [1, true]\n}', {"a": [1, True]}), ("5: x", {"5": "x"}),
])
def test_plain_values_are_read_as_home_assistants_editor_does(text, value):
    found = load(text)
    assert found == value and type(found) is type(value)


@pytest.mark.parametrize("value", ["off", "true", "12:30:00", "2026-01-01", "0123", "50", "1.5e+3", "", "~", "a: b", "é\n"])
def test_text_is_still_text_after_writing_and_reading_it(value):
    assert load(dump({"x": value})) == {"x": value}


def test_mistakes_say_which_line_they_are_on():
    with pytest.raises(ActionYamlError, match="at line 3") as caught:
        load("action: light.turn_on\ndata:\n  a: b: c\n")
    assert caught.value.line == 2


@pytest.mark.parametrize("text", ["a: !secret x", "&a [*a]", "a: !!binary aGk=", "a: !!python/object/apply:os.getcwd []"])
def test_values_that_cannot_be_sent_are_refused(text):
    with pytest.raises(ActionYamlError):
        load(text)


def test_an_action_copied_from_an_automation_is_accepted():
    assert parse_action("- alias: Hall\n  metadata: {}\n  service: light.turn_on\n  entity_id: light.hall\n") == (
        "light", "turn_on", {"entity_id": "light.hall"}, {})


@pytest.mark.parametrize("text, message", [
    ("", "Enter an action"), ("target: {}", "which action to run"), ("action: light", "which action to run"),
    ("action: light.turn_on\nbrightness: 5", "brightness can't be used here"),
    ("action: light.turn_on\ndata: 5", "under data"),
    ("- action: a.b\n- action: c.d", "one action at a time"),
])
def test_an_unusable_action_says_what_is_wrong(text, message):
    with pytest.raises(ActionYamlError, match=message):
        parse_action(text)


# Sending actions

@pytest.fixture
def rest():
    return HomeAssistantRestClient(ConnectionSettings.create("https://ha.example"), "token")


def test_templates_are_run_as_a_script(rest):
    with patch.object(rest, "websocket_command", return_value={"response": {"a": 1}}) as command:
        assert rest.call_developer_action("a", "b", {"x": ["{{ 1 }}"]}, return_response=True) == {"a": 1}
        sent = command.call_args.args[0]
        assert sent["type"] == "execute_script"
        assert sent["sequence"] == [
            {"action": "a.b", "data": {"x": ["{{ 1 }}"]}, "response_variable": "action_response"},
            {"stop": "Done", "response_variable": "action_response"},
        ]
        rest.call_developer_action("a", "b", {"x": "{% if y %}{% endif %}"})
        assert command.call_args.args[0]["sequence"] == [{"action": "a.b", "data": {"x": "{% if y %}{% endif %}"}}]


def test_the_reason_an_action_was_rejected_is_passed_on(rest):
    socket = Mock()
    socket.recv.side_effect = [json.dumps(message) for message in (
        {"type": "auth_required"}, {"type": "auth_ok"},
        {"id": 1, "type": "result", "success": False,
         "error": {"code": "invalid_format", "message": "required key not provided @ data['media_content_id']"}},
    )]
    with patch("accessible_ha.homeassistant.websocket_client.websocket.create_connection", return_value=socket):
        with pytest.raises(HomeAssistantRequestError, match="media_content_id"):
            rest.call_developer_action("media_player", "play_media", {"media": "x"})


# The actions window

@pytest.fixture
def client():
    client = Mock()
    client.action_descriptions.return_value = {
        "homeassistant": {"restart": {"fields": {}}},
        "media_player": {"play_media": {
            "target": {"entity": [{"domain": ["media_player"]}]},
            "fields": {
                "media": {"required": True, "selector": {"media": None}},
                "enqueue": {"selector": {"select": {"options": ["play", {"value": "add", "label": "Add to queue"}]}}},
                "announce": {"selector": {"boolean": None}},
            },
        }},
        "weather": {"get_forecasts": {"fields": {}, "response": {"optional": False}}},
    }
    client.states.return_value = [Entity("media_player.lounge", "Lounge", "idle")]
    client.target_registries.return_value = ([], [])
    prefix = "component.media_player.services.play_media"
    client.translations.return_value = {
        f"{prefix}.name": "Play specified media", f"{prefix}.description": "Starts playing media.",
        f"{prefix}.fields.announce.name": "Announce", f"{prefix}.fields.announce.description": "Play over the top.",
    }
    return client


@pytest.fixture(scope="module", autouse=True)
def app():
    yield get_wx_app()  # kept, or wx destroys it


@pytest.fixture
def dialog(client):
    parent = wx.Frame(None)
    dialog = ActionRunnerDialog(parent, client)
    yield dialog
    dialog.Destroy()
    parent.Destroy()


def choose(dialog, name):
    dialog.action_list.SetSelection(dialog.action_list.FindString(name))
    dialog.on_action_change(None)


def use_yaml(dialog, on, text=None):
    dialog.yaml_mode.SetValue(on)
    dialog.on_yaml_mode(None)
    if text is not None:
        dialog.yaml.SetValue(text)


def test_media_is_sent_as_an_id_and_a_type(dialog, client):
    choose(dialog, "media_player.play_media")
    dialog.target_list.SetSelection(1)
    media = dialog.field_controls["media"]
    media.control.SetValue("https://example.com/song.mp3")
    media.media_type.SetValue("music")
    dialog.field_controls["enqueue"].control.SetStringSelection("Add to queue")
    dialog.field_controls["announce"].control.SetStringSelection("No")
    dialog.on_run(None)
    client.call_developer_action.assert_called_once_with(
        "media_player", "play_media", {**PLAY_DATA, "enqueue": "add", "announce": False})


def test_the_action_and_its_fields_are_described(dialog):
    choose(dialog, "media_player.play_media")
    assert dialog.about.GetValue().splitlines() == [
        "Play specified media", "Starts playing media.", "Announce: Play over the top."]
    assert dialog.field_controls["media"].control.GetName() == "Media content ID, such as a web address, required"


def test_yaml_is_run(dialog, client):
    use_yaml(dialog, True)
    assert dialog.yaml.GetValue() == ""  # ready to paste into
    assert dialog.yaml_panel.IsShown() and not dialog.form.IsShown()
    dialog.yaml.SetValue(PLAY)
    dialog.on_run(None)
    client.call_developer_action.assert_called_once_with("media_player", "play_media", PLAY_DATA)
    assert dialog.status.GetLabel() == "media_player.play_media ran."


def test_a_yaml_mistake_is_not_sent_and_moves_to_its_line(dialog, client):
    use_yaml(dialog, True, "action: light.turn_on\ndata:\n  a: b: c\n")
    dialog.on_run(None)
    client.call_developer_action.assert_not_called()
    assert "line 3" in dialog.status.GetLabel()
    assert dialog.yaml.PositionToXY(dialog.yaml.GetInsertionPoint())[-1] == 2


def test_what_was_entered_is_kept_in_both_directions(dialog, client):
    use_yaml(dialog, True, PLAY + "  extra: 'on'\n")
    use_yaml(dialog, False)
    assert dialog.form.IsShown() and not dialog.yaml_panel.IsShown()
    assert dialog.target_list.GetSelection() == 1
    assert dialog.field_controls["announce"].value() is True
    assert load(dialog.data.GetValue()) == {"extra": "on"}
    use_yaml(dialog, True)
    dialog.on_run(None)
    client.call_developer_action.assert_called_once_with(
        "media_player", "play_media", {**PLAY_DATA, "extra": "on"})


def test_values_the_fields_cannot_show_go_in_additional_data(dialog):
    use_yaml(dialog, True, """\
action: media_player.play_media
target: {entity_id: [media_player.lounge, media_player.other]}
data: {announce: "{{ x }}", enqueue: null, media: {media_content_id: a, metadata: {}}}
""")
    use_yaml(dialog, False)
    assert dialog.target_list.GetSelection() == 0
    assert load(dialog.data.GetValue()) == {
        "announce": "{{ x }}", "enqueue": None, "media": {"media_content_id": "a", "metadata": {}},
        "entity_id": ["media_player.lounge", "media_player.other"],
    }


@pytest.mark.parametrize("text", ["a: b: c", "action: unknown.thing"])
def test_yaml_that_does_not_fit_the_form_stays_as_yaml(dialog, text):
    use_yaml(dialog, True, text)
    use_yaml(dialog, False)
    assert dialog.yaml_mode.GetValue() and dialog.yaml_panel.IsShown()
    assert dialog.yaml.GetValue() == text
    assert dialog.status.GetLabel()


def test_a_failure_gives_the_reason_and_stopping_does_not_claim_one(dialog, client):
    client.call_developer_action.side_effect = HomeAssistantRequestError("required key not provided")
    dialog.on_run(None)
    assert dialog.status.GetLabel() == "homeassistant.restart failed: required key not provided"
    client.call_developer_action.side_effect = NetworkTaskCancelled("Stopped waiting.")
    dialog.on_run(None)
    assert dialog.status.GetLabel() == "Stopped waiting."


def test_a_response_is_asked_for_and_shown(dialog, client):
    client.call_developer_action.return_value = {"weather.home": {"forecast": []}}
    use_yaml(dialog, True, "action: weather.get_forecasts")
    with patch.object(dialog, "_show_response") as show:
        dialog.on_run(None)
    client.call_developer_action.assert_called_once_with("weather", "get_forecasts", {}, return_response=True)
    show.assert_called_once_with({"weather.home": {"forecast": []}})


def test_the_window_works_without_descriptions_or_registries(client):
    client.translations.side_effect = client.target_registries.side_effect = HomeAssistantRequestError("denied")
    parent = wx.Frame(None)
    dialog = ActionRunnerDialog(parent, client)
    choose(dialog, "media_player.play_media")
    assert dialog.about.GetValue() == "Home Assistant has no description."
    assert dialog.target_list.GetCount() == 2
    dialog.Destroy()
    parent.Destroy()
