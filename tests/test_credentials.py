import unittest
from unittest.mock import Mock, patch

from accessible_ha.security.credential_store import (
    CredentialStore,
    CredentialStoreUnavailable,
)


def using_backend(store: CredentialStore, backend: Mock):
    """Use a fake keyring backend, without trying the native macOS update first."""
    return patch.multiple(
        store, _keyring=Mock(return_value=backend), _macos_update_or_set_password=Mock(return_value=False)
    )


class CredentialStoreTests(unittest.TestCase):
    def test_refresh_token_is_saved_to_keyring_service(self) -> None:
        backend = Mock()
        store = CredentialStore()
        with using_backend(store, backend):
            store.save_refresh_token("https://ha.example", "secret-refresh-token")
        backend.set_password.assert_called_once_with(
            "accessible-ha",
            "https://ha.example",
            "secret-refresh-token",
        )

    def test_api_token_is_saved_in_separate_keyring_slot(self) -> None:
        backend = Mock()
        store = CredentialStore()
        with using_backend(store, backend):
            store.save_api_token("https://ha.example", "manual-api-token")
        backend.set_password.assert_called_once_with(
            "accessible-ha",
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
            "accessible-ha",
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
            "accessible-ha",
            "api-token:https://ha.example",
            "manual-api-token",
        )

    def test_credential_store_has_no_filesystem_path(self) -> None:
        store = CredentialStore()
        self.assertFalse(hasattr(store, "storage_path"))

    def test_legacy_token_is_migrated_to_new_service_name(self) -> None:
        backend = Mock()
        backend.get_password.side_effect = [None, "legacy-token", "legacy-token"]
        store = CredentialStore()
        with using_backend(store, backend):
            self.assertEqual(store.load_refresh_token("https://ha.example"), "legacy-token")
        backend.set_password.assert_called_once_with(
            "accessible-ha", "https://ha.example", "legacy-token"
        )
        backend.delete_password.assert_called_once_with(
            "Accessible Home Assistant", "https://ha.example"
        )

    def test_backend_read_failure_has_a_user_facing_error(self) -> None:
        backend = Mock()
        backend.get_password.side_effect = RuntimeError("vault is locked")
        store = CredentialStore()
        with using_backend(store, backend):
            with self.assertRaisesRegex(
                CredentialStoreUnavailable, "Could not read credentials"
            ):
                store.load_api_token("https://ha.example")

    def test_backend_write_failure_has_a_user_facing_error(self) -> None:
        backend = Mock()
        backend.set_password.side_effect = RuntimeError("vault is locked")
        store = CredentialStore()
        with using_backend(store, backend):
            with self.assertRaisesRegex(
                CredentialStoreUnavailable, "Could not save credentials"
            ):
                store.save_api_token("https://ha.example", "secret")


if __name__ == "__main__":
    unittest.main()
