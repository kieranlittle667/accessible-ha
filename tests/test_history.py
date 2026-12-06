import unittest
from unittest.mock import Mock, patch

import wx

from accessible_ha.demo import DemoEntityController
from accessible_ha.gui.dialogs import HistoryDialog
from accessible_ha.gui.main_frame import MainFrame
from accessible_ha.homeassistant.connection import ConnectionSettings
from accessible_ha.homeassistant.live_controller import LiveEntityController
from accessible_ha.homeassistant.rest_client import HomeAssistantRestClient
from accessible_ha.models import Entity, history_lines
from tests.test_main_frame import DummyClient, MemoryConfig
from tests.wx_test_app import get_wx_app


class HistoryTests(unittest.TestCase):
    def test_request_asks_for_one_entity_minimal_history(self) -> None:
        client = HomeAssistantRestClient(ConnectionSettings.create("https://ha.example"), "t")
        with patch.object(client, "_request", return_value=[[{"state": "on", "last_changed": "2026-12-06T09:00:00+00:00"}]]) as request:
            rows = client.history("light.hall", hours=6)
        path = request.call_args.args[1]
        self.assertTrue(path.startswith("/api/history/period/"))
        self.assertIn("filter_entity_id=light.hall", path)
        self.assertIn("minimal_response", path)
        self.assertEqual(rows[0]["state"], "on")

    def test_empty_and_invalid_history(self) -> None:
        client = HomeAssistantRestClient(ConnectionSettings.create("https://ha.example"), "t")
        with patch.object(client, "_request", return_value=[]):
            self.assertEqual(client.history("light.hall"), [])
        with patch.object(client, "_request", return_value={"oops": 1}):
            with self.assertRaises(Exception):
                client.history("light.hall")

    def test_lines_are_newest_first_and_skip_bad_rows(self) -> None:
        lines = history_lines([
            {"state": "off", "last_changed": "2026-12-06T08:00:00+00:00"},
            {"state": "on_hold", "last_changed": "2026-12-06T10:00:00+00:00"},
            {"state": "x", "last_changed": "garbage"},
            {"state": "y"},
        ])
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[0].endswith("on hold"))
        self.assertTrue(lines[1].endswith("off"))


class HistoryGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = get_wx_app()

    def test_dialog_lists_changes_or_says_none(self) -> None:
        parent = wx.Frame(None)
        entity = Entity("light.a", "A", "on")
        self.assertEqual(HistoryDialog(parent, entity, ["one", "two"]).changes.GetCount(), 2)
        self.assertIn("No changes", HistoryDialog(parent, entity, []).changes.GetString(0))
        parent.Destroy()

    def test_context_menu_offers_history_before_details(self) -> None:
        frame = MainFrame(DemoEntityController(), MemoryConfig())
        self.addCleanup(lambda: (frame.Destroy(), wx.Yield()))
        actions = frame.context_actions_for_item(Entity("light.a", "A", "on"))
        self.assertEqual(actions[-2:], ["View history", "View details"])

    def test_live_history_opens_dialog(self) -> None:
        client = DummyClient([Entity("light.a", "A", "on")])
        client.history = Mock(return_value=[{"state": "on", "last_changed": "2026-12-06T09:00:00+00:00"}])
        controller = LiveEntityController(client)
        controller.refresh()
        frame = MainFrame(controller, MemoryConfig())
        self.addCleanup(lambda: (frame.Destroy(), wx.Yield()))
        with patch("accessible_ha.gui.dialogs.HistoryDialog.ShowModal") as show:
            frame.execute_entity_action(Entity("light.a", "A", "on"), "View history")
        show.assert_called_once()
        client.history.assert_called_once_with("light.a")

    def test_demo_mode_explains_history_needs_a_connection(self) -> None:
        frame = MainFrame(DemoEntityController(), MemoryConfig())
        self.addCleanup(lambda: (frame.Destroy(), wx.Yield()))
        frame.execute_entity_action(Entity("light.a", "A", "on"), "View history")
        self.assertIn("needs a connection", frame.status_bar.GetStatusText())


if __name__ == "__main__":
    unittest.main()
