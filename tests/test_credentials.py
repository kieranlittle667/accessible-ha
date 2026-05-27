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

    def test_credential_store_has_no_filesystem_path(self) -> None:
        store = CredentialStore()
        self.assertFalse(hasattr(store, "storage_path"))


if __name__ == "__main__":
    unittest.main()
