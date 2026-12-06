import json
import threading
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlparse
from urllib.request import urlopen as real_urlopen

from accessible_ha.homeassistant import auth
from accessible_ha.homeassistant.auth import (
    HomeAssistantOAuth,
    LoopbackLogin,
    OAuthCallbackError,
    decode_stored_login,
    encode_stored_login,
    refresh_access_token,
)
from accessible_ha.homeassistant.connection import ConnectionSettings
from accessible_ha.homeassistant.rest_client import HomeAssistantRequestError, HomeAssistantRestClient

SETTINGS = ConnectionSettings.create("https://ha.example")


class _Reply:
    def __init__(self, payload) -> None:
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *_a) -> None:
        return None

    def read(self, _limit=-1) -> bytes:
        return json.dumps(self.payload).encode()


def _http_error(code):
    return HTTPError("https://ha.example", code, "x", {}, None)


class LoopbackTests(unittest.TestCase):
    def _browse(self, login, path):
        def go():
            try:
                real_urlopen(f"http://127.0.0.1:{login.port}{path}", timeout=5).read()
            except Exception:
                pass
        thread = threading.Thread(target=go)
        thread.start()
        return thread

    def test_configuration_uses_matching_loopback_origin(self) -> None:
        login = LoopbackLogin()
        self.addCleanup(login._server.server_close)
        cfg = login.configuration
        self.assertEqual(cfg.client_id, f"http://127.0.0.1:{login.port}/")
        self.assertEqual(cfg.redirect_uri, f"http://127.0.0.1:{login.port}/callback")
        self.assertEqual(login._server.server_address[0], "127.0.0.1")

    def test_callback_is_captured_and_verified_with_state(self) -> None:
        login = LoopbackLogin()
        oauth = HomeAssistantOAuth(SETTINGS, login.configuration)
        state = parse_qs(urlparse(oauth.authorization_url()).query)["state"][0]
        thread = self._browse(login, f"/callback?code=abc&state={state}")
        callback = login.wait(10)
        thread.join()
        self.assertEqual(oauth.authorization_code_from_callback(callback), "abc")

    def test_stray_requests_are_ignored_and_wrong_state_is_rejected(self) -> None:
        login = LoopbackLogin()
        oauth = HomeAssistantOAuth(SETTINGS, login.configuration)
        oauth.authorization_url()
        self._browse(login, "/favicon.ico").join()
        thread = self._browse(login, "/callback?code=abc&state=forged")
        callback = login.wait(10)
        thread.join()
        with self.assertRaises(OAuthCallbackError):
            oauth.authorization_code_from_callback(callback)

    def test_wait_times_out_and_can_be_cancelled(self) -> None:
        self.assertIsNone(LoopbackLogin().wait(0.1))
        self.assertIsNone(LoopbackLogin().wait(30, lambda: True))


class TokenTests(unittest.TestCase):
    def test_refresh_posts_grant_and_returns_access_token(self) -> None:
        with patch.object(auth, "urlopen", return_value=_Reply({"access_token": "new"})) as opener:
            self.assertEqual(refresh_access_token(SETTINGS, "http://127.0.0.1:1/", "r1"), "new")
        request = opener.call_args.args[0]
        self.assertTrue(request.full_url.endswith("/auth/token"))
        body = parse_qs(request.data.decode())
        self.assertEqual(body["grant_type"], ["refresh_token"])
        self.assertEqual(body["refresh_token"], ["r1"])
        self.assertEqual(body["client_id"], ["http://127.0.0.1:1/"])

    def test_refresh_failures_do_not_leak_server_text(self) -> None:
        with patch.object(auth, "urlopen", side_effect=_http_error(400)):
            with self.assertRaisesRegex(OAuthCallbackError, "HTTP 400"):
                refresh_access_token(SETTINGS, "c", "r")
        with patch.object(auth, "urlopen", return_value=_Reply({"no": "token"})):
            with self.assertRaises(OAuthCallbackError):
                refresh_access_token(SETTINGS, "c", "r")

    def test_stored_login_round_trip_and_garbage(self) -> None:
        stored = encode_stored_login("http://127.0.0.1:5/", "refresh")
        self.assertEqual(decode_stored_login(stored), ("http://127.0.0.1:5/", "refresh"))
        for bad in (None, "", "plain-token", "[]", '{"client_id": 1}', '{"client_id": "", "refresh_token": "x"}'):
            self.assertIsNone(decode_stored_login(bad))


class RestRefreshTests(unittest.TestCase):
    def test_401_refreshes_once_and_retries(self) -> None:
        refresher = Mock(return_value="fresh")
        client = HomeAssistantRestClient(SETTINGS, "old", refresher)
        seen = []

        def opener(request, timeout):
            seen.append(request.get_header("Authorization"))
            if len(seen) == 1:
                raise _http_error(401)
            return _Reply([])

        with patch("accessible_ha.homeassistant.rest_client.urlopen", side_effect=opener):
            self.assertEqual(client._request("GET", "/api/states"), [])
        self.assertEqual(seen, ["Bearer old", "Bearer fresh"])
        refresher.assert_called_once()

    def test_second_401_or_failed_refresh_is_a_clear_error(self) -> None:
        with patch("accessible_ha.homeassistant.rest_client.urlopen", side_effect=_http_error(401)) as opener:
            client = HomeAssistantRestClient(SETTINGS, "old", Mock(return_value="fresh"))
            with self.assertRaisesRegex(HomeAssistantRequestError, "rejected the token"):
                client._request("GET", "/api/states")
            self.assertEqual(opener.call_count, 2)  # not an endless loop
            broken = HomeAssistantRestClient(SETTINGS, "old", Mock(side_effect=OAuthCallbackError("no")))
            with self.assertRaisesRegex(HomeAssistantRequestError, "sign in again"):
                broken._request("GET", "/api/states")

    def test_without_a_refresher_401_is_unchanged(self) -> None:
        with patch("accessible_ha.homeassistant.rest_client.urlopen", side_effect=_http_error(401)) as opener:
            with self.assertRaisesRegex(HomeAssistantRequestError, "rejected the token"):
                HomeAssistantRestClient(SETTINGS, "t")._request("GET", "/x")
        self.assertEqual(opener.call_count, 1)


if __name__ == "__main__":
    unittest.main()
