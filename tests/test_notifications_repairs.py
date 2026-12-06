import unittest
from unittest.mock import Mock

from accessible_ha.administration import LIVE_ADMIN_SECTIONS, LiveAdministrationController
from accessible_ha.homeassistant.rest_client import HomeAssistantRequestError
from accessible_ha.homeassistant.websocket_commands import get_persistent_notifications, list_repairs


def _controller(response):
    live = Mock()
    live.client.websocket_command.return_value = response
    return LiveAdministrationController(live), live


class NotificationTests(unittest.TestCase):
    def test_sections_and_commands(self) -> None:
        self.assertIn("Notifications", LIVE_ADMIN_SECTIONS)
        self.assertIn("Repairs", LIVE_ADMIN_SECTIONS)
        self.assertEqual(get_persistent_notifications(2)["type"], "persistent_notification/get")
        self.assertEqual(list_repairs(2)["type"], "repairs/list_issues")

    def test_notifications_are_listed_newest_first_with_message(self) -> None:
        controller, _ = _controller({
            "a": {"notification_id": "a", "title": "Old", "message": "first", "created_at": "2026-12-01T10:00:00+00:00"},
            "b": {"notification_id": "b", "title": "New", "message": "second **bold**", "created_at": "2026-12-05T10:00:00+00:00"},
        })
        items = controller.items("Notifications")
        self.assertEqual([item.name for item in items], ["New", "Old"])
        self.assertIn("second **bold**", items[0].configuration_text())

    def test_dismiss_calls_the_service_with_the_notification_id(self) -> None:
        controller, live = _controller({"a": {"notification_id": "a", "title": "T", "message": "m"}})
        item = controller.items("Notifications")[0]
        self.assertIn("dismissed", controller.dismiss(item))
        live.client.call_developer_action.assert_called_with("persistent_notification", "dismiss", {"notification_id": "a"})

    def test_only_notifications_can_be_dismissed(self) -> None:
        controller, _ = _controller({"issues": [{"domain": "zha", "issue_id": "x", "severity": "warning"}]})
        repair = controller.items("Repairs")[0]
        self.assertFalse(controller.can_dismiss(repair))
        with self.assertRaises(ValueError):
            controller.dismiss(repair)

    def test_repairs_are_described_in_words(self) -> None:
        controller, _ = _controller({"issues": [{
            "domain": "mqtt", "issue_id": "i1", "translation_key": "deprecated_sensor", "severity": "error",
            "is_fixable": True, "breaks_in_ha_version": "2027.1.0", "learn_more_url": "https://example.test/x", "ignored": True,
        }]})
        item = controller.items("Repairs")[0]
        self.assertEqual(item.name, "mqtt: deprecated sensor")
        text = item.configuration_text()
        for expected in ("Severity: error", "Ignored", "Can be fixed", "2027.1.0", "https://example.test/x"):
            self.assertIn(expected, text)

    def test_invalid_responses_raise(self) -> None:
        for section, bad in (("Notifications", "nope"), ("Repairs", {"issues": "x"})):
            controller, _ = _controller(bad)
            with self.subTest(section=section), self.assertRaises(HomeAssistantRequestError):
                controller.items(section)


if __name__ == "__main__":
    unittest.main()
