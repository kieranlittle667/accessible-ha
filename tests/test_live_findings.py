"""Regressions found by running the client against a real Home Assistant 2026.12."""
import unittest
from unittest.mock import Mock, patch
from urllib.parse import urlparse, parse_qs

from accessible_ha.administration import LiveAdministrationController
from accessible_ha.homeassistant.connection import ConnectionSettings
from accessible_ha.homeassistant.live_controller import LiveEntityController
from accessible_ha.homeassistant.rest_client import HomeAssistantRequestError, HomeAssistantRestClient

SETTINGS = ConnectionSettings.create("https://ha.example")


class LiveFindingTests(unittest.TestCase):
    def test_calendar_query_times_keep_their_plus_sign_as_an_encoded_offset(self) -> None:
        client = HomeAssistantRestClient(SETTINGS, "t")
        with patch.object(client, "_request", return_value=[]) as request:
            client.calendar_events("calendar.home")
        path = request.call_args.args[1]
        self.assertNotIn("+", path)  # a literal + reads as a space and Home Assistant answers 400
        query = parse_qs(urlparse(path).query)
        self.assertRegex(query["start"][0], r"\+00:00$")

    def test_notifications_arrive_as_a_list_in_current_home_assistant(self) -> None:
        client = Mock()
        client.websocket_command.return_value = [
            {"notification_id": "n1", "title": "Hello", "message": "Body", "created_at": "2026-12-06T11:00:00+00:00"}
        ]
        controller = LiveEntityController(client)
        items = LiveAdministrationController(controller)._notification_items()
        self.assertEqual([(i.item_id, i.name) for i in items], [("n1", "Hello")])

    def test_notifications_still_accept_the_older_keyed_form(self) -> None:
        client = Mock()
        client.websocket_command.return_value = {"n2": {"title": "Old", "message": "m"}}
        items = LiveAdministrationController(LiveEntityController(client))._notification_items()
        self.assertEqual(items[0].item_id, "n2")

    def test_no_notifications_is_an_empty_list_not_an_error(self) -> None:
        client = Mock()
        client.websocket_command.return_value = []
        self.assertEqual(LiveAdministrationController(LiveEntityController(client))._notification_items(), [])

    def test_missing_log_file_has_a_plain_explanation(self) -> None:
        client = HomeAssistantRestClient(SETTINGS, "t")
        with patch.object(client, "_request", side_effect=HomeAssistantRequestError("Home Assistant returned HTTP error 404.")):
            with self.assertRaisesRegex(HomeAssistantRequestError, "does not provide a log file"):
                client.error_log()


if __name__ == "__main__":
    unittest.main()


class ValidationNamesTests(unittest.TestCase):
    """Home Assistant 2026.12 rejects the old singular validate_config names."""

    def _admin(self, handler):
        client = Mock()
        client.websocket_command.side_effect = handler
        live = Mock()
        live.client = client
        return LiveAdministrationController(live), client

    def test_plural_names_are_sent_first(self) -> None:
        admin, client = self._admin(lambda m: {"triggers": {"valid": True}, "actions": {"valid": True}})
        admin._validate("Automations", {"triggers": [{"trigger": "event"}], "actions": []})
        sent = client.websocket_command.call_args.args[0]
        self.assertEqual(set(sent) - {"id", "type"}, {"triggers", "actions"})

    def test_older_home_assistant_falls_back_to_singular_names(self) -> None:
        def handler(message):
            if "triggers" in message:
                raise HomeAssistantRequestError("not a valid option, did you mean 'trigger'? at 'triggers'.")
            return {"trigger": {"valid": True}}
        admin, client = self._admin(handler)
        admin._validate("Automations", {"triggers": [{"platform": "event"}]})
        self.assertEqual(client.websocket_command.call_count, 2)
        self.assertIn("trigger", client.websocket_command.call_args.args[0])

    def test_other_errors_are_not_retried(self) -> None:
        admin, client = self._admin(Mock(side_effect=HomeAssistantRequestError("boom")))
        with self.assertRaisesRegex(HomeAssistantRequestError, "boom"):
            admin._validate("Scripts", {"sequence": []})
        self.assertEqual(client.websocket_command.call_count, 1)
