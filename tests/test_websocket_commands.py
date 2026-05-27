import unittest

from accessible_ha.homeassistant.websocket_commands import (
    call_service,
    get_entity_registry_display,
    get_lovelace_configuration,
    get_panels,
    get_services,
    get_system_log,
    list_lovelace_dashboards,
    save_lovelace_configuration,
    validate_automation_parts,
)


class WebSocketCommandTests(unittest.TestCase):
    def test_dashboard_panels_uses_documented_command(self) -> None:
        self.assertEqual(get_panels(1), {"id": 1, "type": "get_panels"})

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

    def test_service_command_supports_secondary_value_data(self) -> None:
        command = call_service(
            3, "climate", "set_temperature",
            entity_id="climate.hall", service_data={"temperature": 21.5}
        )
        self.assertEqual(command["target"], {"entity_id": "climate.hall"})
        self.assertEqual(command["service_data"], {"temperature": 21.5})

    def test_entity_registry_display_command(self) -> None:
        self.assertEqual(
            get_entity_registry_display(4),
            {"id": 4, "type": "config/entity_registry/list_for_display"},
        )


if __name__ == "__main__":
    unittest.main()
