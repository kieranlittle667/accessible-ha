import io
import json
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlparse
from urllib.request import Request

import pytest
import websocket

from accessible_ha.homeassistant.auth import HomeAssistantOAuth, OAuthCallbackError, OAuthConfiguration, urlopen
from accessible_ha.homeassistant.connection import ConnectionSettings, ConnectionValidationError
from accessible_ha.homeassistant.rest_client import HomeAssistantRequestError, HomeAssistantRestClient
from accessible_ha.homeassistant.websocket_client import HomeAssistantWebSocketClient
from accessible_ha.security.credential_store import CredentialStore, CredentialStoreUnavailable


@pytest.fixture
def oauth():
    client = HomeAssistantOAuth(ConnectionSettings.create("https://ha.example"),
                                OAuthConfiguration("https://client.example", "accessible-ha://oauth/callback"))
    state = parse_qs(urlparse(client.authorization_url()).query)["state"][0]
    return client, state


@pytest.mark.parametrize("address", ["https://evil.example/callback", "accessible-ha://evil/callback",
                                      "accessible-ha://oauth/other", "file:///callback"])
def test_oauth_callback_requires_exact_destination(oauth, address):
    client, state = oauth
    with pytest.raises(OAuthCallbackError):
        client.authorization_code_from_callback(f"{address}?state={state}&code=secret")


@pytest.mark.parametrize("suffix", ["&code=second", "&state=other", "#fragment"])
def test_ambiguous_oauth_callback_rejected(oauth, suffix):
    client, state = oauth
    with pytest.raises(OAuthCallbackError):
        client.authorization_code_from_callback(f"accessible-ha://oauth/callback?state={state}&code=secret{suffix}")


def test_oauth_callback_cannot_replay(oauth):
    client, state = oauth
    url = f"accessible-ha://oauth/callback?state={state}&code=secret"
    assert client.authorization_code_from_callback(url) == "secret"
    with pytest.raises(OAuthCallbackError):
        client.authorization_code_from_callback(url)


def test_oauth_error_requires_state_and_does_not_echo_server_content(oauth):
    client, state = oauth
    with pytest.raises(OAuthCallbackError, match="could not be verified"):
        client.authorization_code_from_callback("accessible-ha://oauth/callback?state=wrong&error=secret")
    with pytest.raises(OAuthCallbackError, match="declined") as error:
        client.authorization_code_from_callback(f"accessible-ha://oauth/callback?state={state}&error=secret")
    assert "secret" not in str(error.value)


def test_oauth_token_exchange_never_follows_redirects():
    # Inspect the actual installed opener; no mocked no-redirect implementation.
    handler = next(h for h in urlopen.__self__.handlers if hasattr(h, "redirect_request"))
    with pytest.raises(HomeAssistantRequestError):
        handler.redirect_request(Request("https://ha.example/auth/token", data=b"code=secret"),
                                 None, 307, "Redirect", {}, "https://evil.example")


def test_websocket_disables_redirects_before_authentication():
    client = HomeAssistantWebSocketClient(ConnectionSettings.create("https://ha.example"), "secret")
    with patch("accessible_ha.homeassistant.websocket_client.websocket.create_connection",
               side_effect=websocket.WebSocketException("Redirect limit exhausted")) as connect:
        with pytest.raises(HomeAssistantRequestError):
            client.command({"id": 1, "type": "get_states"})
    assert connect.call_args.kwargs["redirect_limit"] == 0


def test_server_error_cannot_echo_token_into_ui_or_logs():
    socket = Mock()
    socket.recv.side_effect = [json.dumps({"type": "auth_required"}), json.dumps({"type": "auth_ok"}),
        json.dumps({"type": "result", "id": 1, "success": False, "error": {"message": "secret-value failed"}})]
    client = HomeAssistantWebSocketClient(ConnectionSettings.create("https://ha.example"), "secret-value")
    with patch("accessible_ha.homeassistant.websocket_client.websocket.create_connection", return_value=socket):
        with pytest.raises(HomeAssistantRequestError) as error:
            client.command({"id": 1, "type": "get_states"})
    assert "secret-value" not in str(error.value)


