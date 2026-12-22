"""Store Home Assistant refresh tokens through the operating system vault."""

from __future__ import annotations

import platform
from ctypes import c_int32, c_void_p


class CredentialStoreUnavailable(RuntimeError):
    pass


def _vault_problem(error: Exception, action: str) -> str:
    """Say what went wrong, naming the missing keyring service on Linux."""
    if platform.system() == "Linux" and type(error).__name__ in {"NoKeyringError", "InitError"}:
        return (
            f"Could not {action} because no desktop keyring is running. Install and start "
            "GNOME Keyring or KWallet (the Secret Service), unlock it, and try again."
        )
    return f"Could not {action} in the operating system vault. Check that it is unlocked."


class CredentialStore:
    """Persist Home Assistant credentials directly in the OS credential vault.

    Browser OAuth will retain refresh tokens; the development connection flow
    may retain a user-supplied API token. This class deliberately has no
    filesystem storage path.
    """

    SERVICE_NAME = "accessible-ha"
    LEGACY_SERVICE_NAME = "Accessible Home Assistant"
    API_TOKEN_PREFIX = "api-token:"

    def _keyring(self):
        try:
            if platform.system() == "Windows":
                from keyring.backends.Windows import WinVaultKeyring
                return WinVaultKeyring()
            if platform.system() == "Darwin":
                from keyring.backends.macOS import Keyring
                return Keyring()
            import keyring
        except ImportError as error:
            raise CredentialStoreUnavailable(
                "The keyring package is required to store login credentials securely."
            ) from error
        return keyring

    def _set_password(self, service: str, account: str, password: str) -> None:
        try:
            if platform.system() == "Darwin" and self._macos_update_or_set_password(
                service, account, password
            ):
                return
            self._keyring().set_password(service, account, password)
        except CredentialStoreUnavailable:
            raise
        except Exception as error:
            raise CredentialStoreUnavailable(_vault_problem(error, "save credentials")) from error

    def _get_password(self, service: str, account: str) -> str | None:
        try:
            return self._keyring().get_password(service, account)
        except CredentialStoreUnavailable:
            raise
        except Exception as error:
            raise CredentialStoreUnavailable(
                _vault_problem(error, "read credentials").replace("in the", "from the")
            ) from error

    def _delete_password(self, service: str, account: str) -> None:
        try:
            keyring = self._keyring()
            # Every backend raises when asked to delete an entry that isn't there.
            if keyring.get_password(service, account) is not None:
                keyring.delete_password(service, account)
        except CredentialStoreUnavailable:
            raise
        except Exception as error:
            raise CredentialStoreUnavailable(
                _vault_problem(error, "delete credentials").replace("in the", "from the")
            ) from error

    def _macos_update_or_set_password(
        self, service: str, account: str, password: str
    ) -> bool:
        try:
            from keyring.backends.macOS import api
            from keyring.errors import KeyringError, KeyringLocked, PasswordSetError
        except Exception:
            return False

        try:
            self._macos_update_generic_password(api, service, account, password)
        except api.NotFound:
            self._keyring().set_password(service, account, password)
        except api.KeychainDenied as error:
            raise KeyringLocked(f"Can't store password on keychain: {error}") from error
        except api.Error as error:
            raise PasswordSetError(f"Can't store password on keychain: {error}") from error
        except Exception as error:
            raise KeyringError(f"Can't store password on keychain: {error}") from error
        return True

    def _macos_update_generic_password(
        self, api, service: str, account: str, password: str
    ) -> None:
        SecItemUpdate = api._sec.SecItemUpdate
        SecItemUpdate.restype = c_int32
        SecItemUpdate.argtypes = (c_void_p, c_void_p)

        query = api.create_query(
            kSecClass=api.k_("kSecClassGenericPassword"),
            kSecAttrService=service,
            kSecAttrAccount=account,
        )
        attributes = api.create_query(kSecValueData=password)
        status = SecItemUpdate(query, attributes)
        api.Error.raise_for_status(status)

    def save_refresh_token(self, instance_url: str, refresh_token: str) -> None:
        if not refresh_token:
            raise ValueError("A blank refresh token cannot be stored.")
        self._set_password(self.SERVICE_NAME, instance_url, refresh_token)

    def load_refresh_token(self, instance_url: str) -> str | None:
        return self._load_and_migrate(instance_url)

    def delete_refresh_token(self, instance_url: str) -> None:
        self._delete_password(self.SERVICE_NAME, instance_url)
        self._delete_legacy_password(instance_url)

    def save_api_token(self, instance_url: str, token: str) -> None:
        """Save a manually supplied HA API token in the OS vault, not a file."""
        if not token:
            raise ValueError("A blank API token cannot be stored.")
        self._set_password(
            self.SERVICE_NAME,
            f"{self.API_TOKEN_PREFIX}{instance_url}",
            token,
        )

    def load_api_token(self, instance_url: str) -> str | None:
        return self._load_and_migrate(f"{self.API_TOKEN_PREFIX}{instance_url}")

    def delete_api_token(self, instance_url: str) -> None:
        account = f"{self.API_TOKEN_PREFIX}{instance_url}"
        self._delete_password(self.SERVICE_NAME, account)
        self._delete_legacy_password(account)

    def _load_and_migrate(self, account: str) -> str | None:
        value = self._get_password(self.SERVICE_NAME, account)
        if value is not None:
            return value
        value = self._get_password(self.LEGACY_SERVICE_NAME, account)
        if value is not None:
            self._set_password(self.SERVICE_NAME, account, value)
            self._delete_legacy_password(account)
        return value

    def _delete_legacy_password(self, account: str) -> None:
        try:
            self._delete_password(self.LEGACY_SERVICE_NAME, account)
        except CredentialStoreUnavailable:
            # The current credential operation already succeeded. A legacy vault
            # cleanup failure must not make the user lose access to the new entry.
            pass
