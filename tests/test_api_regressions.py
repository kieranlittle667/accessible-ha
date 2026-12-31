"""Regression coverage for real HA payloads and transport failures."""

import json
from http.client import IncompleteRead
from unittest.mock import Mock, patch

import pytest
import websocket

from accessible_ha.administration import AdministrationItem, LiveAdministrationController
from accessible_ha.homeassistant.connection import ConnectionSettings, ConnectionValidationError
from accessible_ha.homeassistant.live_controller import LiveEntityController
from accessible_ha.homeassistant.rest_client import HomeAssistantRequestError, HomeAssistantRestClient
from accessible_ha.homeassistant.websocket_client import HomeAssistantWebSocketClient
from accessible_ha.models import Entity, EntityCollection


@pytest.fixture
def client():
    return HomeAssistantRestClient(ConnectionSettings.create("https://ha.example"), "test-token")


@pytest.mark.parametrize("payload", [[{}], [{"entity_id": "light.hall", "state": "on", "attributes": None}],
                                     [{"entity_id": "light.hall", "state": None}]])
def test_invalid_states_do_not_escape_as_key_or_attribute_errors(client, payload):
    with patch.object(client, "_request", return_value=payload):
        with pytest.raises(HomeAssistantRequestError, match="invalid entity list"):
            client.states()


@pytest.mark.parametrize("error", [TimeoutError("timed out"), ConnectionResetError("reset"), IncompleteRead(b"{")])
def test_transport_failures_are_reported_to_the_ui(client, error):
    with patch("accessible_ha.homeassistant.rest_client.urlopen", side_effect=error):
        with pytest.raises(HomeAssistantRequestError, match="connection failed"):
            client.states()


def test_null_friendly_name_falls_back_to_entity_id(client):
    with patch.object(client, "_request", return_value=[{
        "entity_id": "light.hall", "state": "on", "attributes": {"friendly_name": None},
    }]):
        assert client.states()[0].spoken_label() == "light.hall, on"


def test_authenticated_redirects_never_forward_token():
    from urllib.request import Request
    from accessible_ha.homeassistant.rest_client import _NoAuthenticatedRedirects

    request = Request("https://ha.example/api/states", headers={"Authorization": "Bearer secret"})
    with pytest.raises(HomeAssistantRequestError, match="not forwarded"):
        _NoAuthenticatedRedirects().redirect_request(request, None, 302, "Found", {}, "http://other.example")


def test_null_logbook_fields_are_not_announced_as_none(client):
    with patch.object(client, "_request", return_value=[{
        "name": None, "entity_id": None, "state": None, "domain": None, "message": "Started",
    }]):
        entry = client.logbook()[0]
    assert entry.name == "Activity"
    assert entry.message == "Started"
    assert entry.entity_id == entry.domain == ""


def test_area_registry_explicit_assignment_overrides_device_area(client):
    replies = [
        [{"area_id": "hall", "name": "Hall"}, {"area_id": "office", "name": "Office"}],
        [{"id": "device", "area_id": "hall"}],
        [{"entity_id": "light.one", "device_id": "device", "area_id": "office"},
         {"entity_id": "light.two", "device_id": "device", "area_id": None},
         {"entity_id": "sensor.three", "device_id": None, "area_id": None}],
    ]
    with patch.object(HomeAssistantWebSocketClient, "commands", return_value=replies) as commands:
        assert client.entity_areas() == {"light.one": "Office", "light.two": "Hall"}
    assert [row["id"] for row in commands.call_args.args[0]] == [1, 2, 3]


def test_area_cache_survives_registry_failure_and_recovers():
    client = Mock()
    client.states.side_effect = lambda: [Entity("light.hall", "Hall light", "on")]
    client.entity_areas.side_effect = [{"light.hall": "Hall"}, HomeAssistantRequestError("denied"),
                                     {"light.hall": "Office"}]
    controller = LiveEntityController(client)
    with patch("accessible_ha.homeassistant.live_controller.time.monotonic", return_value=0):
        assert controller.refresh().all()[0].area == "Hall"
        controller.refresh()
        assert client.entity_areas.call_count == 1
    with patch("accessible_ha.homeassistant.live_controller.time.monotonic", return_value=61):
        assert controller.refresh().all()[0].area == "Hall"
        assert controller.area_error == "denied"
    with patch("accessible_ha.homeassistant.live_controller.time.monotonic", return_value=122):
        assert controller.refresh().all()[0].area == "Office"
        assert controller.area_error is None


