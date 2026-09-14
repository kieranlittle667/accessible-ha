import unittest
from unittest.mock import Mock

from accessible_ha.administration import DemoAdministrationController, LiveAdministrationController
from accessible_ha.models import Entity, EntityCollection


class AdministrationTests(unittest.TestCase):
    def test_sections_include_requested_management_areas(self) -> None:
        controller = DemoAdministrationController()
        self.assertEqual(controller.items("Dashboards")[0].name, "Home")
        self.assertEqual(controller.items("Automations")[0].name, "Hall motion lighting")
        self.assertEqual(controller.items("Scripts")[0].name, "Leave home")
        self.assertEqual(controller.items("Integrations")[0].name, "Philips Hue")
        self.assertEqual(controller.items("Add-ons")[0].name, "Studio Code Server")

    def test_create_edit_and_delete_configuration(self) -> None:
        controller = DemoAdministrationController()
        result = controller.create("Dashboards", "Security", {"views": ["Locks"]})
        item = controller.items("Dashboards")[-1]
        self.assertEqual(result, "Dashboard created. Security.")
        self.assertEqual(item.summary, "1 views")
        controller.update(item, "Doors", {"views": ["Front door", "Garage"]})
        self.assertEqual(item.summary, "2 views")
        self.assertEqual(controller.delete(item), "Dashboard deleted. Doors.")

    def test_addon_update_operation_changes_status(self) -> None:
        controller = DemoAdministrationController()
        item = controller.items("Add-ons")[0]
        self.assertIn("updated", controller.perform(item))
        self.assertEqual(item.summary, "up to date")

    def test_live_administration_lists_entity_backed_sections(self) -> None:
        live = DummyLiveController(
            [
                Entity("automation.entry", "Entry lights", "on", attributes={"id": "entry-id"}),
                Entity("script.goodnight", "Goodnight", "off"),
            ]
        )
        controller = LiveAdministrationController(live)
        self.assertEqual(controller.items("Dashboards")[0].name, "Main home")
        self.assertEqual(controller.items("Automations")[0].name, "Entry lights")
        self.assertTrue(controller.can_edit(controller.items("Automations")[0]))
        self.assertTrue(controller.can_edit(controller.items("Scripts")[0]))

    def test_live_administration_loads_and_saves_ui_automation_json(self) -> None:
        live = DummyLiveController(
            [Entity("automation.entry", "Entry lights", "on", attributes={"id": "entry-id"})]
        )
        controller = LiveAdministrationController(live)
        item = controller.items("Automations")[0]
        self.assertEqual(controller.configuration(item), {"alias": "Entry lights"})
        self.assertEqual(
            controller.save_configuration(item, {"alias": "Edited"}),
            "Automation configuration saved. Entry lights.",
        )
        live.client.ui_configuration.assert_called_once_with("automation", "entry-id")
        live.client.save_ui_configuration.assert_called_once_with(
            "automation", "entry-id", {"alias": "Edited"}
        )
        self.assertEqual(live.refresh.call_count, 1)

    def test_live_script_uses_registry_id_for_configuration(self) -> None:
        live = DummyLiveController([Entity("script.goodnight", "Goodnight", "off")])
        controller = LiveAdministrationController(live)
        item = controller.items("Scripts")[0]
        controller.configuration(item)
        live.client.ui_configuration.assert_called_once_with("script", "original_goodnight")

    def test_connected_administration_loads_and_saves_dashboard_json(self) -> None:
        live = DummyLiveController([])
        controller = LiveAdministrationController(live)
        item = controller.items("Dashboards")[0]
        self.assertEqual(controller.configuration(item), {"views": [{"title": "Home"}]})
        self.assertEqual(
            controller.save_configuration(item, {"views": [{"title": "Accessible"}]}),
            "Dashboard configuration saved. Main home.",
        )
        calls = [call.args[0] for call in live.client.websocket_command.call_args_list]
        self.assertEqual(calls[0], {"id": 1, "type": "lovelace/dashboards/list"})
        self.assertEqual(
            calls[1],
            {"id": 1, "type": "lovelace/config", "url_path": "main-home"},
        )
        self.assertEqual(
            calls[2],
            {
                "id": 1,
                "type": "lovelace/config/save",
                "config": {"views": [{"title": "Accessible"}]},
                "url_path": "main-home",
            },
        )

    def test_connected_administration_includes_system_information_and_logs(self) -> None:
        live = DummyLiveController([])
        controller = LiveAdministrationController(live)
        self.assertIn("2026.5", controller.items("System information")[0].configuration_text())
        self.assertIn("Could not update", controller.items("Logs")[0].configuration_text())


if __name__ == "__main__":
    unittest.main()


class DummyLiveController:
    def __init__(self, entities: list[Entity]) -> None:
        self.entities = EntityCollection(entities)
        self.client = Mock()
        self.client.ui_configuration.return_value = {"alias": "Entry lights"}
        self.client.system_information.return_value = {"version": "2026.5"}
        self.client.system_log.return_value = [
            {"level": "ERROR", "name": "sensor", "message": ["Could not update"], "count": 1}
        ]
        self.client.websocket_command.side_effect = self._websocket_command
        self.refresh = Mock(return_value=self.entities)

    def cached_entities(self) -> EntityCollection:
        return self.entities

    @staticmethod
    def _websocket_command(command: dict[str, object]) -> object:
        if command["type"] == "lovelace/dashboards/list":
            return [{"url_path": "main-home", "title": "Main home"}]
        if command["type"] == "lovelace/config":
            return {"views": [{"title": "Home"}]}
        if command["type"] == "config/entity_registry/get":
            return {"unique_id": "original_goodnight"}
        return None
