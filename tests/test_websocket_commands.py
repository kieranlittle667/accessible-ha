import unittest

from accessible_ha.homeassistant.websocket_commands import (
    get_lovelace_configuration,
    get_services,
    get_system_log,
    list_lovelace_dashboards,
    save_lovelace_configuration,
    validate_automation_parts,
)


class WebSocketCommandTests(unittest.TestCase):
    def test_action_descriptions_use_documented_command(self) -> None:
        self.assertEqual(get_services(2), {"id": 2, "type": "get_services"})

    def test_system_log_uses_home_assistant_log_command(self) -> None:
        self.assertEqual(get_system_log(3), {"id": 3, "type": "system_log/list"})

    def test_lovelace_dashboard_configuration_commands_include_url_path(self) -> None:
        self.assertEqual(
            list_lovelace_dashboards(2),
            {"id": 2, "type": "lovelace/dashboards/list"},
        )
        self.assertEqual(
            get_lovelace_configuration(3, "tablet-view"),
            {"id": 3, "type": "lovelace/config", "url_path": "tablet-view"},
        )
        self.assertEqual(
            save_lovelace_configuration(4, None, {"views": []}),
            {"id": 4, "type": "lovelace/config/save", "config": {"views": []}},
        )

    def test_validation_includes_automation_parts(self) -> None:
        command = validate_automation_parts(2, action=[{"service": "light.turn_on"}])
        self.assertEqual(command["type"], "validate_config")
        self.assertIn("action", command)
        self.assertNotIn("trigger", command)


if __name__ == "__main__":
    unittest.main()
