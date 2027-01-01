from unittest.mock import Mock, patch

import pytest
import wx

from accessible_ha.administration import LiveAdministrationController
from accessible_ha.gui.administration import LiveAdministrationDialog
from accessible_ha.gui.main_frame import BATTERY_LEVEL_KEY, STARTUP_SUMMARY_KEY, MainFrame
from accessible_ha.gui.settings import SettingsDialog
from accessible_ha.gui.summary import StartupSummaryDialog
from accessible_ha.homeassistant.connection import ConnectionSettings
from accessible_ha.homeassistant.live_controller import LiveEntityController
from accessible_ha.homeassistant.rest_client import HomeAssistantRequestError, HomeAssistantRestClient
from accessible_ha.maintenance import (
    integration_problems, load_repairs, low_batteries, startup_summary, unavailable_entities,
)
from accessible_ha.models import Entity
from tests.test_main_frame import DummyClient, MemoryConfig
from tests.wx_test_app import get_wx_app, run_events, wait_until

ISSUES = [
    {"domain": "homeassistant", "issue_domain": "hue", "issue_id": "yaml", "translation_key": "deprecated_yaml",
     "translation_placeholders": {"integration_title": "Philips Hue"}, "severity": "warning"},
    {"domain": "mqtt", "issue_id": "gone", "severity": "error", "is_fixable": True},
    {"domain": "zha", "issue_id": "old", "severity": "critical", "ignored": True},
]
TEXTS = {
    "issues": {
        "component.homeassistant.issues.deprecated_yaml.title": "The {integration_title} YAML is being removed",
        "component.homeassistant.issues.deprecated_yaml.description":
            "Remove **{integration_title}** from `configuration.yaml`. See [the guide](https://example.test/guide). {other}",
        "component.mqtt.issues.gone.title": "The broker has gone",
        "component.mqtt.issues.gone.fix_flow.step.confirm.description": "Press Submit to remove it.",
    },
    "exceptions": {"component.hue.exceptions.no_bridge.message": "Can't reach the bridge at {host}"},
    "title": {"component.hue.title": "Philips Hue", "component.mqtt.title": "MQTT"},
}


def config_entry(entry_id, domain, title, state, **values):
    return {"entry_id": entry_id, "domain": domain, "title": title, "state": state,
            "source": "user", "disabled_by": None, "reason": None, **values}


