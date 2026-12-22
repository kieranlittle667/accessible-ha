"""A persistent WebSocket that streams entity state changes as they happen.

Polling /api/states every ten seconds is slow to notice changes and wasteful.
This keeps one authenticated connection open, subscribes to ``state_changed``
and reports each change. It reconnects with backoff, and never sends anything
other than authentication, one subscription and keep-alive pings, so it cannot
change anything in Home Assistant.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from typing import Any

import websocket

from accessible_ha.homeassistant.connection import ConnectionSettings
from accessible_ha.homeassistant.websocket_client import (
    MAX_MESSAGE_BYTES, _BoundedWebSocket, tls_options,
)

EventCallback = Callable[[str, "dict[str, Any] | None"], None]
StatusCallback = Callable[[bool, str], None]


class LiveStateSubscription(threading.Thread):
    def __init__(
        self,
        connection: ConnectionSettings,
        token_provider: Callable[[], str],
        on_event: EventCallback,
        on_status: StatusCallback,
        *,
        connect=websocket.create_connection,
        ping_seconds: float = 30,
        max_backoff: float = 60,
        renew_token: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(daemon=True, name="ha-live-state")
        self.connection = connection
        self._token_provider = token_provider
        self._on_event = on_event
        self._on_status = on_status
        self._connect = connect
        self._ping_seconds = ping_seconds
        self._max_backoff = max_backoff
        self._stop_requested = threading.Event()
        self._socket = None
        self._next_id = 1
        self._renew_token = renew_token
        self._renewed = False
        self._backoff = 2.0

    # -- control ---------------------------------------------------------
    def stop(self) -> None:
        """End the thread without waiting for it, as this runs on the UI thread."""
        self._stop_requested.set()
        socket = self._socket
        if socket is not None:
            # close() waits for the server's reply. This only shuts the connection down, and
            # the thread closes it once the server answers or its own read times out.
            socket.abort()

    # -- thread body -----------------------------------------------------
    def run(self) -> None:
        while not self._stop_requested.is_set():
            try:
                self._session()
            except _AuthRejected as error:
                # A browser sign-in expires, so try once with a fresh token. Otherwise a
                # rejected token will not start working by retrying.
                if self._renew_token is None or self._renewed:
                    self._report(False, str(error))
                    return
                try:
                    self._renew_token()
                    self._renewed = True
                    continue
                except Exception as failure:
                    self._report(False, f"Live updates disconnected: {failure}")
            except Exception as error:  # network loss, protocol error, closed socket
                if self._stop_requested.is_set():
                    return
                self._report(False, f"Live updates disconnected: {error}")
            if self._stop_requested.wait(self._backoff):
                return
            self._backoff = min(self._backoff * 2, self._max_backoff)

    def _report(self, connected: bool, message: str) -> None:
        try:
            self._on_status(connected, message)
        except Exception:
            pass

    def _session(self) -> None:
        socket = self._connect(
            self.connection.websocket_url, timeout=30, redirect_limit=0,
            class_=_BoundedWebSocket, **tls_options(self.connection),
        )
        self._socket = socket
        try:
            first = self._read(socket)
            if first.get("type") != "auth_required":
                raise RuntimeError("Home Assistant did not start WebSocket authentication.")
            socket.send(json.dumps({"type": "auth", "access_token": self._token_provider()}))
            answer = self._read(socket)
            if answer.get("type") == "auth_invalid":
                raise _AuthRejected("Home Assistant rejected the token for live updates.")
            if answer.get("type") != "auth_ok":
                raise RuntimeError("Unexpected reply to WebSocket authentication.")
            self._next_id = 1
            subscribe_id = self._take_id()
            socket.send(json.dumps({
                "id": subscribe_id, "type": "subscribe_events", "event_type": "state_changed",
            }))
            self._wait_for_result(socket, subscribe_id)
            # Connected, so a later drop starts afresh.
            self._backoff, self._renewed = 2.0, False
            self._report(True, "Live updates connected.")
            self._listen(socket, subscribe_id)
        finally:
            self._socket = None
            try:
                socket.close()
            except Exception:
                pass

    def _wait_for_result(self, socket, message_id: int) -> None:
        while True:
            message = self._read(socket)
            if message.get("id") == message_id and message.get("type") == "result":
                if message.get("success") is not True:
                    raise RuntimeError("Home Assistant refused the live update subscription.")
                return

    def _listen(self, socket, subscribe_id: int) -> None:
        waiting_for_pong = False
        while not self._stop_requested.is_set():
            try:
                message = self._read(socket)
            except websocket.WebSocketTimeoutException:
                if waiting_for_pong:
                    raise RuntimeError("Home Assistant stopped answering.")
                socket.send(json.dumps({"id": self._take_id(), "type": "ping"}))
                waiting_for_pong = True
                continue
            if message.get("type") == "pong":
                waiting_for_pong = False
                continue
            if message.get("type") != "event" or message.get("id") != subscribe_id:
                continue
            data = (message.get("event") or {}).get("data")
            if not isinstance(data, dict) or not isinstance(data.get("entity_id"), str):
                continue
            new_state = data.get("new_state")
            self._on_event(data["entity_id"], new_state if isinstance(new_state, dict) else None)

    def _read(self, socket) -> dict[str, Any]:
        socket.settimeout(self._ping_seconds)
        raw = socket.recv()
        if not raw:
            raise RuntimeError("Home Assistant closed the connection.")
        if len(raw) > MAX_MESSAGE_BYTES:
            raise RuntimeError("Home Assistant sent an oversized message.")
        message = json.loads(raw)
        if not isinstance(message, dict):
            raise RuntimeError("Home Assistant sent an invalid message.")
        return message

    def _take_id(self) -> int:
        self._next_id += 1
        return self._next_id - 1


class _AuthRejected(RuntimeError):
    pass