@pytest.mark.parametrize("domain,action,service,value,data", [
    ("number", "Set value", "set_value", 4.5, {"value": 4.5}),
    ("input_number", "Set value", "set_value", 4.5, {"value": 4.5}),
    ("input_select", "Choose option", "select_option", "Home", {"option": "Home"}),
    ("select", "Choose option", "select_option", "Home", {"option": "Home"}),
    ("input_button", "Press", "press", None, None),
    ("cover", "Open", "open_cover", None, None),
    ("cover", "Close", "close_cover", None, None),
    ("cover", "Stop cover", "stop_cover", None, None),
])
def test_actions_call_the_correct_entity_domain(domain, action, service, value, data):
    client = Mock()
    entity = Entity(f"{domain}.test", "Test", "unknown")
    LiveEntityController(client).perform_action(entity, action, value)
    client.call_service.assert_called_once_with(domain, service, entity.entity_id, data)


@pytest.mark.parametrize("domain", ["automation", "update", "light", "climate"])
def test_unavailable_is_not_announced_as_disabled_or_up_to_date(domain):
    entity = Entity(f"{domain}.test", "Test", "unavailable", attributes={"brightness": 120})
    assert entity.state_summary() == "unavailable"
    assert entity.available_actions() == ["Add to favourites", "View details"]
    assert entity.adjustable_controls() == []


def test_cover_and_update_features_are_respected():
    cover = Entity("cover.test", "Test", "open", attributes={"supported_features": 2, "current_position": 50})
    assert cover.available_actions() == ["Close", "Add to favourites", "View details"]
    update = Entity("update.test", "Test", "on", attributes={"supported_features": 0})
    assert "Install update" not in update.available_actions()


def test_off_dimmable_light_has_brightness_control_without_current_brightness():
    light = Entity("light.test", "Test", "off", attributes={"brightness": None, "supported_color_modes": ["brightness"]})
    assert "Set brightness" in light.available_actions()
    light.attributes["supported_color_modes"] = ["onoff"]
    assert "Set brightness" not in light.available_actions()


def test_uppercase_https_stays_encrypted():
    connection = ConnectionSettings.create("HTTPS://HA.Example:8123/")
    assert connection.base_url == "HTTPS://HA.Example:8123"
    assert connection.websocket_url == "wss://HA.Example:8123/api/websocket"


@pytest.mark.parametrize("url", ["https://ha. example", "https://ha.\nexample", "https://ha.example\t:8123"])
def test_whitespace_in_url_is_rejected(url):
    with pytest.raises(ConnectionValidationError):
        ConnectionSettings.create(url)


def websocket_socket(*responses):
    socket = Mock()
    socket.recv.side_effect = [json.dumps({"type": "auth_required"}), json.dumps({"type": "auth_ok"}),
                               *(json.dumps(row) if not isinstance(row, str) else row for row in responses)]
    return socket


def test_websocket_ignores_events_and_matches_result_type(client):
    socket = websocket_socket({"id": 1, "type": "event"},
                              {"id": 1, "type": "result", "success": True, "result": []})
    with patch("accessible_ha.homeassistant.websocket_client.websocket.create_connection", return_value=socket):
        assert client.websocket_command({"id": 1, "type": "get_states"}) == []
    socket.close.assert_called_once()


@pytest.mark.parametrize("response,match", [("", "closed"), ("[]", "invalid WebSocket"),
    ({"id": 1, "type": "result", "success": False, "error": None}, "rejected")])
