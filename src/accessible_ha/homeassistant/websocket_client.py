"""Authenticated, bounded Home Assistant WebSocket requests."""

from __future__ import annotations

import json
import time
from contextlib import suppress
from typing import Any

import websocket

from accessible_ha.homeassistant.connection import ConnectionSettings
from accessible_ha.homeassistant.rest_client import HomeAssistantRequestError

MAX_MESSAGE_BYTES = 32 * 1024 * 1024


class WebSocketTokenRejected(HomeAssistantRequestError):
    """Authentication failed, so no command was sent."""


class _BoundedWebSocket(websocket.WebSocket):
    """Bound reads while websocket-client assembles frames and fragments."""

    def recv(self):
        self._message_bytes = 0
        self._message_deadline = time.monotonic() + (self.gettimeout() or 30)
        return super().recv()

    def _recv(self, bufsize):
        remaining = self._message_deadline - time.monotonic()
        if remaining <= 0:
            raise websocket.WebSocketTimeoutException("WebSocket message timed out")
        self.settimeout(remaining)
        data = super()._recv(min(bufsize, MAX_MESSAGE_BYTES - self._message_bytes + 1))
        self._message_bytes += len(data)
        if self._message_bytes > MAX_MESSAGE_BYTES:
            raise websocket.WebSocketException("WebSocket message exceeds its size limit")
        return data


def tls_options(connection: ConnectionSettings) -> dict[str, Any]:
    """Trust the same authorities as REST requests: the system's and any private one."""
    context = connection.ssl_context()
    return {} if context is None else {"sslopt": {"context": context}}


class HomeAssistantWebSocketClient:
    def __init__(self, connection: ConnectionSettings, access_token: str) -> None:
        self.connection = connection
        self._access_token = access_token

    def command(self, command: dict[str, Any], timeout: float = 30) -> object:
        return self.commands([command], timeout)[0]

    def commands(self, commands: list[dict[str, Any]], timeout: float = 30) -> list[object]:
        """Execute ordered commands on one connection; never retry mutations."""
        if not commands:
            return []
        previous_id = 0
        for command in commands:
            message_id = command.get("id")
            if type(message_id) is not int or message_id <= previous_id:
                raise ValueError("WebSocket command IDs must be positive and increasing.")
            if not isinstance(command.get("type"), str) or not command["type"]:
                raise ValueError("WebSocket commands must have a type.")
            previous_id = message_id
        socket = None
        try:
            socket = websocket.create_connection(
                self.connection.websocket_url, timeout=30, redirect_limit=0, class_=_BoundedWebSocket,
                **tls_options(self.connection),
            )
            deadline = time.monotonic() + timeout
            initial = self._receive(socket, deadline)
            if initial.get("type") != "auth_required":
                raise HomeAssistantRequestError(
                    "Home Assistant did not start WebSocket authentication."
                )
            socket.send(json.dumps({"type": "auth", "access_token": self._access_token}))
            authentication = self._receive(socket, deadline)
            if authentication.get("type") != "auth_ok":
                raise WebSocketTokenRejected(
                    "Home Assistant rejected the token for WebSocket access."
                )
            results = []
            for command in commands:
                socket.send(json.dumps(command))
                response = self._receive(socket, deadline)
                while response.get("id") != command["id"] or response.get("type") != "result":
                    response = self._receive(socket, deadline)
                if response.get("success") is not True:
                    error = response.get("error")
                    message = error.get("message") if isinstance(error, dict) else None
                    raise HomeAssistantRequestError(
                        self._redact(message or "Home Assistant rejected the WebSocket operation.")
                    )
                results.append(response.get("result"))
            return results
        except HomeAssistantRequestError:
            raise
        except (OSError, ValueError, websocket.WebSocketException) as error:
            raise HomeAssistantRequestError(
                f"Could not communicate with Home Assistant over WebSocket: {self._redact(error)}."
            ) from error
        finally:
            if socket is not None:
                with suppress(OSError, websocket.WebSocketException):
                    socket.close()

    def _redact(self, message: object) -> str:
        text = str(message)
        return text.replace(self._access_token, "[redacted]") if self._access_token else text

    @staticmethod
    def _receive(socket, deadline: float) -> dict[str, Any]:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise HomeAssistantRequestError("Home Assistant WebSocket request timed out.")
        socket.settimeout(remaining)
        raw = socket.recv()
        if not raw:
            raise HomeAssistantRequestError("Home Assistant closed the WebSocket connection.")
        if len(raw) > MAX_MESSAGE_BYTES:
            raise HomeAssistantRequestError("Home Assistant returned an oversized WebSocket message.")
        message = json.loads(raw)
        if not isinstance(message, dict):
            raise HomeAssistantRequestError(
                "Home Assistant returned an invalid WebSocket message."
            )
        return message
