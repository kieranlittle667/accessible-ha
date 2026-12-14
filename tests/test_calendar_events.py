import unittest
from unittest.mock import Mock, patch

import wx

from accessible_ha.gui.lines_dialog import LinesDialog
from accessible_ha.gui.main_frame import MainFrame
from accessible_ha.homeassistant.connection import ConnectionSettings
from accessible_ha.homeassistant.live_controller import LiveEntityController
from accessible_ha.homeassistant.rest_client import HomeAssistantRequestError, HomeAssistantRestClient
from accessible_ha.models import Entity, calendar_event_lines
from tests.test_main_frame import DummyClient, MemoryConfig
from tests.wx_test_app import get_wx_app


class CalendarTests(unittest.TestCase):
    def test_calendar_offers_events(self) -> None:
        entity = Entity("calendar.family", "Family", "on")
        self.assertEqual(entity.available_actions()[0], "View upcoming events")
        self.assertEqual(entity.primary_action(), "View upcoming events")

    def test_request_has_start_and_end_and_validates(self) -> None:
        client = HomeAssistantRestClient(ConnectionSettings.create("https://ha.example"), "t")
        with patch.object(client, "_request", return_value=[{"summary": "x"}]) as request:
            self.assertEqual(client.calendar_events("calendar.family"), [{"summary": "x"}])
        path = request.call_args.args[1]
        self.assertTrue(path.startswith("/api/calendars/calendar.family?start="))
        self.assertIn("&end=", path)
        with patch.object(client, "_request", return_value={}):
            with self.assertRaises(HomeAssistantRequestError):
                client.calendar_events("calendar.family")

    def test_orders_events_by_instant_across_time_zones(self) -> None:
        lines = calendar_event_lines([
            {"summary": "Second", "start": {"dateTime": "2026-12-14T09:30:00Z"}},
            {"summary": "First", "start": {"dateTime": "2026-12-14T10:00:00+01:00"}},
        ])
        self.assertEqual([line.rsplit(": ", 1)[1] for line in lines], ["First", "Second"])

    def test_lines_sorted_with_all_day_times_and_location(self) -> None:
        lines = calendar_event_lines([
            {"summary": "Dentist", "start": {"dateTime": "2026-12-14T09:00:00"}, "end": {"dateTime": "2026-12-14T10:00:00"}, "location": "Main St"},
            {"summary": "Bin day", "start": {"date": "2026-12-12"}, "end": {"date": "2026-12-13"}},
            {"start": {"dateTime": "2026-12-20T12:00:00"}},
            {"summary": "no start"},
        ])
        self.assertEqual(lines, [
            "Sat 12 Dec, all day: Bin day",
            "Mon 14 Dec 09:00 to 10:00: Dentist, at Main St",
            "Sun 20 Dec 12:00: Untitled event",
        ])


class CalendarGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = get_wx_app()

    def test_dialog_and_live_action(self) -> None:
        parent = wx.Frame(None)
        self.assertIn("No events", LinesDialog(parent, "t", "Next", [], "No events here.").lines.GetString(0).replace("here", ""))
        parent.Destroy()
        client = DummyClient([Entity("calendar.family", "Family", "on")])
        client.calendar_events = Mock(return_value=[{"summary": "Bin day", "start": {"date": "2026-12-12"}}])
        controller = LiveEntityController(client)
        controller.refresh()
        frame = MainFrame(controller, MemoryConfig())
        self.addCleanup(lambda: (frame.Destroy(), wx.Yield()))
        with patch("accessible_ha.gui.lines_dialog.LinesDialog.ShowModal") as show:
            frame.execute_entity_action(Entity("calendar.family", "Family", "on"), "View upcoming events")
        show.assert_called_once()
        client.calendar_events.assert_called_once_with("calendar.family")


if __name__ == "__main__":
    unittest.main()