def test_websocket_bad_responses_close_cleanly(client, response, match):
    socket = websocket_socket(response)
    socket.close.side_effect = websocket.WebSocketException("already closed")
    with patch("accessible_ha.homeassistant.websocket_client.websocket.create_connection", return_value=socket):
        with pytest.raises(HomeAssistantRequestError, match=match):
            client.websocket_command({"id": 1, "type": "get_states"})


def test_websocket_deadline_cannot_be_extended_by_unrelated_messages(client):
    socket = websocket_socket({"id": 99, "type": "event"})
    with patch("accessible_ha.homeassistant.websocket_client.websocket.create_connection", return_value=socket), \
         patch("accessible_ha.homeassistant.websocket_client.time.monotonic", side_effect=[0, 0, 0, 1, 31]):
        with pytest.raises(HomeAssistantRequestError, match="timed out"):
            client.websocket_command({"id": 1, "type": "get_states"})


def test_websocket_batch_authenticates_once(client):
    socket = websocket_socket({"id": 1, "type": "result", "success": True, "result": [1]},
                              {"id": 2, "type": "result", "success": True, "result": [2]})
    with patch("accessible_ha.homeassistant.websocket_client.websocket.create_connection", return_value=socket):
        assert HomeAssistantWebSocketClient(client.connection, "test").commands([
            {"id": 1, "type": "get_states"}, {"id": 2, "type": "get_services"},
        ]) == [[1], [2]]
    assert socket.send.call_count == 3


def test_response_services_request_response_data(client):
    with patch.object(client, "websocket_command", return_value={"context": {}, "response": {"a": 1}}) as command:
        assert client.call_developer_action(
            "weather", "get_forecasts", {"type": "daily"}, return_response=True) == {"a": 1}
    assert command.call_args.args[0] == {
        "id": 1, "type": "call_service", "domain": "weather", "service": "get_forecasts",
        "service_data": {"type": "daily"}, "return_response": True,
    }


def test_admin_information_logs_and_stale_entities_are_read_only():
    live = Mock()
    live.cached_entities.return_value = EntityCollection([])
    admin = LiveAdministrationController(live)
    for section in ("Logs", "System information", "Automations", "Scripts"):
        assert not admin.can_edit(AdministrationItem("missing", section, "Test", "", {}))


def test_default_dashboard_is_added_only_when_missing():
    live = Mock()
    admin = LiveAdministrationController(live)
    live.client.websocket_command.return_value = []
    assert admin.items("Dashboards")[0].name == "Overview"
    live.client.websocket_command.return_value = [{"url_path": "lovelace", "title": "Home", "mode": "yaml"}]
    items = admin.items("Dashboards")
    assert len(items) == 1
    assert not admin.can_edit(items[0])
    with pytest.raises(ValueError, match="read-only"):
        admin.save_configuration(items[0], {})


def test_invalid_automation_parts_never_reach_save():
    live = Mock()
    live.cached_entities.return_value = EntityCollection([
        Entity("automation.test", "Test", "on", attributes={"id": "original"}),
    ])
    live.client.websocket_command.return_value = {"triggers": {"valid": False, "error": "bad trigger"}}
    admin = LiveAdministrationController(live)
    item = admin.items("Automations")[0]
    with pytest.raises(ValueError, match="bad trigger"):
        admin.save_configuration(item, {"triggers": [{"trigger": "bad"}]})
    live.client.save_ui_configuration.assert_not_called()


def test_valid_modern_automation_configuration_is_saved_unchanged():
    live = Mock()
    live.cached_entities.return_value = EntityCollection([
        Entity("automation.test", "Test", "on", attributes={"id": "original"}),
    ])
    live.client.websocket_command.return_value = {"actions": {"valid": True, "error": None}}
    admin = LiveAdministrationController(live)
    configuration = {"actions": [{"action": "light.turn_on", "target": {"entity_id": "light.hall"}}]}
    admin.save_configuration(admin.items("Automations")[0], configuration)
    live.client.websocket_command.assert_called_once_with({"id": 1, "type": "validate_config", "actions": configuration["actions"]})
    live.client.save_ui_configuration.assert_called_once_with("automation", "original", configuration)
