import json
import unittest
from unittest.mock import Mock, patch

from accessible_ha.homeassistant.connection import ConnectionSettings
from accessible_ha.homeassistant.rest_client import HomeAssistantRequestError
from accessible_ha.homeassistant.websocket_client import HomeAssistantWebSocketClient, _BoundedWebSocket


class WebSocketClientTests(unittest.TestCase):
    def test_command_authenticates_and_returns_matching_result(self) -> None:
        socket = Mock()
        socket.recv.side_effect = [
            json.dumps({"type": "auth_required"}),
            json.dumps({"type": "auth_ok"}),
            json.dumps({"id": 1, "type": "result", "success": True, "result": {"views": []}}),
        ]
        client = HomeAssistantWebSocketClient(
            ConnectionSettings.create("https://ha.example"), "vaulted-token"
        )
        with patch(
            "accessible_ha.homeassistant.websocket_client.websocket.create_connection",
            return_value=socket,
        ) as connect:
            result = client.command({"id": 1, "type": "lovelace/config"})
        connect.assert_called_once_with("wss://ha.example/api/websocket", timeout=30, redirect_limit=0, class_=_BoundedWebSocket)
        self.assertEqual(
            json.loads(socket.send.call_args_list[0].args[0]),
            {"type": "auth", "access_token": "vaulted-token"},
        )
        self.assertEqual(
            json.loads(socket.send.call_args_list[1].args[0]),
            {"id": 1, "type": "lovelace/config"},
        )
        self.assertEqual(result, {"views": []})
        socket.close.assert_called_once_with()

    def test_command_reports_failed_dashboard_operation(self) -> None:
        socket = Mock()
        socket.recv.side_effect = [
            json.dumps({"type": "auth_required"}),
            json.dumps({"type": "auth_ok"}),
            json.dumps(
                {
                    "id": 1,
                    "type": "result",
                    "success": False,
                    "error": {"message": "Not supported"},
                }
            ),
        ]
        client = HomeAssistantWebSocketClient(
            ConnectionSettings.create("https://ha.example"), "token"
        )
        with (
            patch(
                "accessible_ha.homeassistant.websocket_client.websocket.create_connection",
                return_value=socket,
            ),
            self.assertRaisesRegex(HomeAssistantRequestError, "Not supported"),
        ):
            client.command({"id": 1, "type": "lovelace/config"})


if __name__ == "__main__":
    unittest.main()
