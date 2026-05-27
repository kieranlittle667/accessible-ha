"""Authenticated one-command Home Assistant WebSocket boundary."""

from __future__ import annotations

import json
from typing import Any

import websocket

from accessible_ha.homeassistant.connection import ConnectionSettings
from accessible_ha.homeassistant.rest_client import HomeAssistantRequestError


class HomeAssistantWebSocketClient:
    def __init__(self, connection: ConnectionSettings, access_token: str) -> None:
        self.connection = connection
        self._access_token = access_token

    def command(self, command: dict[str, Any]) -> object:
        socket = None
        try:
            socket = websocket.create_connection(self.connection.websocket_url, timeout=30)
            initial = self._receive(socket)
            if initial.get("type") != "auth_required":
                raise HomeAssistantRequestError(
                    "Home Assistant did not start WebSocket authentication."
                )
            socket.send(json.dumps({"type": "auth", "access_token": self._access_token}))
            authentication = self._receive(socket)
            if authentication.get("type") != "auth_ok":
                raise HomeAssistantRequestError(
                    "Home Assistant rejected the token for dashboard access."
                )
            socket.send(json.dumps(command))
            response = self._receive(socket)
            while response.get("id") != command.get("id"):
                response = self._receive(socket)
            if not response.get("success", False):
                error = response.get("error", {})
                message = error.get("message", "Home Assistant rejected the dashboard operation.")
                raise HomeAssistantRequestError(str(message))
            return response.get("result")
        except HomeAssistantRequestError:
            raise
        except (OSError, ValueError, websocket.WebSocketException) as error:
            raise HomeAssistantRequestError(
                f"Could not communicate with Home Assistant dashboards: {error}."
            ) from error
        finally:
            if socket is not None:
                socket.close()

    @staticmethod
    def _receive(socket) -> dict[str, Any]:
        message = json.loads(socket.recv())
        if not isinstance(message, dict):
            raise HomeAssistantRequestError(
                "Home Assistant returned an invalid WebSocket message."
            )
        return message
