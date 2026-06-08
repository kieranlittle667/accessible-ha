import unittest
from unittest.mock import Mock, patch

from accessible_ha.security.credential_store import CredentialStore


class CredentialStoreTests(unittest.TestCase):
    def test_refresh_token_is_saved_to_keyring_service(self) -> None:
        backend = Mock()
        store = CredentialStore()
        with patch.object(store, "_keyring", return_value=backend):
            store.save_refresh_token("https://ha.example", "secret-refresh-token")
        backend.set_password.assert_called_once_with(
            "Accessible Home Assistant",
            "https://ha.example",
            "secret-refresh-token",
        )

    def test_api_token_is_saved_in_separate_keyring_slot(self) -> None:
        backend = Mock()
        store = CredentialStore()
        with patch.object(store, "_keyring", return_value=backend):
            store.save_api_token("https://ha.example", "manual-api-token")
        backend.set_password.assert_called_once_with(
            "Accessible Home Assistant",
            "api-token:https://ha.example",
            "manual-api-token",
        )

    def test_macos_existing_api_token_is_updated_without_replacing_keychain_item(self) -> None:
        backend = Mock()
        store = CredentialStore()
        with (
            patch("accessible_ha.security.credential_store.platform.system", return_value="Darwin"),
            patch.object(store, "_keyring", return_value=backend),
            patch.object(store, "_macos_update_or_set_password", return_value=True) as native_set,
        ):
            store.save_api_token("https://ha.example", "manual-api-token")
        native_set.assert_called_once_with(
            "Accessible Home Assistant",
            "api-token:https://ha.example",
            "manual-api-token",
        )
        backend.set_password.assert_not_called()

    def test_macos_keychain_falls_back_to_keyring_when_native_update_is_unavailable(self) -> None:
        backend = Mock()
        store = CredentialStore()
        with (
            patch("accessible_ha.security.credential_store.platform.system", return_value="Darwin"),
            patch.object(store, "_keyring", return_value=backend),
            patch.object(store, "_macos_update_or_set_password", return_value=False),
        ):
            store.save_api_token("https://ha.example", "manual-api-token")
        backend.set_password.assert_called_once_with(
            "Accessible Home Assistant",
            "api-token:https://ha.example",
            "manual-api-token",
        )

    def test_credential_store_has_no_filesystem_path(self) -> None:
        store = CredentialStore()
        self.assertFalse(hasattr(store, "storage_path"))


if __name__ == "__main__":
    unittest.main()
