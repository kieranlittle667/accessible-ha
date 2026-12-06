import unittest
from unittest.mock import Mock, patch

import wx

from accessible_ha.gui.assist import AssistDialog
from accessible_ha.homeassistant.connection import ConnectionSettings
from accessible_ha.homeassistant.rest_client import HomeAssistantRequestError, HomeAssistantRestClient
from accessible_ha.homeassistant.websocket_commands import process_conversation
from tests.wx_test_app import get_wx_app

REPLY = {"response": {"speech": {"plain": {"speech": "Turned on the light."}}}, "conversation_id": "c1"}


class AssistClientTests(unittest.TestCase):
    def test_command_shape(self) -> None:
        self.assertEqual(process_conversation(1, "hi"), {"id": 1, "type": "conversation/process", "text": "hi"})
        self.assertEqual(process_conversation(1, "hi", "c")["conversation_id"], "c")

    def test_reply_text_and_conversation_id(self) -> None:
        client = HomeAssistantRestClient(ConnectionSettings.create("https://ha.example"), "t")
        with patch.object(client, "websocket_command", return_value=REPLY) as command:
            self.assertEqual(client.assist("turn on the light", "c0"), ("Turned on the light.", "c1"))
        self.assertEqual(command.call_args.args[0]["conversation_id"], "c0")

    def test_malformed_replies_raise(self) -> None:
        client = HomeAssistantRestClient(ConnectionSettings.create("https://ha.example"), "t")
        for bad in (None, {}, {"response": {}}, {"response": {"speech": "x"}}, {"response": {"speech": {"plain": {}}}}):
            with self.subTest(bad=bad), patch.object(client, "websocket_command", return_value=bad):
                with self.assertRaises(HomeAssistantRequestError):
                    client.assist("x")


class AssistDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = get_wx_app()

    def test_exchange_is_added_announced_and_continues_the_conversation(self) -> None:
        parent = wx.Frame(None)
        client = Mock()
        client.assist.return_value = ("Done.", "c9")
        spoken = []
        dialog = AssistDialog(parent, client, spoken.append)
        dialog.entry.SetValue("lights on")
        dialog.on_send(None)
        self.assertEqual(list(dialog.transcript.GetStrings()), ["You: lights on", "Assist: Done."])
        self.assertEqual(spoken, ["Done."])
        self.assertEqual(dialog.entry.GetValue(), "")
        dialog.entry.SetValue("and the fan")
        dialog.on_send(None)
        client.assist.assert_called_with("and the fan", "c9")
        dialog.Destroy()
        parent.Destroy()

    def test_empty_input_and_errors_are_reported(self) -> None:
        parent = wx.Frame(None)
        client = Mock()
        dialog = AssistDialog(parent, client)
        dialog.on_send(None)
        self.assertIn("Type something", dialog.status.GetLabel())
        client.assist.assert_not_called()
        client.assist.side_effect = HomeAssistantRequestError("Assist is not set up.")
        dialog.entry.SetValue("hello")
        dialog.on_send(None)
        self.assertEqual(dialog.status.GetLabel(), "Assist is not set up.")
        self.assertEqual(dialog.transcript.GetCount(), 0)
        dialog.Destroy()
        parent.Destroy()


if __name__ == "__main__":
    unittest.main()
