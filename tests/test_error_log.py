import unittest
from unittest.mock import Mock, patch

from accessible_ha.administration import LiveAdministrationController
from accessible_ha.homeassistant.connection import ConnectionSettings
from accessible_ha.homeassistant.rest_client import HomeAssistantRequestError, HomeAssistantRestClient


class ErrorLogTests(unittest.TestCase):
    def test_error_log_returns_only_the_tail(self) -> None:
        client = HomeAssistantRestClient(ConnectionSettings.create("https://ha.example"), "t")
        with patch.object(client, "_request", return_value="\n".join(str(i) for i in range(10))) as request:
            self.assertEqual(client.error_log(max_lines=3), "7\n8\n9")
        request.assert_called_once_with("GET", "/api/error_log", parse_json=False)

    def _controller(self, **client_attributes) -> LiveAdministrationController:
        live = Mock()
        live.client.system_log.return_value = []
        for name, value in client_attributes.items():
            setattr(live.client, name, value)
        return LiveAdministrationController(live)

    def test_logs_section_offers_summary_and_full_log(self) -> None:
        controller = self._controller()
        controller.controller.client.error_log.return_value = "line one\nline two"
        items = controller.items("Logs")
        self.assertEqual([item.name for item in items], ["Warnings and errors", "Full log"])
        self.assertEqual(items[1].configuration_text(), "line one\nline two")

    def test_full_log_failure_is_reported_not_raised(self) -> None:
        controller = self._controller()
        controller.controller.client.error_log.side_effect = HomeAssistantRequestError("HTTP error 404")
        items = controller.items("Logs")
        self.assertEqual(items[1].summary, "unavailable")
        self.assertIn("404", items[1].configuration_text())


if __name__ == "__main__":
    unittest.main()
