import io
import json
import unittest
from urllib.error import HTTPError
from unittest.mock import patch

from accessible_ha.homeassistant.connection import ConnectionSettings
from accessible_ha.homeassistant.rest_client import (
    HomeAssistantRequestError,
    HomeAssistantRestClient,
)


class _Response:
    def __init__(self, payload: object) -> None:
        self.read1 = io.BytesIO(json.dumps(payload).encode("utf-8")).read1

    def __enter__(self):
        return self

    def __exit__(self, *_args) -> None:
        return None


class RestClientTests(unittest.TestCase):
    def _http_error(self, code: int, body: bytes) -> HTTPError:
        return HTTPError("https://ha.example/api", code, "Bad", {}, io.BytesIO(body))

    def test_http_error_includes_home_assistant_reason(self) -> None:
        client = HomeAssistantRestClient(ConnectionSettings.create("https://ha.example"), "secret-token")
        reason = "Invalid config for [automation]:\n  expected a list. Got secret-token."
        body = json.dumps({"message": reason}).encode()
        with patch("accessible_ha.homeassistant.rest_client.urlopen", side_effect=self._http_error(400, body)):
            with self.assertRaises(HomeAssistantRequestError) as caught:
                client.save_ui_configuration("automation", "1", {})
        text = str(caught.exception)
        self.assertIn("HTTP error 400: Invalid config for [automation]: expected a list. Got [redacted].", text)
        self.assertNotIn("secret-token", text)

    def test_http_error_without_a_readable_reason_keeps_the_short_message(self) -> None:
        client = HomeAssistantRestClient(ConnectionSettings.create("https://ha.example"), "token")
        for body in (b"<html>nope</html>", b"[1, 2]", b'{"message": 5}', bytes([0xFF, 0xFE])):
            with self.subTest(body=body):
                with patch("accessible_ha.homeassistant.rest_client.urlopen", side_effect=self._http_error(500, body)):
                    with self.assertRaises(HomeAssistantRequestError) as caught:
                        client.states()
                self.assertEqual(str(caught.exception), "Home Assistant returned HTTP error 500.")

    def test_invalid_logbook_payload_has_a_user_facing_error(self) -> None:
        client = HomeAssistantRestClient(
            ConnectionSettings.create("https://ha.example"), "token"
        )
        with patch.object(client, "_request", return_value={"message": "not a list"}):
            with self.assertRaisesRegex(
                HomeAssistantRequestError, "invalid Logbook response"
            ):
                client.logbook()

    def test_invalid_entity_payload_has_a_user_facing_error(self) -> None:
        client = HomeAssistantRestClient(
            ConnectionSettings.create("https://ha.example"), "token"
        )
        with patch.object(client, "_request", return_value=["not an entity"]):
            with self.assertRaisesRegex(
                HomeAssistantRequestError, "invalid entity list"
            ):
                client.states()

    def test_logbook_maps_activity_entries(self) -> None:
        client = HomeAssistantRestClient(
            ConnectionSettings.create("https://ha.example"), "token"
        )
        payload = [
            {
                "when": "2026-05-26T09:00:00+00:00",
                "name": "Front door",
                "state": "unlocked",
                "entity_id": "lock.front_door",
                "domain": "lock",
            }
        ]
        with patch(
            "accessible_ha.homeassistant.rest_client.urlopen",
            return_value=_Response(payload),
        ):
            entries = client.logbook()
        self.assertEqual(entries[0].name, "Front door")
        self.assertEqual(entries[0].message, "unlocked")
        self.assertEqual(entries[0].entity_id, "lock.front_door")
        self.assertEqual(entries[0].raw["state"], "unlocked")

    def test_developer_action_calls_arbitrary_service_with_json_data(self) -> None:
        client = HomeAssistantRestClient(ConnectionSettings.create("https://ha.example"), "token")
        with patch.object(client, "websocket_command", return_value={"context": {}}) as command:
            client.call_developer_action("light", "turn_on", {"entity_id": "light.hall"})
        self.assertEqual(command.call_args.args[0], {
            "id": 1, "type": "call_service", "domain": "light", "service": "turn_on",
            "service_data": {"entity_id": "light.hall"},
        })

    def test_dynamic_route_segments_cannot_change_the_api_path(self) -> None:
        client = HomeAssistantRestClient(
            ConnectionSettings.create("https://ha.example"), "token"
        )
        with patch.object(client, "_request", return_value={}) as request:
            client.call_service("light/admin", "turn/on", "light.hall")
            client.fire_event("test/event", {})
            client.ui_configuration("automation/admin", "entry/id")
        self.assertEqual(
            request.call_args_list[0].args[1],
            "/api/services/light%2Fadmin/turn%2Fon",
        )
        self.assertEqual(request.call_args_list[1].args[1], "/api/events/test%2Fevent")
        self.assertEqual(
            request.call_args_list[2].args[1],
            "/api/config/automation%2Fadmin/config/entry%2Fid",
        )

    def test_states_and_events_developer_operations_use_documented_routes(self) -> None:
        client = HomeAssistantRestClient(ConnectionSettings.create("https://ha.example"), "token")
        with patch.object(client, "_request", return_value={}) as request:
            client.set_state("sensor.test", "42", {"friendly_name": "Test"})
            client.fire_event("accessible_test", {"source": "desktop"})
        self.assertEqual(
            request.call_args_list[0].args,
            ("POST", "/api/states/sensor.test", {"state": "42", "attributes": {"friendly_name": "Test"}}),
        )
        self.assertEqual(
            request.call_args_list[1].args,
            ("POST", "/api/events/accessible_test", {"source": "desktop"}),
        )

    def test_event_types_are_sorted_and_leave_out_the_catch_all(self) -> None:
        client = HomeAssistantRestClient(ConnectionSettings.create("https://ha.example"), "token")
        rows = [{"event": "state_changed", "listener_count": 3}, {"event": "*", "listener_count": 1},
                {"event": "call_service", "listener_count": 1}, "junk"]
        with patch.object(client, "_request", return_value=rows) as request:
            self.assertEqual(client.event_types(), [("call_service", 1), ("state_changed", 3)])
        request.assert_called_once_with("GET", "/api/events")

    def test_ui_configuration_route_can_load_and_save_automation_json(self) -> None:
        client = HomeAssistantRestClient(ConnectionSettings.create("https://ha.example"), "token")
        with patch.object(client, "_request", return_value={}) as request:
            client.ui_configuration("automation", "entry-id")
            client.save_ui_configuration("automation", "entry-id", {"alias": "Entry"})
        self.assertEqual(
            request.call_args_list[0].args,
            ("GET", "/api/config/automation/config/entry-id"),
        )
        self.assertEqual(
            request.call_args_list[1].args,
            ("POST", "/api/config/automation/config/entry-id", {"alias": "Entry"}),
        )

    def test_system_information_uses_config_route(self) -> None:
        client = HomeAssistantRestClient(ConnectionSettings.create("https://ha.example"), "token")
        with patch.object(client, "_request", return_value={"version": "2026.5"}) as request:
            self.assertEqual(client.system_information(), {"version": "2026.5"})
        request.assert_called_once_with("GET", "/api/config")

    def test_action_descriptions_load_through_websocket(self) -> None:
        client = HomeAssistantRestClient(ConnectionSettings.create("https://ha.example"), "token")
        with patch.object(client, "websocket_command", return_value={"light": {}}) as command:
            self.assertEqual(client.action_descriptions(), {"light": {}})
        command.assert_called_once_with({"id": 1, "type": "get_services"})

    def test_system_log_loads_through_websocket(self) -> None:
        client = HomeAssistantRestClient(ConnectionSettings.create("https://ha.example"), "token")
        entries = [{"level": "ERROR", "message": ["Failed"]}]
        with patch.object(client, "websocket_command", return_value=entries) as command:
            self.assertEqual(client.system_log(), entries)
        command.assert_called_once_with({"id": 1, "type": "system_log/list"})


if __name__ == "__main__":
    unittest.main()
