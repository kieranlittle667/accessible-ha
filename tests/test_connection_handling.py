"""Connection handling checked against local sockets and an in-memory vault."""
import json
import socket
import threading
import time
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch
from urllib.request import urlopen as open_url

import pytest
import websocket
from keyring.errors import PasswordDeleteError

from accessible_ha.homeassistant import auth
from accessible_ha.homeassistant.auth import LoopbackLogin, OAuthCallbackError, refresh_access_token
from accessible_ha.homeassistant.connection import ConnectionSettings, ConnectionValidationError
from accessible_ha.homeassistant.live_controller import LiveEntityController
from accessible_ha.homeassistant.live_socket import LiveStateSubscription
from accessible_ha.homeassistant.rest_client import HomeAssistantRequestError, _read_with_deadline
from accessible_ha.homeassistant.websocket_client import _BoundedWebSocket
from accessible_ha.models import ActivityEntry, Entity
from accessible_ha.security.credential_store import CredentialStore, CredentialStoreUnavailable

SETTINGS = ConnectionSettings.create("https://ha.example")


class FakeVault:
    """Raises for a missing entry, as the Windows, macOS and Secret Service backends do."""

    def __init__(self) -> None:
        self.entries = {}

    def get_password(self, service, account):
        return self.entries.get((service, account))

    def delete_password(self, service, account):
        if (service, account) not in self.entries:
            raise PasswordDeleteError(service)
        del self.entries[(service, account)]


@pytest.fixture
def vault(monkeypatch):
    fake = FakeVault()
    monkeypatch.setattr(CredentialStore, "_keyring", lambda self: fake)
    return fake


def test_deleting_a_credential_that_was_never_saved_is_not_an_error(vault):
    store = CredentialStore()
    store.delete_api_token("https://ha.example")
    store.delete_refresh_token("https://ha.example")


def test_deleting_removes_the_current_and_the_older_entry(vault):
    vault.entries = {
        (CredentialStore.LEGACY_SERVICE_NAME, "https://ha.example"): "old",
        (CredentialStore.SERVICE_NAME, "https://ha.example"): "new",
        (CredentialStore.SERVICE_NAME, "https://other.example"): "keep",
    }
    CredentialStore().delete_refresh_token("https://ha.example")
    assert list(vault.entries.values()) == ["keep"]


def test_a_real_delete_failure_is_still_reported(vault):
    vault.entries = {(CredentialStore.SERVICE_NAME, "https://ha.example"): "new"}
    vault.delete_password = Mock(side_effect=RuntimeError("locked"))
    with pytest.raises(CredentialStoreUnavailable, match="Could not delete"):
        CredentialStore().delete_refresh_token("https://ha.example")


def test_sign_in_finishes_while_another_browser_connection_sits_idle():
    login = LoopbackLogin()
    # Browsers open spare connections that may never send a request.
    with socket.create_connection(("127.0.0.1", login.port)):
        browser = threading.Timer(
            0.2, lambda: open_url(f"http://127.0.0.1:{login.port}/callback?code=a&state=b", timeout=5).read())
        browser.start()
        result = []
        waiter = threading.Thread(target=lambda: result.append(login.wait(5)), daemon=True)
        waiter.start()
        waiter.join(8)
        browser.join()
    assert result == [f"http://127.0.0.1:{login.port}/callback?code=a&state=b"]


def test_a_broken_token_reply_is_a_sign_in_error():
    from http.client import IncompleteRead

    with patch.object(auth, "urlopen", side_effect=IncompleteRead(b"")):
        with pytest.raises(OAuthCallbackError, match="Could not reach"):
            refresh_access_token(SETTINGS, "client", "token")


def test_a_redirected_token_request_is_a_sign_in_error():
    with patch.object(auth, "urlopen", side_effect=HomeAssistantRequestError("Redirected.")):
        with pytest.raises(OAuthCallbackError, match="Redirected"):
            refresh_access_token(SETTINGS, "client", "token")


