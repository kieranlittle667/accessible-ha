"""OAuth request construction for Home Assistant browser-based login."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import secrets
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlparse
from urllib.request import HTTPSHandler, Request, build_opener

from accessible_ha.homeassistant.connection import ConnectionSettings
from accessible_ha.homeassistant.rest_client import (
    REQUEST_DEADLINE_SECONDS, HomeAssistantRequestError, _NoAuthenticatedRedirects, _read_with_deadline,
)

MAX_TOKEN_RESPONSE_BYTES = 1024 * 1024

urlopen = build_opener(_NoAuthenticatedRedirects()).open


class OAuthCallbackError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class OAuthConfiguration:
    client_id: str
    redirect_uri: str


class HomeAssistantOAuth:
    def __init__(self, connection: ConnectionSettings, configuration: OAuthConfiguration) -> None:
        self.connection = connection
        self.configuration = configuration
        self._state: str | None = None

    def authorization_url(self) -> str:
        self._state = secrets.token_urlsafe(32)
        query = urlencode(
            {
                "client_id": self.configuration.client_id,
                "redirect_uri": self.configuration.redirect_uri,
                "state": self._state,
            }
        )
        return f"{self.connection.base_url}/auth/authorize?{query}"

    def authorization_code_from_callback(self, callback_url: str) -> str:
        callback = urlparse(callback_url)
        expected = urlparse(self.configuration.redirect_uri)
        if (len(callback_url) > 8192 or callback.fragment
                or any(c.isspace() or ord(c) < 32 for c in callback_url)
                or (callback.scheme, callback.netloc, callback.path, callback.params)
                != (expected.scheme, expected.netloc, expected.path, expected.params)):
            raise OAuthCallbackError("The login response used an unexpected callback address.")
        values = parse_qs(callback.query, keep_blank_values=True, max_num_fields=20)
        if any(len(values.get(name, [])) > 1 for name in ("state", "code", "error")):
            raise OAuthCallbackError("The login response contained duplicate fields.")
        state = values.get("state", [None])[0]
        if not self._state or not secrets.compare_digest((state or "").encode(), self._state.encode()):
            raise OAuthCallbackError("The login response could not be verified. Please sign in again.")
        self._state = None
        if "error" in values:
            raise OAuthCallbackError("Home Assistant declined the login request. Please sign in again.")
        code = values.get("code", [None])[0]
        if not code:
            raise OAuthCallbackError("The login response did not include an authorization code.")
        self._state = None
        return code

    def exchange_authorization_code(self, code: str) -> dict[str, object]:
        return _post_token_form(
            self.connection,
            {
                "grant_type": "authorization_code",
                "code": code,
                "client_id": self.configuration.client_id,
            },
        )


REFRESH_TOKEN_NAME = "accessible-ha"


def _post_token_form(connection: ConnectionSettings, fields: dict[str, str]) -> dict[str, object]:
    request = Request(
        f"{connection.base_url}/auth/token",
        data=urlencode(fields).encode("utf-8"),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    context = getattr(connection, "ssl_context", lambda: None)()
    try:
        if context is None:
            response_manager = urlopen(request, timeout=30)
        else:  # private certificate authority configured for this server
            response_manager = build_opener(
                _NoAuthenticatedRedirects(), HTTPSHandler(context=context)
            ).open(request, timeout=30)
        with response_manager as response:
            raw = _read_with_deadline(response, MAX_TOKEN_RESPONSE_BYTES, REQUEST_DEADLINE_SECONDS)
    except HTTPError as error:
        raise OAuthCallbackError(f"Home Assistant refused the login (HTTP {error.code}).") from error
    except (URLError, OSError, HTTPException) as error:
        raise OAuthCallbackError(f"Could not reach Home Assistant to finish login: {error}") from error
    except HomeAssistantRequestError as error:  # redirected, oversized or too slow
        raise OAuthCallbackError(str(error)) from error
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise OAuthCallbackError("Home Assistant returned an invalid token response.") from error
    if not isinstance(data, dict):
        raise OAuthCallbackError("Home Assistant returned an invalid token response.")
    return data


def refresh_access_token(connection: ConnectionSettings, client_id: str, refresh_token: str) -> str:
    """Trade a long-lived refresh token for a fresh short-lived access token."""
    data = _post_token_form(
        connection,
        {"grant_type": "refresh_token", "refresh_token": refresh_token, "client_id": client_id},
    )
    token = data.get("access_token")
    if not isinstance(token, str) or not token:
        raise OAuthCallbackError("Home Assistant did not return an access token.")
    return token


def encode_stored_login(client_id: str, refresh_token: str) -> str:
    return json.dumps({"client_id": client_id, "refresh_token": refresh_token})


def decode_stored_login(value: str | None) -> tuple[str, str] | None:
    if not value:
        return None
    try:
        data = json.loads(value)
        client_id, token = data["client_id"], data["refresh_token"]
    except (ValueError, KeyError, TypeError):
        return None
    if isinstance(client_id, str) and isinstance(token, str) and client_id and token:
        return client_id, token
    return None


_DONE_PAGE = (
    b"<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\"><title>Signed in</title></head>"
    b"<body><h1>Accessible Home Assistant</h1><p>Sign-in finished. You can close this tab "
    b"and return to the app.</p></body></html>"
)


class LoopbackLogin:
    """Receives the browser redirect on 127.0.0.1 so no URL has to be pasted.

    The redirect address and client id share the same loopback origin, which
    Home Assistant accepts without fetching anything. Only the first request to
    /callback that carries a code or error is kept; the OAuth state is checked
    afterwards by HomeAssistantOAuth, so a stray request cannot sign anyone in.
    """

    def __init__(self) -> None:
        owner = self

        class Handler(BaseHTTPRequestHandler):
            timeout = 10

            def do_GET(self) -> None:  # noqa: N802 - http.server API
                parsed = urlparse(self.path)
                values = parse_qs(parsed.query)
                if parsed.path != "/callback" or not ({"code", "error"} & set(values)):
                    self.send_response(404)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(_DONE_PAGE)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Referrer-Policy", "no-referrer")
                self.end_headers()
                self.wfile.write(_DONE_PAGE)
                owner._finish(self.path)

            def log_message(self, *_args) -> None:
                return None

        # Browsers open spare connections that send nothing, so each gets its own thread.
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.timeout = 0.5
        self.port = self._server.server_address[1]
        self._callback: str | None = None
        self._done = threading.Event()

    @property
    def configuration(self) -> OAuthConfiguration:
        origin = f"http://127.0.0.1:{self.port}"
        return OAuthConfiguration(client_id=f"{origin}/", redirect_uri=f"{origin}/callback")

    def _finish(self, path: str) -> None:
        if self._callback is None:
            self._callback = f"http://127.0.0.1:{self.port}{path}"
            self._done.set()

    def wait(self, timeout: float, cancelled: Callable[[], bool] = lambda: False) -> str | None:
        """Serve until the browser comes back; returns the callback URL or None."""
        deadline = time.monotonic() + timeout
        try:
            while not self._done.is_set() and time.monotonic() < deadline and not cancelled():
                self._server.handle_request()
        finally:
            self._server.server_close()
        return self._callback
