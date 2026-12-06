import unittest
from unittest.mock import Mock, patch

import wx

from accessible_ha.gui.developer import ActionRunnerDialog, _target_allows
from accessible_ha.homeassistant.connection import ConnectionSettings
from accessible_ha.homeassistant.rest_client import HomeAssistantRequestError, HomeAssistantRestClient
from accessible_ha.models import Entity
from tests.wx_test_app import get_wx_app


class TargetRuleTests(unittest.TestCase):
    def test_target_kinds(self) -> None:
        self.assertTrue(_target_allows({"target": {}}, "area"))
        self.assertTrue(_target_allows({"target": {"area": {}, "entity": {}}}, "area"))
        self.assertFalse(_target_allows({"target": {"entity": {}}}, "device"))
        self.assertFalse(_target_allows({}, "area"))


class RegistryTests(unittest.TestCase):
    def test_registries_are_sorted_and_filtered(self) -> None:
        client = HomeAssistantRestClient(ConnectionSettings.create("https://ha.example"), "t")
        areas = [{"area_id": "k", "name": "Kitchen"}, {"area_id": "b", "name": "bedroom"}, {"area_id": 3}]
        devices = [
            {"id": "d1", "name": "Hue bridge", "name_by_user": None},
            {"id": "d2", "name": "Orig", "name_by_user": "Hall speaker"},
            {"id": "d3", "name": "Gone", "disabled_by": "user"},
            {"id": "d4"},
        ]
        with patch("accessible_ha.homeassistant.websocket_client.HomeAssistantWebSocketClient.commands",
                   return_value=[areas, devices]):
            found = client.target_registries()
        self.assertEqual(found[0], [("b", "bedroom"), ("k", "Kitchen")])
        self.assertEqual(found[1], [("d2", "Hall speaker"), ("d1", "Hue bridge")])


class DialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = get_wx_app()

    def _dialog(self, registry_error=False):
        parent = wx.Frame(None)
        client = Mock()
        client.action_descriptions.return_value = {
            "light": {"turn_on": {"target": {}, "fields": {}}},
            "notify": {"send": {"fields": {}}},
        }
        client.states.return_value = [Entity("light.hall", "Hall", "on")]
        if registry_error:
            client.target_registries.side_effect = HomeAssistantRequestError("denied")
        else:
            client.target_registries.return_value = ([("hall", "Hallway")], [("d1", "Hue bridge")])
        dialog = ActionRunnerDialog(parent, client)
        self.addCleanup(lambda: (dialog.Destroy(), parent.Destroy()))
        return dialog, client

    def _select(self, dialog, name):
        index = dialog.action_list.FindString(name)
        dialog.action_list.SetSelection(index)
        dialog.on_action_change(None)

    def test_area_and_device_targets_are_offered_and_sent(self) -> None:
        dialog, client = self._dialog()
        self._select(dialog, "light.turn_on")
        labels = list(dialog.target_list.GetStrings())
        self.assertIn("Area: Hallway", labels)
        self.assertIn("Device: Hue bridge", labels)
        dialog.target_list.SetSelection(labels.index("Area: Hallway"))
        with patch.object(dialog, "EndModal"):
            dialog.on_run(None)
        client.call_developer_action.assert_called_once_with("light", "turn_on", {"area_id": "hall"})

    def test_entity_target_still_works_and_no_target_actions_have_no_extras(self) -> None:
        dialog, client = self._dialog()
        self._select(dialog, "light.turn_on")
        dialog.target_list.SetSelection(1)
        with patch.object(dialog, "EndModal"):
            dialog.on_run(None)
        self.assertEqual(client.call_developer_action.call_args.args[2], {"entity_id": "light.hall"})
        self._select(dialog, "notify.send")
        self.assertEqual(list(dialog.target_list.GetStrings()), ["No target"])

    def test_restricted_registries_leave_entity_targets_working(self) -> None:
        dialog, _client = self._dialog(registry_error=True)
        self._select(dialog, "light.turn_on")
        self.assertEqual(dialog.target_list.GetCount(), 2)


if __name__ == "__main__":
    unittest.main()
