"""OAuth request construction for Home Assistant browser-based login."""

from __future__ import annotations

from dataclasses import dataclass
import json
import secrets
from urllib.parse import parse_qs, urlencode, urlparse
from urllib.request import Request, urlopen

from accessible_ha.homeassistant.connection import ConnectionSettings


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
        values = parse_qs(urlparse(callback_url).query)
        if "error" in values:
            raise OAuthCallbackError(values["error"][0])
        state = values.get("state", [None])[0]
        if not self._state or not secrets.compare_digest(state or "", self._state):
            raise OAuthCallbackError("The login response could not be verified. Please sign in again.")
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
            return json.loads(response.read().decode("utf-8"))
