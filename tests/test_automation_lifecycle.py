import unittest
from unittest.mock import Mock, patch

from accessible_ha.administration import LiveAdministrationController
from accessible_ha.homeassistant.connection import ConnectionSettings
from accessible_ha.homeassistant.rest_client import HomeAssistantRequestError, HomeAssistantRestClient
from accessible_ha.models import Entity, EntityCollection


def _controller(entities, valid=True):
    live = Mock()
    live.cached_entities.return_value = EntityCollection(entities)

    def command(message):
        if message["type"] == "validate_config":
            return {k: {"valid": valid, "error": "bad"} for k in ("triggers", "conditions", "actions") if k in message}
        if message["type"] == "config/entity_registry/get":
            return {"unique_id": "leave_home"}
        return None

    live.client.websocket_command.side_effect = command
    return LiveAdministrationController(live), live


AUTOMATION = Entity("automation.hall", "Hall", "on", attributes={"id": "abc"})
SCRIPT = Entity("script.leave_home", "Leave home", "off")


class LifecycleTests(unittest.TestCase):
    def test_run_and_toggle_use_the_right_services(self) -> None:
        controller, live = _controller([AUTOMATION, SCRIPT])
        auto, script = controller.items("Automations")[0], controller.items("Scripts")[0]
        self.assertIn("triggered", controller.run(auto))
        live.client.call_service.assert_called_with("automation", "trigger", "automation.hall")
        self.assertIn("started", controller.run(script))
        live.client.call_service.assert_called_with("script", "turn_on", "script.leave_home")
        self.assertIn("disabled", controller.toggle(auto))
        live.client.call_service.assert_called_with("automation", "turn_off", "automation.hall")
        self.assertFalse(controller.can_toggle(script))

    def test_delete_uses_the_configuration_id(self) -> None:
        controller, live = _controller([AUTOMATION, SCRIPT])
        controller.delete(controller.items("Automations")[0])
        live.client.delete_ui_configuration.assert_called_with("automation", "abc")
        controller.delete(controller.items("Scripts")[0])
        live.client.delete_ui_configuration.assert_called_with("script", "leave_home")

    def test_yaml_automation_cannot_be_deleted(self) -> None:
        controller, live = _controller([Entity("automation.yaml", "Yaml", "on")])
        with self.assertRaises(ValueError):
            controller.delete(controller.items("Automations")[0])
        live.client.delete_ui_configuration.assert_not_called()

    def test_create_automation_fills_defaults_and_validates_first(self) -> None:
        controller, live = _controller([])
        with patch("accessible_ha.administration.time.time", return_value=1700000000.5):
            controller.create("Automations", "Porch light", {"triggers": [{"trigger": "sun"}]})
        kind, config_id, body = live.client.save_ui_configuration.call_args.args
        self.assertEqual((kind, config_id), ("automation", "1700000000500"))
        self.assertEqual(body["alias"], "Porch light")
        self.assertEqual(body["actions"], [])
        self.assertEqual(body["mode"], "single")

    def test_create_script_slugs_name_and_refuses_to_overwrite(self) -> None:
        controller, live = _controller([SCRIPT])
        live.client.ui_configuration.side_effect = HomeAssistantRequestError(
            "Home Assistant returned HTTP error 404: Resource not found.")
        controller.create("Scripts", "Good Night!", {"sequence": []})
        self.assertEqual(live.client.save_ui_configuration.call_args.args[:2], ("script", "good_night"))
        with self.assertRaises(ValueError):
            controller.create("Scripts", "Leave home", {})
        with self.assertRaises(ValueError):
            controller.create("Scripts", "!!!", {})

    def test_invalid_new_configuration_is_not_saved(self) -> None:
        controller, live = _controller([], valid=False)
        with self.assertRaises(ValueError):
            controller.create("Automations", "X", {"triggers": [1]})
        live.client.save_ui_configuration.assert_not_called()


class DeleteRequestTests(unittest.TestCase):
    def test_delete_is_a_rest_delete(self) -> None:
        client = HomeAssistantRestClient(ConnectionSettings.create("https://ha.example"), "t")
        with patch.object(client, "_request", return_value={"result": "ok"}) as request:
            client.delete_ui_configuration("automation", "a/b")
        request.assert_called_once_with("DELETE", "/api/config/automation/config/a%2Fb")


if __name__ == "__main__":
    unittest.main()
