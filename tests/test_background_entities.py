import unittest
from unittest.mock import Mock, patch

import wx

from accessible_ha.gui.main_frame import MainFrame
from accessible_ha.homeassistant.connection import ConnectionSettings
from accessible_ha.homeassistant.live_controller import LiveEntityController
from accessible_ha.homeassistant.rest_client import HomeAssistantRestClient
from accessible_ha.models import Entity
from tests.test_main_frame import DummyClient, MemoryConfig
from tests.wx_test_app import get_wx_app


class RegistryFlagTests(unittest.TestCase):
    def test_hidden_and_category_are_read_from_the_entity_registry(self) -> None:
        client = HomeAssistantRestClient(ConnectionSettings.create("https://ha.example"), "t")
        rows = [
            {"entity_id": "sensor.a", "hidden_by": "user", "entity_category": None},
            {"entity_id": "sensor.b", "hidden_by": None, "entity_category": "diagnostic"},
            {"entity_id": "sensor.c", "hidden_by": None, "entity_category": None},
        ]
        with patch("accessible_ha.homeassistant.websocket_client.HomeAssistantWebSocketClient.commands",
                   return_value=[[], [], rows]):
            client.entity_areas()
        self.assertEqual(client.hidden_entity_ids, {"sensor.a"})
        self.assertEqual(client.entity_categories, {"sensor.b": "diagnostic"})

    def test_controller_marks_entities(self) -> None:
        client = Mock()
        client.states.return_value = [Entity("sensor.a", "A", "1"), Entity("sensor.b", "B", "2"), Entity("sensor.c", "C", "3")]
        client.entity_areas.return_value = {}
        client.hidden_entity_ids = {"sensor.a"}
        client.entity_categories = {"sensor.b": "config"}
        by_id = {e.entity_id: e for e in LiveEntityController(client).refresh().all()}
        self.assertTrue(by_id["sensor.a"].is_background)
        self.assertTrue(by_id["sensor.b"].is_background)
        self.assertFalse(by_id["sensor.c"].is_background)

    def test_plain_mock_client_does_not_hide_anything(self) -> None:
        client = Mock()
        client.states.return_value = [Entity("sensor.a", "A", "1")]
        client.entity_areas.return_value = {}
        self.assertFalse(LiveEntityController(client).refresh().all()[0].is_background)


class BackgroundViewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = get_wx_app()

    def test_views_hide_background_entities_until_toggled_and_favourites_keep_them(self) -> None:
        visible = Entity("sensor.temp", "Temp", "20")
        hidden = Entity("sensor.rssi", "Signal", "-60")
        client = DummyClient([visible, hidden])
        client.entity_categories = {"sensor.rssi": "diagnostic"}
        controller = LiveEntityController(client)
        controller.refresh()
        config = MemoryConfig()
        frame = MainFrame(controller, config)
        self.addCleanup(lambda: (frame.Destroy(), wx.Yield()))
        frame.go_to_view(frame.view_order.index("All entities"))
        self.assertEqual([i.entity_id for i in frame.items], ["sensor.temp"])
        frame.on_toggle_background_entities(None)
        self.assertEqual(len(frame.items), 2)
        self.assertEqual(config.Read("show_hidden_and_diagnostic_entities", ""), "1")
        frame.on_toggle_background_entities(None)
        frame.set_favourite(hidden, True)
        frame.go_to_view(frame.view_order.index("Favourites"))
        self.assertEqual([i.entity_id for i in frame.items], ["sensor.rssi"])

    def test_updates_view_lists_categorised_update_entities(self) -> None:
        # Home Assistant gives update entities the config category if they can
        # be installed and diagnostic otherwise.
        attributes = {"installed_version": "1.0", "latest_version": "1.1", "supported_features": 1}
        core = Entity("update.home_assistant_core", "Core", "on", attributes=attributes)
        firmware = Entity("update.plug_firmware", "Plug firmware", "off")
        hidden = Entity("update.old_addon", "Old add-on", "off")
        client = DummyClient([core, firmware, hidden])
        client.entity_categories = {"update.home_assistant_core": "config", "update.plug_firmware": "diagnostic"}
        client.hidden_entity_ids = {"update.old_addon"}
        controller = LiveEntityController(client)
        controller.refresh()
        frame = MainFrame(controller, MemoryConfig())
        self.addCleanup(lambda: (frame.Destroy(), wx.Yield()))
        frame.go_to_view(frame.view_order.index("Updates"))
        self.assertEqual(
            sorted(i.entity_id for i in frame.items),
            ["update.home_assistant_core", "update.plug_firmware"],
        )
        self.assertEqual(frame.item_list.GetCount(), 2)
        core_item = next(i for i in frame.items if i.entity_id == "update.home_assistant_core")
        self.assertEqual(core_item.primary_action(), "Install update")
        frame.go_to_view(frame.view_order.index("All entities"))
        self.assertEqual(frame.items, [])


if __name__ == "__main__":
    unittest.main()
