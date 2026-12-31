import unittest
from unittest.mock import Mock, patch

import wx

from accessible_ha.gui.developer import (
    ActionRunnerDialog,
    EventRunnerDialog,
    RepresentedStateEditorDialog,
    StatesDialog,
)
from accessible_ha.homeassistant.rest_client import HomeAssistantRequestError
from tests.wx_test_app import get_wx_app
from accessible_ha.models import Entity


class DeveloperToolsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = get_wx_app()

    def test_action_runner_presents_actions_targets_and_fields(self) -> None:
        parent = wx.Frame(None)
        client = Mock()
        client.action_descriptions.return_value = {
            "media_player": {
                "play_media": {
                    "target": {"entity": [{"domain": "media_player"}]},
                    "fields": {"media_content_type": {"name": "Media type"}},
                }
            }
        }
        client.states.return_value = [Entity("media_player.lounge", "Lounge speaker", "idle")]
        dialog = ActionRunnerDialog(parent, client)
        self.assertEqual(dialog.action_list.GetString(0), "media_player.play_media")
        self.assertIn("Lounge speaker", dialog.target_list.GetString(1))
        dialog.target_list.SetSelection(1)
        dialog.field_controls["media_content_type"].control.SetValue("music")
        with patch.object(dialog, "EndModal") as end_modal:
            dialog.on_run(None)
        client.call_developer_action.assert_called_once_with(
            "media_player",
            "play_media",
            {"entity_id": "media_player.lounge", "media_content_type": "music"},
        )
        end_modal.assert_not_called()
        self.assertEqual(dialog.status.GetLabel(), "media_player.play_media ran.")
        dialog.Destroy()
        parent.Destroy()

    def test_states_dialog_lists_raw_live_entities(self) -> None:
        parent = wx.Frame(None)
        client = Mock()
        client.states.return_value = [Entity("sensor.temp", "Temperature", "20")]
        dialog = StatesDialog(parent, client)
        self.assertEqual(dialog.list.GetString(0), "Temperature, 20")
        self.assertIn("Entity ID: sensor.temp", dialog.details.GetValue())
        dialog.Destroy()
        parent.Destroy()

    def test_states_dialog_filters_by_name_or_entity_id(self) -> None:
        parent = wx.Frame(None)
        client = Mock()
        client.states.return_value = [
            Entity("sensor.outdoor_temp", "Outside temperature", "20"),
            Entity("sensor.battery", "Phone battery", "70"),
        ]
        dialog = StatesDialog(parent, client)
        dialog.filter.SetValue("outdoor")
        dialog.apply_filter()
        self.assertEqual(dialog.list.GetCount(), 1)
        self.assertIn("Outside temperature", dialog.list.GetString(0))
        dialog.Destroy()
        parent.Destroy()

    def test_represented_state_editor_posts_state_and_attributes(self) -> None:
        parent = wx.Frame(None)
        client = Mock()
        entity = Entity("sensor.temp", "Temperature", "20", attributes={"unit": "C"})
        dialog = RepresentedStateEditorDialog(parent, entity, client)
        dialog.state.SetValue("21")
        dialog.attributes.SetValue('{"unit": "C"}')
        with patch.object(dialog, "EndModal") as end_modal:
            dialog.on_save(None)
        client.set_state.assert_called_once_with("sensor.temp", "21", {"unit": "C"})
        end_modal.assert_called_once_with(wx.ID_OK)
        dialog.Destroy()
        parent.Destroy()

    def test_event_runner_posts_event_json(self) -> None:
        parent = wx.Frame(None)
        client = Mock()
        client.event_types.return_value = []
        dialog = EventRunnerDialog(parent, client)
        dialog.event_type.SetValue("desktop_test")
        dialog.data.SetValue('{"value": 1}')
        with patch.object(dialog, "EndModal") as end_modal:
            dialog.on_fire(None)
        client.fire_event.assert_called_once_with("desktop_test", {"value": 1})
        end_modal.assert_called_once_with(wx.ID_OK)
        dialog.Destroy()
        parent.Destroy()

    def test_event_runner_focuses_the_type_field_when_no_events_are_listed(self) -> None:
        parent = wx.Frame(None)
        client = Mock()
        client.event_types.return_value = []
        # Test windows don't get real focus on every platform, so check the request.
        focused = []
        with patch.object(wx.Window, "SetFocus", lambda window: focused.append(window)):
            dialog = EventRunnerDialog(parent, client)
        self.assertIs(focused[-1], dialog.event_type)
        dialog.Destroy()
        parent.Destroy()

    def test_event_runner_lists_events_and_fills_the_chosen_type(self) -> None:
        parent = wx.Frame(None)
        client = Mock()
        client.event_types.return_value = [("call_service", 1), ("state_changed", 12)]
        dialog = EventRunnerDialog(parent, client)
        self.assertEqual(dialog.event_list.GetString(0), "call_service, 1 listener")
        self.assertEqual(dialog.event_list.GetString(1), "state_changed, 12 listeners")
        self.assertEqual(dialog.event_type.GetValue(), "call_service")
        dialog.event_list.SetSelection(1)
        dialog.on_event_change(None)
        self.assertEqual(dialog.event_type.GetValue(), "state_changed")
        client.fire_event.assert_not_called()
        dialog.Destroy()
        parent.Destroy()

    def test_event_runner_still_accepts_a_typed_event_if_the_list_fails(self) -> None:
        parent = wx.Frame(None)
        client = Mock()
        client.event_types.side_effect = HomeAssistantRequestError("No access.")
        dialog = EventRunnerDialog(parent, client)
        self.assertEqual(dialog.event_list.GetCount(), 0)
        self.assertEqual(dialog.status.GetLabel(), "No access.")
        dialog.event_type.SetValue("desktop_test")
        with patch.object(dialog, "EndModal"):
            dialog.on_fire(None)
        client.fire_event.assert_called_once_with("desktop_test", {})
        dialog.Destroy()
        parent.Destroy()

    def test_dialog_messages_are_spoken_through_the_main_window(self) -> None:
        parent = wx.Frame(None)
        parent.announce_after_focus = Mock()
        client = Mock()
        client.event_types.return_value = []
        dialog = EventRunnerDialog(parent, client)
        message = "The data must be names and values, such as brightness: 50."
        dialog.data.SetValue("[1]")
        dialog.event_type.SetValue("desktop_test")
        dialog.on_fire(None)
        self.assertEqual(dialog.status.GetLabel(), message)
        parent.announce_after_focus.assert_called_once_with(message)
        client.fire_event.assert_not_called()
        dialog.Destroy()
        parent.Destroy()


if __name__ == "__main__":
    unittest.main()