class Client(DummyClient):
    connection = ConnectionSettings.create("https://ha.example")
    entity_platforms = {"light.hall": "hue", "light.shed": "hue", "sensor.power": "mqtt"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.issues = [dict(issue) for issue in ISSUES]
        self.restart_needed = False
        self.after_reload = {"state": "loaded", "reason": None}
        self.reloaded = []
        self.config_entries = [
            config_entry("retry", "hue", "Upstairs", "setup_retry", reason="No bridge",
                         error_reason_translation_key="no_bridge",
                         error_reason_translation_domain="hue",
                         error_reason_translation_placeholders={"host": "192.0.2.4"}),
            config_entry("failed", "mqtt", "MQTT", "setup_error", reason="Wrong password"),
            config_entry("moved", "hue", "Old bridge", "migration_error"),
            config_entry("fine", "hue", "Downstairs", "loaded"),
            config_entry("off", "hue", "Garage", "not_loaded", disabled_by="user"),
            config_entry("found", "hue", "Next door", "not_loaded", source="ignore"),
        ]

    def websocket_command(self, command):
        if command["type"] == "config_entries/get":
            return self.config_entries
        if command["type"] == "repairs/ignore_issue":
            issue = next(issue for issue in self.issues
                         if (issue["domain"], issue["issue_id"]) == (command["domain"], command["issue_id"]))
            issue["ignored"] = command["ignore"]
            return None
        assert command["type"] == "repairs/list_issues"
        return {"issues": self.issues}

    def reload_integration(self, entry_id):
        self.reloaded.append(entry_id)
        next(entry for entry in self.config_entries if entry["entry_id"] == entry_id).update(self.after_reload)
        return self.restart_needed

    def translations(self, category, integrations):
        return {key: text for key, text in TEXTS[category].items() if key.split(".")[1] in integrations}


ENTITIES = [
    Entity("light.hall", "Hall lamp", "unavailable", area="Hallway"),
    Entity("light.shed", "Shed lamp", "unavailable", attributes={"restored": True}, hidden=True),
    Entity("sensor.power", "Power", "20"),
    Entity("sensor.odd", "Odd one", "unavailable"),
    Entity("update.core", "Core", "on", attributes={"installed_version": "2026.12.1", "latest_version": "2026.12.3"}),
    Entity("update.app", "App", "off"),
    Entity("update.mine", "Hidden by me", "on", hidden=True),
]


@pytest.fixture
def controller():
    controller = LiveEntityController(Client())
    for entity in ENTITIES:
        controller.entities.upsert(entity)
    return controller


@pytest.fixture(scope="module")
def app():
    return get_wx_app()


@pytest.fixture
def frame(app, controller):
    frame = MainFrame(controller, MemoryConfig())
    yield frame
    frame.Destroy()
    wx.Yield()


def test_repairs_use_home_assistants_own_words():
    repairs = load_repairs(Client())
    assert [(repair.title, repair.summary) for repair in repairs] == [
        ("The broker has gone", "error"),
        ("The Philips Hue YAML is being removed", "warning"),
        ("zha: old", "critical, ignored"),
    ]
    assert "Integration: MQTT" in repairs[0].details
    assert "Press Submit to remove it." in repairs[0].details
    assert "Integration: Philips Hue" in repairs[1].details
    assert ("Remove Philips Hue from configuration.yaml. See the guide (https://example.test/guide). {other}"
            in repairs[1].details)


def test_repairs_are_still_listed_without_translations():
    client = Client()
    client.translations = Mock(side_effect=HomeAssistantRequestError("Unknown command."))
    assert [repair.title for repair in load_repairs(client)] == ["mqtt: gone", "homeassistant: deprecated yaml", "zha: old"]


def test_unavailable_entities_are_grouped_by_integration():
    hue, unknown = unavailable_entities(Client(), ENTITIES)
    assert (hue.name, hue.summary) == ("Philips Hue", "1 unavailable, 1 not supplied")
    details = hue.details()
    assert details.index("Hall lamp, light.hall, Hallway") < details.index("Not supplied") < details.index("Shed lamp")
    assert "Shed lamp, light.shed, hidden" in details
    assert (unknown.name, unknown.summary) == ("Unknown integration", "1 unavailable")


def test_maintenance_is_a_category_that_offers_no_changes(app, controller):
    parent = wx.Frame(None)
    dialog = LiveAdministrationDialog(parent, LiveAdministrationController(controller), Mock(), "Maintenance", "hue")
    assert dialog.selected_section() == "Maintenance"
    assert dialog.selected_item().name == "Philips Hue"
    assert "Hall lamp" in dialog.details.GetValue()
    for button in (dialog.edit_button, dialog.run_button, dialog.delete_button, dialog.new_button):
        assert not button.IsEnabled()
    controller.entities.upsert(Entity("light.hall", "Hall lamp", "on"))
    for entity_id in ("light.shed", "sensor.odd"):
        controller.entities.remove(entity_id)
    dialog.refresh_items()
    assert dialog.details.GetValue() == "No unavailable entities."
    dialog.Destroy()
    parent.Destroy()


def test_the_registry_says_which_integration_an_entity_belongs_to():
    client = HomeAssistantRestClient(ConnectionSettings.create("https://ha.example"), "t")
    rows = [{"entity_id": "light.hall", "platform": "hue"}, {"entity_id": "light.odd"}]
    with patch("accessible_ha.homeassistant.websocket_client.HomeAssistantWebSocketClient.commands",
               return_value=[[], [], rows]):
        client.entity_areas()
    assert client.entity_platforms == {"light.hall": "hue"}


def test_translations_ask_for_the_integrations_named():
    client = HomeAssistantRestClient(ConnectionSettings.create("https://ha.example"), "t")
    with patch.object(client, "websocket_command", return_value={"resources": {"a": "b", "c": None}}) as command:
        assert client.translations("issues", ["hue"]) == {"a": "b"}
    assert command.call_args.args[0] == {
        "id": 1, "type": "frontend/get_translations", "language": "en", "category": "issues", "integration": ["hue"]}


def test_the_summary_includes_only_what_was_asked_for(controller):
    rows, problem = startup_summary(controller, {"repairs", "updates"})
    assert problem == ""
    assert [(row.label, row.section) for row in rows] == [
        ("The broker has gone, repair, error", "Repairs"),
        ("The Philips Hue YAML is being removed, repair, warning", "Repairs"),
        ("Core, update available, installed 2026.12.1, latest 2026.12.3", "Updates"),
    ]
    rows, _problem = startup_summary(controller, {"unavailable"})
    assert [row.label for row in rows] == [
        "Philips Hue, 1 unavailable, 1 not supplied", "Unknown integration, 1 unavailable"]


def test_updates_are_still_shown_if_repairs_cannot_be_read(controller):
    with patch.object(controller.client, "websocket_command", side_effect=HomeAssistantRequestError("Not allowed.")):
        rows, problem = startup_summary(controller, {"repairs", "updates"})
    assert [row.item_id for row in rows] == ["update.core"]
    assert problem == "Could not check for repairs. Not allowed."


def test_the_summary_is_looked_for_once_and_not_at_all_when_turned_off(frame):
    with patch.object(frame, "_show_startup_summary") as show:
        frame._begin_startup_summary()
        frame._begin_startup_summary()
        wait_until(lambda: show.called)
        run_events()
        show.assert_called_once()
        assert len(show.call_args.args[1]) == 3
        show.reset_mock()
        frame.startup_summary_done = False
        frame.config.Write(STARTUP_SUMMARY_KEY, "")
        frame._begin_startup_summary()
        run_events()
        show.assert_not_called()


@pytest.mark.parametrize("active, dialog_open", [(False, False), (True, True)])
def test_the_summary_waits_until_it_will_not_interrupt(frame, controller, active, dialog_open):
    rows, _problem = startup_summary(controller, {"updates"})
    with patch.object(frame, "IsActive", return_value=active), \
            patch.object(frame, "_dialog_is_open", return_value=dialog_open), \
            patch.object(StartupSummaryDialog, "ShowModal") as shown:
        frame._show_startup_summary(controller, rows)
        shown.assert_not_called()
    assert frame.pending_startup_summary is not None


def test_nothing_is_shown_when_nothing_needs_attention(frame, controller):
    with patch.object(StartupSummaryDialog, "ShowModal") as shown:
        frame._show_startup_summary(controller, [])
    shown.assert_not_called()
    assert frame.pending_startup_summary is None


def _open_row(frame, controller, wanted):
    rows, _problem = startup_summary(controller, wanted)
    with patch.object(frame, "IsActive", return_value=True), \
            patch.object(StartupSummaryDialog, "ShowModal", return_value=wx.ID_OPEN), \
            patch.object(frame, "_request_auto_refresh"), \
            patch.object(frame, "on_administration") as administration:
        frame._show_startup_summary(controller, rows)
    return administration


def test_opening_a_repair_goes_to_it_in_administration(frame, controller):
    _open_row(frame, controller, {"repairs"}).assert_called_once_with(None, "Repairs", "mqtt/gone")


def test_opening_an_update_selects_it_in_the_updates_view(frame, controller):
    _open_row(frame, controller, {"updates"}).assert_not_called()
    assert frame.current_view() == "Updates"
    assert frame.selected_item().entity_id == "update.core"


def test_opening_an_update_says_if_the_updates_view_is_hidden(frame, controller):
    frame.hidden_domains = {"update"}
    frame.rebuild_view_list()
    with patch.object(frame, "announce_after_focus") as announce:
        _open_row(frame, controller, {"updates"})
    assert "Updates view is hidden" in announce.call_args.args[0]


def test_settings_offer_what_the_summary_includes(app):
    parent = wx.Frame(None)
    dialog = SettingsDialog(parent, ["light"], set(), startup_summary={"repairs"})
    assert dialog.startup_summary() == {"repairs"}
    dialog.summary_boxes["repairs"].SetValue(False)
    dialog.summary_boxes["unavailable"].SetValue(True)
    assert dialog.startup_summary() == {"unavailable"}
    dialog.Destroy()
    parent.Destroy()


def test_ignoring_a_repair_and_bringing_it_back(app, controller):
    parent, announce = wx.Frame(None), Mock()
    dialog = LiveAdministrationDialog(parent, LiveAdministrationController(controller), announce, "Repairs", "mqtt/gone")
    assert dialog.ignore_button.GetLabelText() == "Ignore"
    dialog.on_ignore(None)
    assert controller.client.issues[1]["ignored"] is True
    assert announce.call_args.args[0] == "Repair ignored. The broker has gone."
    assert dialog.selected_item().item_id == "mqtt/gone"
    assert dialog.selected_item().summary == "error, ignored"
    assert dialog.ignore_button.GetLabelText() == "Stop ignoring"
    assert "mqtt/gone" not in [row.item_id for row in startup_summary(controller, {"repairs"})[0]]
    dialog.on_ignore(None)
    assert controller.client.issues[1]["ignored"] is False
    assert announce.call_args.args[0] == "Repair no longer ignored. The broker has gone."
    dialog.Destroy()
    parent.Destroy()


def test_ignoring_sends_the_command_home_assistant_expects():
    client = Client()
    admin = LiveAdministrationController(LiveEntityController(client))
    item = next(item for item in admin.items("Repairs") if item.item_id == "homeassistant/yaml")
    with patch.object(client, "websocket_command") as command:
        admin.toggle_ignored(item)
    command.assert_called_once_with({
        "id": 1, "type": "repairs/ignore_issue", "domain": "homeassistant", "issue_id": "yaml", "ignore": True})


def test_integrations_that_are_not_working_say_why():
    problems = integration_problems(Client())
    assert [(problem.name, problem.summary, problem.can_reload) for problem in problems] == [
        ("MQTT", "failed to set up", True),
        ("Old bridge", "Philips Hue, migration error", False),
        ("Upstairs", "Philips Hue, failed setup, will retry", True),
    ]
    assert "Reason: Wrong password" in problems[0].details()
    assert "Reason: not given, check the logs" in problems[1].details()
    assert "Restart Home Assistant" in problems[1].details()
    assert "Reason: Can't reach the bridge at 192.0.2.4" in problems[2].details()


def test_an_integration_whose_code_is_missing_is_listed():
    client = Client()
    client.config_entries = [config_entry("gone", "custom_thing", "Thing", "not_loaded")]
    assert [problem.summary for problem in integration_problems(client)] == ["custom thing, not loaded"]


def test_an_invalid_integrations_list_is_reported():
    client = Client()
    client.config_entries = {"unexpected": True}
    with pytest.raises(HomeAssistantRequestError):
        integration_problems(client)


def test_reloading_an_integration_says_how_it_went(app, controller):
    client, announce, parent = controller.client, Mock(), wx.Frame(None)
    dialog = LiveAdministrationDialog(
        parent, LiveAdministrationController(controller), announce, "Integrations with problems", "failed")
    assert dialog.reload_button.IsEnabled() and not dialog.ignore_button.IsEnabled()
    client.after_reload = {"state": "setup_error", "reason": "Still the wrong password"}
    dialog.on_reload(None)
    assert announce.call_args.args[0] == "MQTT still isn't working. Still the wrong password"
    assert dialog.selected_item().item_id == "failed"
    client.after_reload = {"state": "loaded", "reason": None}
    dialog.on_reload(None)
    assert announce.call_args.args[0] == "Integration reloaded. MQTT."
    assert "failed" not in [item.item_id for item in dialog.items]
    assert client.reloaded == ["failed", "failed"]
    # Only a restart can bring this one back.
    assert dialog.selected_item().item_id == "moved" and not dialog.reload_button.IsEnabled()
    dialog.Destroy()
    parent.Destroy()


def test_reloading_says_if_a_restart_is_needed(controller):
    controller.client.restart_needed = True
    admin = LiveAdministrationController(controller)
    assert admin.reload(admin.items("Integrations with problems")[0]) == (
        "Restart Home Assistant to finish reloading MQTT.")


def test_reload_waits_longer_than_other_requests():
    client = HomeAssistantRestClient(ConnectionSettings.create("https://ha.example"), "t")
    with patch("accessible_ha.homeassistant.rest_client.urlopen") as urlopen:
        urlopen.return_value.__enter__.return_value.read1.side_effect = [b'{"require_restart": true}', b""]
        assert client.reload_integration("abc/1") is True
    request = urlopen.call_args.args[0]
    assert request.get_method() == "POST"
    assert request.full_url == "https://ha.example/api/config/config_entries/entry/abc%2F1/reload"
    assert urlopen.call_args.kwargs["timeout"] == 120


BATTERIES = [
    Entity("sensor.door", "Door battery", "20", area="Hallway", attributes={"device_class": "battery"}, category="diagnostic"),
    Entity("sensor.remote", "Remote battery", "7.5", attributes={"device_class": "battery"}),
    Entity("sensor.flat", "Flat battery", "0", attributes={"device_class": "battery"}),
    Entity("sensor.phone", "Phone battery", "21", attributes={"device_class": "battery"}),
    Entity("sensor.lost", "Lost battery", "unavailable", attributes={"device_class": "battery"}),
    Entity("sensor.mine", "Hidden battery", "1", attributes={"device_class": "battery"}, hidden=True),
    Entity("sensor.humidity", "Humidity", "5", attributes={"device_class": "humidity"}),
    Entity("binary_sensor.smoke", "Smoke alarm battery", "on", attributes={"device_class": "battery"}),
    Entity("binary_sensor.leak", "Leak battery", "off", attributes={"device_class": "battery"}),
]


def test_low_batteries_are_listed_lowest_first():
    assert [(battery.entity.name, battery.summary) for battery in low_batteries(BATTERIES)] == [
        ("Flat battery", "0%"), ("Remote battery", "7.5%"), ("Door battery", "20%, Hallway"),
        ("Smoke alarm battery", "low"),
    ]
    assert len(low_batteries(BATTERIES, 25)) == 5
    assert len(low_batteries(BATTERIES, 5)) == 2


def test_the_battery_level_comes_from_settings(frame, controller):
    for battery in BATTERIES:
        controller.entities.upsert(battery)
    controller.client.entity_platforms = {"sensor.phone": "mqtt"}
    frame.config.Write(BATTERY_LEVEL_KEY, "25")
    items = {}

    def look(dialog):
        items.update({item.item_id: item for item in dialog.items})
        return wx.ID_CLOSE

    with patch.object(LiveAdministrationDialog, "ShowModal", look):
        frame.on_administration(None, "Low batteries")
    assert list(items) == ["sensor.flat", "sensor.remote", "sensor.door", "sensor.phone", "binary_sensor.smoke"]
    assert items["sensor.phone"].details == "Phone battery\nBattery: 21%\nIntegration: MQTT\nEntity: sensor.phone"


@pytest.mark.parametrize("stored, level", [("", 20), ("35", 35), ("nonsense", 20)])
def test_a_stored_battery_level_is_read_safely(frame, stored, level):
    frame.config.Write(BATTERY_LEVEL_KEY, stored)
    assert frame._battery_level() == level


def test_settings_offer_the_battery_level(app):
    parent = wx.Frame(None)
    dialog = SettingsDialog(parent, ["light"], set(), battery_level=35)
    assert dialog.battery_level() == 35
    dialog.battery_choice.SetStringSelection("10%")
    assert dialog.battery_level() == 10
    dialog.Destroy()
    assert SettingsDialog(parent, ["light"], set(), battery_level=33).battery_level() == 20
    parent.Destroy()