def test_vault_errors_do_not_display_credentials():
    backend = Mock()
    backend.set_password.side_effect = RuntimeError("cannot write secret-value")
    with patch.object(CredentialStore, "_keyring", return_value=backend), \
            patch.object(CredentialStore, "_macos_update_or_set_password", return_value=False):
        with pytest.raises(CredentialStoreUnavailable) as error:
            CredentialStore().save_api_token("https://ha.example", "secret-value")
    assert "secret-value" not in str(error.value)


@pytest.mark.parametrize("host", ["192.0.2.1", "198.51.100.1", "203.0.113.1", "0.0.0.0", "[::]", "224.0.0.1"])
def test_http_exception_excludes_non_private_reserved_addresses(host):
    with pytest.raises(ConnectionValidationError):
        ConnectionSettings.create(f"http://{host}:8123", allow_insecure_local=True)


def test_empty_userinfo_is_not_an_acceptable_address():
    with pytest.raises(ConnectionValidationError):
        ConnectionSettings.create("https://@ha.example")


def test_rest_response_size_is_bounded():
    response = Mock()
    response.__enter__ = Mock(return_value=response)
    response.__exit__ = Mock(return_value=False)
    response.read1.return_value = b" " * (32 * 1024 * 1024 + 1)
    client = HomeAssistantRestClient(ConnectionSettings.create("https://ha.example"), "secret")
    with patch("accessible_ha.homeassistant.rest_client.urlopen", return_value=response):
        with pytest.raises(HomeAssistantRequestError, match="oversized"):
            client.states()
    response.read1.assert_called()  # read in bounded chunks; the cap is what matters


@pytest.mark.parametrize("fragmented", [False, True])
def test_websocket_wire_size_limit_stops_frame_assembly(monkeypatch, fragmented):
    from accessible_ha.homeassistant.websocket_client import _BoundedWebSocket
    monkeypatch.setattr("accessible_ha.homeassistant.websocket_client.MAX_MESSAGE_BYTES", 128)
    if fragmented:
        frames = [websocket.ABNF.create_frame("a" * 100, websocket.ABNF.OPCODE_TEXT, fin=0),
                  websocket.ABNF.create_frame("b" * 100, websocket.ABNF.OPCODE_CONT, fin=1)]
    else:
        frames = [websocket.ABNF.create_frame("a" * 200, websocket.ABNF.OPCODE_TEXT)]
    wire = io.BytesIO(b"".join(frame.format() for frame in frames))
    monkeypatch.setattr(websocket.WebSocket, "_recv", lambda self, size: wire.read(size))
    socket = _BoundedWebSocket()
    with pytest.raises(websocket.WebSocketException, match="size limit"):
        socket.recv()
    assert wire.tell() <= 129


def test_websocket_wire_limit_allows_a_normal_message(monkeypatch):
    from accessible_ha.homeassistant.websocket_client import _BoundedWebSocket
    wire = io.BytesIO(websocket.ABNF.create_frame('{"type":"auth_required"}', websocket.ABNF.OPCODE_TEXT).format())
    monkeypatch.setattr(websocket.WebSocket, "_recv", lambda self, size: wire.read(size))
    assert json.loads(_BoundedWebSocket().recv()) == {"type": "auth_required"}


def test_websocket_commands_renew_an_expired_sign_in() -> None:
    from unittest.mock import patch

    from accessible_ha.homeassistant.rest_client import HomeAssistantRestClient
    from accessible_ha.homeassistant.websocket_client import WebSocketTokenRejected

    client = HomeAssistantRestClient(ConnectionSettings.create("https://ha.example"), "old", lambda: "new")
    used = []

    def command(socket, _command, timeout):
        used.append(socket._access_token)
        if socket._access_token == "old":
            raise WebSocketTokenRejected("expired")
        return "done"

    with patch.object(HomeAssistantWebSocketClient, "command", command):
        assert client.websocket_command({"id": 1, "type": "ping"}) == "done"
    assert used == ["old", "new"]
