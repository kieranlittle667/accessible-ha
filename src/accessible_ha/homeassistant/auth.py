"""OAuth request construction for Home Assistant browser-based login."""

from __future__ import annotations

from dataclasses import dataclass
import json
import secrets
from urllib.parse import parse_qs, urlencode, urlparse
from urllib.request import Request, build_opener

from accessible_ha.homeassistant.connection import ConnectionSettings
from accessible_ha.homeassistant.rest_client import _NoAuthenticatedRedirects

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
        fields = urlencode(
            {
                "grant_type": "authorization_code",
                "code": code,
                "client_id": self.configuration.client_id,
            }
        ).encode("utf-8")
        request = Request(
            f"{self.connection.base_url}/auth/token",
            data=fields,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        with urlopen(request, timeout=30) as response:
            raw = response.read(1024 * 1024 + 1)
            if len(raw) > 1024 * 1024:
                raise OAuthCallbackError("Home Assistant returned an oversized token response.")
            data = json.loads(raw.decode("utf-8"))
            if not isinstance(data, dict):
                raise OAuthCallbackError("Home Assistant returned an invalid token response.")
            return data
