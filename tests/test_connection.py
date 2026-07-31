import unittest
from urllib.parse import parse_qs, urlparse

from accessible_ha.homeassistant.auth import (
    HomeAssistantOAuth,
    OAuthCallbackError,
    OAuthConfiguration,
)
from accessible_ha.homeassistant.connection import ConnectionSettings, ConnectionValidationError


class ConnectionTests(unittest.TestCase):
    def test_https_is_accepted_by_default(self) -> None:
        connection = ConnectionSettings.create("https://home.example:8123/")
        self.assertEqual(connection.base_url, "https://home.example:8123")
        self.assertEqual(connection.websocket_url, "wss://home.example:8123/api/websocket")

    def test_http_is_rejected_without_explicit_opt_in(self) -> None:
        with self.assertRaises(ConnectionValidationError):
            ConnectionSettings.create("http://192.168.1.20:8123")

    def test_http_opt_in_applies_only_to_private_addresses(self) -> None:
        ConnectionSettings.create("http://192.168.1.20:8123", allow_insecure_local=True)
        with self.assertRaises(ConnectionValidationError):
            ConnectionSettings.create("http://example.com:8123", allow_insecure_local=True)

    def test_invalid_port_is_reported_as_a_connection_error(self) -> None:
        with self.assertRaisesRegex(ConnectionValidationError, "valid Home Assistant"):
            ConnectionSettings.create("https://home.example:99999")
        with self.assertRaisesRegex(ConnectionValidationError, "valid Home Assistant port"):
            ConnectionSettings.create("https://home.example:")

    def test_path_query_and_fragment_are_rejected(self) -> None:
        for address in (
            "https://home.example/api",
            "https://home.example?redirect=elsewhere",
            "https://home.example#section",
        ):
            with self.subTest(address=address):
                with self.assertRaisesRegex(ConnectionValidationError, "without a path"):
                    ConnectionSettings.create(address)


class OAuthTests(unittest.TestCase):
    def setUp(self) -> None:
        self.oauth = HomeAssistantOAuth(
            ConnectionSettings.create("https://home.example"),
            OAuthConfiguration("https://client.example", "accessible-ha://oauth/callback"),
        )

    def test_authorization_callback_requires_generated_state(self) -> None:
        authorize_url = self.oauth.authorization_url()
        state = parse_qs(urlparse(authorize_url).query)["state"][0]
        callback = f"accessible-ha://oauth/callback?code=abc&state={state}"
        self.assertEqual(self.oauth.authorization_code_from_callback(callback), "abc")

    def test_authorization_callback_rejects_wrong_state(self) -> None:
        self.oauth.authorization_url()
        with self.assertRaises(OAuthCallbackError):
            self.oauth.authorization_code_from_callback(
                "accessible-ha://oauth/callback?code=abc&state=incorrect"
            )


if __name__ == "__main__":
    unittest.main()