def test_a_reply_that_trickles_in_is_cut_off_at_the_deadline():
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class Drip(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", "1000")
            self.end_headers()
            try:
                for _ in range(30):
                    self.wfile.write(b"x")
                    time.sleep(0.1)
            except OSError:
                pass

        def log_message(self, *_args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Drip)
    threading.Thread(target=server.handle_request, daemon=True).start()
    started = time.monotonic()
    with open_url(f"http://127.0.0.1:{server.server_address[1]}/", timeout=5) as response:
        with pytest.raises(HomeAssistantRequestError, match="too long"):
            _read_with_deadline(response, 1024, 0.5)
    assert time.monotonic() - started < 2
    server.server_close()


@pytest.mark.parametrize("address", ["https://ha.example?", "https://ha.example#"])
def test_an_empty_query_or_fragment_is_rejected(address):
    with pytest.raises(ConnectionValidationError):
        ConnectionSettings.create(address)


def test_stopping_live_updates_does_not_wait_for_a_silent_server():
    listener = socket.create_server(("127.0.0.1", 0))
    ready = threading.Event()
    held = []

    def serve():
        import base64
        import hashlib

        peer, _address = listener.accept()
        held.append(peer)
        request = b""
        while b"\r\n\r\n" not in request:
            request += peer.recv(4096)
        key = next(line.split(b": ")[1] for line in request.split(b"\r\n")
                   if line.lower().startswith(b"sec-websocket-key"))
        accept = base64.b64encode(hashlib.sha1(key + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest())
        peer.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
                     b"Connection: Upgrade\r\nSec-WebSocket-Accept: " + accept + b"\r\n\r\n")
        for message in ({"type": "auth_required"}, {"type": "auth_ok"},
                        {"id": 1, "type": "result", "success": True}):
            text = json.dumps(message).encode()
            peer.sendall(bytes([0x81, len(text)]) + text)

    threading.Thread(target=serve, daemon=True).start()
    settings = ConnectionSettings.create(
        f"http://127.0.0.1:{listener.getsockname()[1]}", allow_insecure_local=True)
    subscription = LiveStateSubscription(
        settings, lambda: "token", lambda *_args: None, lambda connected, _message: ready.set())
    subscription.start()
    assert ready.wait(5)
    time.sleep(0.2)  # let the thread start waiting for an event
    started = time.monotonic()
    subscription.stop()
    waited = time.monotonic() - started
    for peer in held:
        peer.close()
    listener.close()
    subscription.join(5)
    finished = not subscription.is_alive()
    assert waited < 0.5
    assert finished


def test_a_change_pushed_during_a_refresh_is_kept():
    client = Mock(hidden_entity_ids=set(), entity_categories={})
    client.entity_areas.return_value = {}
    client.states.return_value = [Entity("light.a", "A", "off"), Entity("light.b", "B", "off")]
    controller = LiveEntityController(client)
    controller.refresh()

    def states():
        fetched = [Entity("light.a", "A", "off"), Entity("light.b", "B", "off")]
        # Home Assistant built its answer, then two changes arrived over the live connection.
        controller.apply_state_change("light.a", {"entity_id": "light.a", "state": "on", "attributes": {}})
        controller.apply_state_change("light.b", None)
        return fetched

    client.states.side_effect = states
    collection = controller.refresh()
    assert collection.get("light.a").state == "on"
    assert collection.get("light.b") is None


def test_an_entity_added_back_stays_hidden():
    client = Mock(hidden_entity_ids={"light.a"}, entity_categories={"light.a": "diagnostic"})
    client.entity_areas.return_value = {"light.a": "Hall"}
    client.states.return_value = [Entity("light.a", "A", "off")]
    controller = LiveEntityController(client)
    controller.refresh()
    controller.apply_state_change("light.a", None)
    controller.apply_state_change("light.a", {"entity_id": "light.a", "state": "on", "attributes": {}})
    entity = controller.entities.get("light.a")
    assert (entity.hidden, entity.category, entity.area) == (True, "diagnostic", "Hall")


def test_the_logbook_catches_up_after_more_than_a_day():
    # Home Assistant answers with one day of activity from the requested time.
    old = datetime.now(timezone.utc) - timedelta(days=3)
    client = Mock()
    client.logbook.return_value = [ActivityEntry(old.isoformat(), "Old", "changed")]
    controller = LiveEntityController(client)
    controller.activity()
    controller.refresh_activity()
    requested = datetime.fromisoformat(client.logbook.call_args.args[0])
    assert timedelta(hours=20) < datetime.now(timezone.utc) - requested < timedelta(days=1, minutes=1)


def test_live_updates_trust_the_private_and_the_system_authorities():
    context = object()
    connection = Mock(websocket_url="wss://ha.example/api/websocket", ca_file="ca.pem")
    connection.ssl_context.return_value = context
    connect = Mock(side_effect=websocket.WebSocketException("stop here"))
    subscription = LiveStateSubscription(
        connection, lambda: "t", lambda *_a: None, lambda *_a: None, connect=connect)
    with pytest.raises(websocket.WebSocketException):
        subscription._session()
    assert connect.call_args.kwargs["sslopt"] == {"context": context}
    assert connect.call_args.kwargs["class_"] is _BoundedWebSocket
