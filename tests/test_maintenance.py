from unittest.mock import Mock, patch

import pytest
import wx

from accessible_ha.administration import LiveAdministrationController
from accessible_ha.gui.administration import LiveAdministrationDialog
from accessible_ha.gui.main_frame import STARTUP_SUMMARY_KEY, MainFrame
from accessible_ha.gui.settings import SettingsDialog
from accessible_ha.gui.summary import StartupSummaryDialog
from accessible_ha.homeassistant.connection import ConnectionSettings
from accessible_ha.homeassistant.live_controller import LiveEntityController
from accessible_ha.homeassistant.rest_client import HomeAssistantRequestError, HomeAssistantRestClient
from accessible_ha.maintenance import load_repairs, startup_summary, unavailable_entities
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
    "title": {"component.hue.title": "Philips Hue", "component.mqtt.title": "MQTT"},
}


class Client(DummyClient):
    entity_platforms = {"light.hall": "hue", "light.shed": "hue", "sensor.power": "mqtt"}

    def websocket_command(self, command):
        assert command["type"] == "repairs/list_issues"
        return {"issues": ISSUES}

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
